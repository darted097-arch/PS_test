# -*- coding: utf-8 -*-
"""새 제품 추가용 틀 — 등록 목록(__init__.py)에 넣기 전까지는 사용되지 않는다 (exe 에도 안 들어감).

새 제품 추가 순서
  1) 이 파일을 복사해서 이름을 바꾼다          예: cpoia24.py  (영문 소문자·숫자)
  2) 아래 PRODUCT 값을 채운다
  3) products/__init__.py 의 PRODUCTS 목록에 한 줄 추가  →  메인 화면에 타일이 생긴다
  4) build_exe.bat 으로 exe 를 다시 만든다

값은 처음 실행할 때 settings.ini 의 [key] 섹션으로 복사된다. 그 뒤로는 settings.ini 값이 우선한다.
"""
from .base import Product

PRODUCT = Product(
    key="NEWPROD",            # settings.ini 섹션 이름 (영문 대문자, 다른 제품과 겹치면 안 됨)
    name="제품 이름",          # 메인 타일·제목줄에 표시
    part_no="",               # 품번 기본값 (시험 화면에서 수정 가능)
    conditions=[(115, 60)],   # 입력 조건 (전압 V, 주파수 Hz). 여러 개면 화면에 선택 버튼, 첫 번째가 기본
    ac_range="LOW",           # AC 레인지: LOW(0~150 V) / HIGH(0~300 V)
    curr_limit=16.20,         # AC 전류제한 (A)
    # screen=Screen,          # 아래 전용 화면을 쓸 때만 주석 해제 (Screen 정의 뒤로 옮길 것)
)


# ---------------------------------------------------------------------------
# CPOIA 와 '동작'이 다른 제품일 때만 아래를 쓴다. 값만 다르면 여기는 지우거나 그대로 둔다.
# 공통 화면(TestScreen)을 이어받아 필요한 부분만 고친다. 다른 제품에는 영향이 없다.
# ---------------------------------------------------------------------------
# from ..screens.test_base import TestScreen
#
# class Screen(TestScreen):
#
#     # 예 1) 화면에 들어오면 측정기 채널을 미리 체크해 두기
#     def default_channels(self):
#         return [101, 102, 103, 104]
#
#     # 예 2) [측정 시작] 직전에 확인할 것이 있으면 (False 를 돌려주면 시작하지 않음)
#     def before_start(self):
#         from tkinter import messagebox
#         return messagebox.askyesno("확인", "모듈 1만 켜져 있습니까?", parent=self)
#
#     # 예 3) CSV 맨 위에 제품 전용 정보 줄 추가
#     def extra_meta(self):
#         return [("시험 항목", "6.3.9 연속동작시험")]
#
# PRODUCT.screen = Screen
