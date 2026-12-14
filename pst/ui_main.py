# -*- coding: utf-8 -*-
"""메인 화면: 제품 타일 5×5, 여러 페이지. 프리셋은 항상 마지막 페이지의 마지막 칸."""
import math
import tkinter as tk

from .ui_common import C

ROWS = COLS = 5
PER_PAGE = ROWS * COLS
MIN_PAGES = 2


class MainScreen(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=C["bg"])
        self.app = app
        f = app.fonts
        head = tk.Frame(self, bg=C["white"], highlightbackground="#d4d4d4", highlightthickness=1, height=90)
        head.pack(fill="x", padx=24, pady=(16, 0))
        head.pack_propagate(False)
        tk.Label(head, text="전원공급기 측정 시험기", bg=C["white"], fg=C["tile_fg"],
                 font=f.s(26, True)).place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(head, text="(주)코아네트", bg=C["white"], font=f.s(11)).place(relx=1.0, x=-16, y=10, anchor="ne")

        self.grid_frame = tk.Frame(self, bg=C["bg"])
        self.grid_frame.pack(fill="both", expand=True, padx=24, pady=(16, 0))
        for i in range(COLS):
            self.grid_frame.columnconfigure(i, weight=1, uniform="c")
        for i in range(ROWS):
            self.grid_frame.rowconfigure(i, weight=1, uniform="r")

        nav = tk.Frame(self, bg=C["bg"])
        nav.pack(fill="x", pady=10)
        inner = tk.Frame(nav, bg=C["bg"])
        inner.pack()
        self.b_prev = tk.Button(inner, text="◀ 이전 페이지", width=14, font=f.s(11, True), command=lambda: self.go(-1))
        self.b_prev.pack(side="left", padx=10)
        self.lbl_page = tk.Label(inner, text="", bg=C["bg"], font=f.m(12, True), width=8)
        self.lbl_page.pack(side="left")
        self.b_next = tk.Button(inner, text="다음 페이지 ▶", width=14, font=f.s(11, True), command=lambda: self.go(1))
        self.b_next.pack(side="left", padx=10)

        self.products = app.settings.products()
        self.pages = max(MIN_PAGES, math.ceil((len(self.products) + 1) / PER_PAGE))
        self.page = 0
        self.render()

    def go(self, d):
        self.page = min(max(self.page + d, 0), self.pages - 1)
        self.render()

    def render(self):
        f = self.app.fonts
        for w in self.grid_frame.winfo_children():
            w.destroy()
        last = self.page == self.pages - 1
        for idx in range(PER_PAGE):
            r, c = divmod(idx, COLS)
            gi = self.page * PER_PAGE + idx
            if last and idx == PER_PAGE - 1:
                w = tk.Button(self.grid_frame, text="프리셋\nAC·로드 직접 설정", bg=C["preset"], fg=C["preset_fg"],
                              activebackground=C["preset"], font=f.s(16, True), relief="raised", bd=1,
                              command=lambda: self.app.open_test(None))
            elif gi < len(self.products):
                p = self.products[gi]
                w = tk.Button(self.grid_frame, text=p.name, bg=C["tile"], fg=C["tile_fg"],
                              activebackground=C["tile"], font=f.s(19, True), relief="raised", bd=2,
                              command=lambda p=p: self.app.open_test(p))
            else:
                w = tk.Label(self.grid_frame, bg=C["empty"], relief="solid", bd=1)
            w.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)
        self.lbl_page.config(text=f"{self.page + 1} / {self.pages}")
        self.b_prev.config(state="normal" if self.page > 0 else "disabled")
        self.b_next.config(state="normal" if self.page < self.pages - 1 else "disabled")

    def handle(self, kind, d):
        pass
