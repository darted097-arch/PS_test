# -*- coding: utf-8 -*-
"""제품 정의 공통 클래스.

제품 파일(cpoia15.py 등)은 Product(...) 하나만 만들면 된다.
값 우선순위: settings.ini 의 [제품키] 섹션 > 제품 파일의 기본값
  - 처음 실행할 때 settings.ini 에 섹션이 없으면 제품 파일 기본값으로 자동 생성
  - 제품 파일의 기본값을 바꿨는데 반영이 안 되면 → settings.ini 에서 그 줄(또는 섹션)을 지우고 다시 실행
"""
import logging

log = logging.getLogger("pst")


class Product:
    def __init__(self, key, name, part_no="", conditions=((115, 60),), ac_range="LOW", curr_limit=16.20,
                 screen=None):
        self.key = key                      # settings.ini 섹션 이름 (영문 대문자, 제품마다 다르게)
        self.name = name                    # 메인 타일·제목줄 표시 이름
        self.part_no = part_no              # 품번 기본값 (시험 화면에서 수정 가능)
        self.conditions = [(float(v), float(f)) for v, f in conditions]   # 입력 조건, 첫 번째가 기본
        self.ac_range = ac_range.upper()    # AC 레인지 LOW(0~150V) / HIGH(0~300V)
        self.curr_limit = float(curr_limit)  # AC 전류제한 (A)
        self.screen = screen                # 전용 화면 클래스 (없으면 공통 시험 화면)

    # ---------- settings.ini ----------
    def _defaults(self):
        return {
            "NAME": self.name,
            "PART_NO": self.part_no,
            "CONDITIONS": ";".join(f"{v:g}/{f:g}" for v, f in self.conditions),
            "RANGE": self.ac_range,
            "CURR_LIMIT": f"{self.curr_limit:.2f}",
        }

    def fill_ini(self, settings):
        """settings.ini 에 없는 항목만 기본값으로 채운다. 채운 게 있으면 True."""
        added = False
        for k, v in self._defaults().items():
            if not settings.cfg.has_option(self.key, k):
                settings.set(self.key, k, v)
                added = True
        return added

    def with_settings(self, settings):
        """settings.ini 값을 적용한 사본. 잘못된 값은 기본값을 쓰고 로그에 남긴다."""
        g = lambda k: settings.get(self.key, k, "").strip()     # noqa: E731
        p = Product(self.key, self.name, self.part_no, self.conditions, self.ac_range, self.curr_limit, self.screen)
        p.name = g("NAME") or self.name
        p.part_no = g("PART_NO")
        try:
            conds = []
            for item in g("CONDITIONS").split(";"):
                if item.strip():
                    v, f = item.split("/")
                    conds.append((float(v), float(f)))
            if conds:
                p.conditions = conds
        except ValueError:
            log.warning("settings.ini [%s] CONDITIONS 형식 오류 → 기본값 사용", self.key)
        if g("RANGE").upper() in ("LOW", "HIGH"):
            p.ac_range = g("RANGE").upper()
        try:
            p.curr_limit = float(g("CURR_LIMIT"))
        except ValueError:
            log.warning("settings.ini [%s] CURR_LIMIT 형식 오류 → 기본값 사용", self.key)
        return p
