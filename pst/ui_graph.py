# -*- coding: utf-8 -*-
"""그래프 창.

- 장비와 통신하지 않는다. CSV 파일만 읽으므로 측정에 영향이 없다.
- [실시간]: 측정 중인 CSV 를 5초마다 이어 읽는다 (새로 추가된 줄만).
- [불러오기]: 저장된 CSV 를 연다.
- 채널마다 그래프 하나, 한 페이지에 최대 4개. 가로축은 측정 시작부터의 경과 시간.
- 마우스를 올린 그래프에만 세로줄, 아래 칸에 그 위치의 경과 시간·저장 시각·값.
"""
import bisect
import csv
import datetime as dt
import math
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib

matplotlib.use("TkAgg")
import matplotlib.dates as mdates                                                   # noqa: E402
import matplotlib.ticker                                                            # noqa: E402,F401
from matplotlib import font_manager                                                 # noqa: E402
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # noqa: E402
from matplotlib.figure import Figure                                                # noqa: E402

from .csvlog import DATA_HEADER                                                     # noqa: E402
from .ui_common import C, button                                                    # noqa: E402

PER_PAGE = 4
REFRESH_MS = 5000
COLORS = ["#1d4f91", "#a33b1f", "#1b6e2a", "#7a4fb0", "#8a5a00", "#00707a", "#b0306a", "#4a4a4a"]
Y_AUTO, Y_SPEC = "자동 (채널별 확대)", "규격 폭 (공칭 ±300 mV)"
X_ALL, X_1H, X_10M = "전체", "최근 1시간", "최근 10분"

_fams = {f.name for f in font_manager.fontManager.ttflist}
_KO = ("Malgun Gothic", "Gulim", "Dotum", "NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP", "AppleGothic")
matplotlib.rcParams["font.family"] = [f for f in _KO if f in _fams][:1] or ["DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


class CsvTail:
    """CSV 를 이어 읽는다. poll() 은 마지막으로 읽은 위치 이후의 '완성된 줄'만 처리한다."""

    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.buf = b""
        self.meta = {}
        self.channels = []
        self.times = []
        self.vals = {}
        self.in_data = False

    def poll(self):
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read()
            self.pos = f.tell()
        if not data:
            return 0
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")     # 끝이 안 난 줄은 다음에 처리
        n = 0
        for raw in lines:
            line = raw.decode("utf-8", "replace").lstrip("\ufeff").rstrip("\r")
            if not line.strip():
                continue
            rec = next(csv.reader([line]))
            if not self.in_data:
                if rec[0] == DATA_HEADER:
                    self.channels = [int(x) for x in rec[1:] if x.strip()]
                    self.vals = {ch: [] for ch in self.channels}
                    self.in_data = True
                else:
                    self.meta[rec[0]] = ", ".join(x for x in rec[1:] if x)
                continue
            try:
                t = dt.datetime.strptime(rec[0], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            self.times.append(t)
            for i, ch in enumerate(self.channels):
                cell = rec[i + 1].strip() if i + 1 < len(rec) else ""
                try:
                    v = float(cell) if cell else math.nan
                except ValueError:
                    v = math.nan
                self.vals[ch].append(v)
            n += 1
        return n


STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 43200, 86400]   # 눈금 간격(초) 후보


def fmt_elapsed(sec, with_sec=True):
    sec = int(round(sec))
    sign, sec = ("-", -sec) if sec < 0 else ("", sec)
    h, m, s_ = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{sign}{h:02d}:{m:02d}:{s_:02d}" if with_sec else f"{sign}{h:02d}:{m:02d}"


class ElapsedLocator(matplotlib.ticker.Locator):
    """경과 시간 축: 보이는 범위에 맞춰 10초·1분·15분·1시간 같은 딱 떨어지는 간격으로 눈금을 잡는다."""

    def __init__(self, max_ticks=8):
        self.max_ticks = max_ticks
        self.step = 60

    def __call__(self):
        lo, hi = self.axis.get_view_interval()
        return self.tick_values(lo, hi)

    def tick_values(self, vmin, vmax):
        span = max(vmax - vmin, 1)
        self.step = next((st for st in STEPS if span / st <= self.max_ticks), STEPS[-1])
        first = math.ceil(vmin / self.step) * self.step
        return [first + k * self.step for k in range(int((vmax - first) // self.step) + 1)]


BRIDGE = 2    # 무효가 이 횟수 이하로 연속이면 앞뒤 값을 이어 그린다 (그 이상이면 선을 끊어 문제 구간을 보여준다)


def _bridged(vals):
    """그리기용 값: 짧은 무효 구간(1~2개)은 앞뒤 값으로 직선 보간. CSV·통계·커서 값은 원래 값 그대로."""
    out = list(vals)
    n, i = len(out), 0
    while i < n:
        if not math.isnan(out[i]):
            i += 1
            continue
        j = i
        while j < n and math.isnan(out[j]):
            j += 1
        if j - i <= BRIDGE and i > 0 and j < n:
            a, b = out[i - 1], out[j]
            for k in range(i, j):
                out[k] = a + (b - a) * (k - i + 1) / (j - i + 1)
        i = j
    return out


def _stats(vals):
    ok = [v for v in vals if not math.isnan(v)]
    if not ok:
        return None
    return {"start": ok[0], "last": ok[-1], "max": max(ok), "min": min(ok), "avg": sum(ok) / len(ok), "n": len(ok)}


class GraphWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app, self.f = app, app.fonts
        self.title("그래프 — Power Supply Tester")
        self.geometry("1280x900")
        self.minsize(1000, 700)
        self.configure(bg=C["bg"])
        self.tail = None
        self.mode = None           # "live" / "file"
        self.paused = False
        self.page = 0
        self.v_ch = {}
        self.ax_ch = {}
        self._job = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)

    # ---------- 화면 ----------
    def _build(self):
        f = self.f
        tb = tk.Frame(self, bg=C["title_bg"], height=48)
        tb.pack(fill="x")
        tb.pack_propagate(False)
        tk.Label(tb, text="그래프", bg=C["title_bg"], fg=C["title_fg"], font=f.s(20, True)).place(
            relx=0.5, rely=0.5, anchor="center")
        self.lbl_mode = tk.Label(tb, text="", bg=C["title_bg"], fg=C["title_fg"], font=f.s(10, True), padx=10, pady=3)
        self.lbl_mode.place(relx=1.0, x=-16, rely=0.5, anchor="e")

        bar = tk.Frame(self, bg=C["ctrl"], highlightbackground=C["border"], highlightthickness=1)
        bar.pack(fill="x", padx=12, pady=(8, 0))
        self.b_live = button(bar, f, "실시간", self.show_live, width=10, height=1, size=11)
        self.b_live.pack(side="left", padx=4, pady=6)
        self.b_file = button(bar, f, "불러오기", self.load_file, width=10, height=1, size=11)
        self.b_file.pack(side="left", padx=4)
        self.lbl_path = tk.Label(bar, text="파일: —", bg=C["ctrl"], font=f.m(9), anchor="w")
        self.lbl_path.pack(side="left", padx=10, fill="x", expand=True)
        button(bar, f, "닫기", self.close, width=7).pack(side="right", padx=4)
        button(bar, f, "이미지 저장", self.save_image, width=10).pack(side="right", padx=4)
        self.b_pause = button(bar, f, "일시정지", self.toggle_pause, width=8)
        self.b_pause.pack(side="right", padx=4)

        self.lbl_info = tk.Label(self, text="", bg=C["panel"], font=f.s(10), anchor="w", justify="left",
                                 padx=10, pady=4, relief="solid", bd=1)
        self.lbl_info.pack(fill="x", padx=12, pady=(6, 0))

        opt = tk.Frame(self, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        opt.pack(fill="x", padx=12, pady=(6, 0))
        tk.Label(opt, text="채널 표시", bg=C["panel"], font=f.s(10, True)).pack(side="left", padx=(8, 4), pady=4)
        self.ch_frame = tk.Frame(opt, bg=C["panel"])
        self.ch_frame.pack(side="left")
        self.v_x = tk.StringVar(value=X_ALL)
        self.v_y = tk.StringVar(value=Y_AUTO)
        for lbl, var, vals in (("가로축", self.v_x, [X_ALL, X_1H, X_10M]), ("세로축", self.v_y, [Y_AUTO, Y_SPEC])):
            cb = ttk.Combobox(opt, textvariable=var, values=vals, state="readonly", width=20, font=f.s(10))
            cb.pack(side="right", padx=(2, 10))
            cb.bind("<<ComboboxSelected>>", lambda e: self.draw())
            tk.Label(opt, text=lbl, bg=C["panel"], font=f.s(10, True)).pack(side="right")

        # 아래쪽 (먼저 배치해서 창이 작아도 안 잘리게)
        self.lbl_cur = tk.Label(self, text="커서  —", bg=C["white"], font=f.m(13, True), anchor="w", padx=12, pady=6,
                                relief="solid", bd=2)
        self.lbl_cur.pack(side="bottom", fill="x", padx=12, pady=(4, 8))
        nav = tk.Frame(self, bg=C["bg"])
        nav.pack(side="bottom", fill="x", padx=12, pady=(4, 0))
        self.b_prev = button(nav, f, "◀ 이전 페이지", lambda: self.go(-1), width=12)
        self.b_prev.pack(side="left")
        self.lbl_page = tk.Label(nav, text="", bg=C["bg"], font=f.m(11, True))
        self.lbl_page.pack(side="left", padx=10)
        self.b_next = button(nav, f, "다음 페이지 ▶", lambda: self.go(1), width=12)
        self.b_next.pack(side="left")
        tk.Label(nav, text="한 페이지에 최대 4채널", bg=C["bg"], fg=C["muted"], font=f.s(9)).pack(side="left", padx=12)
        tbf = tk.Frame(nav, bg=C["bg"])
        tbf.pack(side="right")

        self.fig = Figure(figsize=(12, 6), dpi=100, facecolor="#ffffff")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=12, pady=(6, 0))
        self.toolbar = NavigationToolbar2Tk(self.canvas, tbf, pack_toolbar=False)
        self.toolbar.set_message = lambda s: None       # 좌표 표시는 아래 커서 칸에서
        self.toolbar.update()
        self.toolbar.pack(side="right")
        self.canvas.mpl_connect("motion_notify_event", self._on_move)
        self.canvas.mpl_connect("axes_leave_event", self._on_leave)
        self._set_mode_label()
        self.draw()

    def _set_mode_label(self):
        if self.mode == "live":
            txt, bg = ("● 실시간 · 일시정지", "#8a5a00") if self.paused else ("● 실시간", C["ok"])
        elif self.mode == "file":
            txt, bg = "파일 보기", "#555555"
        else:
            txt, bg = "파일 없음", "#555555"
        self.lbl_mode.config(text=txt, bg=bg)
        self.b_live.config(bg=C["btn_ac"] if self.mode == "live" else C["btn"])
        self.b_file.config(bg=C["btn_ac"] if self.mode == "file" else C["btn"])
        self.b_pause.config(state="normal" if self.mode == "live" else "disabled",
                            text="재개" if self.paused else "일시정지")

    # ---------- 데이터 ----------
    def _open(self, path, mode):
        try:
            tail = CsvTail(path)
            tail.poll()
        except OSError as e:
            messagebox.showerror("그래프", f"파일을 열 수 없습니다:\n{e}", parent=self)
            return
        if not tail.in_data:
            messagebox.showerror("그래프", "측정 데이터 줄(time,...)이 없는 파일입니다.", parent=self)
            return
        self.tail, self.mode, self.page, self.paused = tail, mode, 0, False
        self.lbl_path.config(text=f"파일: {os.path.basename(path)}" + (" (측정 중)" if mode == "live" else ""))
        self._build_checks()
        self._show_info()
        self._set_mode_label()
        self.draw()
        self._schedule()

    def show_live(self):
        path = self.app.live_path
        if not path or not os.path.exists(path):
            messagebox.showinfo("그래프", "측정 중인 시험이 없습니다.\n측정을 시작한 뒤 [실시간]을 누르거나, [불러오기]로 파일을 여세요.",
                                parent=self)
            return
        self._open(path, "live")

    def load_file(self):
        path = filedialog.askopenfilename(parent=self, title="결과 CSV 불러오기",
                                          initialdir=self.app.settings.result_dir(),
                                          filetypes=[("CSV", "*.csv"), ("모든 파일", "*.*")])
        if path:
            self._open(path, "file")

    def _schedule(self):
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        if self.mode == "live":
            self._job = self.after(REFRESH_MS, self._refresh)

    def _refresh(self):
        self._job = None
        if self.mode != "live":
            return
        # 새 측정이 시작됐으면 그 파일로 바꾼다
        if self.app.live_path and self.tail and self.app.live_path != self.tail.path:
            self._open(self.app.live_path, "live")
            return
        zooming = str(getattr(self.toolbar, "mode", "")) != ""      # 확대·이동 중이면 화면을 안 바꾼다
        if not self.paused and not zooming:
            try:
                if self.tail.poll():
                    self.draw()
            except OSError:
                pass
        self._schedule()

    def toggle_pause(self):
        self.paused = not self.paused
        self._set_mode_label()

    def _build_checks(self):
        for w in self.ch_frame.winfo_children():
            w.destroy()
        self.v_ch = {}
        for i, ch in enumerate(self.tail.channels):
            v = tk.IntVar(value=1)
            self.v_ch[ch] = v
            tk.Checkbutton(self.ch_frame, text=str(ch), variable=v, command=self._on_check, bg=C["panel"],
                           activebackground=C["panel"], fg=COLORS[i % len(COLORS)], font=self.f.m(10, True)).pack(side="left")

    def _on_check(self):
        self.page = 0
        self.draw()

    def _show_info(self):
        m = self.tail.meta
        g = lambda k: m.get(k, "—") or "—"    # noqa: E731
        part = f" ({m['품번']})" if m.get("품번") else ""
        self.lbl_info.config(text=(
            f"제품 {g('제품')}{part}    일련번호 {g('일련번호')}    시험자 {g('시험자')}    확인자 {g('확인자')}    "
            f"Test Date {g('Test Date')} {m.get('Test Time', '')}\n"
            f"측정 시작 {g('측정 시작')}    시험 시간 {g('시험 시간')}    입력조건 {g('입력조건')}    로드(A) {g('로드(A)')}"))

    # ---------- 그리기 ----------
    def _visible(self):
        if not self.tail:
            return []
        return [ch for ch in self.tail.channels if self.v_ch.get(ch) and self.v_ch[ch].get()]

    def go(self, d):
        self.page += d
        self.draw()

    def draw(self):
        self.fig.clear()
        self.ax_ch = {}
        chans = self._visible()
        pages = max(1, math.ceil(len(chans) / PER_PAGE))
        self.page = min(max(self.page, 0), pages - 1)
        sub = chans[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]
        self.lbl_page.config(text=f"{self.page + 1} / {pages}" + (f" ({sub[0]}~{sub[-1]})" if sub else ""))
        self.b_prev.config(state="normal" if self.page > 0 else "disabled")
        self.b_next.config(state="normal" if self.page < pages - 1 else "disabled")
        if not self.tail or not sub or not self.tail.times:
            msg = "[실시간] 또는 [불러오기]를 누르세요" if not self.tail else \
                "표시할 채널이 없습니다" if not sub else "아직 측정값이 없습니다"
            self.fig.text(0.5, 0.5, msg, ha="center", va="center", fontsize=14, color="#777777")
            self.canvas.draw_idle()
            return
        times = self.tail.times
        t0 = self._t0()
        self.el = [(t - t0).total_seconds() for t in times]      # 경과 초 (가로축)
        axes = self.fig.subplots(len(sub), 1, sharex=True, squeeze=False)[:, 0]
        self.vline = {}
        end_word = "현재" if self.mode == "live" else "종료"
        for ax, ch in zip(axes, sub):
            color = COLORS[self.tail.channels.index(ch) % len(COLORS)]
            vals = self.tail.vals[ch]
            ax.plot(self.el, _bridged(vals), color=color, linewidth=1.2)
            ax.grid(True, color="#e2e2e2", linewidth=0.8)
            ax.set_ylabel(str(ch), rotation=0, labelpad=30, fontsize=13, fontweight="bold", color=color,
                          va="center", ha="center")
            ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))
            ax.yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%.3f"))
            st = _stats(vals)
            if st:
                if self.v_y.get() == Y_SPEC:
                    nom = round(st["avg"])
                    ax.set_ylim(nom - 0.3, nom + 0.3)
                else:
                    # 분해능 1 mV: 변화가 거의 없어도 최소 ±3 mV 폭은 보여준다 (눈금 겹침·과도한 확대 방지)
                    lo, hi = st["min"], st["max"]
                    pad = max((hi - lo) * 0.15, 0.001)
                    if hi - lo < 0.006:
                        mid = (hi + lo) / 2
                        lo, hi = mid - 0.003, mid + 0.003
                    ax.set_ylim(lo - pad, hi + pad)
                # 통계: 글자(한글 글꼴)와 숫자(고정폭)를 따로 써서 한글이 깨지지 않게
                labels = ["시작", end_word, "최대", "최소", "평균"]
                nums = [st["start"], st["last"], st["max"], st["min"], st["avg"]]
                ax.text(1.015, 0.5, "\n".join(labels), transform=ax.transAxes, va="center", ha="left", fontsize=9)
                ax.text(1.125, 0.5, "\n".join(f"{v:.3f}" for v in nums), transform=ax.transAxes, va="center",
                        ha="right", fontsize=9, family="monospace")
            self.ax_ch[ax] = ch
            self.vline[ax] = ax.axvline(self.el[0], color="#333333", linewidth=1.0, visible=False)
        last = self.el[-1]
        span = {X_1H: 3600, X_10M: 600}.get(self.v_x.get())
        if span:
            axes[0].set_xlim(last - span, last)
        loc = ElapsedLocator()
        axes[-1].xaxis.set_major_locator(loc)
        axes[-1].xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda x, pos: fmt_elapsed(x, with_sec=loc.step < 60)))
        axes[-1].set_xlabel(f"경과 시간 — 측정 시작 {t0:%H:%M:%S} 기준", fontsize=9, color="#555555")
        self.fig.subplots_adjust(left=0.11, right=0.85, top=0.97, bottom=0.12, hspace=0.18)
        self.canvas.draw_idle()

    def _t0(self):
        try:
            return dt.datetime.strptime(self.tail.meta.get("측정 시작", ""), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return self.tail.times[0]

    def _on_leave(self, ev):
        changed = False
        for ln in getattr(self, "vline", {}).values():
            if ln.get_visible():
                ln.set_visible(False)
                changed = True
        if changed:
            self.canvas.draw_idle()

    def _on_move(self, ev):
        ch = self.ax_ch.get(ev.inaxes)
        if ch is None or ev.xdata is None or not self.tail or not self.tail.times:
            self._on_leave(ev)
            return
        el = self.el
        i = bisect.bisect_left(el, ev.xdata)
        if i >= len(el):
            i = len(el) - 1
        elif i > 0 and (ev.xdata - el[i - 1]) < (el[i] - ev.xdata):
            i -= 1
        # 마우스가 올라간 그래프에만 세로줄
        for ax, ln in self.vline.items():
            ln.set_visible(ax is ev.inaxes)
            if ax is ev.inaxes:
                ln.set_xdata([el[i], el[i]])
        self.canvas.draw_idle()
        v = self.tail.vals[ch][i]
        val = "무효 (값 없음)" if math.isnan(v) else f"{v:.3f} V"
        color = COLORS[self.tail.channels.index(ch) % len(COLORS)]
        self.lbl_cur.config(fg=color, text=f"커서  경과 {fmt_elapsed(el[i])}   │   저장 시각 "
                                           f"{self.tail.times[i]:%Y-%m-%d %H:%M:%S}   │   {ch}  {val}")

    # ---------- 기타 ----------
    def save_image(self):
        path = filedialog.asksaveasfilename(parent=self, title="그래프 이미지 저장", defaultextension=".png",
                                            initialdir=self.app.settings.result_dir(),
                                            filetypes=[("PNG", "*.png")])
        if path:
            self.fig.savefig(path, dpi=150)

    def close(self):
        if self._job:
            self.after_cancel(self._job)
        self.app.graph = None
        self.destroy()
