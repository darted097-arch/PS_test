# -*- coding: utf-8 -*-
"""전원공급기 측정 시험기.

실행
  python app.py          실제 장비
  python app.py --sim    가상 장비 (장비 없이 화면 점검)
"""
import argparse
import datetime as dt
import logging
import os
import queue
import subprocess
import sys
import tkinter as tk
import traceback
from tkinter import messagebox

from pst.config import Settings, app_dir
from pst.engine import LABEL, Controller
from pst.ui_common import C, Fonts
from pst.ui_main import MainScreen
from pst.ui_settings import SettingsScreen
from pst.screens.preset import PresetScreen
from pst.screens.test_base import TestScreen

VERSION = "1.0.0"


def setup_logging():
    d = os.path.join(app_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"app_{dt.date.today():%Y%m%d}.log")
    h = logging.FileHandler(path, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(threadName)-7s %(levelname)-7s %(message)s",
                                     "%H:%M:%S"))
    lg = logging.getLogger("pst")
    lg.setLevel(logging.DEBUG)       # 장비 송수신(TX/RX)까지 기록
    lg.addHandler(h)
    return path


class App(tk.Tk):
    def __init__(self, force_sim=False):
        super().__init__()
        self.settings = Settings()
        self.events = queue.Queue()
        self.ctrl = Controller(self.settings, self.events, force_sim=force_sim)
        self.fonts = Fonts(self)
        self.title(f"Power Supply Tester {VERSION}" + ("  [가상 장비]" if self.ctrl.sim else ""))
        self.geometry("1280x900")
        self.minsize(1100, 700)
        if sys.platform.startswith("win"):
            try:
                self.state("zoomed")       # 시작할 때 최대화
            except tk.TclError:
                pass
        self.configure(bg=C["bg"])
        self.option_add("*Font", self.fonts.s(10))
        self._build_menu()
        self._build_status()                       # 상태바를 먼저 배치 (창이 작아도 안 잘리게)
        self.container = tk.Frame(self, bg=C["bg"])
        self.container.pack(fill="both", expand=True)
        self.screen = None
        self.graph = None          # 그래프 창 (하나만)
        self.live_path = None      # 측정 중(또는 마지막으로 측정한) CSV
        self.show_main()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._pump)

    # ---------- 메뉴 / 상태바 ----------
    def _build_menu(self):
        m = tk.Menu(self)
        conn = tk.Menu(m, tearoff=0)
        conn.add_command(label="모두 연결", command=self.connect)
        conn.add_command(label="모두 해제 (로드 OFF → AC OFF 후 해제)", command=self.disconnect)
        m.add_cascade(label="연결하기", menu=conn)
        m.add_command(label="결과파일", command=self.open_results)
        m.add_command(label="그래프", command=lambda: self.open_graph(live=self.ctrl.measuring))
        m.add_command(label="System Setting & Calibration and Offset", command=self.show_settings)
        m.add_command(label="정보", command=self.about)
        m.add_command(label="종료", command=self.on_close)
        self.config(menu=m)

    def _build_status(self):
        sb = tk.Frame(self, bg=C["white"], highlightbackground="#d4d4d4", highlightthickness=1)
        sb.pack(fill="x", side="bottom")
        self.lbl_dev = {}
        ports = {"AC": "AC", "LOAD": "LOAD", "METER": "METER"}
        for k in ("AC", "LOAD", "METER"):
            lbl = tk.Label(sb, bg=C["white"], font=self.fonts.s(9))
            lbl.pack(side="left", padx=10)
            self.lbl_dev[k] = lbl
        self.lbl_status = tk.Label(sb, text="", bg=C["white"], fg=C["muted"], font=self.fonts.s(9), anchor="w")
        self.lbl_status.pack(side="left", fill="x", expand=True, padx=10)
        tk.Label(sb, text="설정 파일: settings.ini", bg=C["white"], fg=C["muted"], font=self.fonts.s(9)).pack(side="right", padx=10)
        for k in ports:
            self._set_dev(k, False)

    def _set_dev(self, kind, ok, msg=""):
        port = "가상" if self.ctrl.sim else self.settings.get("COM PORT", kind)
        self.lbl_dev[kind].config(text=f"{LABEL[kind]} {port} ● {'연결' if ok else '미연결'}",
                                  fg=C["ok"] if ok else C["bad"])

    def status_msg(self, text):
        self.lbl_status.config(text=text)

    # ---------- 화면 전환 ----------
    def _swap(self, frame):
        if self.screen is not None:
            self.screen.destroy()
        self.screen = frame
        frame.pack(fill="both", expand=True)

    def _busy_guard(self):
        if self.ctrl.measuring:
            messagebox.showwarning("측정 중", "측정 중에는 화면을 바꿀 수 없습니다.\n측정 정지 후 이동하세요.", parent=self)
            return True
        return False

    def show_main(self):
        if self._busy_guard():
            return
        self._swap(MainScreen(self.container, self))

    def show_settings(self):
        if isinstance(self.screen, TestScreen) and (self.ctrl.ac_output or self.ctrl.any_load_on()):
            messagebox.showwarning("설정", "시험 화면에서 EXIT로 나온 뒤 여세요 (AC 또는 로드가 켜져 있음).", parent=self)
            return
        if self._busy_guard():
            return
        self._swap(SettingsScreen(self.container, self))

    def open_test(self, product):
        if self._busy_guard():
            return
        if product is None:
            screen = PresetScreen(self.container, self)
        else:
            cls = product.screen or TestScreen        # 제품 전용 화면이 있으면 그것을 쓴다
            screen = cls(self.container, self, product)
        self._swap(screen)
        if not all(self.ctrl.connected(k) for k in ("AC", "LOAD", "METER")):
            self.status_msg("연결되지 않은 장비가 있습니다. 메뉴 [연결하기 → 모두 연결]을 하세요.")

    def open_graph(self, live=False):
        from pst.ui_graph import GraphWindow        # matplotlib 은 처음 열 때만 불러온다
        if self.graph is None or not self.graph.winfo_exists():
            self.graph = GraphWindow(self)
        self.graph.lift()
        if live:
            self.graph.show_live()

    # ---------- 연결 ----------
    def connect(self):
        self.status_msg("연결 중…")
        self.wait_future(self.ctrl.connect_all(), lambda: self.status_msg("연결 완료 (상태바 확인)"))

    def disconnect(self):
        if self._busy_guard():
            return
        self.status_msg("해제 중… (로드 OFF → AC OFF)")
        self.wait_future(self.ctrl.disconnect_all(), lambda: self.status_msg("모두 해제"))

    def wait_future(self, fut, then=None):
        def poll():
            if fut.done():
                try:
                    fut.result()
                except Exception as e:     # noqa: BLE001
                    messagebox.showerror("오류", str(e), parent=self)
                if then:
                    then()
            else:
                self.after(100, poll)
        poll()

    # ---------- 이벤트 ----------
    def _pump(self):
        try:
            while True:
                kind, d = self.events.get_nowait()
                if kind == "conn":
                    self._set_dev(d["dev"], d["ok"])
                    if not d["ok"] and d.get("msg") and d["msg"] != "연결 해제":
                        self.status_msg(f"{LABEL[d['dev']]} 연결 실패: {d['msg']}")
                elif kind == "error":
                    messagebox.showerror("오류", d["msg"], parent=self)
                elif kind == "msg":
                    self.status_msg(d["text"])
                elif kind == "meas_started":
                    self.live_path = d["path"]
                if self.screen is not None:
                    self.screen.handle(kind, d)
        except queue.Empty:
            pass
        self.after(100, self._pump)

    # ---------- 기타 ----------
    def open_results(self):
        d = self.settings.result_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(d)                # noqa: S606
            else:
                subprocess.Popen(["xdg-open", d])
        except Exception:
            messagebox.showinfo("결과파일", d, parent=self)

    def about(self):
        messagebox.showinfo("정보", f"전원공급기 측정 시험기 {VERSION}\n(주)코아네트\n\n"
                                  f"AC 소스 Chroma 61604 · 로드 GW PEL-2004 · 측정기 GW GDM-8255A + SC1A\n"
                                  f"설정: {self.settings.path}", parent=self)

    def on_close(self):
        if self.ctrl.measuring:
            if not messagebox.askyesno("종료", "측정 중입니다. 측정을 멈추고 로드 OFF → AC OFF 후 종료할까요?", parent=self):
                return
        elif self.ctrl.ac_output or self.ctrl.any_load_on():
            if not messagebox.askyesno("종료", "로드 OFF → AC OFF 후 종료합니다.", parent=self):
                return
        self.status_msg("종료 중… (로드 OFF → AC OFF → 로컬 복귀)")
        self.wait_future(self.ctrl.shutdown(), self.destroy)

    def report_callback_exception(self, exc, val, tb):
        logging.getLogger("pst").error("화면 오류:\n%s", "".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror("프로그램 오류", f"{val}\n(자세한 내용은 logs 폴더)", parent=self)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", action="store_true", help="가상 장비로 실행")
    a = ap.parse_args()
    path = setup_logging()
    logging.getLogger("pst").info("시작 %s (sim=%s) 로그=%s", VERSION, a.sim, path)
    App(force_sim=a.sim).mainloop()


if __name__ == "__main__":
    main()
