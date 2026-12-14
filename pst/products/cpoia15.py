# -*- coding: utf-8 -*-
"""CPOIA 15V (CNC-CPOIA-15, 이중화 ±15V 전원공급기)

시험절차서 연속동작시험 형태: 입력 조건을 골라 AC 설정 → 로드 부하 → 측정기 연속 측정.
공통 시험 화면을 그대로 쓰므로 값만 적는다.
"""
from .base import Product

PRODUCT = Product(
    key="CPOIA15",
    name="CPOIA 15V",
    part_no="34-C92-HQ-REV1",
    conditions=[(115, 60),     # 기본
                (125, 63),     # 입력전압 안정화시험
                (105, 47)],    # 입력전압 안정화시험
    ac_range="LOW",
    curr_limit=16.20,          # 돌입전류 트립 방지 (정리본)
)
