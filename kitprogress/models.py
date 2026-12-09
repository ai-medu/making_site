from django.conf import settings
from django.db import models
from django.utils import timezone

from robot_LvUP.models import LevelUpGuide

# 진도 체크 대상은 로봇 교구만 (단계업 안내 분류 중에서)
ROBOT_KEYS = ('cubo', 'olloai', 'connect', 'xrobo', 'technic', 'jrobo')
KIT_CHOICES = [(key, dict(LevelUpGuide.ROBOTS)[key]) for key in ROBOT_KEYS]
KIT_NAMES = dict(KIT_CHOICES)

UPGRADE_CHOICES = [(0, '없음')] + [(i, f'별 {i}개') for i in range(1, 6)]
ACCURACY_CHOICES = [(i, f'{i}점') for i in range(1, 6)]


class KitModel(models.Model):
    """교구·단계별 교재 로봇 순서"""
    robot = models.CharField("교구", max_length=20, choices=KIT_CHOICES)
    stage = models.CharField("단계", max_length=30)
    number = models.PositiveIntegerField("순서")
    name = models.CharField("로봇 이름", max_length=80)

    class Meta:
        ordering = ['robot', 'stage', 'number']
        constraints = [models.UniqueConstraint(fields=['robot', 'stage', 'number'], name='kitmodel_unique_number')]

    def __str__(self):
        return f"{self.get_robot_display()} {self.stage} {self.number}. {self.name}"


class KitImage(models.Model):
    """로봇 사진. 로봇 목록을 다시 저장해도 남도록 번호가 아니라 이름에 연결한다."""
    robot = models.CharField("교구", max_length=20, choices=KIT_CHOICES)
    stage = models.CharField("단계", max_length=30)
    name = models.CharField("로봇 이름", max_length=80)
    image = models.ImageField("사진", upload_to='kitprogress/')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['robot', 'stage', 'name'], name='kitimage_unique_name')]

    def __str__(self):
        return f"{self.get_robot_display()} {self.stage} {self.name}"


class StudentTrack(models.Model):
    """학생이 지금 진행 중인 교구·단계"""
    student = models.OneToOneField('students.Student', on_delete=models.CASCADE, related_name='kit_track')
    robot = models.CharField("교구", max_length=20, choices=KIT_CHOICES)
    stage = models.CharField("단계", max_length=30)
    start_number = models.PositiveIntegerField("시작 로봇 번호", default=1)
    current_number = models.PositiveIntegerField("지금 만드는 로봇 번호", null=True, blank=True)  # 순서를 바꿨을 때만
    updated_at = models.DateTimeField(auto_now=True)


class RobotBuild(models.Model):
    """로봇 1개 완성 기록.
    학생 명단을 다시 올리면 Student가 새로 만들어지므로 이름·학년·반을 함께 남긴다."""
    institution = models.ForeignKey('teachers.TeachingInstitution', on_delete=models.CASCADE, related_name='robot_builds')
    student = models.ForeignKey('students.Student', on_delete=models.SET_NULL, null=True, blank=True, related_name='robot_builds')
    student_name = models.CharField("학생명", max_length=50)
    grade = models.CharField("학년", max_length=10, blank=True)
    class_name = models.CharField("반", max_length=10, blank=True)
    division = models.CharField("부", max_length=10, blank=True)

    robot = models.CharField("교구", max_length=20, choices=KIT_CHOICES)
    stage = models.CharField("단계", max_length=30)
    number = models.PositiveIntegerField("순서")
    name = models.CharField("로봇 이름", max_length=80)

    built_on = models.DateField("완성일", default=timezone.localdate)
    accuracy = models.PositiveSmallIntegerField("정확도", choices=ACCURACY_CHOICES)
    upgrade = models.PositiveSmallIntegerField("업그레이드", choices=UPGRADE_CHOICES, default=0)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-built_on', '-id']
        constraints = [models.UniqueConstraint(fields=['student', 'robot', 'stage', 'number'], name='robotbuild_once_per_student')]

    def __str__(self):
        return f"{self.student_name} {self.get_robot_display()} {self.stage} {self.name}"
