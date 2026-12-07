import requests
import re
import time
from bs4 import BeautifulSoup
from datetime import datetime, date
from urllib.parse import urljoin

from .models import CollectedPost, LinkhubConfig, post_is_expired


def collect_posts(site):
    """
    SourceSite.collector 기준으로 수집 방식 분기
    """
    if site.collector == "NEULBOM":
        return collect_neulbom(site)

    if site.collector == "JNE_COMMON":
        return collect_jne_common(site)

    if site.collector == "JNE_REGION":
        return collect_jne_region(site)

    raise ValueError(f"지원하지 않는 collector 타입: {site.collector}")


# ==================================================
# 늘봄허브: 로그인해야 목록을 볼 수 있어 서버 자동수집 불가
# → linkhub/neulbom_import.py (관리자 브라우저에서 가져오기)
# ==================================================
def collect_neulbom(site):
    print("[NEULBOM] 로그인이 필요해 자동수집하지 않습니다. 광주 탭의 '늘봄허브에서 가져오기'를 사용하세요.")
    return 0


# ==================================================
# JNE COMMON (기존 유지)
# ==================================================
def collect_jne_common(site):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/121.0.0.0 Safari/537.36"
        ),
        "Referer": site.url,
        "Accept-Language": "ko-KR,ko;q=0.9",
    }

    existing_mng = set(
        CollectedPost.objects
        .filter(source=site)
        .values_list("mng_no", flat=True)
    )

    new_saved = 0
    page = 1
    MAX_PAGES = 50
    lconfig = LinkhubConfig.get()

    while page <= MAX_PAGES:
        params = site.extra_params.copy() if site.extra_params else {}
        params["pageIndex"] = page

        try:
            response = requests.get(site.url, params=params, headers=headers, timeout=60)
            response.raise_for_status()
        except Exception:
            break

        soup = BeautifulSoup(response.text, "html.parser")
        rows = soup.select(site.list_selector)
        if not rows:
            break

        expired_in_page = 0
        for row in rows:
            school_el = row.select_one("td:nth-child(2)")
            school_name = school_el.get_text(strip=True) if school_el else ""

            title_el = row.select_one("td.al a.nttInfoBtn")
            if not title_el:
                continue

            title = title_el.get_text(strip=True)
            mng_no = title_el.get("data-id")
            if not mng_no or mng_no in existing_mng:
                continue

            link = (
                "https://www.jne.go.kr/aftersc/na/ntt/selectNttInfo.do"
                f"?bbsId=367&nttSn={mng_no}&mi=762"
            )

            date_el = row.select_one("td:nth-child(5)")
            post_date = date_el.get_text(strip=True) if date_el else ""
            if post_is_expired(post_date, config=lconfig):    # 이미 기간이 지난 공고는 다시 담지 않음 (지워도 되살아나는 것 방지)
                expired_in_page += 1
                continue

            CollectedPost.objects.create(
                source=site,
                mng_no=mng_no,
                title=title,
                link=link,
                region="전라남도",
                school_name=school_name,
                post_date=post_date,
                status="무관",
                is_new=True,
            )

            existing_mng.add(mng_no)
            new_saved += 1

        if expired_in_page and expired_in_page >= len(rows):    # 한 쪽이 전부 기간 지난 공고면 더 뒤쪽도 볼 필요 없음
            break
        page += 1
        time.sleep(0.5)

    return new_saved


# ==================================================
# JNE REGION (기존 유지)
# ==================================================
def collect_jne_region(site):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/121.0.0.0 Safari/537.36"
        ),
        "Referer": site.url,
        "Accept-Language": "ko-KR,ko;q=0.9",
    }

    existing_mng = set(
        CollectedPost.objects
        .filter(source=site)
        .values_list("mng_no", flat=True)
    )

    new_saved = 0
    page = 1
    MAX_PAGES = 10
    lconfig = LinkhubConfig.get()

    while page <= MAX_PAGES:
        params = {
            "bbsId": site.extra_params.get("bbsId"),
            "mi": site.extra_params.get("mi"),
            "pageIndex": page,
        }

        response = requests.get(site.url, params=params, headers=headers, timeout=60)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        rows = soup.select("tbody tr")
        if not rows:
            break

        saved_in_page = 0

        for row in rows:
            title_el = row.select_one("a.nttInfoBtn")
            if not title_el:
                continue

            title = title_el.get_text(strip=True)
            mng_no = title_el.get("data-id")
            if not mng_no or mng_no in existing_mng:
                continue

            tds = row.select("td")
            if len(tds) < 4:
                continue

            school_name = tds[2].get_text(strip=True)
            post_date = tds[3].get_text(strip=True)
            if post_is_expired(post_date, config=lconfig):    # 이미 기간이 지난 공고는 다시 담지 않음
                continue

            link = urljoin(
                site.url,
                f"/hped/na/ntt/selectNttInfo.do"
                f"?bbsId={site.extra_params.get('bbsId')}"
                f"&nttSn={mng_no}"
                f"&mi={site.extra_params.get('mi')}"
            )

            CollectedPost.objects.create(
                source=site,
                mng_no=mng_no,
                title=title,
                link=link,
                region="전라남도",
                school_name=school_name,
                post_date=post_date,
                status="",
                is_new=True,
            )

            existing_mng.add(mng_no)
            new_saved += 1
            saved_in_page += 1

        if saved_in_page == 0:
            break

        page += 1
        time.sleep(0.1)

    print(f"[DONE][JNE_REGION] 신규 수집 {new_saved}건")
    return new_saved

