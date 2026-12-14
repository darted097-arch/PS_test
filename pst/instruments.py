# -*- coding: utf-8 -*-
"""장비 드라이버. 정리본에서 검증된 명령과 v2 실측에서 확정된 측정기 방식만 쓴다.

- AC 소스 Chroma 61604 : 종단 \\n, 명령마다 따로 보내고 SYST:ERR? 로 확인 (';' 로 합치지 않음)
- 로드 GW PEL-2004     : 종단 \\n, 명령 간격 0.1초 (몰아 보내면 멈춤), 응답에 이전 응답이 ';' 로 붙을 수 있음
- 측정기 GW GDM-8255A  : 종단 \\r\\n, 응답 줄끝 LF+CR, step 모드.
    step 이 끝나면 측정기가 'SCAN OK' 를 스스로 보낸다. 질의 없이 받아서 비우면 밀림이 생기지 않는다.
    val1? 는 step 안에서만 보낸다 (step 밖의 val1? 는 다음 step 시작 때 과도값으로 끼어든다).
"""
import logging
import re
import time

log = logging.getLogger("pst")


class CommError(Exception):
    pass


def open_serial(port, baud):
    import serial
    return serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.05,
                         write_timeout=2, xonxoff=False, rtscts=False, dsrdtr=False)


def detect_ports(baud=19200):
    """연결된 COM 포트마다 *IDN? 을 보내 AC/로드/측정기를 찾는다. {'AC': 'COM20', ...}"""
    from serial.tools import list_ports
    found = {}
    for info in list_ports.comports():
        try:
            s = open_serial(info.device, baud)
        except Exception:
            continue
        try:
            for term in (b"\n", b"\r\n"):
                s.reset_input_buffer()
                s.write(b"*IDN?" + term)
                data, end = b"", time.monotonic() + 1.0
                while time.monotonic() < end:
                    data += s.read(s.in_waiting or 1)
                txt = data.decode("ascii", "replace").upper()
                kind = "AC" if "61604" in txt else "LOAD" if "PEL" in txt else "METER" if "GDM" in txt else None
                if kind:
                    found.setdefault(kind, info.device)
                    break
        except Exception:
            pass
        finally:
            try:
                s.close()
            except Exception:
                pass
    return found


def fmt_num(x):
    """정수면 정수로 (시험 조건 115/60 등은 정수로 검증됨)"""
    x = float(x)
    return str(int(x)) if x.is_integer() else f"{x:g}"


def to_float(s, who):
    try:
        return float(s.strip())
    except (ValueError, AttributeError):
        raise CommError(f"{who} 응답을 숫자로 못 읽음: {s!r}")


class LineDevice:
    """\\n 종단 장비 공통 (AC, 로드)"""
    name = "?"

    def __init__(self, port, gap, timeout=2.0):
        self.p = port
        self.gap = gap
        self.timeout = timeout
        self.buf = b""
        self.last = 0.0

    def write(self, cmd):
        el = time.monotonic() - self.last
        if el < self.gap:
            time.sleep(self.gap - el)
        try:
            self.p.write((cmd + "\n").encode("ascii"))
        except Exception as e:
            raise CommError(f"{self.name} 쓰기 실패: {e}")
        self.last = time.monotonic()
        log.debug("%s TX %s", self.name, cmd)

    def readline(self):
        end = time.monotonic() + self.timeout
        while True:
            m = re.search(rb"[\r\n]", self.buf)
            if m:
                raw, self.buf = self.buf[:m.start()], self.buf[m.end():]
                if raw.strip():
                    txt = raw.decode("ascii", "replace").strip()
                    log.debug("%s RX %s", self.name, txt)
                    return txt
                continue
            if time.monotonic() > end:
                raise CommError(f"{self.name} 응답 없음")
            try:
                n = self.p.in_waiting
                chunk = self.p.read(n if n else 1)
            except Exception as e:
                raise CommError(f"{self.name} 읽기 실패: {e}")
            if chunk:
                self.buf += chunk

    def query(self, cmd):
        self.flush()
        self.write(cmd)
        return self.readline()

    def flush(self):
        try:
            self.p.reset_input_buffer()
        except Exception:
            pass
        self.buf = b""

    def close(self):
        try:
            self.p.close()
        except Exception:
            pass


class ACSource(LineDevice):
    name = "AC"

    def __init__(self, port):
        super().__init__(port, gap=0.05)

    def identify(self):
        idn = self.query("*IDN?")
        if "61604" not in idn and "CHROMA" not in idn.upper():
            raise CommError(f"AC 소스 응답이 아님: {idn}")
        self.write("*CLS")
        return idn

    def _check(self, cmd):
        self.write(cmd)
        err = self.query("SYST:ERR?")
        if not err.lstrip("+").startswith("0"):
            raise CommError(f"AC '{cmd}' 오류: {err}")

    def apply(self, rng, volt, freq, curr_lim):
        """레인지 → 전압 → 주파수 → 전류제한. 출력은 건드리지 않는다."""
        self._check(f"VOLT:RANG {rng}")
        self._check(f"VOLT:AC {fmt_num(volt)}")
        self._check(f"FREQ {fmt_num(freq)}")
        self._check(f"CURR:LIM {curr_lim:.2f}")

    def output_state(self):
        st = self.query("OUTP?").strip().upper()
        return st.startswith("ON") or st == "1"

    def output(self, on):
        if on:
            self._check("OUTP:PROT:CLE")
            self._check("OUTP ON")
        else:
            self.write("OUTP OFF")
        return self.output_state()

    def measure(self):
        v = to_float(self.query("MEAS:VOLT:ACDC?"), "AC 전압")
        f = to_float(self.query("MEAS:FREQ?"), "AC 주파수")
        return v, f

    def local(self):
        self.write("SYST:LOC")


class Load(LineDevice):
    name = "LOAD"

    def __init__(self, port):
        super().__init__(port, gap=0.1)

    def _q(self, cmd):
        return self.query(cmd).split(";")[-1].strip()

    def identify(self):
        r = self.query("*IDN?")
        seg = [s for s in r.split(";") if "PEL" in s.upper()]
        if not seg:
            raise CommError(f"로드 응답이 아님: {r}")
        self.write("*CLS")
        return seg[0].strip()

    def apply_current(self, ch, amps):
        """CCL 모드로 전류만 설정 (부하는 켜지 않음). 장비에서 다시 읽은 값을 돌려준다."""
        self.write(f":CHAN {ch}")
        self.write(":MODE CCL")
        self.write(f":CURR:STAT:L1 {amps:.3f}")
        return to_float(self._q(":CURR:STAT:L1?"), f"로드 CH{ch} 전류")

    def set_load(self, ch, on):
        self.write(f":CHAN {ch}")
        self.write(":LOAD ON" if on else ":LOAD OFF")
        r = self._q(":LOAD?").upper()
        return r in ("1", "ON")

    def modules(self):
        """*RDT? → 채널 1~8 모듈 종류. 빈 채널은 '0'. 모듈이 있는 채널 번호 목록을 돌려준다."""
        r = self._q("*RDT?")
        mods = [x.strip() for x in r.split(",")]
        if len(mods) < 8:
            raise CommError(f"로드 *RDT? 응답 이상: {r}")
        return [i + 1 for i, m in enumerate(mods[:8]) if m not in ("0", "")], mods[:8]

    def read_channel(self, ch):
        """연결 직후 채널 상태 확인: (부하 ON 여부, 설정 전류)"""
        self.write(f":CHAN {ch}")
        on = self._q(":LOAD?").upper() in ("1", "ON")
        amps = to_float(self._q(":CURR:STAT:L1?"), f"로드 CH{ch} 전류")
        return on, amps

    def measure(self):
        v = [to_float(x, "로드 전압") for x in self._q(":MEAS:ALLV?").split(",")]
        c = [to_float(x, "로드 전류") for x in self._q(":MEAS:ALLC?").split(",")]
        if len(v) < 8 or len(c) < 8:
            raise CommError("로드 측정 응답 길이 이상")
        return v[:8], c[:8]


# ---------------- 측정기 ----------------
VALUE_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def classify(raw):
    """수신 한 줄 → (종류, 값): scanok / garbled / value / idn / other"""
    if b"AN OK" in raw:                  # 'SCAN OK', 앞 글자 깨진 'SAN OK'
        return "scanok", None
    if any(b >= 0x80 for b in raw):      # 앞 두 글자 깨짐
        return "garbled", raw
    s = raw.decode("ascii").strip()
    if VALUE_RE.match(s) and ("." in s or "e" in s.lower()):
        return "value", float(s)
    if "GDM" in s.upper():
        return "idn", s
    return "other", s


class Meter:
    name = "METER"
    EARLY = 0.08   # val1? 보낸 뒤 이보다 빨리 온 값은 이전 질의의 과도값으로 본다

    def __init__(self, port, gap=0.10, rout_del=100, rout_coun=7, step_timeout=10.0):
        self.p = port
        self.gap = gap
        self.rout_del = rout_del
        self.rout_coun = rout_coun
        self.step_timeout = step_timeout
        self.buf = b""
        self.last = 0.0
        self.dirty = False     # 직전 step 실패 → 다음 step 전에 버리는 step 1회

    def send(self, cmd, wait=0.0):
        el = time.monotonic() - self.last
        if el < self.gap:
            time.sleep(self.gap - el)
        try:
            self.p.write((cmd + "\r\n").encode("ascii"))
        except Exception as e:
            raise CommError(f"측정기 쓰기 실패: {e}")
        self.last = time.monotonic()
        log.debug("METER TX %s", cmd)
        if wait:
            time.sleep(wait)
        return self.last

    def _pop(self):
        while True:
            m = re.search(rb"[\r\n]", self.buf)
            if not m:
                return None
            raw, self.buf = self.buf[:m.start()], self.buf[m.end():]
            if raw.strip():
                return raw

    def readline(self, timeout):
        end = time.monotonic() + timeout
        while True:
            raw = self._pop()
            if raw is not None:
                log.debug("METER RX %r", raw)
                return raw
            if time.monotonic() > end:
                return None
            try:
                n = self.p.in_waiting
                chunk = self.p.read(n if n else 1)
            except Exception as e:
                raise CommError(f"측정기 읽기 실패: {e}")
            if chunk:
                self.buf += chunk

    def drain(self, quiet=0.3, max_time=3.0):
        """질의 없이 들어와 있는 줄을 조용해질 때까지 모두 읽는다."""
        got, end = [], time.monotonic() + max_time
        while time.monotonic() < end:
            raw = self.readline(quiet)
            if raw is None:
                break
            got.append(classify(raw))
        return got

    def flush(self):
        try:
            self.p.reset_input_buffer()
        except Exception:
            pass
        self.buf = b""

    def identify(self):
        self.flush()
        self.send("*IDN?")
        got = self.drain(quiet=1.0)
        idn = [v for k, v in got if k == "idn"]
        if not idn:
            raise CommError("측정기 응답 없음 (전원·RS-232 19200 설정 확인)")
        for cmd in ("*CLS", "conf:volt:dc 100", "sens:det:rate s"):
            self.send(cmd, 0.2)
        self.drain()
        self.dirty = False
        return idn[-1]

    def step(self, ch, card_b, abort=None):
        """채널 ch 를 step 1회 측정. (값 또는 None, 사유) 반환."""
        if self.dirty:
            log.info("METER 직전 실패 → 버리는 step (%s)", ch)
            self._step(ch, card_b, abort)
            self.dirty = False
        return self._step(ch, card_b, abort)

    def _step(self, ch, card_b, abort):
        left = self.drain(quiet=0.2)
        if left:
            log.warning("METER step 전 남은 줄 %d개: %s", len(left), left)
        self.send("rout:func 0", 0.3)
        self.send("rout:mult:clos 101,118", 0.3)
        if card_b:
            self.send("rout:mult:clos 201,218", 0.3)
        self.send(f"rout:mult:open {ch},{ch}", 0.15)
        self.send(f"rout:del {self.rout_del}")
        self.send(f"rout:coun {self.rout_coun}")
        self.send("rout:func 2")
        t_q = self.send("val1?")
        vals, scan_ok = [], False
        end = t_q + self.step_timeout
        while True:
            now = time.monotonic()
            if now >= end:
                break
            if abort is not None and abort.is_set():
                self.dirty = True
                return None, "중단"
            if scan_ok and any(t >= self.EARLY for t, _ in vals):
                break
            raw = self.readline(min(0.3, end - now))
            if raw is None:
                continue
            k, v = classify(raw)
            if k == "value":
                vals.append((time.monotonic() - t_q, v))
            elif k == "scanok":
                scan_ok = True
        good = [v for t, v in vals if t >= self.EARLY]
        early = [v for t, v in vals if t < self.EARLY]
        if early:
            log.warning("METER %s: val1? 직후 끼어든 값 %s (버림)", ch, early)
        if not scan_ok:
            self.dirty = True
            return None, "SCAN OK 없음"
        if not good:
            self.dirty = True
            return None, "값 없음"
        if len(good) > 1:
            log.warning("METER %s: 값 %d개 → 마지막 값 사용 %s", ch, len(good), good)
        return good[-1], ""

    def close(self, card_b=True):
        try:
            self.send("rout:func 0", 0.3)
            self.send("rout:mult:clos 101,118", 0.3)
            if card_b:
                self.send("rout:mult:clos 201,218", 0.3)
            self.send("syst:loc")
        except CommError:
            pass
        try:
            self.p.close()
        except Exception:
            pass
