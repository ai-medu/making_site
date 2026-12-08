from datetime import datetime, date as date_type
import re as _re
import json
from django.shortcuts import render
from django.urls import reverse

from .models import CollectedPost, LinkhubConfig, post_is_expired, GWANGJU_REGION_Q, HUB_JEONNAM_REGION_Q
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import user_passes_test

from .forms import SourceSiteForm
from django.core.paginator import Paginator

from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from django.shortcuts import render
from django.utils import timezone
from django.core.paginator import Paginator
from collections import defaultdict
import re

from collections import defaultdict
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from teachers.models import TeachingInstitution
from main.notify import display_name
from django.contrib.auth.decorators import login_required
from .models import PostFavorite, PostSchedule, SchoolApply, SchoolLocation
from .school_apply import apply_key, can_apply
from .school_location import post_area

from .constants import (
    DEPARTMENT_KEYWORD_MAP,
    DEPARTMENT_COLORS,
    DEPARTMENT_KEYWORDS,
)
from .models import CollectedPost, SourceSite
from schools.models import School
from .utils import highlight_department, normalize   # ✅ normalize 추가
from .utils import extract_program_keywords_from_title
from .utils import render_weekday_badges

from django.db.models import Max


from datetime import datetime, date
from collections import defaultdict
from django.db.models import Max
from django.utils import timezone


SOURCE_COLOR_MAP = {

    # 🔹 전체
    "전체": "bg-dark",
    
    # 전남 공통
    "전남늘봄지원": "bg-success",

    # 전남 지역 교육지원청
    "영광교육지원청": "bg-orange",
    "나주교육지원청": "bg-info",
    "담양교육지원청": "bg-warning text-dark",
    "함평교육지원청": "bg-purple",
    "화순교육지원청": "bg-danger",
    "장성교육지원청": "bg-primary",
}

WEEKDAY_KO = "월화수목금토일"


def _decorate_period(post, today):
    """목록 표시용 접수기간·상태·D-day"""
    found = re.findall(r"(\d{4})[./\-](\d{1,2})[./\-](\d{1,2})", post.post_date or "")
    try:
        days = [date(int(y), int(m), int(d)) for y, m, d in found]
    except ValueError:
        days = []

    post.start_date = days[0] if len(days) >= 2 else None
    post.end_date = days[1] if len(days) >= 2 else None
    post.status_label = post.status_tone = post.dday = ""
    if not post.end_date:
        post.period_text = (post.post_date or "").replace("등록일", "").replace("모집기간", "").strip()
        return

    short = lambda d: f"{d.month}.{d.day}({WEEKDAY_KO[d.weekday()]})"
    post.period_text = f"{short(post.start_date)} ~ {short(post.end_date)}"
    if today < post.start_date:
        post.status_label, post.status_tone = "모집예정", "soon"
        post.dday = f"D-{(post.start_date - today).days} 접수 시작"
    elif today > post.end_date:
        post.status_label, post.status_tone = "마감", "closed"
    else:
        left = (post.end_date - today).days
        post.status_label, post.status_tone = ("마감임박", "urgent") if left <= 3 else ("모집중", "open")
        post.dday = f"마감 D-{left}" if left else "오늘 마감"


def _clean_school(name):
    return (name or "").replace("작성자", "").replace(":", "").strip()


def _attach_schedules(posts):
    rows = {r.post_key: r for r in PostSchedule.objects.filter(post_key__in=[apply_key(p) for p in posts])}
    for p in posts:
        p.schedule = rows.get(apply_key(p))
        p.is_hub = bool(p.mng_no)  # 첨부 공고문이 있는 늘봄허브 공고


def _open_school_count(region_q, today):
    """지금 접수 중인 공고가 있는 학교 수"""
    schools = set()
    for p in CollectedPost.objects.filter(region_q).only("school_name", "post_date"):
        _decorate_period(p, today)
        if p.status_tone in ("open", "urgent"):
            schools.add(_clean_school(p.school_name))
    schools.discard("")
    return len(schools)


@login_required
def apply_list(request):
    """학교접수 체크 목록. 강사는 본인 것, 관리자는 전체 회원."""
    if not can_apply(request.user):
        return redirect("linkhub:post_hub")

    rows = SchoolApply.objects.select_related("user").order_by("-created_at")
    teachers, selected_user = [], ""
    if request.user.is_staff:
        counts = defaultdict(int)
        for row in rows:
            counts[row.user] += 1
        teachers = sorted(((u.id, display_name(u), n) for u, n in counts.items()), key=lambda t: t[1])
        selected_user = request.GET.get("user", "")
        if selected_user.isdigit():
            rows = rows.filter(user_id=selected_user)
    else:
        rows = rows.filter(user=request.user)

    today = timezone.localdate()
    posts = {apply_key(p): p for p in CollectedPost.objects.all()}
    _attach_schedules(list(posts.values()))
    locations = {(r.area, r.school_name): r.location for r in SchoolLocation.objects.all()}
    items = []
    for row in rows:
        post = posts.get(row.post_key)
        location = ""
        if post:
            _decorate_period(post, today)
            location = locations.get((post_area(post.region), row.school_name), "")
        items.append({"apply": row, "name": display_name(row.user), "post": post, "location": location})

    return render(request, "linkhub/apply_list.html", {
        "items": items,
        "teachers": teachers,
        "selected_user": selected_user,
    })


def post_hub(request):
    qs = CollectedPost.objects.select_related("source")
    # 관심공고 보기: 지역 구분 없이 하트 누른 공고만
    fav_keys = set()
    if request.user.is_authenticated:
        fav_keys = set(PostFavorite.objects.filter(user=request.user).values_list("post_key", flat=True))
    fav_mode = request.user.is_authenticated and request.GET.get("view") == "fav"

    # ===============================
    # 🔥 지역 페이지 분기
    # ===============================
    # gwangju / hub_jeonnam: 늘봄허브공고,  jeonnam: 모집공고-전남(교육지원청)
    area = request.GET.get("area", "gwangju")

    if fav_mode:
        area = "gwangju"
        enable_department = False
    elif area == "jeonnam":
        qs = qs.filter(region__icontains="전라남도")
        enable_department = False
    elif area == "hub_jeonnam":
        qs = qs.filter(HUB_JEONNAM_REGION_Q)
        enable_department = True
    else:
        area = "gwangju"
        qs = qs.filter(GWANGJU_REGION_Q)
        enable_department = True

    # ===============================
    # 🔍 필터 파라미터
    # ===============================
    source_id = None if fav_mode else request.GET.get("source")
    status = None if fav_mode else request.GET.get("status")
    department = request.GET.get("department") if enable_department else None
    school_kw = "" if fav_mode else request.GET.get("school", "").strip()

    if source_id:
        qs = qs.filter(source_id=source_id)

    today = timezone.localdate()
    lconfig_cur = LinkhubConfig.get()
    # 마감·등록 후 기간이 지난 공고는 (자동삭제 전이라도) 보여주지 않음
    posts = [p for p in qs if not post_is_expired(p.post_date, timezone.localtime(p.collected_at).date(), lconfig_cur, today)]
    for p in posts:
        p.favorite = apply_key(p) in fav_keys
    if fav_mode:
        posts = [p for p in posts if p.favorite]

    # ===============================
    # 🔥 NEW / 상태 / 마감일 / 강조 계산
    # ===============================
    for p in posts:
        # NEW
        p.is_new_today = (timezone.localtime(p.collected_at).date() == today)

        # 상태 / 접수기간
        p.auto_status = p.get_auto_status()
        _decorate_period(p, today)
        found = re.search(r"\((광주|전남)\)\s*(.*)", p.region or "")
        p.region_short = f"{found.group(1)} {found.group(2)}".strip() if found else p.region

        p.source_badge_class = SOURCE_COLOR_MAP.get(
            p.source.name,
            "bg-secondary"
        )

         # 🔥 school_name 정제 (작성자 제거)
        if p.school_name:
            p.school_name = (
                p.school_name
                .replace("작성자", "")
                .replace(":", "")
                .strip()
            )


        # 우리 프로그램 여부
        p.is_our_program = False
        if p.school_name:
            matched_programs = extract_program_keywords_from_title(p.title)
            if matched_programs:
                p.is_our_program = TeachingInstitution.objects.filter(
                    place_type="school",
                    school__name=p.school_name,
                    program__in=matched_programs
                ).exists()

        # 제목 강조
        p.highlighted_title = highlight_department(
            p.title,
            department,
            DEPARTMENT_KEYWORD_MAP,
            DEPARTMENT_COLORS,
        )

        # 요일 badge
        p.weekday_badges = render_weekday_badges(p.weekday)

    # ===============================
    # 🔥 상태 필터
    # ===============================
    if status:
        posts = [p for p in posts if p.auto_status == status]

    # ===============================
    # 🔍 학교명 검색
    # ===============================
    if school_kw:
        kw_norm = normalize(school_kw)
        posts = [
            p for p in posts
            if kw_norm in normalize(p.school_name or "")
        ]

    # ===============================
    # 🔥 부서 필터
    # ===============================
    if department and department in DEPARTMENT_KEYWORD_MAP:
        keywords = DEPARTMENT_KEYWORD_MAP[department]
        posts = [
            p for p in posts
            if any(normalize(k) in normalize(p.title) for k in keywords)
        ]

    # ===============================
    # 🔥 정렬: 등록일 내림차순 → 마감일 내림차순
    # ===============================
    posts.sort(
        key=lambda p: (
            -(p.collected_at.timestamp()),                              # 등록일 내림차순
            -(p.end_date.toordinal() if p.end_date else 0),            # 마감일 내림차순
        )
    )

    # ===============================
    # 🏫 학교별 그룹화 + NEW 여부
    # ===============================
    grouped = defaultdict(list)
    for p in posts:
        grouped[p.school_name or "학교명 없음"].append(p)

    grouped_posts = []

    locations = {(row.area, row.school_name): row.location for row in SchoolLocation.objects.all()}

    # 학교접수 체크 (강사: 내 체크, 관리자: 누가 접수했는지)
    show_apply = can_apply(request.user)
    mine, applicants = set(), defaultdict(list)
    if show_apply:
        keys = [apply_key(p) for p in posts]
        for row in SchoolApply.objects.filter(post_key__in=keys).select_related("user").order_by("created_at"):
            if row.user_id == request.user.id:
                mine.add(row.post_key)
            applicants[row.post_key].append(display_name(row.user))
    for p in posts:
        p.applied = apply_key(p) in mine
        p.applicants = applicants.get(apply_key(p), []) if request.user.is_staff else []
    _attach_schedules(posts)

    for school_name, plist in grouped.items():
        student_count = "-"

        if school_name != "학교명 없음":
            school_obj = School.objects.filter(name=school_name).first()
            if school_obj and school_obj.student_count:
                student_count = school_obj.student_count

        # 접수기간이 모두 같으면 학교 제목줄에 한 번만 표시
        first = min(plist, key=lambda p: (p.status_tone == "closed", p.end_date or date.max))
        grouped_posts.append({
            "school": school_name,
            "student_count": student_count,
            "location": locations.get((post_area(plist[0].region), school_name), ""),
            "applied": any(p.applied for p in plist),
            "posts": plist,
            "first": first,
            "same_period": len({p.post_date for p in plist}) == 1,
            "has_new": any(p.is_new_today for p in plist),  # ✅ 학교 NEW 표시
        })

    # 광주: 접수 중(마감 빠른 순) → 모집예정 → 마감
    if area != "jeonnam":
        order = {"urgent": 0, "open": 0, "soon": 1, "closed": 3}
        grouped_posts.sort(key=lambda g: (
            order.get(g["first"].status_tone, 2),
            g["first"].end_date or date.max,
            g["school"],
        ))

    paginator = Paginator(grouped_posts, 100)
    page_obj = paginator.get_page(request.GET.get("page"))

    # ===============================
    # 🔥 최근 수집일 (보고 있는 지역 기준)
    # ===============================
    latest_collected_at = qs.aggregate(last=Max("collected_at"))["last"]

    latest_collected_date = (
        timezone.localtime(latest_collected_at).date()
        if latest_collected_at else None
    )

    # ===============================
    # 🔥 SourceSite 지역별 분리
    # ===============================
    if area == "jeonnam":
        sources = SourceSite.objects.filter(active=True, area="JEONNAM")
    else:
        sources = SourceSite.objects.filter(active=True, area="GWANGJU")

    page_params = request.GET.copy()
    page_params.pop("page", None)

    # 🔥 SourceSite 색상 매핑 (라디오 버튼용)
    for s in sources:
        s.badge_class = SOURCE_COLOR_MAP.get(
            s.name,
            "bg-secondary"
        )

    # 상단 버튼에 보여줄 개수
    fav_count = apply_count = 0
    if fav_keys:
        fav_count = sum(
            1 for p in CollectedPost.objects.only("source_id", "mng_no", "link", "post_date", "collected_at")
            if apply_key(p) in fav_keys
            and not post_is_expired(p.post_date, timezone.localtime(p.collected_at).date(), lconfig_cur, today))
    if show_apply:
        applies = SchoolApply.objects.all()
        if not request.user.is_staff:
            applies = applies.filter(user=request.user)
        apply_count = applies.count()

    area_counts = {}
    if area != "jeonnam" and not fav_mode:
        area_counts = {
            "gwangju": _open_school_count(GWANGJU_REGION_Q, today),
            "hub_jeonnam": _open_school_count(HUB_JEONNAM_REGION_Q, today),
        }

    return render(request, "linkhub/post_hub.html", {
        "show_apply": show_apply,
        "fav_mode": fav_mode,
        "fav_count": fav_count,
        "apply_count": apply_count,
        "area_counts": area_counts,
        "groups": page_obj,
        "page_obj": page_obj,
        "sources": sources, 
        "departments": DEPARTMENT_KEYWORDS,
        "enable_department": enable_department,
        "area": area,
        "selected": {
            "source": source_id,
            "status": status,
            "department": department,
            "school": school_kw,
        },
        "school_count": len(grouped_posts),
        "post_count": len(posts),
        "page_query": page_params.urlencode(),
        "latest_collected_date": latest_collected_date,
        "crontab_active": _crontab_is_active() if request.user.is_staff else False,
        "linkhub_config": LinkhubConfig.get() if request.user.is_staff else None,
    })



def post_hub_gwangju(request):
    qs = CollectedPost.objects.select_related("source") \
        .filter(GWANGJU_REGION_Q)

    return post_hub(
        request,
        qs,
        title="광주 늘봄 모집 공고",
        enable_department=True
    )

def post_hub_jeonnam(request):
    qs = CollectedPost.objects.select_related("source") \
        .filter(region__contains="전라남도")

    return post_hub(
        request,
        qs,
        title="전남 방과후 / 늘봄 모집 공고",
        enable_department=False
    )



from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import redirect
from django.views.decorators.http import require_POST
from django.urls import reverse

from .models import CollectedPost


@staff_member_required
@require_POST
def collectedpost_delete_all(request):
    """
    모집/공지 통합 보기의 수집된 게시글 삭제
    - 지역(area) 기준으로만 삭제
    - staff만 가능, POST만 허용
    """

    area = request.POST.get("area", "gwangju")

    if area == "jeonnam":
        qs = CollectedPost.objects.filter(region__icontains="전라남도")
        area_label = "전남"
    elif area == "hub_jeonnam":
        qs = CollectedPost.objects.filter(HUB_JEONNAM_REGION_Q)
        area_label = "늘봄허브 전남"
    else:
        qs = CollectedPost.objects.filter(GWANGJU_REGION_Q)
        area_label = "광주"

    deleted_count = qs.count()
    qs.delete()

    messages.success(
        request,
        f"{area_label} 수집 데이터 {deleted_count}건을 삭제했습니다."
    )

    return redirect(f"{reverse('linkhub:post_hub')}?area={area}")


from django.contrib import messages
from django.shortcuts import redirect
from django.views.decorators.http import require_POST
from django.contrib.admin.views.decorators import staff_member_required

from .services import (
    collect_neulbom,
    collect_jne_common,
    collect_jne_region,
)


@staff_member_required
@require_POST
def collect_posts_view(request):
    area = request.POST.get("area", "gwangju")

    if area == "jeonnam":
        sites = SourceSite.objects.filter(active=True, area="JEONNAM")
    else:
        sites = SourceSite.objects.filter(active=True, area="GWANGJU")

    if not sites.exists():
        messages.error(request, "해당 지역에 활성화된 수집 사이트가 없습니다.")
        return redirect(f"{reverse('linkhub:post_hub')}?area={area}")

    # 🔥 기존 NEW 해제
    CollectedPost.objects.filter(is_new=True).update(is_new=False)

    total_new = 0

    for site in sites:
        try:
            if site.collector == "NEULBOM":
                new_count = collect_neulbom(site)
            elif site.collector == "JNE_COMMON":
                new_count = collect_jne_common(site)
            elif site.collector == "JNE_REGION":
                new_count = collect_jne_region(site)
            else:
                continue

            total_new += new_count

        except Exception as e:
            print(f"[수집 오류] {site.name}: {e}")

    messages.success(
        request,
        f"{'광주' if area=='gwangju' else '전남'} 수집 완료: 신규 공고 {total_new}건"
    )

    return redirect(f"{reverse('linkhub:post_hub')}?area={area}")



@staff_member_required
def source_list(request):
    area = request.GET.get("area", "gwangju")

    if area == "jeonnam":
        sources = SourceSite.objects.filter(area="JEONNAM")
    else:
        sources = SourceSite.objects.filter(area="GWANGJU")

    return render(request, "linkhub/source_list.html", {
        "sources": sources,
        "area": area,
    })



@staff_member_required
def source_create(request):
    area = request.GET.get("area", "gwangju")

    if request.method == "POST":
        form = SourceSiteForm(request.POST)
        if form.is_valid():
            source = form.save(commit=False)

            # 🔥 지역 자동 지정
            source.area = "JEONNAM" if area == "jeonnam" else "GWANGJU"
            source.save()

            messages.success(request, "SourceSite가 추가되었습니다.")
            return redirect(f"{reverse('linkhub:source_list')}?area={area}")
    else:
        form = SourceSiteForm()

    return render(request, "linkhub/source_form.html", {
        "form": form,
        "mode": "add",
        "area": area,
    })



@staff_member_required
def source_update(request, pk):
    source = get_object_or_404(SourceSite, pk=pk)
    area = source.area.lower()  # GWANGJU → gwangju

    if request.method == "POST":
        form = SourceSiteForm(request.POST, instance=source)
        if form.is_valid():
            form.save()
            messages.success(request, "SourceSite가 수정되었습니다.")
            return redirect(f"{reverse('linkhub:source_list')}?area={area}")
    else:
        form = SourceSiteForm(instance=source)

    return render(request, "linkhub/source_form.html", {
        "form": form,
        "mode": "edit",
        "area": area,
    })



@staff_member_required
def source_delete(request, pk):
    source = get_object_or_404(SourceSite, pk=pk)
    area = source.area.lower()

    if request.method == "POST":
        source.delete()
        messages.success(request, "SourceSite가 삭제되었습니다.")
        return redirect(f"{reverse('linkhub:source_list')}?area={area}")

    return render(request, "linkhub/source_confirm_delete.html", {
        "source": source,
        "area": area,
    })


@require_POST
@user_passes_test(lambda u: u.is_staff)
def source_toggle_active(request, pk):
    site = SourceSite.objects.get(pk=pk)
    site.active = not site.active
    site.save(update_fields=["active"])

    return JsonResponse({
        "active": site.active
    })


from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.contrib.admin.views.decorators import staff_member_required


import subprocess
import sys
from django.conf import settings
from .models import LinkhubConfig


def _crontab_is_active():
    try:
        result = subprocess.run(
            [sys.executable, "manage.py", "crontab", "show"],
            capture_output=True, text=True, cwd=settings.BASE_DIR
        )
        return "collect_linkhub" in result.stdout
    except Exception:
        return False


# 수집은 1분 넘게 걸려 요청 안에서 기다리면 서버(gunicorn 30초 제한)가 끊어버리므로, 백그라운드로 돌리고 상태만 확인한다
COLLECT_PID = "collect_run.pid"
COLLECT_LOG = "collect_run.log"
COLLECT_MAX_SEC = 600


def _collect_state():
    """(실행 중 여부, 로그 끝부분)"""
    import os
    import time
    base = settings.BASE_DIR
    pid_path, log_path = os.path.join(base, COLLECT_PID), os.path.join(base, COLLECT_LOG)
    running = False
    try:
        with open(pid_path) as f:
            pid = int(f.read().strip())
        if time.time() - os.path.getmtime(pid_path) < COLLECT_MAX_SEC:
            # 서버(리눅스)에서는 프로세스 상태를 직접 확인 - 끝난 프로세스(Z)는 실행 중이 아님
            try:
                with open(f"/proc/{pid}/stat") as sf:
                    running = sf.read().rsplit(")", 1)[-1].split()[0] != "Z"
            except OSError:
                running = False
    except (OSError, ValueError):
        running = False
    tail = ""
    try:
        with open(log_path, encoding="utf-8", errors="ignore") as f:
            tail = "".join(f.readlines()[-8:])
    except OSError:
        pass
    return running, tail


@staff_member_required
@require_POST
def collect_run(request):
    """공고수집 버튼 → collect_linkhub 커맨드를 백그라운드로 실행"""
    import os
    running, _ = _collect_state()
    if running:
        return JsonResponse({"ok": True, "started": False, "running": True})
    try:
        log = open(os.path.join(settings.BASE_DIR, COLLECT_LOG), "w", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, "manage.py", "collect_linkhub"],
            stdout=log, stderr=subprocess.STDOUT, cwd=settings.BASE_DIR, start_new_session=True,
        )
        with open(os.path.join(settings.BASE_DIR, COLLECT_PID), "w") as f:
            f.write(str(proc.pid))
        return JsonResponse({"ok": True, "started": True, "running": True})
    except Exception as e:
        return JsonResponse({"ok": False, "error": str(e)}, status=500)


@staff_member_required
def collect_status(request):
    running, tail = _collect_state()
    return JsonResponse({"ok": True, "running": running, "output": "" if running else tail})


@staff_member_required
@require_POST
def post_delete(request, post_id):
    """공고 단건 삭제"""
    post = get_object_or_404(CollectedPost, id=post_id)
    post.delete()
    return JsonResponse({"ok": True})


@staff_member_required
@require_POST
def posts_bulk_delete(request):
    """공고 다중 삭제"""
    ids = request.POST.getlist("ids[]") or request.POST.getlist("ids")
    if not ids:
        import json
        try:
            body = json.loads(request.body)
            ids = body.get("ids", [])
        except Exception:
            pass
    count, _ = CollectedPost.objects.filter(id__in=ids).delete()
    return JsonResponse({"ok": True, "deleted": count})


@staff_member_required
@require_POST
def linkhub_settings_update(request):
    """자동수집/자동삭제 설정 저장"""
    config = LinkhubConfig.get()
    auto_collect = request.POST.get("auto_collect") == "1"
    try:
        expire_deadline_days = int(request.POST.get("expire_deadline_days", config.expire_deadline_days))
        expire_no_deadline_days = int(request.POST.get("expire_no_deadline_days", config.expire_no_deadline_days))
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "숫자를 입력해주세요."}, status=400)

    config.expire_deadline_days = expire_deadline_days
    config.expire_no_deadline_days = expire_no_deadline_days
    config.auto_collect = auto_collect
    config.save()

    # crontab 상태 동기화
    currently_active = _crontab_is_active()
    if auto_collect and not currently_active:
        subprocess.run([sys.executable, "manage.py", "crontab", "add"],
                       capture_output=True, cwd=settings.BASE_DIR, timeout=15)
    elif not auto_collect and currently_active:
        subprocess.run([sys.executable, "manage.py", "crontab", "remove"],
                       capture_output=True, cwd=settings.BASE_DIR, timeout=15)

    return JsonResponse({"ok": True, "auto_collect": auto_collect})
