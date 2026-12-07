"""알림이 필요한 일이 저장될 때 알림 생성."""
import logging
from functools import wraps

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from accounts.models import Profile
from materials.models import MaterialReleaseItem
from openbanking.models import BankTransaction
from recruit.models import DispatchApplication, InstructorApplication

from .notify import display_name, notify_admins, notify_user, release_url

logger = logging.getLogger(__name__)


def safe(handler):
    """알림 처리 오류가 저장 자체를 막지 않게 한다."""
    @wraps(handler)
    def wrapper(*args, **kwargs):
        if kwargs.get("raw"):
            return
        try:
            handler(*args, **kwargs)
        except Exception:
            logger.exception("알림 처리 실패: %s", handler.__name__)
    return wrapper


# ── 회원가입 승인 요청 ─────────────────────────────
@receiver(post_save, sender=Profile, dispatch_uid="notify_signup")
@safe
def signup_requested(sender, instance, created, **kwargs):
    if created and not instance.user.is_active:
        notify_admins("signup", "회원가입 승인 요청",
                      f"{display_name(instance.user)} ({instance.user.username})", "/accounts/approve_users/")


# ── 모집 지원·신청 / 결과 ──────────────────────────
@receiver(pre_save, sender=InstructorApplication, dispatch_uid="notify_instructor_old")
@receiver(pre_save, sender=DispatchApplication, dispatch_uid="notify_dispatch_old")
@safe
def remember_status(sender, instance, **kwargs):
    instance._old_status = sender.objects.filter(pk=instance.pk).values_list("status", flat=True).first() if instance.pk else None


def _result_changed(instance, created):
    old = getattr(instance, "_old_status", None)
    return not created and old and old != instance.status and instance.status in ("approved", "rejected")


@receiver(post_save, sender=InstructorApplication, dispatch_uid="notify_instructor")
@safe
def instructor_application(sender, instance, created, **kwargs):
    if created:
        notify_admins("apply", "지도사교육과정 신청",
                      f"{instance.applicant_name} · {instance.recruit.title}",
                      f"/recruit/instructor/{instance.recruit_id}/applications/")
    elif _result_changed(instance, created) and instance.applicant:
        notify_user(instance.applicant.user, "apply_result", f"지도사교육과정 신청 {instance.get_status_display()}",
                    instance.recruit.title, "/recruit/instructor/")


@receiver(post_save, sender=DispatchApplication, dispatch_uid="notify_dispatch")
@safe
def dispatch_application(sender, instance, created, **kwargs):
    if created:
        notify_admins("apply", "출강강사 모집 지원",
                      f"{display_name(instance.user)} · {instance.recruit}",
                      f"/recruit/dispatch/applications/?recruit={instance.recruit_id}")
    elif _result_changed(instance, created):
        notify_user(instance.user, "apply_result", f"출강강사 지원 {instance.get_status_display()}",
                    str(instance.recruit), "/recruit/dispatch/")


# ── 입금 자동 확인 ────────────────────────────────
@receiver(post_save, sender=BankTransaction, dispatch_uid="notify_deposit")
@safe
def deposit_matched(sender, instance, created, update_fields=None, **kwargs):
    release = instance.matched_release
    if release and instance.is_auto_matched and update_fields and "matched_release" in update_fields:
        inst = release.institution
        notify_admins("deposit", "교구 대금 입금 확인",
                      f"{instance.print_content} · {instance.tran_amt:,}원 → "
                      f"{inst.school.name if inst.school else inst.name} {release.order_month}",
                      release_url(release))


# ── 강사: 교구 출고 완료 ──────────────────────────
@receiver(post_save, sender=MaterialReleaseItem, dispatch_uid="notify_released")
@safe
def item_released(sender, instance, created, update_fields=None, **kwargs):
    if instance.status != "released" or not update_fields or "status" not in update_fields:
        return
    release = instance.release
    inst = release.institution
    done = MaterialReleaseItem.objects.filter(
        release__institution=inst, release__order_month=release.order_month, status="released"
    ).count()
    notify_user(release.teacher, "shipped", "교구 출고 완료",
                f"{inst.school.name if inst.school else inst.name} · {release.order_month} · {done}개 품목 출고",
                release_url(release))
