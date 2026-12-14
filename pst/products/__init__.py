# -*- coding: utf-8 -*-
"""제품 등록 목록. PRODUCTS 순서 = 메인 화면 타일 순서 (프리셋은 항상 마지막 페이지 마지막 칸).

새 제품: _template.py 를 복사해서 값을 채우고 아래 목록에 한 줄 추가.
"""
from . import cpoia15

PRODUCTS = [
    cpoia15.PRODUCT,
]


def load_products(settings):
    """settings.ini 에 없는 제품 항목은 기본값으로 채워 저장하고, ini 값을 적용한 제품 목록을 돌려준다."""
    keys = [p.key for p in PRODUCTS]
    if len(keys) != len(set(keys)):
        raise ValueError(f"제품 key 가 겹칩니다: {keys}")
    if any([p.fill_ini(settings) for p in PRODUCTS]):
        settings.save()
    return [p.with_settings(settings) for p in PRODUCTS]
