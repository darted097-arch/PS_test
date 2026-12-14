# -*- coding: utf-8 -*-
"""가상 장비 (--sim 또는 settings.ini 의 DEMOMODE=1).

실제 장비 대신 시리얼 포트처럼 동작한다. 세 장비가 하나의 가상 DUT 를 공유해서
AC 를 켜야 전압이 나오고, 로드 전류를 걸면 전압이 조금 내려간다.
측정기는 v2 실측 로그와 같은 방식으로 동작한다 (val1? 응답 → 약 1.3초 뒤 SCAN OK 자동 송신).
"""
import random
import threading
import time


class World:
    """가상 DUT: 101/102 = 좌·우 +15V, 103/104 = 좌·우 -15V (측정기), 로드 CH1~4 = 좌-, 좌+, 우-, 우+"""
    RAIL = {"L+": 15.136, "R+": 15.131, "L-": -15.142, "R-": -15.139}
    METER_MAP = {101: "L+", 102: "R+", 103: "L-", 104: "R-"}
    LOAD_MAP = {1: "L-", 2: "L+", 3: "R-", 4: "R+"}

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.lock = threading.Lock()
        self.ac_on = False
        self.volt, self.freq = 0.0, 60.0
        self.load_i = {ch: 0.0 for ch in range(1, 9)}
        self.load_on = {ch: False for ch in range(1, 9)}

    def _rail_current(self, rail):
        return sum(self.load_i[ch] for ch, r in self.LOAD_MAP.items() if r == rail and self.load_on[ch])

    def rail(self, rail):
        if not self.ac_on or self.volt < 80:
            return 0.0
        base = self.RAIL[rail]
        drop = 0.13 * self._rail_current(rail)
        return base - drop if base > 0 else base + drop

    def meter(self, ch):
        rail = self.METER_MAP.get(ch)
        v = self.rail(rail) if rail else 0.0
        return v + self.rng.gauss(0, 0.0003) + (0.001 if not rail else 0.0)

    def load_v(self, ch):
        if ch not in self.LOAD_MAP:
            return 0.0
        return abs(self.rail(self.LOAD_MAP[ch])) - 0.03 * (1 if self.load_on[ch] else 0)

    def load_c(self, ch):
        if ch not in self.LOAD_MAP:
            return 0.0
        return self.load_i[ch] if (self.load_on[ch] and self.rail(self.LOAD_MAP[ch]) != 0) else 0.0


class _FakePort:
    """시리얼 포트 흉내: 응답을 예약 시각에 수신 버퍼로 넣는다."""
    term = b"\n"

    def __init__(self, world):
        self.w = world
        self.sched = []
        self.out = b""
        self.inbuf = b""
        self.is_open = True
        self.fault = None     # 시험용 고장 주입: "dead" 응답 없음, "broken" 포트 오류

    def _emit(self, text, delay=0.01, end=b"\n"):
        self.sched.append((time.monotonic() + delay, text.encode("latin-1") + end))

    def _pump(self):
        now = time.monotonic()
        due = sorted(x for x in self.sched if x[0] <= now)
        self.sched = [x for x in self.sched if x[0] > now]
        for _, b in due:
            self.out += b

    @property
    def in_waiting(self):
        if self.fault == "broken":
            raise OSError("가상 포트 끊김")
        self._pump()
        return len(self.out)

    def read(self, n=1):
        if self.fault == "broken":
            raise OSError("가상 포트 끊김")
        self._pump()
        if not self.out:
            time.sleep(0.005)
        d, self.out = self.out[:n], self.out[n:]
        return d

    def reset_input_buffer(self):
        self._pump()
        self.out = b""

    def close(self):
        self.is_open = False

    def write(self, data):
        if self.fault == "broken":
            raise OSError("가상 포트 끊김")
        if self.fault == "dead":
            return len(data)
        self.inbuf += data
        while b"\n" in self.inbuf:
            line, self.inbuf = self.inbuf.split(b"\n", 1)
            cmd = line.decode("ascii").strip()
            if cmd:
                with self.w.lock:
                    self.handle(cmd)
        return len(data)

    def handle(self, cmd):
        raise NotImplementedError


class FakeAC(_FakePort):
    def __init__(self, world):
        super().__init__(world)
        self.err = []
        self.rng = "LOW"
        self.set_v, self.set_f, self.lim = 0.0, 60.0, 16.2

    def handle(self, cmd):
        c = cmd.upper()
        w = self.w
        if c == "*IDN?":
            self._emit("Chroma ATE,61604,005030,1.90  ,1.70  ,1.80")
        elif c in ("*CLS", "OUTP:PROT:CLE", "SYST:LOC"):
            pass
        elif c == "SYST:ERR?":
            self._emit(self.err.pop(0) if self.err else '0,"No error"')
        elif c.startswith("VOLT:RANG "):
            self.rng = c.split()[1]
        elif c.startswith("VOLT:AC "):
            v = float(c.split()[1])
            if v > (150 if self.rng == "LOW" else 300):
                self.err.append('-222,"Data out of range"')
            else:
                self.set_v = v
        elif c.startswith("FREQ "):
            self.set_f = float(c.split()[1])
        elif c.startswith("CURR:LIM "):
            self.lim = float(c.split()[1])
        elif c == "OUTP ON":
            w.ac_on, w.volt, w.freq = True, self.set_v, self.set_f
        elif c == "OUTP OFF":
            w.ac_on = False
        elif c == "OUTP?":
            self._emit("ON" if w.ac_on else "OFF")
        elif c == "MEAS:VOLT:ACDC?":
            self._emit(f"{(w.volt + w.rng.gauss(0, 0.05)) if w.ac_on else 0.0:.2f}")
        elif c == "MEAS:FREQ?":
            self._emit(f"{w.freq if w.ac_on else 0.0:.2f}")
        else:
            self.err.append('-100,"Command error"')


class FakeLoad(_FakePort):
    def __init__(self, world):
        super().__init__(world)
        self.ch = 1
        self.mode = {ch: "CCL" for ch in range(1, 9)}

    def handle(self, cmd):
        c = cmd.upper()
        w = self.w
        if c == "*IDN?":
            self._emit("GW,PEL-2004,GEO131298,V2.07")
        elif c in ("*CLS",):
            pass
        elif c == "*RDT?":
            self._emit("2020L,2020R,2020L,2020R,0,0,0,0")     # 지금 장비와 같은 구성 (듀얼 모듈 2개)
        elif c.startswith(":CHAN "):
            self.ch = int(c.split()[1])
        elif c.startswith(":MODE "):
            self.mode[self.ch] = c.split()[1]
        elif c.startswith(":CURR:STAT:L1 "):
            w.load_i[self.ch] = float(c.split()[1])
        elif c == ":CURR:STAT:L1?":
            self._emit(f"{w.load_i[self.ch]:.5f}")
        elif c == ":LOAD ON":
            w.load_on[self.ch] = True
        elif c == ":LOAD OFF":
            w.load_on[self.ch] = False
        elif c == ":LOAD?":
            self._emit("1" if w.load_on[self.ch] else "0")
        elif c == ":MEAS:ALLV?":
            vals = [w.load_v(ch) for ch in range(1, 9)]
            self._emit(",".join(f"{max(v, 0):.4f}" for v in vals))
        elif c == ":MEAS:ALLC?":
            vals = [w.load_c(ch) for ch in range(1, 9)]
            self._emit(",".join(f"{v:.4f}" for v in vals))


class FakeMeter(_FakePort):
    """응답 줄끝 LF+CR. step 이 끝나면 SCAN OK 를 스스로 보낸다."""

    def __init__(self, world):
        super().__init__(world)
        self.opened = set()
        self.coun = 1
        self.func = 0
        self.cur = None
        self.pending_val1 = 0   # step 밖의 val1? (다음 step 시작 때 과도값으로 나옴)

    def write(self, data):
        # 측정기는 \r\n 종단
        return super().write(data.replace(b"\r", b""))

    def _val(self, ch):
        v = self.w.meter(ch)
        return f"{v:.4E}".replace("E+0", "E").replace("E+", "E")

    def handle(self, cmd):
        c = cmd.lower()
        end = b"\n\r"
        if c == "*idn?":
            self._emit("GW,GDM8255A,2.30", 0.015, end)
        elif c.startswith("rout:mult:open"):
            a, b = [int(x) for x in c.split()[1].split(",")]
            self.opened = set(range(a, b + 1))
        elif c.startswith("rout:mult:clos"):
            a, b = [int(x) for x in c.split()[1].split(",")]
            self.opened -= set(range(a, b + 1))
        elif c.startswith("rout:coun"):
            self.coun = int(c.split()[1])
        elif c.startswith("rout:func"):
            self.func = int(c.split()[1])
            if self.func == 2:
                self.cur = min(self.opened) if self.opened else 101
                if self.pending_val1:
                    self._emit("0.5993E1", 0.02, end)   # 이전 step 밖 val1? 의 과도값
                    self.pending_val1 = 0
                self._emit("SCAN OK", 0.18 * self.coun, end)
                self.step_end = time.monotonic() + 0.18 * self.coun
        elif c == "val1?":
            if self.func == 2 and time.monotonic() < getattr(self, "step_end", 0):
                self._emit(self._val(self.cur), 0.15, end)
            else:
                self.pending_val1 += 1
        # 그 외 설정 명령은 응답 없음


def make_port(kind, world):
    return {"AC": FakeAC, "LOAD": FakeLoad, "METER": FakeMeter}[kind](world)
