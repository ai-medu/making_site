"""강사가 '이 학교에 접수했는지' 체크하는 기능. 체크하면 관리자에게 알림."""
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from main.notify import display_name, notify_admins

from .models import CollectedPost, SchoolApply
from .school_location import clean_school_name, post_area

TEACHER_TYPES = ("teacher", "center_teacher", "pre_teacher")


def can_apply(user):
    if not user.is_authenticated:
        return False
    return user.is_staff or getattr(getattr(user, "profile", None), "user_type", "") in TEACHER_TYPES


def apply_key(post):
    """공고를 지웠다가 다시 가져와도 체크가 유지되도록 공고번호로 묶는다."""
    return f"{post.source_id}:{post.mng_no or post.link}"[:255]


@login_required
@require_POST
def apply_toggle(request, post_id):
    if not can_apply(request.user):
        return JsonResponse({"ok": False, "error": "강사 회원만 체크할 수 있습니다."}, status=403)

    post = get_object_or_404(CollectedPost, id=post_id)
    school = clean_school_name(post.school_name)
    key = apply_key(post)
    # 화면에서 원하는 상태를 보내므로 두 번 눌려도 뒤집히지 않는다
    if request.POST.get("applied") != "1":
        SchoolApply.objects.filter(user=request.user, post_key=key).delete()
        return JsonResponse({"ok": True, "applied": False})

    _, created = SchoolApply.objects.get_or_create(
        user=request.user, post_key=key, defaults={"school_name": school, "title": post.title[:300]})
    if created:
        area = {"광주": "gwangju", "전남": "hub_jeonnam"}.get(post_area(post.region), "gwangju")
        if "전라남도" in (post.region or ""):
            area = "jeonnam"
        notify_admins(
            "school_apply", "학교 접수",
            f"{display_name(request.user)} 강사 · {school or '학교명 없음'} · {post.title}",
            "/linkhub/?" + urlencode({"area": area, "school": school, "post": post.id, "by": request.user.id}),
        )
    return JsonResponse({"ok": True, "applied": True})
