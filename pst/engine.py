# -*- coding: utf-8 -*-
"""장비 제어 엔진.

- 장비 하나당 작업 스레드 하나. 버튼 명령과 자동 갱신이 같은 큐를 거쳐 포트 충돌이 없다.
- 화면에는 events 큐로만 알린다 (다른 스레드에서 위젯을 건드리지 않음).
- 안전 순서는 항상 로드 OFF → AC OFF. AC OFF 버튼, 시험 시간 종료, EXIT, 창 닫기, AC 통신 장애 모두 같다.
- 로드는 주기적으로 조회하지 않는다 (오래 조회하면 로드가 멈춘 적이 있음).
  연결·설정 적용·ON/OFF·측정 시작 전·측정 종료 후·[지금 읽기] 때만 읽는다.
  로드가 응답하지 않으면 연결을 해제하고 안내만 한다. 측정은 계속한다.
"""
import concurrent.futures as cf
import datetime as dt
import logging
import queue
import threading
import time

from . import sim
from .config import LOAD_CHANNELS
from .csvlog import CsvLogger
from .instruments import ACSource, CommError, Load, Meter, open_serial

log = logging.getLogger("pst")
LABEL = {"AC": "AC 소스", "LOAD": "로드", "METER": "측정기"}


class Worker(threading.Thread):
    def __init__(self, name):
        super().__init__(name=name, daemon=True)
        self.q = queue.Queue()
        self.busy = False
        self.start()

    def submit(self, fn, *a, **kw):
        fut = cf.Future()
        self.q.put((fut, fn, a, kw))
        return fut

    def idle(self):
        return self.q.empty() and not self.busy

    def run(self):
        while True:
            item = self.q.get()
            if item is None:
                return
            fut, fn, a, kw = item
            if not fut.set_running_or_notify_cancel():
                continue
            self.busy = True
            try:
                fut.set_result(fn(*a, **kw))
            except BaseException as e:   # noqa: BLE001 - 호출한 쪽에서 처리
                fut.set_exception(e)
            finally:
                self.busy = False


class Controller:
    POLL_S = 2.0          # AC 상태 갱신 주기 (로드는 주기 조회 안 함)
    FAIL_LIMIT = 3        # 연속 통신 실패 이 횟수면 연결 끊김으로 처리

    def __init__(self, settings, events, force_sim=False):
        self.s = settings
        self.ev = events
        self.force_sim = force_sim
        self.world = None
        self.ac = self.load = self.meter = None
        self.w = {k: Worker(k) for k in ("AC", "LOAD", "METER", "SEQ")}
        self.ac_output = False
        self.ac_applied = None
        self.load_state = {ch: False for ch in LOAD_CHANNELS}
        self.load_present = []            # 모듈이 있는 로드 채널 (연결할 때 *RDT? 로 확인)
        self.load_applied = {ch: 0.0 for ch in LOAD_CHANNELS}
        self.measuring = False
        self.stop_evt = threading.Event()
        self.abort_reason = None
        self.fail = {"AC": 0}
        self._closing = False
        threading.Thread(target=self._poller, name="poller", daemon=True).start()

    # ---------- 공통 ----------
    @property
    def sim(self):
        return self.force_sim or self.s.demo

    def emit(self, kind, **d):
        self.ev.put((kind, d))

    def dev(self, kind):
        return {"AC": self.ac, "LOAD": self.load, "METER": self.meter}[kind]

    def connected(self, kind):
        return self.dev(kind) is not None

    def _guard(self, kind, fn, *a):
        """장비 작업을 그 장비 스레드에 넣는다. 실패는 화면에 오류로 알린다."""
        if not self.connected(kind):
            self.emit("error", msg=f"{LABEL[kind]}가 연결되지 않았습니다. 메뉴의 [연결하기]를 먼저 하세요.")
            return None

        def wrapped():
            try:
                return fn(*a)
            except CommError as e:
                log.error("%s: %s", kind, e)
                self.emit("error", msg=str(e))
                self._comm_fail(kind, str(e))
        return self.w[kind].submit(wrapped)

    def _open(self, kind):
        if self.sim:
            if self.world is None:
                self.world = sim.World()
            return sim.make_port(kind, self.world)
        port = self.s.get("COM PORT", kind)
        try:
            return open_serial(port, self.s.getint("COM PORT", "BAUD", 19200))
        except Exception as e:
            raise CommError(f"{LABEL[kind]} {port} 열기 실패: {e}")

    # ---------- 연결 ----------
    def connect_all(self):
        return self.w["SEQ"].submit(self._connect_all)

    def _connect_all(self):
        for kind in ("AC", "LOAD", "METER"):
            if self.connected(kind):
                continue
            try:
                self.w[kind].submit(self._connect_one, kind).result(timeout=30)
            except Exception as e:
                log.error("연결 실패 %s: %s", kind, e)
                self.emit("conn", dev=kind, ok=False, msg=str(e))

    def _connect_one(self, kind):
        port = self._open(kind)
        try:
            if kind == "AC":
                d = ACSource(port)
                idn = d.identify()
                self.ac = d
                self.ac_output = d.output_state()
                self.emit("ac_output", on=self.ac_output)
            elif kind == "LOAD":
                d = Load(port)
                idn = d.identify()
                present, mods = d.modules()
                for ch in LOAD_CHANNELS:
                    if ch in present:
                        self.load_state[ch], self.load_applied[ch] = d.read_channel(ch)
                    else:
                        self.load_state[ch], self.load_applied[ch] = False, 0.0
                self.load_present = present
                log.info("로드 모듈: %s → 사용 채널 %s", mods, present)
                self.load = d
                self.emit("load_modules", present=list(present))
                self.emit("load_applied", values=dict(self.load_applied))
                self.emit("load_state", states=dict(self.load_state))
                self._read_load()
            else:
                d = Meter(port, gap=self.s.getfloat("METER", "CMD_GAP", 0.10),
                          rout_del=self.s.getint("METER", "ROUT_DEL", 100),
                          rout_coun=self.s.getint("METER", "ROUT_COUN", 7),
                          step_timeout=self.s.getfloat("METER", "STEP_TIMEOUT", 10.0))
                idn = d.identify()
                self.meter = d
        except Exception:
            try:
                port.close()
            except Exception:
                pass
            raise
        if kind in self.fail:
            self.fail[kind] = 0
        log.info("연결 %s: %s", kind, idn)
        self.emit("conn", dev=kind, ok=True, msg=idn)

    def disconnect_all(self):
        return self.w["SEQ"].submit(self._shutdown, False)

    @staticmethod
    def _close_quiet(d, name, timeout=3.0):
        """멈춘 장비는 포트 닫기도 멈출 수 있다 → 제한 시간 안에 안 끝나면 포기 (앱이 붙잡히지 않게)"""
        def run():
            try:
                d.close()
            except Exception:
                pass
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            log.error("%s 포트 닫기가 %.0f초 안에 끝나지 않음 (장비 멈춤 의심)", name, timeout)

    def _drop(self, kind):
        d = self.dev(kind)
        if d is None:
            return
        if kind == "AC":
            self.ac = None
        elif kind == "LOAD":
            self.load = None
        else:
            self.meter = None
        self._close_quiet(d, kind)
        self.emit("conn", dev=kind, ok=False, msg="연결 해제")

    def _comm_fail(self, kind, msg):
        if kind not in self.fail:
            return
        self.fail[kind] += 1
        log.error("%s 통신 실패 %d/%d: %s", kind, self.fail[kind], self.FAIL_LIMIT, msg)
        if self.fail[kind] < self.FAIL_LIMIT:
            return
        log.error("%s 연속 통신 실패 → 연결 끊김 처리", kind)
        self._drop(kind)
        self.emit("error", msg=f"{LABEL[kind]} 통신이 끊겼습니다: {msg}")
        if self.measuring:
            self.abort_reason = f"{LABEL[kind]} 통신 끊김"
            self.stop_evt.set()
        else:
            self.w["SEQ"].submit(self._safe_off)

    # ---------- 자동 갱신 ----------
    def _poller(self):
        while not self._closing:
            time.sleep(self.POLL_S)
            if self.ac is not None and self.w["AC"].idle():
                self.w["AC"].submit(self._poll_ac)

    def _poll_ac(self):
        if self.ac is None:
            return
        try:
            v, f = self.ac.measure()
            on = self.ac.output_state()
            self.fail["AC"] = 0
        except CommError as e:
            self._comm_fail("AC", str(e))
            return
        if on != self.ac_output:
            if self.ac_output and not on:
                self.emit("msg", text="AC 출력이 꺼졌습니다 (보호 동작 또는 앞판 조작 확인)")
            self.ac_output = on
            self.emit("ac_output", on=on)
        self.emit("ac_meas", volt=v, freq=f)

    # ---------- AC ----------
    def ac_apply(self, rng, volt, freq, lim):
        def job():
            self.ac.apply(rng, volt, freq, lim)
            self.ac_applied = dict(range=rng, volt=volt, freq=freq, lim=lim)
            self.emit("ac_applied", **self.ac_applied)
            self.emit("msg", text=f"AC 설정 적용: {rng} {volt:g} V / {freq:g} Hz / 전류제한 {lim:.2f} A (출력은 꺼진 상태)")
        return self._guard("AC", job)

    def ac_on(self):
        def job():
            self.ac_output = self.ac.output(True)
            self.emit("ac_output", on=self.ac_output)
            self.emit("msg", text="AC 출력 ON" if self.ac_output else "AC 출력이 켜지지 않았습니다")
        return self._guard("AC", job)

    def ac_off(self):
        """항상 로드를 먼저 끄고 AC 를 끈다."""
        return self.w["SEQ"].submit(self._safe_off)

    def _ac_off_raw(self):
        self.ac_output = self.ac.output(False)
        self.emit("ac_output", on=self.ac_output)

    # ---------- 로드 ----------
    def _load_job(self, fn, read_after=True):
        """로드 작업은 모두 여기를 거친다. 끝나면 판독값을 한 번 읽는다 (명령 2개)."""
        if self.load is None:
            self.emit("error", msg="로드가 연결되지 않았습니다. 메뉴의 [연결하기]를 먼저 하세요.")
            return None

        def wrapped():
            if self.load is None:
                return None
            try:
                r = fn()
                if read_after:
                    self._read_load()
                return r
            except CommError as e:
                log.error("LOAD 명령 실패: %s", e)
                self._load_failed(str(e))
        return self.w["LOAD"].submit(wrapped)

    def _read_load(self):
        v, c = self.load.measure()
        self.emit("load_meas", volts=v, currs=c, at=time.strftime("%H:%M:%S"))

    def _load_failed(self, msg):
        """명령이 실패하면 *IDN? 로 한 번만 살아 있는지 확인한다."""
        try:
            self.load.identify()
            self.emit("error", msg=f"로드 명령이 실패했습니다: {msg}\n로드는 응답합니다. 다시 시도하세요.")
            return
        except CommError:
            pass
        log.error("LOAD 응답 없음 → 연결 해제 (측정 중=%s)", self.measuring)
        self._drop("LOAD")
        text = ("로드가 응답하지 않습니다.\n"
                "로드 전원을 껐다 켜고 (USB 연결이면 케이블도 다시 꽂고) 메뉴 [연결하기 → 모두 연결]을 하세요.")
        if self.measuring:
            text += "\n\n측정은 계속합니다. 로드는 마지막 설정대로 부하를 유지하고 있을 가능성이 큽니다."
        self.emit("error", msg=text)

    def load_read(self):
        """[지금 읽기]"""
        return self._load_job(lambda: None)

    def load_apply(self, currents):
        def job():
            for ch, amps in currents.items():
                self.load_applied[ch] = self.load.apply_current(ch, amps)
            self.emit("load_applied", values=dict(self.load_applied))
            self.emit("msg", text="로드 설정 적용: " + ", ".join(
                f"CH{ch}={self.load_applied[ch]:.3f}A" for ch in currents) + " (부하는 꺼진 상태)")
        return self._load_job(job)

    def load_on(self, channels):
        def job():
            for ch in channels:
                self.load_state[ch] = self.load.set_load(ch, True)
            self.emit("load_state", states=dict(self.load_state))
            self.emit("msg", text="로드 ON: " + ", ".join(f"CH{ch}" for ch in channels))
        return self._load_job(job)

    def load_off_all(self):
        return self._load_job(self._load_off_raw)

    def _load_off_raw(self):
        for ch in self.load_present:
            self.load_state[ch] = self.load.set_load(ch, False)
        self.emit("load_state", states=dict(self.load_state))

    def any_load_on(self):
        return any(self.load_state.values())

    # ---------- 안전 정지 ----------
    def _safe_off(self):
        """로드 OFF → AC OFF. 한쪽이 실패해도 다른 쪽은 시도한다."""
        errs = []
        if self.load is not None:
            try:
                self.w["LOAD"].submit(self._load_off_raw).result(timeout=20)
            except Exception as e:
                errs.append(f"로드 OFF 실패: {e}")
            else:
                try:
                    self.w["LOAD"].submit(self._read_load).result(timeout=10)
                except Exception as e:     # 판독 실패는 안전 정지 실패가 아님
                    log.warning("로드 OFF 후 판독 실패: %s", e)
        elif self.any_load_on():
            errs.append("로드와 통신할 수 없어 부하를 끄지 못했습니다.")
        if self.ac is not None:
            try:
                self.w["AC"].submit(self._ac_off_raw).result(timeout=20)
            except Exception as e:
                errs.append(f"AC OFF 실패: {e}")
        for e in errs:
            log.error(e)
            self.emit("error", msg=e + "\n장비 앞판에서 직접 꺼주세요.")
        if not errs:
            self.emit("msg", text="로드 OFF → AC OFF 완료")
        return not errs

    def leave_screen(self):
        """EXIT: 측정 정지 → 로드 OFF → AC OFF"""
        return self.w["SEQ"].submit(self._leave)

    def _leave(self):
        self._stop_and_wait()
        return self._safe_off()

    def _stop_and_wait(self, timeout=20):
        if self.measuring:
            self.stop_evt.set()
            end = time.monotonic() + timeout
            while self.measuring and time.monotonic() < end:
                time.sleep(0.1)

    def shutdown(self):
        """창 닫기: 측정 정지 → 로드 OFF → AC OFF → 로컬 복귀 → 포트 닫기"""
        return self.w["SEQ"].submit(self._shutdown, True)

    def _shutdown(self, final):
        self._stop_and_wait()
        self._safe_off()
        if self.ac is not None:
            try:
                self.w["AC"].submit(self.ac.local).result(timeout=5)
            except Exception:
                pass
        for kind in ("METER", "LOAD", "AC"):
            d = self.dev(kind)
            if d is not None:
                try:
                    if kind == "METER":
                        self.w[kind].submit(d.close).result(timeout=10)
                    self._drop(kind)
                except Exception:
                    pass
        if final:
            self._closing = True

    # ---------- 측정 ----------
    def start_measure(self, channels, duration_s, meta, csv_path):
        if not self.connected("METER"):
            self.emit("error", msg="측정기가 연결되지 않았습니다. 메뉴의 [연결하기]를 먼저 하세요.")
            return False
        if self.measuring:
            return False
        self.stop_evt.clear()
        self.abort_reason = None
        if self.load is not None:
            self.load_read()                  # 측정 시작 직전 로드 판독 (명령 2개)
        self.measuring = True
        self.w["METER"].submit(self._measure_job, list(channels), duration_s, meta, csv_path)
        return True

    def stop_measure(self):
        self.stop_evt.set()

    def _step(self, ch, card_b, offsets):
        v, why = self.meter.step(ch, card_b, self.stop_evt)
        if v is not None:
            v += offsets.get(ch, 0.0)
            log.info("측정 %s = %.4f V", ch, v)
        elif why and why != "중단":
            log.warning("측정 %s = 무효 (%s)", ch, why)
        return v, why

    def _reconnect_meter(self):
        port_obj = self.meter.p if self.meter else None
        try:
            if port_obj:
                port_obj.close()
        except Exception:
            pass
        for i in range(3):
            if self.stop_evt.wait(3.0):
                return False
            self.emit("msg", text=f"측정기 재연결 시도 {i + 1}/3")
            try:
                port = self._open("METER")
                m = Meter(port, gap=self.meter.gap, rout_del=self.meter.rout_del,
                          rout_coun=self.meter.rout_coun, step_timeout=self.meter.step_timeout)
                m.identify()
                self.meter = m
                self.emit("msg", text="측정기 재연결 성공")
                return True
            except Exception as e:
                log.error("측정기 재연결 실패: %s", e)
        return False

    def _measure_job(self, channels, duration_s, meta, csv_path):
        offsets = self.s.offsets()
        card_b = any(ch >= 200 for ch in channels)
        try:
            logger = CsvLogger(csv_path, meta, channels)
        except OSError as e:
            self.measuring = False
            self.emit("error", msg=f"CSV 파일을 만들 수 없습니다: {e}")
            self.emit("meas_stopped", reason="CSV 생성 실패", completed=False, error=True, rows=0)
            return
        t0 = time.monotonic()
        log.info("측정 시작: 채널 %s, %d초, %s", channels, duration_s, csv_path)
        self.emit("meas_started", path=csv_path, t0=t0, duration=duration_s)
        reason, completed, failed = "사용자 정지", False, False
        bad_run = 0                       # 연속 무효 수
        bad_limit = max(2 * len(channels), 4)
        try:
            while not self.stop_evt.is_set():
                if time.monotonic() - t0 >= duration_s:
                    completed, reason = True, "시험 시간 종료"
                    break
                cyc0 = time.monotonic()
                row, row_ts = {}, None
                for ch in channels:
                    if self.stop_evt.is_set():
                        break
                    ts = dt.datetime.now()
                    try:
                        v, why = self._step(ch, card_b, offsets)
                    except CommError as e:
                        log.error("측정기 통신 오류: %s", e)
                        if not self._reconnect_meter():
                            raise
                        v, why = None, "통신 오류"
                    if why == "중단":
                        break
                    bad_run = bad_run + 1 if v is None else 0
                    if bad_run >= bad_limit:
                        self.emit("msg", text=f"측정기 연속 무효 {bad_run}회 → 재연결 시도")
                        log.error("측정기 연속 무효 %d회 → 재연결", bad_run)
                        if not self._reconnect_meter():
                            raise CommError(f"측정기 응답 없음 (연속 무효 {bad_run}회, 재연결 실패)")
                        bad_run = 0
                    row_ts = row_ts or ts
                    row[ch] = v
                    self.emit("meas_value", ch=ch, value=v, reason=why, one_shot=False)
                if row:
                    logger.write(row_ts, row)
                if len(row) == len(channels):
                    self.emit("cycle", seconds=time.monotonic() - cyc0)
        except CommError as e:
            failed, reason = True, f"측정기 통신 실패: {e}"
        except Exception as e:     # noqa: BLE001
            log.exception("측정 중 오류")
            failed, reason = True, f"오류: {e}"
        finally:
            logger.close()
            self.measuring = False
        if self.abort_reason and not failed:
            failed, reason = True, self.abort_reason
        info = dict(reason=reason, completed=completed, error=failed, rows=logger.n, path=csv_path)
        log.info("측정 종료: %s (%d줄) %s", reason, logger.n, csv_path)
        if completed or failed:
            # 측정 정지 → 로드 OFF → AC OFF → 화면에 알림 (로드 OFF 후 판독 포함)
            self.w["SEQ"].submit(lambda: (self._safe_off(), self.emit("meas_stopped", **info)))
        else:
            self.emit("meas_stopped", **info)
            if self.load is not None:
                self.load_read()              # 측정 종료 후 로드 판독

    def one_shot(self, channels):
        if self.measuring:
            return None
        offsets = self.s.offsets()
        card_b = any(ch >= 200 for ch in channels)

        def job():
            try:
                for ch in channels:
                    v, why = self._step(ch, card_b, offsets)
                    self.emit("meas_value", ch=ch, value=v, reason=why, one_shot=True)
            finally:
                self.emit("one_shot_done")
        return self._guard("METER", job)
