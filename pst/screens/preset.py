# -*- coding: utf-8 -*-
"""프리셋 화면: 사용자가 AC(레인지·전압·주파수·전류제한)를 직접 넣는다. 나머지는 공통 시험 화면과 같다.
마지막에 쓴 값은 settings.ini 의 [PRESET] 에 남겨서 다음에 열 때 그대로 나온다.
"""
import tkinter as tk
from tkinter import ttk

from ..ui_common import C
from .test_base import TestScreen


class PresetScreen(TestScreen):
    def __init__(self, master, app):
        super().__init__(master, app, None)

    def title_name(self):
        return "프리셋 (Preset)"

    def pn_default(self):
        return ""

    def pn_title(self, pn):
        return f"품번 {pn}" if pn else "사용자 설정 시험"

    def build_ac_inputs(self, box):
        s, f = self.app.settings, self.f
        self.v_rng = tk.StringVar(value=s.get("PRESET", "RANGE", "LOW"))
        self.v_volt = tk.StringVar(value=s.get("PRESET", "VOLT", "115"))
        self.v_freq = tk.StringVar(value=s.get("PRESET", "FREQ", "60"))
        self.v_lim = tk.StringVar(value=s.get("PRESET", "CURR_LIMIT", "16.20"))
        tk.Label(box, text="레인지", bg=C["white"], font=f.s(10)).pack(side="left")
        ttk.Combobox(box, textvariable=self.v_rng, values=["LOW", "HIGH"], width=6,
                     state="readonly", font=f.m(10)).pack(side="left", padx=(4, 10))
        for lbl, var, unit in (("전압", self.v_volt, "V"), ("주파수", self.v_freq, "Hz"), ("전류제한", self.v_lim, "A")):
            tk.Label(box, text=lbl, bg=C["white"], font=f.s(10)).pack(side="left")
            tk.Entry(box, textvariable=var, width=7, font=f.m(10), justify="right").pack(side="left", padx=2)
            tk.Label(box, text=unit, bg=C["white"], font=f.s(10)).pack(side="left", padx=(0, 10))

    def ac_values(self):
        try:
            rng = self.v_rng.get().upper()
            v, fq, lim = float(self.v_volt.get()), float(self.v_freq.get()), float(self.v_lim.get())
        except ValueError:
            raise ValueError("전압·주파수·전류제한은 숫자로 입력하세요.")
        vmax = 150 if rng == "LOW" else 300
        if not 0 < v <= vmax:
            raise ValueError(f"전압은 0~{vmax} V ({rng} 레인지) 범위로 입력하세요.")
        if not 15 <= fq <= 1000:
            raise ValueError("주파수는 15~1000 Hz 범위로 입력하세요.")
        if not 0 < lim <= 16.2:
            raise ValueError("전류제한은 0~16.2 A 범위로 입력하세요.")
        return rng, v, fq, lim

    def ac_text(self, a):
        if a is None:
            return "미적용"
        return f"{a['range']} · {a['volt']:g} V · {a['freq']:g} Hz · {a['lim']:.2f} A"

    def sync_ac_selection(self):
        pass          # 직접 입력이라 맞출 선택이 없다

    def on_ac_apply(self, vals):
        s = self.app.settings
        rng, v, fq, lim = vals
        s.set("PRESET", "RANGE", rng)
        s.set("PRESET", "VOLT", f"{v:g}")
        s.set("PRESET", "FREQ", f"{fq:g}")
        s.set("PRESET", "CURR_LIMIT", f"{lim:.2f}")
        s.save()

    def info_fields(self):
        self.v_name = tk.StringVar(value=self.app.settings.get("PRESET", "PRODUCT_NAME", ""))
        return [("제품명", self.v_name)] + super().info_fields()

    def csv_name(self):
        return self.v_name.get().strip() or "프리셋"

    def save_settings(self):
        self.app.settings.set("PRESET", "PRODUCT_NAME", self.v_name.get().strip())
