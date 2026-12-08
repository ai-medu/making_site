"""공고문에서 서류발표·면접·최종발표 날짜를 찾아 저장한다.

학교마다 쓰는 방식이 달라, 확실하게 읽은 것만 저장하고 나머지는 비워 둔다(화면에는 '공고문 확인').
"""
import logging
import re
import threading
from datetime import date, timedelta

import requests
from django.contrib.admin.views.decorators import staff_member_required
from django.db import close_old_connections
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from .hwp_text import extract_lines
from .models import CollectedPost, PostSchedule
from .school_apply import apply_key

logger = logging.getLogger(__name__)

FILE_PREFIX = "https://neulbomhub.kosac.re.kr/hmpg/comm/file/fileDownLoad.do?"
MAX_BYTES = 10 * 1024 * 1024
FIELDS = ("document", "interview", "final")
WEEKDAY_KO = "월화수목금토일"

# 2026.12.18.(금) / 2026년 12월 18일 / 12.18(금) / 12월 18일
DATE_RE = re.compile(
    r"(?:(20\d\d)\s*[.\-/년]\s*|(?<![\d.]))(\d{1,2})\s*([.\-/월])\s*(\d{1,2})(?!\d)\s*(일)?\.?\s*(\([월화수목금토일]\))?")
TIME_RE = re.compile(r"\s*,?\s*(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?)")


def _classify(text):
    """글줄이 어느 일정에 대한 말인지 → (종류, 점수). 접수·계약 등 다른 일정이면 ('other', 0)"""
    t = re.sub(r"\s+", "", text)
    if re.search(r"최종(결과|합격|선정|발표)|최종.{0,8}(발표|통보|통지)|위탁강사(선정)?(발표|공고)"
                 r"|면접(심사)?(결과)?(발표|통보|통지)|2차(심사|평가|면접)?(결과|합격)", t):
        return "final", 2
    if re.search(r"(서류|1차).{0,10}(발표|통보|통지|합격)|(심사|면접)대상자.{0,4}(선정|발표|통보)", t):
        return "document", 3
    if re.search(r"(심사|선정)결과(발표|통보|통지)|합격자(발표|통보|통지)", t):
        return "final", 2
    if re.search(r"서류(심사|전형)|1차.{0,4}(심사|전형|평가)|제안서평가", t):
        return "document", 1
    if re.search(r"면접|운영능력평가|수업시연|2차(심사|전형|평가|프로그램)", t):
        return "interview", 2
    if re.search(r"접수|계약|연수|공고|운영기간|모집기간|검진", t):
        return "other", 0
    return None


def _format(day, weekday, line, end):
    # 요일은 공고문에 적힌 것을 우선
    text = f"{day.month}.{day.day}{weekday or f'({WEEKDAY_KO[day.weekday()]})'}"
    rest = line[end:]
    found = TIME_RE.match(rest)
    if found:
        ampm, hour, minute, minute_ko = found.groups()
        hour, minute = int(hour), int(minute or minute_ko or 0)
        if ampm == "오후" and hour < 12:
            hour += 12
        if hour < 24 and minute < 60:
            text += f" {hour}:{minute:02d}"
            rest = rest[found.end():]
    if re.match(r"\s*(이후|~?\s*이후)", rest):
        text += " 이후"
    return text


def parse_schedule(lines, end):
    """lines: 공고문 글줄, end: 접수 마감일. → {'document': '12.18(금)', ...} 찾은 것만"""
    best = {}  # 종류 → (점수, 날짜, 표시글)
    label, age = None, 0
    previous_line = ""
    for line in lines:
        matches = [m for m in DATE_RE.finditer(line)
                   if m.group(1) or m.group(6) or (m.group(3) == "월" and m.group(5))]
        whole = _classify(line)
        # 표에서는 "2차 심사 / 대상자 선정"처럼 두 줄로 나뉜다
        if len(line) < 20 and len(previous_line) < 20 and not DATE_RE.search(previous_line):
            joined = _classify(previous_line + line)
            if joined and (joined[0] == "final" or joined == ("document", 3)):
                whole = joined
        previous_line = line
        previous_end = 0
        for m in matches:
            before = line[previous_end:m.start()]
            previous_end = m.end()
            # 기간의 끝 날짜 (줄 앞의 "-" 는 목록 기호)
            if before.strip() in ("~", "∼") or (m.start() > len(before) and before.strip() == "-"):
                continue
            found = _classify(before) or (whole if len(matches) == 1 else None) or label
            if not found or found[0] == "other":
                continue
            year = int(m.group(1)) if m.group(1) else end.year
            try:
                day = date(year, int(m.group(2)), int(m.group(4)))
                if not m.group(1) and day < end:
                    day = day.replace(year=year + 1)
            except ValueError:
                continue
            # 발표·면접은 접수 마감 이후. (재공고문에 남은 이전 일정, 작성일 등은 제외)
            if not end <= day <= end + timedelta(days=90):
                continue
            kind, score = found
            if kind in ("document", "final") and re.search(r"발표|통보|통지", line):
                score += 1
            if kind not in best or score > best[kind][0]:
                best[kind] = (score, day, _format(day, m.group(6), line, m.end()))

        # 날짜 없는 제목 줄이면 아래 몇 줄에 이어서 적용
        if whole:
            label, age = whole, 0
        else:
            age += 1
            if age > 4:
                label = None

    # 순서가 뒤바뀌면 잘못 읽은 것이므로 버린다
    if "interview" in best:
        if "document" in best and best["document"][1] > best["interview"][1]:
            del best["document"]
        if "final" in best and best["final"][1] < best["interview"][1]:
            del best["final"]
    return {kind: value[2] for kind, value in best.items()}


def _deadline(post):
    found = re.findall(r"(\d{4})[./\-](\d{1,2})[./\-](\d{1,2})", post.post_date or "")
    try:
        days = [date(int(y), int(m), int(d)) for y, m, d in found]
    except ValueError:
        return None
    return days[1] if len(days) >= 2 else None


def _urls(post):
    return [f.get("url", "") for f in post.attachment_urls or [] if str(f.get("url", "")).startswith(FILE_PREFIX)]


def _download(url):
    with requests.get(url, timeout=20, stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        data = b""
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                return b""
        return data


def read_post(post):
    """공고 한 건의 첨부파일을 읽어 일정 dict 반환. 내려받기에 실패하면 예외(다음에 다시 시도)."""
    deadline = _deadline(post)
    result = {}
    for url in _urls(post)[:3]:
        data = _download(url)
        try:
            found = parse_schedule(extract_lines(data), deadline) if deadline else {}
        except Exception:
            logger.warning("공고문을 읽지 못함: %s", url)
            found = {}
        for kind, value in found.items():
            result.setdefault(kind, value)
        if len(result) == len(FIELDS):
            break
    return result


def fill_schedules(posts, force=False):
    """아직 안 읽었거나 첨부파일이 바뀐 공고만 읽는다. 관리자가 고친 것은 건드리지 않는다."""
    saved = {row.post_key: row for row in PostSchedule.objects.all()}
    count = 0
    for post in posts:
        source = "\n".join(_urls(post))
        key = apply_key(post)
        row = saved.get(key)
        if not source or (row and (row.manual or (row.source == source and not force))):
            continue
        try:
            result = read_post(post)
        except requests.RequestException:
            logger.warning("공고문 내려받기 실패: %s", key)
            continue
        values = {field: result.get(field, "") for field in FIELDS}
        saved[key], _ = PostSchedule.objects.update_or_create(post_key=key, defaults={**values, "source": source})
        count += 1
    return count


def fill_in_background(post_ids):
    def work():
        try:
            fill_schedules(CollectedPost.objects.filter(id__in=post_ids))
        except Exception:
            logger.exception("공고 일정 저장 실패")
        finally:
            close_old_connections()

    threading.Thread(target=work, daemon=True).start()


@staff_member_required
@require_POST
def schedule_edit(request, post_id):
    """관리자 직접 수정. 모두 비우면 공고문을 다시 읽는다."""
    post = get_object_or_404(CollectedPost, id=post_id)
    key = apply_key(post)
    values = {field: request.POST.get(field, "").strip()[:40] for field in FIELDS}
    if any(values.values()):
        PostSchedule.objects.update_or_create(post_key=key, defaults={**values, "manual": True})
    else:
        PostSchedule.objects.filter(post_key=key).delete()
        fill_in_background([post.id])
    return JsonResponse({"ok": True})
