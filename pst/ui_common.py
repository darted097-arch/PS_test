# -*- coding: utf-8 -*-
"""화면 공통: 색, 글꼴, 자주 쓰는 위젯."""
import tkinter as tk
from tkinter import font as tkfont

C = {
    "bg": "#f0f0f0", "panel": "#e6e6e6", "ctrl": "#dcdcdc", "border": "#bdbdbd",
    "tile": "#b8cce4", "tile_fg": "#10233d", "empty": "#c8c8c8",
    "preset": "#e6d3a8", "preset_fg": "#3d2f10",
    "title_bg": "#111111", "title_fg": "#ffffff", "title_sub": "#c8c8c8",
    "cur": "#f6d6dc", "read": "#f4f4f4", "white": "#ffffff", "ok": "#1b6e2a", "bad": "#a33b1f", "muted": "#555555",
    "btn": "#fafafa", "btn_ac": "#d7e6f7", "btn_meas": "#dcebd5",
}


class Fonts:
    def __init__(self, root):
        fams = set(tkfont.families(root))
        self.sans = next((f for f in ("Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR", "NanumGothic")
                          if f in fams), "TkDefaultFont")
        self.mono = next((f for f in ("Consolas", "D2Coding", "DejaVu Sans Mono", "Courier New")
                          if f in fams), "TkFixedFont")

    def s(self, size=10, bold=False):
        return (self.sans, size, "bold" if bold else "normal")

    def m(self, size=10, bold=False):
        return (self.mono, size, "bold" if bold else "normal")


def section(parent, fonts, title):
    return tk.LabelFrame(parent, text=title, bg=C["panel"], fg="#1a1a1a", font=fonts.s(10, True),
                         bd=1, relief="solid", padx=8, pady=6, labelanchor="nw")


def value_box(parent, fonts, width=12, bg=None, anchor="e"):
    return tk.Label(parent, text="—", width=width, anchor=anchor, bg=bg or C["white"], relief="solid",
                    bd=1, font=fonts.m(10), padx=4)


def button(parent, fonts, text, cmd, width=9, height=1, bg=None, size=10):
    return tk.Button(parent, text=text, command=cmd, width=width, height=height, bg=bg or C["btn"],
                     activebackground=bg or C["btn"], font=fonts.s(size, True), relief="raised", bd=1)


def fmt3(v):
    return "—" if v is None else f"{v:.3f}"
