from django.db import models

from django.db import models


class SourceSite(models.Model):

    AREA_CHOICES = (
        ("GWANGJU", "광주"),
        ("JEONNAM", "전남"),
    )

    area = models.CharField(
        "관리 지역",
        max_length=10,
        choices=AREA_CHOICES,
        default="GWANGJU",
        db_index=True,
        help_text="광주 / 전남 구분"
    )

    name = models.CharField("사이트명", max_length=100)
    url = models.URLField("목록 URL")
    active = models.BooleanField("사용 여부", default=True)

    REQUEST_METHOD_CHOICES = (
        ("GET", "GET"),
        ("POST", "POST"),
    )
    request_method = models.CharField(
        "요청 방식",
        max_length=10,
        choices=REQUEST_METHOD_CHOICES,
        default="GET",
    )

    extra_params = models.JSONField(
        "추가 파라미터",
        blank=True,
        null=True,
        help_text="POST 또는 GET으로 함께 전송할 파라미터 (dict 형태)"
    )

    list_selector = models.CharField(
        "목록 셀렉터",
        max_length=200,
        help_text="게시글 목록 CSS Selector"
    )
    title_selector = models.CharField("제목 셀렉터", max_length=200)
    link_selector = models.CharField("링크 셀렉터", max_length=200)
    date_selector = models.CharField("날짜 셀렉터", max_length=200, blank=True)

    collector = models.CharField(
        max_length=30,
        choices=(
            ("NEULBOM", "늘봄허브"),
            ("JNE_COMMON", "전남교육청 공통"),
            ("JNE_REGION", "전남교육청 지역형"),
        )
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"[{self.get_area_display()}] {self.name}"


import re
from datetime import date, timedelta

from django.db import models


# 광주 공고 지역명: 예전 "광주광역시 …", 통합 후 "전남광주통합특별시(광주) …"
GWANGJU_REGION_Q = models.Q(region__startswith="광주") | models.Q(region__contains="(광주)")
# 늘봄허브 전남 공고 "전남광주통합특별시(전남) …" (교육지원청 수집분은 지역명이 "전라남도")
HUB_JEONNAM_REGION_Q = models.Q(region__contains="(전남)")


class CollectedPost(models.Model):
    source = models.ForeignKey(
        SourceSite,
        on_delete=models.CASCADE,
        related_name="posts"
    )

    title = models.CharField(max_length=300)

    # 🔥 늘봄허브 핵심 ID (파일 다운로드에도 사용)
    mng_no = models.CharField(
        "공고 관리번호",
        max_length=50,
        blank=True,
        db_index=True
    )

    link = models.URLField()

    region = models.CharField("지역", max_length=100, blank=True)
    school_name = models.CharField("학교명", max_length=150, blank=True)

    # 🔹 모집 기간 문자열
    # 예: 2025.03.01 ~ 2025.03.10
    post_date = models.CharField(max_length=50, blank=True)

    status = models.CharField(
        "상태",
        max_length=30,
        blank=True,
        help_text="모집중 / 마감 등 (자동 계산)"
    )

    # ✅ NEW 여부 (수집 시점 기준)
    is_new = models.BooleanField(default=True)

    collected_at = models.DateTimeField(auto_now_add=True)

    # ==================================================
    # ✅ 추가된 필드 (상세 페이지 수집용)
    # ==================================================

    weekday = models.CharField(
        "운영요일",
        max_length=50,
        blank=True,
        help_text="예: 월, 수, 금"
    )

    attachment_urls = models.JSONField(
        "첨부파일 URL 목록",
        default=list,
        blank=True,
        help_text='[{"name": "...", "url": "..."}]'
    )

    class Meta:
        unique_together = ("source", "mng_no")
        ordering = ["-collected_at"]

    def __str__(self):
        return self.title

    # ==================================================
    # 🔥 모집 상태 자동 계산 (post_date 기반)
    # ==================================================
    def get_auto_status(self):
        """
        post_date 예시:
        - 2025.03.01 ~ 2025.03.10
        - 2025-03-01~2025-03-10
        - 03.01 ~ 03.10
        """

        if not self.post_date:
            return ""

        # 날짜 형태 추출
        dates = re.findall(r"\d{2,4}[./\-]\d{1,2}[./\-]\d{1,2}", self.post_date)
        if len(dates) < 2:
            return ""

        def parse_date(d):
            d = re.sub(r"[./]", "-", d)
            parts = d.split("-")

            # 연도 없는 경우 → 올해 기준
            if len(parts[0]) == 2:
                year = date.today().year
                month, day = map(int, parts)
            else:
                year, month, day = map(int, parts)

            return date(year, month, day)

        try:
            start_date = parse_date(dates[0])
            end_date = parse_date(dates[1])
        except Exception:
            return ""

        today = date.today()

        if today < start_date:
            return "예정"
        elif today > end_date:
            return "마감"
        elif end_date - today <= timedelta(days=3):
            return "마감임박"
        else:
            return "모집중"


class NeulbomConfig(models.Model):
    cutoff_date = models.DateField(verbose_name="늘봄 수집 기준 날짜")

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"늘봄 기준일: {self.cutoff_date}"


class LinkhubConfig(models.Model):
    """linkhub 자동수집/자동삭제 설정"""
    auto_collect = models.BooleanField("자동수집 ON/OFF", default=False)
    expire_deadline_days = models.PositiveIntegerField("마감 후 삭제 기준(일)", default=3)
    expire_no_deadline_days = models.PositiveIntegerField("등록일 기준 삭제(일, 마감일 없는 공고)", default=30)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "linkhub 설정"

    def __str__(self):
        return f"LinkhubConfig (자동수집={self.auto_collect})"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

def post_end_or_reg_date(post_date_str):
    """post_date 문자열에서 기준 날짜를 찾는다 → (날짜, 마감일인지)
    '2026.10.01 ~ 2026.10.10' 처럼 기간이면 끝 날짜(마감일), '등록일2026.10.16' 처럼 하나뿐이면 등록일."""
    dates = re.findall(r"\d{2,4}[./\-]\d{1,2}[./\-]\d{1,2}", post_date_str or "")
    if not dates:
        return None, False
    is_end = len(dates) >= 2
    raw = re.sub(r"[./]", "-", dates[1] if is_end else dates[0]).split("-")
    try:
        if len(raw[0]) == 2:
            y, m, d = date.today().year, int(raw[1]), int(raw[2])
        else:
            y, m, d = int(raw[0]), int(raw[1]), int(raw[2])
        return date(y, m, d), is_end
    except ValueError:
        return None, False


def post_is_expired(post_date_str, collected_on=None, config=None, today=None):
    """마감 후 N일(마감일 있는 공고) / 등록 후 N일(등록일만 있는 공고)이 지났으면 True.
    날짜를 전혀 못 읽으면 수집일(collected_on) 기준."""
    config = config or LinkhubConfig.get()
    today = today or date.today()
    d, is_end = post_end_or_reg_date(post_date_str)
    if d is None:
        d = collected_on
        if d is None:
            return False
        days = config.expire_no_deadline_days
    else:
        days = config.expire_deadline_days if is_end else config.expire_no_deadline_days
    return (today - d).days > days


class SchoolLocation(models.Model):
    """학교 위치(구·동). NEIS 학교기본정보에서 한 번 가져와 저장."""
    area = models.CharField("지역", max_length=4)          # 광주 / 전남
    school_name = models.CharField("학교명", max_length=150)
    location = models.CharField("위치", max_length=60, blank=True)

    class Meta:
        unique_together = ("area", "school_name")


class SchoolApply(models.Model):
    """강사의 '학교접수' 체크. 공고가 삭제 후 다시 수집돼도 남도록 공고번호로 저장."""
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="school_applies")
    post_key = models.CharField(max_length=255, db_index=True)
    school_name = models.CharField(max_length=150, blank=True)
    title = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "post_key")
        verbose_name = "학교접수 체크"
        verbose_name_plural = "학교접수 체크"


class PostFavorite(models.Model):
    """회원의 관심공고(하트). SchoolApply 처럼 공고번호로 저장."""
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="post_favorites")
    post_key = models.CharField(max_length=255, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "post_key")
        verbose_name = "관심공고"
        verbose_name_plural = "관심공고"


class PostSchedule(models.Model):
    """공고문에서 읽은 발표·면접 일정. 다시 수집돼도 남도록 공고번호로 저장."""
    post_key = models.CharField(max_length=255, unique=True)
    document = models.CharField("서류발표", max_length=40, blank=True)
    interview = models.CharField("면접", max_length=40, blank=True)
    final = models.CharField("최종발표", max_length=40, blank=True)
    manual = models.BooleanField("직접 수정", default=False)
    source = models.TextField("읽은 첨부파일", blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "공고 일정"
        verbose_name_plural = "공고 일정"

    @property
    def found(self):
        return bool(self.document or self.interview or self.final)
