# -*- coding: utf-8 -*-
"""System Setting & Calibration and Offset 화면. 값은 settings.ini 에 저장한다."""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from .config import METER_CHANNELS
from .ui_common import C, button, section

FIELDS = [   # (섹션, 키, 라벨, 너비, 형식)
    ("COM PORT", "AC", "AC 소스", 10, str),
    ("COM PORT", "LOAD", "로드", 10, str),
    ("COM PORT", "METER", "측정기", 10, str),
    ("COM PORT", "BAUD", "통신속도", 10, int),
    ("PROGRAM", "TEST_HOURS", "기본 시험 시간 (시간)", 6, int),
    ("PROGRAM", "TEST_MINUTES", "기본 시험 시간 (분)", 6, int),
    ("PROGRAM", "RESULT_DIR", "결과 저장 폴더", 34, str),
    ("USER", "TESTER", "시험자", 16, str),
    ("USER", "CHECKER", "확인자", 16, str),
    ("METER", "ROUT_DEL", "채널 전환 지연 (ms, rout:del)", 6, int),
    ("METER", "ROUT_COUN", "step 반복 수 (rout:coun)", 6, int),
    ("METER", "CMD_GAP", "명령 간격 (초)", 6, float),
    ("METER", "STEP_TIMEOUT", "step 최대 대기 (초)", 6, float),
]


class SettingsScreen(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=C["bg"])
        self.app, self.s, self.f = app, app.settings, app.fonts
        f = self.f
        tb = tk.Frame(self, bg=C["title_bg"], height=56)
        tb.pack(fill="x")
        tb.pack_propagate(False)
        tk.Label(tb, text="System Setting & Calibration and Offset", bg=C["title_bg"], fg=C["title_fg"],
                 font=f.s(20, True)).place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(tb, text="settings.ini", bg=C["title_bg"], fg=C["title_sub"], font=f.m(11)).place(
            relx=1.0, x=-16, rely=0.5, anchor="e")

        body = tk.Frame(self, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=10)
        left = tk.Frame(body, bg=C["bg"])
        left.pack(side="left", fill="y", padx=(0, 10))
        right = tk.Frame(body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True)

        self.vars = {}
        groups = {"COM PORT": "[COM PORT] 통신 포트", "PROGRAM": "[PROGRAM] 동작 설정", "USER": "[USER] 기본 시험자"}
        frames = {}
        for sec, title in groups.items():
            fr = section(left, f, title)
            fr.pack(fill="x", pady=(0, 10))
            frames[sec] = fr
        mf = section(right, f, "[METER] 측정기 측정 설정")
        frames["METER"] = mf
        rows = {}
        for sec, key, lbl, w, _ in FIELDS:
            fr = frames[sec]
            r = rows.get(sec, 0)
            tk.Label(fr, text=lbl, bg=C["panel"], font=f.s(10)).grid(row=r, column=0, sticky="w", pady=2)
            v = tk.StringVar()
            e = tk.Entry(fr, textvariable=v, width=w, font=f.m(10))
            e.grid(row=r, column=1, sticky="w", padx=6)
            if key == "RESULT_DIR":
                button(fr, f, "…", self._pick_dir, width=2).grid(row=r, column=2)
            self.vars[(sec, key)] = v
            rows[sec] = r + 1
        button(frames["COM PORT"], f, "포트 자동 찾기 (*IDN?)", self._detect, width=20).grid(
            row=rows["COM PORT"], column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.v_demo = tk.IntVar()
        tk.Checkbutton(frames["PROGRAM"], text="가상 장비 모드 (장비 없이 화면 점검, DEMOMODE)", variable=self.v_demo,
                       bg=C["panel"], activebackground=C["panel"], font=f.s(10)).grid(
            row=rows["PROGRAM"], column=0, columnspan=3, sticky="w", pady=(4, 0))

        of = section(right, f, "[OFFSET] 측정기 채널별 보정 (V)  ·  기록값 = 측정값 + 오프셋  ·  기본 0")
        of.pack(fill="x", pady=(0, 10))
        self.v_off = {}
        for i, ch in enumerate(METER_CHANNELS):
            r, c = divmod(i, 4)
            tk.Label(of, text=str(ch), bg=C["panel"], font=f.m(10)).grid(row=r, column=c * 2, sticky="e", padx=(10, 4), pady=1)
            v = tk.StringVar()
            tk.Entry(of, textvariable=v, width=9, font=f.m(10), justify="right").grid(row=r, column=c * 2 + 1, sticky="w")
            self.v_off[ch] = v
        mf.pack(fill="x", pady=(0, 10))

        self.pf = section(right, f, "제품 고정값 (기본값은 pst/products/ 의 제품 파일, settings.ini 값이 우선)")
        self.pf.pack(fill="x")

        bar = tk.Frame(self, bg=C["bg"])
        bar.pack(fill="x", padx=12, pady=(0, 10))
        button(bar, f, "닫기", self.app.show_main, width=12).pack(side="right", padx=4)
        button(bar, f, "저장", self._save, width=12, bg=C["btn_ac"]).pack(side="right", padx=4)
        button(bar, f, "기본값 복원", self._defaults, width=12).pack(side="right", padx=4)
        button(bar, f, "INI 다시 읽기", self._reload, width=12).pack(side="right", padx=4)
        self._fill()

    def _fill(self):
        for (sec, key), v in self.vars.items():
            v.set(self.s.get(sec, key, ""))
        self.v_demo.set(1 if self.s.demo else 0)
        for ch, v in self.v_off.items():
            v.set(self.s.get("OFFSET", str(ch), "0.000"))
        for w in self.pf.winfo_children():
            w.destroy()
        for i, p in enumerate(self.s.products()):
            conds = " · ".join(f"{v:g}/{fq:g}" for v, fq in p.conditions)
            text = (f"[{p.key}] {p.name}   품번 {p.part_no}\n"
                    f"  입력 조건  {conds}  (첫 번째가 기본)\n"
                    f"  AC 레인지 {p.ac_range} · 전류제한 {p.curr_limit:.2f} A · 로드 CCL")
            tk.Label(self.pf, text=text, bg=C["panel"], font=self.f.m(10), anchor="w", justify="left").grid(
                row=i, column=0, sticky="w", pady=(0, 4))

    def _pick_dir(self):
        d = filedialog.askdirectory(parent=self)
        if d:
            self.vars[("PROGRAM", "RESULT_DIR")].set(d)

    def _reload(self):
        self.s.load()
        self._fill()

    def _defaults(self):
        if messagebox.askyesno("기본값 복원", "화면의 값을 기본값으로 바꿉니다. (저장을 눌러야 파일에 반영)", parent=self):
            self.s.reset_defaults()
            self._fill()

    def _save(self):
        try:
            for sec, key, lbl, _, typ in FIELDS:
                val = self.vars[(sec, key)].get().strip()
                if typ is not str:
                    typ(val)
                self.s.set(sec, key, val)
            for ch, v in self.v_off.items():
                self.s.set("OFFSET", str(ch), f"{float(v.get() or 0):.4f}")
        except ValueError:
            messagebox.showerror("저장", "숫자 칸에 숫자가 아닌 값이 있습니다.", parent=self)
            return
        self.s.set("PROGRAM", "DEMOMODE", "1" if self.v_demo.get() else "0")
        self.s.save()
        messagebox.showinfo("저장", "settings.ini 에 저장했습니다.\n포트·가상 장비·측정기 설정은 다음 [연결하기]부터 적용됩니다.",
                            parent=self)

    def _detect(self):
        if any(self.app.ctrl.connected(k) for k in ("AC", "LOAD", "METER")):
            messagebox.showwarning("포트 자동 찾기", "장비 연결을 먼저 해제하세요 (메뉴 [연결하기] → 모두 해제).", parent=self)
            return
        self.app.status_msg("포트를 찾는 중… (포트당 약 2초)")

        def run():
            try:
                from .instruments import detect_ports
                found = detect_ports(int(self.vars[("COM PORT", "BAUD")].get() or 19200))
            except Exception as e:     # noqa: BLE001
                found = {"오류": str(e)}
            self.after(0, lambda: self._detected(found))
        threading.Thread(target=run, daemon=True).start()

    def _detected(self, found):
        if "오류" in found:
            messagebox.showerror("포트 자동 찾기", found["오류"], parent=self)
            return
        for k in ("AC", "LOAD", "METER"):
            if k in found:
                self.vars[("COM PORT", k)].set(found[k])
        names = {"AC": "AC 소스", "LOAD": "로드", "METER": "측정기"}
        text = "\n".join(f"{names[k]}: {found.get(k, '못 찾음')}" for k in names)
        messagebox.showinfo("포트 자동 찾기", text + "\n\n[저장]을 눌러야 반영됩니다.", parent=self)
        self.app.status_msg("")

    def handle(self, kind, d):
        pass
