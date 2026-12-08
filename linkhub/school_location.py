"""학교 위치("서구 금호동")를 교육부 NEIS 학교기본정보에서 가져와 저장한다. 보내는 값은 학교 이름뿐."""
import logging
import re
import threading

import requests
from django.db import close_old_connections

from .models import SchoolLocation

logger = logging.getLogger(__name__)
NEIS_URL = "https://open.neis.go.kr/hub/schoolInfo"
OFFICE_CODE = {"광주": "F10", "전남": "Q10"}


def post_area(region):
    """공고 지역명 → '광주' / '전남' / ''"""
    region = region or ""
    if "(광주)" in region or region.startswith("광주"):
        return "광주"
    if "(전남)" in region or "전라남도" in region:
        return "전남"
    return ""


def clean_school_name(name):
    return (name or "").replace("작성자", "").replace(":", "").strip()


def parse_location(road, detail):
    """도로명주소 '… 서구 금호운천길 67' + 상세 '(금호동, 상무초등학교)' → '서구 금호동'"""
    parts = (road or "").split()
    if len(parts) < 2:
        return ""
    district = parts[1]                                    # 서구 / 담양군 / 목포시
    town = next((p for p in parts[2:3] if p.endswith(("읍", "면"))), "")
    if not town:
        town = next((t for t in re.split(r"[(),/\s]+", detail or "")
                     if re.fullmatch(r"[가-힣0-9·.]*[가-힣0-9](동|읍|면|[0-9]가)", t)), "")
    return f"{district} {town}".strip()


def fetch_location(area, name):
    """찾으면 위치, 학교가 없으면 '', 통신 오류면 None(다음에 다시 시도)."""
    try:
        body = requests.get(NEIS_URL, timeout=8, params={
            "Type": "json", "ATPT_OFCDC_SC_CODE": OFFICE_CODE[area], "SCHUL_NM": name,
        }).json()
        if "schoolInfo" not in body:
            return "" if body.get("RESULT", {}).get("CODE") == "INFO-200" else None
        for row in body["schoolInfo"][1]["row"]:
            if row.get("SCHUL_NM") == name:
                return parse_location(row.get("ORG_RDNMA"), row.get("ORG_RDNDA"))
        return ""
    except Exception as error:
        logger.warning("학교 위치 조회 실패: %s", error)
        return None


def fill_locations(pairs):
    """(지역, 학교명) 중 아직 저장 안 된 것만 조회해 저장. 저장한 건수를 돌려준다."""
    known = set(SchoolLocation.objects.values_list("area", "school_name"))
    saved = 0
    for area, name in sorted(set(pairs) - known):
        if area not in OFFICE_CODE or not name.endswith("학교") and not name.endswith("유치원"):
            continue
        location = fetch_location(area, name)
        if location is None:
            continue
        SchoolLocation.objects.update_or_create(area=area, school_name=name, defaults={"location": location})
        saved += 1
    return saved


def fill_in_background(pairs):
    def work():
        try:
            fill_locations(pairs)
        except Exception:
            logger.exception("학교 위치 저장 실패")
        finally:
            close_old_connections()

    threading.Thread(target=work, daemon=True).start()
