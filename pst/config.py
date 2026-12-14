# -*- coding: utf-8 -*-
"""settings.ini 읽기·쓰기. 제품 정의는 pst/products/ 에 있다.

settings.ini 는 실행 파일(또는 app.py)과 같은 폴더에 둔다.
없으면 기본값으로 새로 만든다.
"""
import configparser
import os
import sys

METER_CHANNELS = [100 + i for i in range(1, 17)] + [200 + i for i in range(1, 17)]
LOAD_CHANNELS = [1, 2, 3, 4, 5, 6, 7, 8]   # 본체 4슬롯 × 듀얼 모듈. 실제 있는 채널은 *RDT? 로 확인


def app_dir():
    """실행 파일(exe) 또는 app.py 가 있는 폴더"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(sys.argv[0]))


INI_PATH = os.path.join(app_dir(), "settings.ini")

DEFAULTS = {
    "COM PORT": {"AC": "COM20", "LOAD": "COM15", "METER": "COM10", "BAUD": "19200"},
    "PROGRAM": {"TEST_HOURS": "4", "TEST_MINUTES": "0", "RESULT_DIR": "results", "DEMOMODE": "0"},
    "USER": {"TESTER": "", "CHECKER": ""},
    "OFFSET": {str(ch): "0.000" for ch in METER_CHANNELS},
    "METER": {"ROUT_DEL": "100", "ROUT_COUN": "7", "CMD_GAP": "0.10", "STEP_TIMEOUT": "10"},
    "PRESET": {
        "PRODUCT_NAME": "",
        "RANGE": "LOW",
        "VOLT": "115",
        "FREQ": "60",
        "CURR_LIMIT": "16.20",
    },
}


class Settings:
    def __init__(self, path=INI_PATH):
        self.path = path
        self.cfg = configparser.ConfigParser()
        self.cfg.optionxform = str      # 키 대소문자 유지
        self.load()

    # ---------- 파일 ----------
    def load(self):
        self.cfg.read_dict(DEFAULTS)
        if os.path.exists(self.path):
            self.cfg.read(self.path, encoding="utf-8")
        else:
            self.save()

    def reset_defaults(self):
        self.cfg = configparser.ConfigParser()
        self.cfg.optionxform = str
        self.cfg.read_dict(DEFAULTS)

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("; 전원공급기 측정 시험기 설정 파일\n")
            f.write("; [OFFSET] 기록값 = 측정값 + 오프셋 (V), 기본 0\n\n")
            self.cfg.write(f)

    # ---------- 값 ----------
    def get(self, sec, key, default=""):
        return self.cfg.get(sec, key, fallback=default)

    def set(self, sec, key, value):
        if not self.cfg.has_section(sec):
            self.cfg.add_section(sec)
        self.cfg.set(sec, key, str(value))

    def getfloat(self, sec, key, default=0.0):
        try:
            return float(self.cfg.get(sec, key))
        except (ValueError, configparser.Error):
            return default

    def getint(self, sec, key, default=0):
        try:
            return int(float(self.cfg.get(sec, key)))
        except (ValueError, configparser.Error):
            return default

    @property
    def demo(self):
        return self.get("PROGRAM", "DEMOMODE", "0").strip() in ("1", "true", "True", "yes")

    def offsets(self):
        return {ch: self.getfloat("OFFSET", str(ch), 0.0) for ch in METER_CHANNELS}

    def result_dir(self):
        d = self.get("PROGRAM", "RESULT_DIR", "results")
        if not os.path.isabs(d):
            d = os.path.join(app_dir(), d)
        os.makedirs(d, exist_ok=True)
        return d

    def products(self):
        """제품 목록 (pst/products). settings.ini 의 제품 섹션 값이 우선한다."""
        from .products import load_products
        return load_products(self)
