# -*- coding: utf-8 -*-
"""공통 시험 화면. 제품 화면과 프리셋이 모두 이 화면을 이어받는다.

흐름
  AC  : 입력 조건 선택 → [설정 적용] (출력은 안 켜짐) → 앞판 확인 → [AC ON]
  로드: 전류 입력 → [설정 적용] (부하는 안 걸림) → [로드 ON]
  측정: [1회 측정] (저장 안 함) / [측정 시작] ~ [측정 정지] 또는 시험 시간 종료
잠금
  AC 가 켜져 있으면 입력 조건을 못 바꾼다 ("AC OFF 후 변경하세요")
  측정 중에는 AC·로드 설정 적용과 로드 ON 을 못 한다 ("측정 정지 후 변경하세요")
  로드가 켜져 있으면 AC ON 을 못 한다 ("로드 OFF 후 AC ON 하세요")

제품마다 다르게 하고 싶으면 아래 "훅" 메서드만 고친다 (products/_template.py 참고).
"""
import datetime as dt
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

from ..config import LOAD_CHANNELS, METER_CHANNELS
from ..csvlog import safe_name
from ..ui_common import C, button, fmt3, section, value_box

LOAD_MAX = 2.0     # CCL 레인지


class TestScreen(tk.Frame):
    def __init__(self, master, app, product):
        super().__init__(master, bg=C["bg"])
        self.app, self.ctrl, self.f = app, app.ctrl, app.fonts
        self.product = product          # 프리셋이면 None
        self.entered = dt.datetime.now()
        self.stats = {}
        self.rt_oneshot = False
        self.meas_chans = []
        self.meas_t0 = None
        self.duration = 0
        self.measuring = False
        self._alive = True
        self._build()
        self._sync_from_ctrl()
        for ch in self.default_channels():
            if ch in self.v_ch:
                self.v_ch[ch].set(1)
        self._rebuild_tables()
        self._tick()

    # ================= 훅: 제품마다 바꿀 수 있는 부분 =================
    # 기본은 일반 제품(CPOIA 15V 등)의 동작. 프리셋은 screens/preset.py 에서 바꾼다.
    def title_name(self):
        """제목줄 가운데 이름"""
        return self.product.name

    def pn_default(self):
        """품번 입력 칸 기본값"""
        return self.product.part_no

    def pn_title(self, pn):
        """제목줄 왼쪽 표시 (품번을 고치면 따라 바뀜)"""
        return f"품번 {pn}" if pn else "품번 —"

    def build_ac_inputs(self, box):
        """AC 소스 칸의 입력 부분. 제품은 입력 조건을 버튼으로 고른다."""
        self.v_cond = tk.IntVar(value=0)
        self._cond_prev = 0
        for i, (v, fq) in enumerate(self.product.conditions):
            tk.Radiobutton(box, text=f"{v:g} Vac / {fq:g} Hz" + (" (기본)" if i == 0 else ""),
                           variable=self.v_cond, value=i, command=self._on_cond, bg=C["white"],
                           activebackground=C["white"], font=self.f.s(11)).pack(side="left", padx=6)

    def ac_values(self):
        """[설정 적용]으로 보낼 값 (레인지, 전압, 주파수, 전류제한). 잘못되면 ValueError."""
        v, fq = self.product.conditions[self.v_cond.get()]
        return self.product.ac_range, v, fq, self.product.curr_limit

    def ac_text(self, a):
        """적용값 표시 문구 (AC 칸 제목, 상태 줄, CSV '입력조건')"""
        if a is None:
            return "미적용"
        return f"{a['volt']:g} Vac / {a['freq']:g} Hz"

    def sync_ac_selection(self):
        """AC 적용값이 바뀌면 화면 선택을 맞춘다."""
        idx = self._applied_cond_index()
        if idx is not None:
            self.v_cond.set(idx)
            self._cond_prev = idx

    def on_ac_apply(self, vals):
        """[설정 적용]을 보내기 직전에 할 일 (프리셋은 마지막 값 저장)"""

    def info_fields(self):
        """시험 설정 칸의 입력 항목 [(라벨, 변수), ...]"""
        return [("품번", self.v_pn), ("일련번호", self.v_sn), ("시험자", self.v_tester), ("확인자", self.v_checker)]

    def csv_name(self):
        """CSV 맨 위 '제품' 값"""
        return self.product.name

    def save_settings(self):
        """[측정 시작] 때 settings.ini 에 남길 것 (시험자·확인자는 공통으로 저장)"""

    def default_channels(self):
        """화면에 들어올 때 미리 체크할 측정기 채널 (기본: 없음)"""
        return []

    def before_start(self):
        """[측정 시작] 직전 확인. False 면 시작하지 않는다."""
        return True

    def extra_meta(self):
        """CSV 맨 위에 추가할 줄 [(키, 값), ...]"""
        return []

    # ================= 화면 구성 =================
    def _build(self):
        f, s = self.f, self.app.settings
        name = self.title_name()
        tb = tk.Frame(self, bg=C["title_bg"], height=48)
        tb.pack(fill="x")
        tb.pack_propagate(False)
        self.v_pn = tk.StringVar(value=self.pn_default())
        self.lbl_pn = tk.Label(tb, bg=C["title_bg"], fg=C["title_sub"], font=f.s(10))
        self.lbl_pn.place(x=16, rely=0.5, anchor="w")
        self.v_pn.trace_add("write", lambda *a: self._update_pn())
        self._update_pn()
        tk.Label(tb, text=name, bg=C["title_bg"], fg=C["title_fg"], font=f.s(22, True)).place(
            relx=0.5, rely=0.5, anchor="center")
        self.lbl_clock = tk.Label(tb, bg=C["title_bg"], fg=C["title_fg"], font=f.m(20))
        self.lbl_clock.place(relx=1.0, x=-16, rely=0.5, anchor="e")

        # ---- 제어 줄 ----
        cr = tk.Frame(self, bg=C["ctrl"], highlightbackground=C["border"], highlightthickness=1)
        cr.pack(fill="x", padx=12, pady=(6, 0))
        self.ac_box = tk.LabelFrame(cr, text="AC 소스", bg=C["white"], font=f.s(10, True), padx=8, pady=4)
        self.ac_box.pack(side="left", padx=8, pady=6)
        self.build_ac_inputs(self.ac_box)
        self.b_ac_apply = button(self.ac_box, f, "설정 적용", self._ac_apply, width=8)
        self.b_ac_apply.pack(side="left", padx=(12, 3))
        button(self.ac_box, f, "AC ON", self._ac_on, width=7, bg=C["btn_ac"]).pack(side="left", padx=3)
        button(self.ac_box, f, "AC OFF", self._ac_off, width=7).pack(side="left", padx=3)

        right = tk.Frame(cr, bg=C["ctrl"])
        right.pack(side="right", padx=8)
        self.b_once = button(right, f, "1회 측정", self._one_shot, width=8, height=2, size=11)
        self.b_start = button(right, f, "측정 시작", self._start, width=8, height=2, bg=C["btn_meas"], size=11)
        self.b_stop = button(right, f, "측정 정지", self._stop, width=8, height=2, size=11)
        self.b_exit = button(right, f, "EXIT", self._exit, width=6, height=2, size=11)
        for b in (self.b_once, self.b_start, self.b_stop, self.b_exit):
            b.pack(side="left", padx=3)
        self.b_stop.config(state="disabled")

        # ---- 설정 줄: 로드 | 측정기 채널 | 시험 설정 ----
        r2 = tk.Frame(self, bg=C["bg"])
        r2.pack(fill="x", padx=12, pady=(6, 0))
        r2.columnconfigure(1, weight=1)

        lf = section(r2, f, '로드 부하')
        lf.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        colw = (44, 74, 64, 46, 76, 66)           # 열 너비(px): 제목 줄과 채널 줄을 맞춘다
        rowh = 28
        hd = tk.Frame(lf, bg=C["panel"])
        hd.grid(row=0, column=0, columnspan=6, sticky="w")
        for j, (h, w) in enumerate(zip(("", "입력", "적용값", "상태", "판독 V", "판독 A"), colw)):
            hd.columnconfigure(j, minsize=w)
            tk.Label(hd, text=h, bg=C["panel"], fg=C["muted"], font=f.s(9)).grid(row=0, column=j, sticky="w")
        box = tk.Frame(lf, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        box.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(2, 0))
        self.load_cv = tk.Canvas(box, height=4 * rowh, width=sum(colw) + 4, bg=C["panel"], highlightthickness=0,
                                 yscrollincrement=rowh)
        lsb = ttk.Scrollbar(box, orient="vertical", command=self.load_cv.yview)
        self.load_cv.configure(yscrollcommand=lsb.set)
        self.load_cv.pack(side="left")
        lsb.pack(side="right", fill="y")
        inner = tk.Frame(self.load_cv, bg=C["panel"])
        self.load_cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: self.load_cv.configure(scrollregion=self.load_cv.bbox("all")))
        for j, w in enumerate(colw):
            inner.columnconfigure(j, minsize=w)
        # 마우스가 로드 칸 위에 있을 때만 휠로 스크롤
        box.bind("<Enter>", lambda e: self._wheel_bind(True))
        box.bind("<Leave>", lambda e: self._wheel_bind(False))
        self.v_load, self.lbl_applied, self.lbl_state, self.lbl_rv, self.lbl_ra = {}, {}, {}, {}, {}
        self.lbl_ch, self.e_load = {}, {}
        for i, ch in enumerate(LOAD_CHANNELS):
            inner.rowconfigure(i, minsize=rowh)
            self.lbl_ch[ch] = tk.Label(inner, text=f"CH{ch}", bg=C["panel"], font=f.s(10, True))
            self.lbl_ch[ch].grid(row=i, column=0, sticky="w")
            self.v_load[ch] = tk.StringVar(value="0.000")
            self.e_load[ch] = tk.Entry(inner, textvariable=self.v_load[ch], width=7, font=f.m(10), justify="right",
                                       disabledbackground="#e4e4e4")
            self.e_load[ch].grid(row=i, column=1, sticky="w")
            self.lbl_applied[ch] = value_box(inner, f, width=6)
            self.lbl_applied[ch].grid(row=i, column=2, sticky="w")
            self.lbl_state[ch] = tk.Label(inner, text="OFF", width=4, bg=C["panel"], fg=C["muted"], font=f.s(10, True))
            self.lbl_state[ch].grid(row=i, column=3, sticky="w")
            self.lbl_rv[ch] = value_box(inner, f, width=7, bg=C["read"])
            self.lbl_rv[ch].config(fg=C["muted"])
            self.lbl_rv[ch].grid(row=i, column=4, sticky="w")
            self.lbl_ra[ch] = value_box(inner, f, width=6, bg=C["read"])
            self.lbl_ra[ch].config(fg=C["muted"])
            self.lbl_ra[ch].grid(row=i, column=5, sticky="w")
        tk.Label(lf, text="", bg=C["panel"], fg="#777777", font=f.s(8)).grid(
            row=4, column=0, columnspan=6, sticky="e")
        rd = tk.Frame(lf, bg=C["panel"])
        rd.grid(row=5, column=0, columnspan=6, pady=(2, 0), sticky="ew")
        self.lbl_read_at = tk.Label(rd, text="", bg=C["panel"], fg=C["muted"], font=f.s(9))
        self.lbl_read_at.pack(side="left")
        button(rd, f, "지금 읽기", self._load_read, width=8, size=9).pack(side="right")
        bf = tk.Frame(lf, bg=C["panel"])
        bf.grid(row=6, column=0, columnspan=6, pady=(6, 0), sticky="ew")
        button(bf, f, "설정 적용", self._load_apply, width=9).pack(side="left", padx=2)
        button(bf, f, "로드 ON", self._load_on, width=9, bg=C["btn_ac"]).pack(side="left", padx=2)
        button(bf, f, "로드 OFF", self._load_off, width=9).pack(side="left", padx=2)

        mf = section(r2, f, "측정기 채널")
        mf.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        self.v_ch, self.cb_ch = {}, []
        for i, ch in enumerate(METER_CHANNELS):
            self.v_ch[ch] = tk.IntVar(value=0)
            cb = tk.Checkbutton(mf, text=str(ch), variable=self.v_ch[ch], command=self._on_channels,
                                bg=C["panel"], activebackground=C["panel"], font=f.m(10))
            cb.grid(row=i // 8, column=i % 8, sticky="w", padx=2)
            self.cb_ch.append(cb)
        self.b_clear = button(mf, f, "전체 해제", self._clear_channels, width=8)
        self.b_clear.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))

        tf = section(r2, f, "시험 설정")
        tf.grid(row=0, column=2, sticky="nsew")
        self.v_h = tk.StringVar(value=s.get("PROGRAM", "TEST_HOURS", "4"))
        self.v_m = tk.StringVar(value=s.get("PROGRAM", "TEST_MINUTES", "0"))
        self.v_sn = tk.StringVar()
        self.v_tester = tk.StringVar(value=s.get("USER", "TESTER", ""))
        self.v_checker = tk.StringVar(value=s.get("USER", "CHECKER", ""))
        row = 0
        tk.Label(tf, text="시험시간", bg=C["panel"], font=f.s(10)).grid(row=row, column=0, sticky="w", pady=2)
        tt = tk.Frame(tf, bg=C["panel"])
        tt.grid(row=row, column=1, sticky="w")
        self.e_h = tk.Entry(tt, textvariable=self.v_h, width=4, font=f.m(10), justify="right")
        self.e_h.pack(side="left")
        tk.Label(tt, text="시간", bg=C["panel"], font=f.s(10)).pack(side="left", padx=(2, 6))
        self.e_m = tk.Entry(tt, textvariable=self.v_m, width=4, font=f.m(10), justify="right")
        self.e_m.pack(side="left")
        tk.Label(tt, text="분", bg=C["panel"], font=f.s(10)).pack(side="left", padx=2)
        row += 1
        for lbl, val in (("Test Date", self.entered.strftime("%Y-%m-%d")), ("Test Time", self.entered.strftime("%H:%M:%S"))):
            tk.Label(tf, text=lbl, bg=C["panel"], font=f.s(10)).grid(row=row, column=0, sticky="w", pady=2)
            tk.Label(tf, text=val, bg=C["panel"], font=f.m(10)).grid(row=row, column=1, sticky="w")
            row += 1
        fields = self.info_fields()
        self.e_info = []
        for lbl, var in fields:
            tk.Label(tf, text=lbl, bg=C["panel"], font=f.s(10)).grid(row=row, column=0, sticky="w", pady=2)
            e = tk.Entry(tf, textvariable=var, width=18, font=f.s(10))
            e.grid(row=row, column=1, sticky="w", padx=(6, 0))
            self.e_info.append(e)
            row += 1

        # ---- 상태 줄 (먼저 배치해서 창이 작아도 안 잘리게) ----
        sb = tk.Frame(self, bg=C["white"], highlightbackground="#d4d4d4", highlightthickness=1)
        sb.pack(fill="x", side="bottom", padx=12, pady=(6, 6))
        self.lbl_st_ac = tk.Label(sb, bg=C["white"], font=f.s(10), anchor="w")
        self.lbl_st_ac.pack(side="left", padx=8)
        self.lbl_st_meas = tk.Label(sb, text="측정: 대기", bg=C["white"], font=f.s(10, True), anchor="w")
        self.lbl_st_meas.pack(side="left", padx=16)
        self.lbl_msg = tk.Label(sb, text="", bg=C["white"], fg=C["muted"], font=f.s(10), anchor="w")
        self.lbl_msg.pack(side="left", padx=16, fill="x", expand=True)

        # ---- 측정 데이터 (채널 = 행) | 장비 상태 ----
        r3 = tk.Frame(self, bg=C["bg"])
        r3.pack(fill="both", expand=True, padx=12, pady=(6, 0))
        r3.columnconfigure(0, weight=1)
        r3.rowconfigure(0, weight=1)
        df = section(r3, f, "측정 데이터")
        df.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        top = tk.Frame(df, bg=C["panel"])
        top.pack(fill="x", pady=(0, 4))
        self.lbl_file = tk.Label(top, text="저장 파일: —", bg=C["panel"], fg=C["muted"], font=f.s(9), anchor="w")
        self.lbl_file.pack(side="left", fill="x", expand=True)
        button(top, f, "그래프 (실시간)", lambda: self.app.open_graph(live=True), width=14, bg=C["btn_ac"]).pack(side="right")
        style = ttk.Style(self)
        style.configure("RT.Treeview", font=f.m(10), rowheight=21)
        style.configure("RT.Treeview.Heading", font=f.s(10, True))
        cols = ("ch", "cur", "start", "end", "max", "min", "avg")
        heads = ("채널", "현재", "시작값", "종료값", "최대", "최소", "평균")
        tv = tk.Frame(df, bg=C["panel"])
        tv.pack(fill="both", expand=True)
        self.tbl = ttk.Treeview(tv, columns=cols, show="headings", height=8, style="RT.Treeview")
        for c, h in zip(cols, heads):
            self.tbl.heading(c, text=h)
            self.tbl.column(c, width=70 if c == "ch" else 110, anchor="center" if c == "ch" else "e")
        sy = ttk.Scrollbar(tv, orient="vertical", command=self.tbl.yview)
        self.tbl.configure(yscrollcommand=sy.set)
        self.tbl.pack(side="left", fill="both", expand=True)
        sy.pack(side="right", fill="y")

        sf = section(r3, f, "장비 상태")
        sf.grid(row=0, column=1, sticky="nsew")
        self.st = {}
        for r, (lbl, key) in enumerate((("AC 실측", "ac"), ("경과 / 남은", "time"), ("한 바퀴", "cycle"))):
            tk.Label(sf, text=lbl, bg=C["panel"], font=f.s(10)).grid(row=r, column=0, sticky="w", pady=3)
            self.st[key] = value_box(sf, f, width=24, anchor="w")
            self.st[key].grid(row=r, column=1, sticky="w", padx=(8, 0), pady=3)

    # ================= 상태 표시 =================
    def _update_ac_legend(self):
        on = self.ctrl.ac_output
        self.ac_box.config(text=f"AC 소스 · 적용값 {self.ac_text(self.ctrl.ac_applied)} · 출력 {'ON' if on else 'OFF'}",
                           fg=C["ok"] if on else "#1a1a1a")
        self.lbl_st_ac.config(text=f"AC: {'ON' if on else 'OFF'} ({self.ac_text(self.ctrl.ac_applied)})")

    def _present(self):
        """모듈이 있는 로드 채널. 한 번도 연결 안 했으면 전부로 본다."""
        return list(self.ctrl.load_present) or list(LOAD_CHANNELS)

    def _update_load(self):
        present = self._present()
        for ch in LOAD_CHANNELS:
            if ch not in present:
                self.lbl_ch[ch].config(fg="#9a9a9a")
                self.v_load[ch].set("")
                self.e_load[ch].config(state="disabled")
                self.lbl_applied[ch].config(text="—", bg="#ececec")
                self.lbl_state[ch].config(text="없음", fg="#9a9a9a")
                self.lbl_rv[ch].config(text="—")
                self.lbl_ra[ch].config(text="—")
                continue
            self.lbl_ch[ch].config(fg="#1a1a1a")
            self.e_load[ch].config(state="normal")
            if not self.v_load[ch].get().strip():
                self.v_load[ch].set("0.000")
            self.lbl_applied[ch].config(text=f"{self.ctrl.load_applied[ch]:.3f}" if self.ctrl.connected("LOAD") else "—",
                                        bg=C["white"])
            on = self.ctrl.load_state[ch]
            self.lbl_state[ch].config(text="ON" if on else "OFF", fg=C["ok"] if on else C["muted"])

    def _update_pn(self):
        self.lbl_pn.config(text=self.pn_title(self.v_pn.get().strip()))

    def _wheel_bind(self, on):
        if on:
            self.bind_all("<MouseWheel>", self._wheel)             # 윈도우
            self.bind_all("<Button-4>", lambda e: self.load_cv.yview_scroll(-1, "units"))   # 리눅스
            self.bind_all("<Button-5>", lambda e: self.load_cv.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.unbind_all(ev)

    def _wheel(self, e):
        self.load_cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _sync_from_ctrl(self):
        self._update_ac_legend()
        self._update_load()
        if self.ctrl.ac_applied:
            self.sync_ac_selection()

    def _tick(self):
        if not self._alive:
            return
        self.lbl_clock.config(text=time.strftime("%H:%M:%S"))
        if self.measuring and self.meas_t0 is not None:
            el = time.monotonic() - self.meas_t0
            rem = max(self.duration - el, 0)
            self.st["time"].config(text=f"{hms(el)} / {hms(rem)}")
        self.after(1000, self._tick)

    def msg(self, text, color=None):
        self.lbl_msg.config(text=text, fg=color or C["muted"])

    # ================= 측정 표 =================
    def _selected(self):
        return [ch for ch in METER_CHANNELS if self.v_ch[ch].get()]

    def _table_chans(self):
        return self.meas_chans if self.measuring else self._selected()

    def _rebuild_tables(self):
        self.tbl.delete(*self.tbl.get_children())
        for ch in self._table_chans():
            self.tbl.insert("", "end", iid=str(ch), values=self._row_vals(ch))

    def _row_vals(self, ch):
        st = self.stats.get(ch)
        if st is None:
            return [ch] + ["—"] * 6
        if self.rt_oneshot:
            return [ch, fmt3(st["cur"])] + ["0.000"] * 5
        end = "—" if self.measuring else fmt3(st["last"])
        avg = st["sum"] / st["n"] if st["n"] else None
        return [ch, fmt3(st["cur"]), fmt3(st["first"]), end, fmt3(st["max"]), fmt3(st["min"]), fmt3(avg)]

    def _refresh_tables(self):
        for ch in self._table_chans():
            if self.tbl.exists(str(ch)):
                self.tbl.item(str(ch), values=self._row_vals(ch))

    def _new_stats(self, chans):
        self.stats = {ch: {"cur": None, "first": None, "last": None, "max": None, "min": None, "sum": 0.0, "n": 0}
                      for ch in chans}

    def _on_value(self, ch, v, reason, one_shot):
        st = self.stats.get(ch)
        if st is None:
            return
        if v is None:
            st["cur"] = None
            self.msg(f"{ch} 측정 무효: {reason} (CSV 빈칸)", C["bad"])
        else:
            st["cur"] = v
            if not one_shot:
                st["first"] = v if st["first"] is None else st["first"]
                st["last"] = v
                st["max"] = v if st["max"] is None else max(st["max"], v)
                st["min"] = v if st["min"] is None else min(st["min"], v)
                st["sum"] += v
                st["n"] += 1
        self._refresh_tables()

    # ================= 잠금 =================
    def _lock(self, on):
        state = "disabled" if on else "normal"
        for w in self.cb_ch + [self.b_clear, self.e_h, self.e_m] + self.e_info:
            w.config(state=state)
        self.b_once.config(state=state)
        self.b_start.config(state=state)
        self.b_stop.config(state="normal" if on else "disabled")

    # ================= AC =================
    def _applied_cond_index(self):
        a = self.ctrl.ac_applied
        if not a:
            return None
        for i, (v, fq) in enumerate(self.product.conditions):
            if abs(a["volt"] - v) < 1e-6 and abs(a["freq"] - fq) < 1e-6 and a["range"] == self.product.ac_range \
                    and abs(a["lim"] - self.product.curr_limit) < 1e-6:
                return i
        return None

    def _on_cond(self):
        if self.ctrl.ac_output:
            messagebox.showwarning("입력 조건", "AC가 켜져 있습니다.\nAC OFF 후 변경하세요.", parent=self)
            self.v_cond.set(self._cond_prev)
            return
        self._cond_prev = self.v_cond.get()

    def _ac_apply(self):
        if self.measuring:
            messagebox.showwarning("AC 설정", "측정 중입니다.\n측정 정지 후 변경하세요.", parent=self)
            return
        if self.ctrl.ac_output:
            messagebox.showwarning("AC 설정", "AC가 켜져 있습니다.\nAC OFF 후 변경하세요.", parent=self)
            return
        try:
            vals = self.ac_values()
        except ValueError as e:
            messagebox.showerror("AC 설정", str(e), parent=self)
            return
        self.on_ac_apply(vals)
        self.ctrl.ac_apply(*vals)

    def _ac_on(self):
        if self.ctrl.any_load_on():
            on = ", ".join(f"CH{c}" for c, v in self.ctrl.load_state.items() if v)
            messagebox.showwarning("AC ON", f"로드가 켜져 있습니다 ({on}).\n로드 OFF 후 AC ON 하세요.", parent=self)
            return
        try:
            rng, v, fq, lim = self.ac_values()
        except ValueError as e:
            messagebox.showerror("AC ON", str(e), parent=self)
            return
        a = self.ctrl.ac_applied
        if not a or a["range"] != rng or abs(a["volt"] - v) > 1e-6 or abs(a["freq"] - fq) > 1e-6 \
                or abs(a["lim"] - lim) > 1e-6:
            messagebox.showwarning("AC ON", "선택한 값이 AC 소스에 적용되지 않았습니다.\n[설정 적용]을 먼저 하세요.",
                                   parent=self)
            return
        self.ctrl.ac_on()

    def _ac_off(self):
        self.ctrl.ac_off()

    # ================= 로드 =================
    def _load_inputs(self):
        vals = {}
        for ch in self._present():
            try:
                a = float(self.v_load[ch].get())
            except ValueError:
                raise ValueError(f"CH{ch} 전류를 숫자로 입력하세요.")
            if not 0 <= a <= LOAD_MAX:
                raise ValueError(f"CH{ch} 전류는 0~{LOAD_MAX:g} A 범위로 입력하세요.")
            vals[ch] = round(a, 3)
        return vals

    def _load_apply(self):
        if self.measuring:
            messagebox.showwarning("로드 설정", "측정 중입니다.\n측정 정지 후 변경하세요.", parent=self)
            return
        try:
            vals = self._load_inputs()
        except ValueError as e:
            messagebox.showerror("로드 설정", str(e), parent=self)
            return
        busy = [ch for ch in vals
                if self.ctrl.load_state[ch] and abs(vals[ch] - self.ctrl.load_applied[ch]) > 1e-6]
        if busy:
            messagebox.showwarning("로드 설정", "부하가 걸린 채널입니다: " + ", ".join(f"CH{c}" for c in busy)
                                   + "\n로드 OFF 후 변경하세요.", parent=self)
            return
        todo = {ch: a for ch, a in vals.items() if not self.ctrl.load_state[ch]}
        for ch in vals:
            self.v_load[ch].set(f"{vals[ch]:.3f}")
        if todo:
            self.ctrl.load_apply(todo)

    def _load_on(self):
        if self.measuring:
            messagebox.showwarning("로드 ON", "측정 중입니다.\n측정 정지 후 변경하세요.", parent=self)
            return
        try:
            vals = self._load_inputs()
        except ValueError as e:
            messagebox.showerror("로드 ON", str(e), parent=self)
            return
        diff = [ch for ch in vals if abs(vals[ch] - self.ctrl.load_applied[ch]) > 1e-6]
        if diff:
            messagebox.showwarning("로드 ON", "입력값이 적용되지 않은 채널이 있습니다: " + ", ".join(f"CH{c}" for c in diff)
                                   + "\n[설정 적용]을 먼저 하세요.", parent=self)
            return
        chans = [ch for ch in vals if self.ctrl.load_applied[ch] > 0 and not self.ctrl.load_state[ch]]
        if not chans:
            messagebox.showinfo("로드 ON", "켤 채널이 없습니다 (적용값이 0이거나 이미 ON).", parent=self)
            return
        self.ctrl.load_on(chans)

    def _load_off(self):
        self.ctrl.load_off_all()

    def _load_read(self):
        self.ctrl.load_read()

    # ================= 측정 =================
    def _on_channels(self):
        if not self.measuring:
            self.stats = {ch: st for ch, st in self.stats.items() if ch in self._selected()}
            self._rebuild_tables()

    def _clear_channels(self):
        for v in self.v_ch.values():
            v.set(0)
        self._on_channels()

    def _one_shot(self):
        chans = self._selected()
        if not chans:
            messagebox.showwarning("1회 측정", "측정기 채널을 체크하세요.", parent=self)
            return
        if not self.ctrl.connected("METER"):
            messagebox.showerror("1회 측정", "측정기가 연결되지 않았습니다.", parent=self)
            return
        self.rt_oneshot = True
        self._new_stats(chans)
        self._rebuild_tables()
        self.b_once.config(state="disabled")
        self.b_start.config(state="disabled")
        self.lbl_st_meas.config(text="측정: 1회 측정 중", fg="#1a1a1a")
        if self.ctrl.one_shot(chans) is None:
            self._one_shot_done()

    def _one_shot_done(self):
        if not self.measuring:
            self.b_once.config(state="normal")
            self.b_start.config(state="normal")
            self.lbl_st_meas.config(text="측정: 대기")

    def _duration(self):
        try:
            h, m = int(self.v_h.get() or 0), int(self.v_m.get() or 0)
        except ValueError:
            raise ValueError("시험시간은 정수로 입력하세요.")
        if h < 0 or not 0 <= m < 60 or h * 60 + m <= 0:
            raise ValueError("시험시간을 확인하세요 (분은 0~59, 전체 1분 이상).")
        return h, m

    def _start(self):
        chans = self._selected()
        if not chans:
            messagebox.showwarning("측정 시작", "측정기 채널을 체크하세요.", parent=self)
            return
        try:
            h, m = self._duration()
        except ValueError as e:
            messagebox.showerror("측정 시작", str(e), parent=self)
            return
        if not self.ctrl.connected("METER"):
            messagebox.showerror("측정 시작", "측정기가 연결되지 않았습니다.", parent=self)
            return
        if not self.before_start():
            return
        now = dt.datetime.now()
        sn = self.v_sn.get().strip()
        name = self.csv_name()
        pn = self.v_pn.get().strip()
        meta = [("제품", name)]
        if pn or self.product is not None:
            meta.append(("품번", pn))
        meta += [("일련번호", sn), ("시험자", self.v_tester.get().strip()), ("확인자", self.v_checker.get().strip()),
                 ("Test Date", self.entered.strftime("%Y-%m-%d")), ("Test Time", self.entered.strftime("%H:%M:%S")),
                 ("측정 시작", now.strftime("%Y-%m-%d %H:%M:%S")), ("시험 시간", f"{h}시간 {m}분"),
                 ("입력조건", self.ac_text(self.ctrl.ac_applied).replace(" ", "")),
                 ("AC 출력(시작 시)", "ON" if self.ctrl.ac_output else "OFF"),
                 (["로드(A)"] + [f"CH{ch}={self.ctrl.load_applied[ch]:.3f}({'ON' if self.ctrl.load_state[ch] else 'OFF'})"
                                for ch in self.ctrl.load_present]) if self.ctrl.connected("LOAD")
                 else ("로드(A)", "로드 연결 안 됨")]
        offs = self.app.settings.offsets()
        used = [f"{ch}={offs[ch]:+.4f}" for ch in chans if abs(offs.get(ch, 0.0)) > 0]
        if used:
            meta.append(["오프셋(V)"] + used)
        meta += list(self.extra_meta())
        path = os.path.join(self.app.settings.result_dir(), f"{safe_name(sn)}_{now:%Y%m%d_%H%M%S}.csv")
        s = self.app.settings
        s.set("USER", "TESTER", self.v_tester.get().strip())
        s.set("USER", "CHECKER", self.v_checker.get().strip())
        self.save_settings()
        s.save()

        self.rt_oneshot = False
        self.meas_chans = chans
        self._new_stats(chans)
        self.duration = (h * 60 + m) * 60
        self.measuring = True
        self._rebuild_tables()
        self._lock(True)
        self.lbl_st_meas.config(text="측정: 시작 중…", fg="#1a1a1a")
        if not self.ctrl.start_measure(chans, self.duration, meta, path):
            self.measuring = False
            self._lock(False)
            self.lbl_st_meas.config(text="측정: 대기")

    def _stop(self):
        self.ctrl.stop_measure()
        self.lbl_st_meas.config(text="측정: 정지 중… (현재 채널 마무리)")

    def _exit(self):
        c = self.ctrl
        if c.measuring or c.ac_output or c.any_load_on():
            if not messagebox.askyesno("나가기", "측정을 멈추고 로드 OFF → AC OFF 후 메인 화면으로 나갑니다.\n계속할까요?",
                                       parent=self):
                return
            self.msg("정지 중… 로드 OFF → AC OFF")
            self.app.wait_future(c.leave_screen(), self.app.show_main)
        else:
            self.app.show_main()

    # ================= 이벤트 =================
    def handle(self, kind, d):
        if kind in ("ac_applied", "ac_output"):
            self._update_ac_legend()
            if kind == "ac_applied":
                self.sync_ac_selection()
        elif kind == "ac_meas":
            self.st["ac"].config(text=f"{d['volt']:.1f} V · {d['freq']:.2f} Hz")
        elif kind in ("load_applied", "load_state", "conn", "load_modules"):
            self._update_load()
            self._update_ac_legend()
            if kind == "conn" and d.get("dev") == "LOAD" and not d.get("ok"):
                for ch in LOAD_CHANNELS:
                    self.lbl_rv[ch].config(text="—")
                    self.lbl_ra[ch].config(text="—")
                self.lbl_read_at.config(text="판독값: 로드 연결 안 됨")
        elif kind == "load_meas":
            present = self._present()
            for i, ch in enumerate(LOAD_CHANNELS):
                ok = ch in present and i < len(d["volts"])
                self.lbl_rv[ch].config(text=f"{d['volts'][i]:.3f}" if ok else "—")
                self.lbl_ra[ch].config(text=f"{d['currs'][i]:.3f}" if ok else "—")
            self.lbl_read_at.config(text=f"판독값: {d['at']}")
        elif kind == "meas_started":
            self.meas_t0 = d["t0"]
            self.lbl_file.config(text=f"저장 파일: {os.path.basename(d['path'])}")
            self.lbl_st_meas.config(text="측정: 진행 중", fg=C["ok"])
        elif kind == "meas_value":
            self._on_value(d["ch"], d["value"], d["reason"], d["one_shot"])
            if self.measuring:
                self.lbl_st_meas.config(text=f"측정: 진행 중 ({d['ch']})", fg=C["ok"])
        elif kind == "cycle":
            self.st["cycle"].config(text=f"약 {d['seconds']:.1f} s ({len(self.meas_chans)}채널)")
        elif kind == "one_shot_done":
            self._one_shot_done()
        elif kind == "meas_stopped":
            self._on_stopped(d)
        elif kind == "msg":
            self.msg(d["text"])

    def _on_stopped(self, d):
        self.measuring = False
        self._lock(False)
        self._refresh_tables()
        self.lbl_st_meas.config(text=f"측정: 종료 ({d['reason']})", fg="#1a1a1a")
        info = f"저장: {d.get('path', '')}\n기록 {d['rows']}행"
        if d.get("error"):
            messagebox.showerror("측정 중단", f"{d['reason']}\n로드 OFF → AC OFF 를 실행했습니다.\n\n{info}", parent=self)
        elif d.get("completed"):
            messagebox.showinfo("측정 완료", f"시험 시간이 끝나 측정을 마쳤습니다.\n로드 OFF → AC OFF 완료\n\n{info}",
                                parent=self)
        else:
            self.msg(f"측정 정지. {info.replace(chr(10), ' / ')}")

    def destroy(self):
        self._alive = False
        self._wheel_bind(False)
        super().destroy()


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
