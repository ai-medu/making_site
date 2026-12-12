from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login
from .forms import SignUpForm
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from .forms import UserUpdateForm, CustomPasswordChangeForm
from django.http import JsonResponse
from django.contrib.auth.models import User
from .models import Profile
from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import Q
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.contrib.auth.decorators import user_passes_test, login_required
from django.shortcuts import render
import requests
from django.conf import settings
from django.http import JsonResponse, HttpResponse
from .models import KakaoToken
from django.utils import timezone
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login
from .forms import SignUpForm
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from .forms import UserUpdateForm, CustomPasswordChangeForm
from django.http import JsonResponse
from django.contrib.auth.models import User
from .models import Profile
from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from django.core.mail import EmailMessage
from django.db.models import Q
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.contrib.auth.decorators import user_passes_test, login_required
from django.shortcuts import render
import requests
from django.conf import settings
from django.http import JsonResponse, HttpResponse
from .models import KakaoToken
from django.utils import timezone
from datetime import timedelta
from .models import Profile, Child
from .forms import ChildForm
from .forms import InstitutionSignUpForm
from django.views.decorators.http import require_POST

from django.urls import reverse
from django.db import transaction
from .forms import MemberInfoForm

from django.contrib.auth.views import LoginView

STAY_LOGGED_IN_SECONDS = 10 * 365 * 24 * 3600  # 사실상 기간 제한 없음(브라우저는 쿠키를 최대 약 400일로 제한)


class SessionLoginView(LoginView):
    """'로그인 상태 유지'를 고른 경우만 오래 유지하고, 아니면 브라우저를 닫으면 로그아웃된다(학교 공용 컴퓨터 대비)."""

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.POST.get('stay_logged_in'):
            self.request.session.set_expiry(STAY_LOGGED_IN_SECONDS)
        else:
            self.request.session.set_expiry(0)
        return response


def kakao_login(request):
    client_id = settings.KAKAO_REST_API_KEY
    # 현재 접속 중인 도메인을 기반으로 리다이렉트 URI 생성
    redirect_uri = request.build_absolute_uri(reverse('kakao_callback'))
    
    kakao_auth_url = (
        f"https://kauth.kakao.com/oauth/authorize?"
        f"client_id={client_id}&redirect_uri={redirect_uri}&response_type=code"
        f"&scope=talk_message,friends,profile_nickname,account_email,name"
    )
    return redirect(kakao_auth_url)

def kakao_callback(request):
    code = request.GET.get("code")
    if not code:
        return HttpResponse("인가 코드가 없습니다.", status=400)

    # 1. 토큰 요청
    token_url = "https://kauth.kakao.com/oauth/token"
    redirect_uri = request.build_absolute_uri(reverse('kakao_callback'))
    
    data = {
        "grant_type": "authorization_code",
        "client_id": settings.KAKAO_REST_API_KEY,
        "redirect_uri": redirect_uri,
        "code": code,
    }
    res = requests.post(token_url, data=data)
    token_json = res.json()

    if "access_token" not in token_json:
        return JsonResponse(token_json, status=400)

    access_token = token_json["access_token"]

    # 2. 사용자 정보 요청
    user_info_url = "https://kapi.kakao.com/v2/user/me"
    headers = {"Authorization": f"Bearer {access_token}"}
    user_res = requests.get(user_info_url, headers=headers)
    user_info = user_res.json()

    kakao_id = str(user_info.get("id"))
    kakao_account = user_info.get("kakao_account", {})
    email = kakao_account.get("email")
    # 동의 항목 설정에 따라 nickname이 kakao_account.profile 또는 최상위 properties에 들어있을 수 있어 둘 다 확인
    nickname = (
        kakao_account.get("profile", {}).get("nickname")
        or user_info.get("properties", {}).get("nickname")
        or ""
    )

    # 3. 로그인/연동/가입 로직
    if request.user.is_authenticated:
        # 로그인 상태: 현재 계정에 카카오 연동
        # ⚠️ 이미 다른 계정에 연동된 카카오 ID인지 확인
        existing_profile = Profile.objects.filter(kakao_id=kakao_id).exclude(user=request.user).first()
        if existing_profile:
            messages.error(request, f"이 카카오 계정은 이미 다른 사용자({existing_profile.user.username})에게 연동되어 있습니다.")
            return redirect("profile")

        profile, created = Profile.objects.get_or_create(user=request.user)
        profile.kakao_id = kakao_id
        profile.kakao_name = nickname # ✅ 카카오 닉네임 저장
        profile.kakao_email = email or None
        profile.save()
        
        # 토큰 저장
        KakaoToken.objects.update_or_create(
            user=request.user,
            defaults={
                "access_token": token_json["access_token"],
                "refresh_token": token_json.get("refresh_token", ""),
                "expires_in": token_json.get("expires_in", 0),
                "refresh_token_expires_in": token_json.get("refresh_token_expires_in", 0),
            }
        )
        messages.success(request, "카카오 계정이 연동되었습니다.")
        return redirect("profile")

    else:
        # 비로그인 상태: 로그인 또는 가입 처리
        profile = Profile.objects.filter(kakao_id=kakao_id).first()
        
        if not profile and email:
            # 카카오 ID는 없지만 이메일이 일치하는 사용자가 있는 경우 자동 연동
            user = User.objects.filter(email=email).first()
            if user:
                profile, created = Profile.objects.get_or_create(user=user)
                profile.kakao_id = kakao_id
                profile.kakao_name = nickname # ✅ 카카오 닉네임 저장
                profile.save()

        if profile:
            # 정지·승인 대기 계정은 로그인 불가
            if not profile.user.is_active:
                messages.error(request, _inactive_message(profile.user))
                return redirect("login")
            # 기존 사용자 로그인
            login(request, profile.user, backend='accounts.backends.CaseInsensitiveModelBackend')
            request.session.set_expiry(0)  # 공용 컴퓨터 대비: 브라우저를 닫으면 로그아웃

            # 이전 로그인 시 동의 항목이 없어 닉네임을 못 받아온 계정도 이번 로그인에서 채워준다
            if nickname and not profile.kakao_name:
                profile.kakao_name = nickname
                profile.save(update_fields=["kakao_name"])
            if nickname and not profile.user.first_name:
                profile.user.first_name = nickname
                profile.user.save(update_fields=["first_name"])

            # 토큰 저장
            KakaoToken.objects.update_or_create(
                user=profile.user,
                defaults={
                    "access_token": token_json["access_token"],
                    "refresh_token": token_json.get("refresh_token", ""),
                    "expires_in": token_json.get("expires_in", 0),
                    "refresh_token_expires_in": token_json.get("refresh_token_expires_in", 0),
                }
            )
            messages.success(request, f"{profile.user.first_name or profile.user.username}님, 환영합니다!")
            return redirect("home")
        else:
            # 신규 가입: 계정은 바로 만들지 않고, 추가 정보를 입력받는 화면으로 보낸다
            mail = (email or "").strip().lower()
            if mail and User.objects.filter(username__iexact=mail).exists():
                messages.error(request, f"이미 {mail} 아이디로 가입된 계정이 있습니다. 해당 아이디로 로그인한 뒤 마이페이지에서 카카오 계정을 연동해주세요.")
                return redirect("login")
            request.session[KAKAO_SIGNUP_KEY] = {
                "kakao_id": kakao_id,
                "nickname": nickname,
                "name": (kakao_account.get("name") or nickname or "").strip(),
                "email": mail,
                "at": timezone.now().timestamp(),
                "token": {
                    "access_token": token_json["access_token"],
                    "refresh_token": token_json.get("refresh_token", ""),
                    "expires_in": token_json.get("expires_in", 0),
                    "refresh_token_expires_in": token_json.get("refresh_token_expires_in", 0),
                },
            }
            return redirect("kakao_signup")


KAKAO_SIGNUP_KEY = "kakao_signup"


def _notify_signup(user, join_reason):
    """관리자에게 가입 승인 요청 메일"""
    email = EmailMessage(
        subject='[메듀사] 새로운 회원 가입 승인 요청',
        body=(f'새 가입 요청:\n이름: {user.first_name}\n아이디: {user.username}\n'
              f'가입 사유: {join_reason}\n회원목록에서 확인 후 승인해주세요.'),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=['robotmaking@naver.com'],
    )
    email.content_subtype = "plain"
    email.encoding = 'utf-8'
    email.send(fail_silently=True)


def kakao_signup(request):
    """카카오 인증을 마친 신규 회원의 추가 정보 입력. 저장해야 가입 신청이 된다."""
    if request.user.is_authenticated:
        return redirect("home")
    pending = request.session.get(KAKAO_SIGNUP_KEY)
    if not pending or timezone.now().timestamp() - pending["at"] > 30 * 60:
        request.session.pop(KAKAO_SIGNUP_KEY, None)
        messages.error(request, "카카오 인증 시간이 지났습니다. 카카오 회원가입을 다시 눌러주세요.")
        return redirect("login")

    kakao_id, mail = pending["kakao_id"], pending["email"]
    if request.method == "POST":
        form = MemberInfoForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            if (Profile.objects.filter(kakao_id=kakao_id).exists()
                    or (mail and User.objects.filter(username__iexact=mail).exists())):
                request.session.pop(KAKAO_SIGNUP_KEY, None)
                messages.error(request, "이미 가입 신청된 계정입니다.")
                return redirect("login")
            username = mail or f"kakao_{kakao_id}"
            if User.objects.filter(username=username).exists():
                username = f"{username}_{kakao_id[:5]}"
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username, email=mail, first_name=data["first_name"],
                    is_active=False)  # 관리자 승인 대기
                Profile.objects.create(
                    user=user, user_type="teacher", kakao_id=kakao_id,
                    kakao_name=pending["nickname"], kakao_email=mail or None,
                    **{key: data[key] for key in ("birth_date", "phone_number", "postcode",
                                                  "address", "detail_address", "join_reason")})
                KakaoToken.objects.update_or_create(user=user, defaults=pending["token"])
            request.session.pop(KAKAO_SIGNUP_KEY, None)
            _notify_signup(user, data["join_reason"])
            messages.success(request, "카카오 계정으로 가입 신청이 완료되었습니다. 관리자 승인 후 이용 가능합니다.")
            return redirect("login")
    else:
        form = MemberInfoForm(initial={"first_name": pending["name"]})
    return render(request, "accounts/kakao_signup.html", {"form": form, "kakao_email": mail})


def _fill_kakao_email(user, profile):
    """연동은 돼 있는데 카카오 계정(이메일)이 저장 안 된 경우, 저장된 토큰으로 한 번 조회해 채운다"""
    try:
        token = KakaoToken.objects.filter(user=user).order_by("-created_at").first()
        if not token:
            return
        res = requests.get("https://kapi.kakao.com/v2/user/me",
                           headers={"Authorization": f"Bearer {token.access_token}"}, timeout=5)
        mail = (res.json().get("kakao_account") or {}).get("email")
        if mail:
            profile.kakao_email = mail
            profile.save(update_fields=["kakao_email"])
    except Exception:
        pass


@login_required
@require_POST
def kakao_test_send(request):
    """카카오톡 알림 연결 확인용 테스트 메시지를 나와 관리자에게 보낸다"""
    from accounts.utils import send_kakao_message
    text = ("[테스트] 카카오톡 알림 연결 확인\n"
            "이 메시지가 보이면 카카오톡 알림이 정상 연결된 것입니다.\n"
            "견적서 발행일이 되면 같은 방식으로 알림이 옵니다.")
    link = f"{settings.SITE_URL}/teachers/institutions/"
    res = send_kakao_message(request.user, text, link_url=link)
    if res.get("result_code") == 0:
        messages.success(request, "나에게 보내기: 카카오톡 '나와의 채팅'으로 테스트 알림을 보냈습니다.")
    elif res.get("error") == "no_token":
        messages.error(request, "카카오 연동 정보가 없습니다. 연동 해제 후 다시 연동해주세요.")
        return redirect("profile")
    else:
        messages.error(request, f"나에게 보내기 실패: {res.get('msg') or res.get('error') or res}. 연동 해제 후 다시 연동해 보세요.")

    # 관리자 카카오로도 같은 내용을 보냄 (본인이 관리자면 생략)
    from accounts.utils import find_friend_uuid, send_kakao_friend_message
    admin_user = User.objects.filter(username="robotmaking@naver.com").first() or User.objects.filter(is_staff=True).first()
    if not admin_user or admin_user == request.user:
        return redirect("profile")
    admin_profile = getattr(admin_user, "profile", None)
    if not admin_profile or not admin_profile.kakao_id:
        messages.warning(request, "관리자 카카오 계정이 연동되어 있지 않아 관리자에게는 보내지 못했습니다.")
        return redirect("profile")
    uuid = find_friend_uuid(request.user, admin_profile.kakao_id)
    if not uuid:
        messages.warning(request, "관리자가 카카오톡 친구 목록에 없거나 친구 메시지 권한이 없어 관리자에게는 보내지 못했습니다.")
        return redirect("profile")
    who = request.user.first_name or request.user.username
    res2 = send_kakao_friend_message(request.user, uuid, f"{text}\n(보낸 강사: {who})", link_url=link)
    if res2 and not res2.get("error") and res2.get("successful_receiver_uuids"):
        messages.success(request, "관리자에게도 테스트 알림을 보냈습니다.")
    else:
        messages.warning(request, f"관리자에게 보내기 실패: {res2.get('msg') or res2.get('error') or res2}")
    return redirect("profile")


@login_required
@require_POST
def kakao_unlink(request):
    """카카오 계정 연동 해제"""
    profile = getattr(request.user, 'profile', None)
    if profile:
        profile.kakao_id = None
        profile.kakao_name = None
        profile.kakao_email = None
        profile.save()
        
        # 관련 토큰 삭제
        KakaoToken.objects.filter(user=request.user).delete()
        
        messages.success(request, "카카오 계정 연동이 해제되었습니다.")
    return redirect("profile")

@login_required
def redirect_after_login(request):
    if request.user.is_staff:
        return redirect('admin_dashboard')

    profile = getattr(request.user, "profile", None)
    user_type = getattr(profile, "user_type", "")

    if user_type in ["teacher", "center_teacher"]:
        return redirect('teacher_dashboard')
    if user_type == "parent":
        return redirect('parent_dashboard')

    return redirect('home')

@staff_member_required
def admin_dashboard(request):
    from teachers.models import TeachingInstitution
    from materials.models import Material, MaterialRelease, Vendor, VendorType
    from django.contrib.auth.models import User
    from django.db.models import Count, Q
    
    # ✅ 주요 통계 데이터
    # 회원 통계
    total_users = User.objects.count()
    active_users = User.objects.filter(is_active=True).count()
    pending_users = _pending_qs().count()
    teachers = User.objects.filter(profile__user_type='teacher').count()
    center_teachers = User.objects.filter(profile__user_type='center_teacher').count()
    
    # 기관/장소 통계
    total_institutions = TeachingInstitution.objects.count()
    active_institutions = TeachingInstitution.objects.filter(is_closed=False).count()
    
    # 교구재 통계
    total_materials = Material.objects.count()
    total_vendors = Vendor.objects.count()
    total_vendor_types = VendorType.objects.count()
    
    # 출고/주문 통계
    total_releases = MaterialRelease.objects.count()
    unpaid_releases = MaterialRelease.objects.filter(payment_status='unpaid').count()
    paid_releases = MaterialRelease.objects.filter(payment_status='paid').count()
    
    # ✅ 최근 활동 (최근 7일)
    recent_releases = MaterialRelease.objects.order_by('-created_at')[:5]
    
    context = {
        # 회원
        'total_users': total_users,
        'active_users': active_users,
        'pending_users': pending_users,
        'teachers': teachers,
        'center_teachers': center_teachers,
        # 기관
        'total_institutions': total_institutions,
        'active_institutions': active_institutions,
        # 교구재
        'total_materials': total_materials,
        'total_vendors': total_vendors,
        'total_vendor_types': total_vendor_types,
        # 출고
        'total_releases': total_releases,
        'unpaid_releases': unpaid_releases,
        'paid_releases': paid_releases,
        # 최근 활동
        'recent_releases': recent_releases,
    }
    
    return render(request, 'admin_dashboard.html', context)

from django.contrib.admin.views.decorators import staff_member_required
from django.contrib import messages
from django.contrib.auth.models import User
from django.shortcuts import render, redirect

def _inactive_message(user):
    if getattr(getattr(user, "profile", None), "suspended_at", None):
        return "장기간 미접속으로 정지된 계정입니다. 관리자에게 문의해주세요."
    return "관리자의 승인이 필요합니다. 승인이 완료될 때까지 기다려주세요."


def _pending_qs():
    """가입 승인 대기자 (정지된 회원은 제외)"""
    return User.objects.filter(is_active=False).filter(
        Q(profile__isnull=True) | Q(profile__suspended_at__isnull=True))


def _mark_seen(user, key):
    from .models import AdminSeen
    AdminSeen.objects.update_or_create(user=user, key=key, defaults={"seen_at": timezone.now()})


@staff_member_required
def approve_users(request):
    # 가입 승인 대기자
    inactive_users = _pending_qs()
    if request.method == 'GET':
        _mark_seen(request.user, "approve")

    # 회원탈퇴 요청자 (활성 계정이면서 탈퇴 요청한 경우)
    withdrawal_users = User.objects.filter(is_active=True, profile__withdrawal_requested=True)

    if request.method == 'POST':
        user_id = request.POST.get('user_id')
        action = request.POST.get('action')

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            messages.error(request, "해당 사용자를 찾을 수 없습니다.")
            return redirect('approve_users')

        if action == 'approve':
            user.is_active = True
            user.save()
            messages.success(request, f'{user.first_name}님의 가입이 승인되었습니다.')

        elif action == 'reject':
            user.delete()
            messages.warning(request, f'{user.first_name}님의 가입이 거절되어 삭제되었습니다.')

        elif action == 'withdraw_approve':   # ✅ 회원탈퇴 승인
            user.delete()
            messages.success(request, f'{user.first_name}님의 회원탈퇴가 승인되었습니다.')

        return redirect('approve_users')

    return render(request, 'accounts/approve_users.html', {
        'inactive_users': inactive_users,
        'withdrawal_users': withdrawal_users,
    })

@staff_member_required
def suspended_users(request):
    """정지된 회원 명단 + 정지 해제"""
    from . import suspension
    if request.method == 'POST':
        user = User.objects.filter(id=request.POST.get('user_id'), profile__suspended_at__isnull=False).first()
        if not user:
            messages.error(request, "해당 정지 회원을 찾을 수 없습니다.")
        elif request.POST.get('action') == 'restore':
            suspension.restore(user)
            messages.success(request, f'{user.first_name or user.username}님의 정지를 해제했습니다.')
        return redirect('suspended_users')

    _mark_seen(request.user, "suspended")
    users = (User.objects.filter(profile__suspended_at__isnull=False)
             .select_related('profile').order_by('-profile__suspended_at'))
    return render(request, 'accounts/suspended_users.html', {'users': users})


def check_username(request):
    username = request.GET.get('username', None)
    exists = User.objects.filter(username__iexact=(username or '').strip()).exists()
    return JsonResponse({'exists': exists})

from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required

@login_required
def profile(request):
    user = request.user
    profile = getattr(user, "profile", None)  # 학부모/학생/강사
    institution_profile = getattr(user, "institution_profile", None)  # 기관

    if request.method == "GET" and profile and profile.kakao_id and not profile.kakao_email:
        _fill_kakao_email(user, profile)

    if request.method == "POST":
        if profile and profile.user_type in ["parent", "student", "teacher", "pre_teacher", "center_teacher"]:
            # ✅ 일반 회원(강사/학부모/학생) 업데이트
            user.first_name = request.POST.get("first_name", user.first_name)
            profile.user_type = request.POST.get("user_type", profile.user_type)
            profile.birth_date = request.POST.get("birth_date") or profile.birth_date
            profile.phone_number = request.POST.get("phone_number") or profile.phone_number
            profile.postcode = request.POST.get("postcode") or profile.postcode
            profile.address = request.POST.get("address") or profile.address
            profile.detail_address = request.POST.get("detail_address", profile.detail_address)

            user.save()
            profile.save()

        elif institution_profile:
            # ✅ 기관 회원 업데이트
            institution_profile.institution_name = request.POST.get("institution_name", institution_profile.institution_name)
            institution_profile.business_number = request.POST.get("business_number", institution_profile.business_number)
            institution_profile.contact_name = request.POST.get("contact_name", institution_profile.contact_name)
            institution_profile.contact_phone = request.POST.get("contact_phone", institution_profile.contact_phone)
            institution_profile.office_phone = request.POST.get("office_phone", institution_profile.office_phone)
            institution_profile.fax = request.POST.get("fax", institution_profile.fax)
            institution_profile.postcode = request.POST.get("postcode", institution_profile.postcode)
            institution_profile.address = request.POST.get("address", institution_profile.address)
            institution_profile.detail_address = request.POST.get("detail_address", institution_profile.detail_address)
            institution_profile.industry = request.POST.get("industry", institution_profile.industry)
            institution_profile.website = request.POST.get("website", institution_profile.website)
            institution_profile.note = request.POST.get("note", institution_profile.note)

            institution_profile.save()

        messages.success(request, "회원 정보가 성공적으로 수정되었습니다.")
        return redirect("profile")

    return render(request, "accounts/profile.html", {
        "user": user,
        "profile": profile,
        "institution_profile": institution_profile,
    })


def signup(request):
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.username = user.email = user.email.strip().lower()  # 이메일을 username으로 설정 (소문자로 통일)
            user.is_active = False      # 관리자 승인 전까지 비활성화
            user.save()

            # ✅ Profile 생성
            profile = Profile.objects.create(
                user=user,
                user_type=form.cleaned_data['user_type'],
                birth_date=form.cleaned_data['birth_date'],
                phone_number=form.cleaned_data['phone_number'],
                postcode=form.cleaned_data['postcode'],
                address=form.cleaned_data['address'],
                detail_address=form.cleaned_data['detail_address'],
                join_reason=form.cleaned_data['join_reason'],
            )

            # ✅ 학부모일 경우 자녀 정보 저장
            if profile.user_type == "parent":
                child_names = request.POST.getlist("child_name[]")
                child_births = request.POST.getlist("child_birth[]")
                for name, birth in zip(child_names, child_births):
                    if name and birth:
                        Child.objects.create(
                            parent=profile,
                            name=name,
                            birth_date=birth
                        )

            # ✅ 가입 성공 메시지
            messages.success(request, "회원가입 신청이 완료되었습니다.\n관리자의 승인을 기다려주세요.")

            # ✅ 관리자에게 승인 요청 메일 보내기
            _notify_signup(user, form.cleaned_data['join_reason'])

            return redirect('login')
    else:
        form = SignUpForm()
    return render(request, 'accounts/signup.html', {'form': form})

@login_required
def change_password(request):
    if request.method == "POST":
        form = CustomPasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            form.save()
            update_session_auth_hash(request, form.user)  # 비밀번호 변경 후 자동 로그인 유지
            messages.success(request, "비밀번호가 성공적으로 변경되었습니다.")
            return redirect('profile')
    else:
        form = CustomPasswordChangeForm(user=request.user)

    return render(request, 'accounts/change_password.html', {'form': form})

def is_admin(user):
    return user.is_staff  # 필요 시 .is_staff 로 변경 가능

@login_required
@user_passes_test(is_admin)
def admin_user_list(request):
    q = request.GET.get('q', '').strip()
    user_type = request.GET.get('user_type', '')
    order = request.GET.get('order', '-date_joined')
    page = request.GET.get('page', 1)

    queryset = (
        User.objects.select_related('profile', 'institution_profile')
        .all()
        .order_by(order)
    )

    if q:
        queryset = queryset.filter(
            Q(username__icontains=q) |
            Q(email__icontains=q) |
            Q(first_name__icontains=q) |
            Q(last_name__icontains=q)
        )

    # 필터 버튼에 보여줄 인원수 (검색어는 반영, 유형 필터는 제외)
    pending_q = Q(is_active=False) & Q(profile__suspended_at__isnull=True)
    suspended_q = Q(profile__suspended_at__isnull=False)
    active_q = Q(is_active=True)
    count_base = queryset
    type_counts = {'all': count_base.count(), 'admin': count_base.filter(is_staff=True).count(),
                   'pending': count_base.filter(pending_q).count(),
                   'suspended': count_base.filter(suspended_q).count()}
    for val, _label in Profile.ACTIVE_USER_TYPES:
        type_counts[val] = count_base.filter(profile__user_type=val).filter(active_q).count()

    if user_type == 'admin':          # 관리자 = staff 계정
        queryset = queryset.filter(is_staff=True)
    elif user_type == 'suspended':    # 정지 = 장기 미접속 등으로 정지된 회원
        queryset = queryset.filter(suspended_q)
    elif user_type == 'pending':      # 대기 = 미승인(정지 아님)
        queryset = queryset.filter(pending_q)
    elif user_type:
        queryset = queryset.filter(profile__user_type=user_type).filter(active_q)

    paginator = Paginator(queryset, 20)
    page_obj = paginator.get_page(page)

    context = {
        'page_obj': page_obj,
        'q': q,
        'user_type': user_type,
        'order': order,
        'USER_TYPE_CHOICES': Profile.ACTIVE_USER_TYPES,
        'type_counts': type_counts,
    }
    return render(request, 'accounts/admin_user_list.html', context)


@login_required
def request_withdrawal(request):
    profile = request.user.profile
    profile.withdrawal_requested = True
    profile.save()
    messages.success(request, "회원탈퇴 요청이 접수되었습니다. 관리자의 승인을 기다려주세요.")
    return redirect("profile")  # ✅ 'mypage' → 'profile'

# ✅ 학부모 전용 접근 제한
def is_parent(user):
    return hasattr(user, "profile") and user.profile.user_type == "parent"

@login_required
def parent_dashboard(request):
    """학부모 대시보드 안내 페이지"""
    return render(request, "accounts/parent_dashboard.html")

@login_required
def child_list(request):
    """자녀 관리 리스트 + 등록"""
    if not is_parent(request.user):
        return redirect("home")

    if request.method == "POST":
        form = ChildForm(request.POST)
        if form.is_valid():
            child = form.save(commit=False)
            child.parent = request.user.profile  # ✅ Profile 연결
            child.save()
            return redirect("child_list")
    else:
        form = ChildForm()

    children = Child.objects.filter(parent=request.user.profile)
    return render(request, "accounts/child_list.html", {"children": children, "form": form})

@login_required
def child_edit(request, pk):
    """자녀 수정"""
    child = get_object_or_404(Child, pk=pk, parent=request.user.profile)
    if request.method == "POST":
        form = ChildForm(request.POST, instance=child)
        if form.is_valid():
            form.save()
            return redirect("child_list")
    else:
        form = ChildForm(instance=child)
    return render(request, "accounts/child_form.html", {"form": form, "child": child})

@login_required
def child_delete(request, pk):
    """자녀 삭제"""
    child = get_object_or_404(Child, pk=pk, parent=request.user.profile)
    if request.method == "POST":
        child.delete()
        return redirect("child_list")
    return render(request, "accounts/child_confirm_delete.html", {"child": child})

def institution_signup(request):
    if request.method == 'POST':
        form = InstitutionSignUpForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "가입 신청이 접수되었습니다. 관리자 승인 후 이용 가능합니다.")
            return redirect('login')
        else:
            print("❌ 유효성 검사 실패:", form.errors)  # 🚨 콘솔에서 에러 확인
    else:
        form = InstitutionSignUpForm()
    return render(request, 'accounts/institution_signup.html', {'form': form})

@staff_member_required
@require_POST
def admin_user_activate(request, user_id):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        return JsonResponse({"success": False, "error": "user_not_found"})

    if getattr(getattr(user, "profile", None), "suspended_at", None):
        from . import suspension
        suspension.restore(user)
    else:
        user.is_active = True
        user.save(update_fields=["is_active"])

    return JsonResponse({"success": True})

@staff_member_required
@require_POST
def admin_user_bulk_create(request):
    emails = request.POST.getlist("email[]")
    names = request.POST.getlist("first_name[]")
    types = request.POST.getlist("user_type[]")
    passwords = request.POST.getlist("password[]")

    created = 0

    for email, name, utype, pw in zip(emails, names, types, passwords):
        if not email:
            continue

        if User.objects.filter(username=email).exists():
            continue

        user = User.objects.create_user(
            username=email,
            email=email,
            password=pw or "m123456*",
            first_name=name,
            is_active=True,
        )

        Profile.objects.create(
            user=user,
            user_type=utype
        )

        created += 1

    messages.success(request, f"{created}명 회원이 등록되었습니다.")
    return redirect("admin_user_list")


@staff_member_required
@require_POST
def admin_user_bulk_delete(request):
    """선택한 회원 삭제(탈퇴 처리) - 본인·관리자 계정은 제외"""
    ids = set()
    for raw in request.POST.getlist("user_ids[]"):
        try:
            ids.add(int(raw))
        except (TypeError, ValueError):
            continue
    if not ids:
        return JsonResponse({"success": False, "error": "no_users_selected"}, status=400)
    qs = User.objects.filter(id__in=ids, is_staff=False, is_superuser=False).exclude(id=request.user.id)
    deleted_count = qs.count()
    qs.delete()
    return JsonResponse({"success": True, "deleted_count": deleted_count,
                         "skipped_count": len(ids) - deleted_count})


@staff_member_required
@require_POST
def admin_user_bulk_update_type(request):
    raw_ids = request.POST.getlist("user_ids[]")
    new_type = request.POST.get("user_type", "").strip()

    valid_types = {value for value, _label in Profile.USER_TYPES}
    if new_type not in valid_types:
        return JsonResponse({"success": False, "error": "invalid_user_type"}, status=400)

    user_ids = []
    for raw_id in raw_ids:
        try:
            user_id = int(raw_id)
        except (TypeError, ValueError):
            continue

        if user_id > 0:
            user_ids.append(user_id)

    if not user_ids:
        return JsonResponse({"success": False, "error": "no_users_selected"}, status=400)

    unique_user_ids = list(set(user_ids))
    updated_count = Profile.objects.filter(user_id__in=unique_user_ids).update(user_type=new_type)
    skipped_count = max(len(unique_user_ids) - updated_count, 0)

    return JsonResponse(
        {
            "success": True,
            "updated_count": updated_count,
            "skipped_count": skipped_count,
        }
    )

