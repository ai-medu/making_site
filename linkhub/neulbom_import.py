"""
늘봄허브는 로그인해야 공고를 볼 수 있어 서버에서 자동수집할 수 없다.
관리자가 자기 브라우저(늘봄허브 로그인 상태)에서 즐겨찾기 버튼을 누르면
읽은 공고가 이 화면으로 전달되어 등록된다. 계정 정보는 서버에 오지 않는다.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from .models import CollectedPost, SourceSite
from .schedule import fill_in_background as fill_schedules_later
from .school_location import clean_school_name, fill_in_background, post_area

HUB = "https://neulbomhub.kosac.re.kr"
FILE_PREFIX = HUB + "/hmpg/comm/file/fileDownLoad.do?"
COLLECTOR_JS = Path(__file__).with_name("neulbom_collector.js")


def _clean(item, today):
    """브라우저에서 받은 공고 한 건 검증. 등록 대상이 아니면 None."""
    if not isinstance(item, dict):
        return None

    def text(key, limit):
        return str(item.get(key) or "").strip()[:limit]

    mng_no = text("mng_no", 50)
    title = text("title", 300)
    region = text("region", 100)
    period = text("post_date", 50)
    if not (re.fullmatch(r"[0-9A-Za-z]{16,50}", mng_no) and title and ("(광주)" in region or "(전남)" in region)):
        return None
    try:
        end_date = datetime.strptime(period.split("~")[1].strip(), "%Y-%m-%d").date()
    except (IndexError, ValueError):
        return None
    if end_date < today:
        return None

    attachments = [
        {"name": str(f.get("name") or "첨부파일")[:200], "url": str(f.get("url"))}
        for f in (item.get("attachments") or [])
        if isinstance(f, dict) and str(f.get("url") or "").startswith(FILE_PREFIX)
    ]
    # 기존 수집과 동일하게 첨부파일 없는 공고는 제외
    if not attachments:
        return None

    return mng_no, {
        "title": title,
        "link": f"{HUB}/prrg/papr/papr/paprDetail.do?mode=E&prgrm_pbanc_mng_no={mng_no}",
        "region": region,
        "school_name": text("school_name", 150),
        "post_date": period,
        "status": text("status", 30),
        "weekday": text("weekday", 50),
        "attachment_urls": attachments,
    }


def _save(request):
    try:
        items = json.loads(request.body)["posts"]
        assert isinstance(items, list) and len(items) <= 3000
    except Exception:
        return JsonResponse({"ok": False, "error": "받은 자료의 형식이 올바르지 않습니다."}, status=400)

    source = SourceSite.objects.filter(collector="NEULBOM", area="GWANGJU").first()
    if not source:
        return JsonResponse({"ok": False, "error": "광주 늘봄허브 SourceSite가 없습니다."}, status=400)

    today = timezone.localdate()
    CollectedPost.objects.filter(source=source, is_new=True, collected_at__date__lt=today).update(is_new=False)

    created_count = updated_count = skipped = 0
    schools = set()
    post_ids = []
    saved = {"gwangju": 0, "jeonnam": 0}
    for item in items:
        cleaned = _clean(item, today)
        if not cleaned:
            skipped += 1
            continue
        mng_no, defaults = cleaned
        schools.add((post_area(defaults["region"]), clean_school_name(defaults["school_name"])))
        post, created = CollectedPost.objects.update_or_create(source=source, mng_no=mng_no, defaults=defaults)
        post_ids.append(post.id)
        saved["jeonnam" if "(전남)" in defaults["region"] else "gwangju"] += 1
        if created:
            created_count += 1
        else:
            updated_count += 1

    fill_in_background(schools)   # 새 학교의 구·동 위치
    fill_schedules_later(post_ids)   # 공고문의 발표·면접 날짜
    return JsonResponse({"ok": True, "created": created_count, "updated": updated_count, "skipped": skipped, **saved})


def neulbom_import(request):
    if request.method == "POST":
        if not request.user.is_staff:
            return JsonResponse({"ok": False, "error": "관리자 로그인이 필요합니다."}, status=403)
        return _save(request)

    response = render(request, "linkhub/neulbom_import.html", {
        "collector_js": COLLECTOR_JS.read_text(encoding="utf-8") if request.user.is_staff else "",
    })
    # 늘봄허브 창에서 열린 뒤에도 window.opener 로 자료를 받을 수 있어야 함
    response["Cross-Origin-Opener-Policy"] = "unsafe-none"
    return response
