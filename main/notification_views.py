import secrets

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import Notification, TelegramBot, TelegramLink
from .notify import TelegramError, telegram_api


def _internal(request, url, fallback):
    if url and url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
        return url
    return fallback


@login_required
def notification_list(request):
    return render(request, "main/notification_list.html", {
        "items": Notification.objects.filter(recipient=request.user)[:100],
    })


@login_required
def notification_open(request, pk):
    item = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if not item.is_read:
        item.is_read = True
        item.save(update_fields=["is_read"])
    return redirect(_internal(request, item.url, "/notifications/"))


@login_required
@require_POST
def notification_read_all(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    return redirect(_internal(request, request.POST.get("next"), "/notifications/"))


@staff_member_required
def telegram_settings(request):
    bot = TelegramBot.get()
    link = TelegramLink.objects.filter(user=request.user).first()

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "save_bot" and request.user.is_superuser:
                token = request.POST.get("token", "").strip()
                me = telegram_api(token, "getMe") if token else None
                if not me:
                    raise TelegramError("봇 토큰을 입력해 주세요.")
                # 봇이 바뀌면 기존 연결은 새 봇으로 다시 해야 함
                if bot and bot.username != me["username"]:
                    TelegramLink.objects.all().delete()
                TelegramBot.objects.update_or_create(pk=1, defaults={"token": token, "username": me["username"]})
                messages.success(request, f"봇 @{me['username']} 을 등록했습니다. 이제 내 텔레그램을 연결하세요.")

            elif action == "confirm" and bot and link:
                chat_id = ""
                for update in telegram_api(bot.token, "getUpdates", limit=100):
                    msg = update.get("message") or {}
                    if msg.get("text", "").strip() == f"/start {link.code}" and msg.get("chat", {}).get("type") == "private":
                        chat_id = str(msg["chat"]["id"])
                if not chat_id:
                    raise TelegramError("아직 연결 요청이 없습니다. 텔레그램에서 '시작'을 누른 뒤 다시 확인해 주세요.")
                link.chat_id = chat_id
                link.linked_at = timezone.now()
                link.save(update_fields=["chat_id", "linked_at"])
                telegram_api(bot.token, "sendMessage", chat_id=chat_id, text="✅ 메듀사 관리자 알림이 연결되었습니다.")
                messages.success(request, "텔레그램이 연결되었습니다.")

            elif action == "test" and bot and link and link.chat_id:
                telegram_api(bot.token, "sendMessage", chat_id=link.chat_id, text="🔔 메듀사 알림 테스트입니다.")
                messages.success(request, "테스트 메시지를 보냈습니다.")

            elif action == "disconnect" and link:
                link.delete()
                messages.success(request, "텔레그램 연결을 해제했습니다.")
        except TelegramError as error:
            messages.error(request, str(error))
        return redirect("telegram_settings")

    if bot and not link:
        link = TelegramLink.objects.create(user=request.user, code=secrets.token_hex(12))

    return render(request, "main/telegram_settings.html", {"bot": bot, "link": link})
