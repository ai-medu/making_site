"""사이트 알림(종 아이콘)과 관리자 텔레그램 발송."""
import logging
import threading
from datetime import timedelta

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .models import Notification, TelegramBot, TelegramLink

logger = logging.getLogger(__name__)
KEEP_DAYS = 90
# 품목마다 반복 저장되는 알림만 안 읽은 것 하나로 합침
MERGE_KINDS = ("release", "shipped", "quote", "school_apply")


class TelegramError(Exception):
    pass


def telegram_api(token, method, **data):
    """텔레그램 Bot API 호출. 오류 메시지에 토큰이 든 주소가 섞이지 않게 한다."""
    try:
        res = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=data, timeout=10)
        body = res.json()
    except Exception:
        raise TelegramError("텔레그램 서버에 연결하지 못했습니다.")
    if not body.get("ok"):
        raise TelegramError(body.get("description") or "텔레그램 요청이 거절되었습니다.")
    return body.get("result")


def _deliver(token, chat_ids, text):
    for chat_id in chat_ids:
        try:
            telegram_api(token, "sendMessage", chat_id=chat_id, text=text, disable_web_page_preview="true")
        except TelegramError as error:
            logger.warning("텔레그램 알림 발송 실패: %s", error)


def _send_telegram(users, text):
    bot = TelegramBot.get()
    if not bot or not bot.token:
        return
    chat_ids = list(TelegramLink.objects.filter(user__in=users).exclude(chat_id="").values_list("chat_id", flat=True))
    if not chat_ids:
        return
    # 화면 응답이 텔레그램을 기다리지 않도록 저장이 끝난 뒤 별도 스레드로 발송
    transaction.on_commit(
        lambda: threading.Thread(target=_deliver, args=(bot.token, chat_ids, text), daemon=True).start()
    )


def notify(users, kind, title, message="", url=""):
    """users 에게 알림 생성. 반복되는 종류는 같은 대상의 안 읽은 알림을 갱신한다."""
    now = timezone.now()
    for user in users:
        values = {"title": title[:120], "message": message[:300], "created_at": now}
        same = Notification.objects.filter(recipient=user, kind=kind, url=url[:300], is_read=False)
        if not (kind in MERGE_KINDS and url and same.update(**values)):
            Notification.objects.create(recipient=user, kind=kind, url=url[:300], **values)
    Notification.objects.filter(created_at__lt=now - timedelta(days=KEEP_DAYS)).delete()


def notify_admins(kind, title, message="", url=""):
    """관리자 전원에게 알림 + 연결해 둔 텔레그램으로 발송. 실패해도 본래 작업은 계속된다."""
    try:
        admins = list(User.objects.filter(is_staff=True, is_active=True))
        notify(admins, kind, title, message, url)
        text = "\n".join(part for part in (f"🔔 {title}", message, f"{settings.SITE_URL}{url}" if url else "") if part)
        _send_telegram(admins, text)
    except Exception:
        logger.exception("관리자 알림 생성 실패")


def notify_user(user, kind, title, message="", url=""):
    try:
        if user and user.is_active:
            notify([user], kind, title, message, url)
    except Exception:
        logger.exception("알림 생성 실패")


def display_name(user):
    return user.first_name or user.username


def release_url(release):
    return f"/materials/releases/?institution={release.institution_id}&order_month={release.order_month}"


def notify_release_registered(release, title="교구 출고 등록"):
    """강사가 출고를 등록·요청했을 때 관리자에게"""
    try:
        inst = release.institution
        qty = sum(item.quantity for item in release.items.all())
        notify_admins(
            "release", title,
            f"{display_name(release.teacher)} 강사 · {inst.school.name if inst.school else inst.name} · {release.order_month} · {qty}개",
            release_url(release),
        )
    except Exception:
        logger.exception("출고 알림 생성 실패")
