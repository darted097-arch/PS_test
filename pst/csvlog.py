# -*- coding: utf-8 -*-
"""결과 CSV.

형식
    제품,CPOIA 15V            ← 맨 위 시험 정보 (키,값...)
    ...
    time,101,102,103,104      ← 이 줄부터 데이터
    2026-09-29 15:20:03,15.136,15.131,-15.142,-15.139
검증에 실패한 값은 빈칸. 한 줄 쓸 때마다 바로 디스크에 저장한다.
"""
import csv
import os
import re

DATA_HEADER = "time"


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", s.strip())
    return s or "NoSN"


def fmt_v(v):
    return "" if v is None else f"{v:.6g}"


class CsvLogger:
    def __init__(self, path, meta, channels):
        self.path = path
        self.channels = list(channels)
        self.f = open(path, "w", encoding="utf-8-sig", newline="")
        self.w = csv.writer(self.f)
        for row in meta:
            self.w.writerow(row)
        self.w.writerow([DATA_HEADER] + [str(ch) for ch in self.channels])
        self._sync()
        self.n = 0

    def _sync(self):
        self.f.flush()
        try:
            os.fsync(self.f.fileno())
        except OSError:
            pass

    def write(self, ts, values):
        self.w.writerow([ts.strftime("%Y-%m-%d %H:%M:%S")] + [fmt_v(values.get(ch)) for ch in self.channels])
        self.n += 1
        self._sync()

    def close(self):
        try:
            self._sync()
            self.f.close()
        except Exception:
            pass


def read_csv(path):
    """(시험 정보 dict, 채널 목록, [(시각 문자열, {채널: 값 또는 None}), ...])"""
    meta, channels, rows = {}, [], []
    with open(path, encoding="utf-8-sig", newline="") as f:
        in_data = False
        for rec in csv.reader(f):
            if not rec:
                continue
            if not in_data:
                if rec[0] == DATA_HEADER:
                    channels = [int(x) for x in rec[1:] if x]
                    in_data = True
                else:
                    meta[rec[0]] = rec[1:] if len(rec) > 2 else (rec[1] if len(rec) > 1 else "")
                continue
            vals = {}
            for ch, cell in zip(channels, rec[1:]):
                vals[ch] = float(cell) if cell.strip() else None
            rows.append((rec[0], vals))
    return meta, channels, rows
