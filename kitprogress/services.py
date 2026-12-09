"""교구 단계 순서, 현재 단계, 다음 로봇 계산, 로봇 사진"""
import uuid
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from PIL import Image, ImageOps

from materials.models import Material
from robot_LvUP.models import LevelUpGuide, RobotLevelUp

from .models import KIT_CHOICES, KIT_NAMES, Absence, ClassSession, KitImage, KitModel, RobotBuild

# 엑스로보는 XB·SD가 4단계, XW가 5단계에 이어지는 과정
_STAGE_ORDER = {'xrobo': ['1단계', '2단계', '3단계', '4단계', 'XB단계', 'SD단계', '5단계', 'XW단계', '6단계']}

# 교재 단계별 색 (제조사 레벨 표시색). 여기 없는 교구는 기본 연두색 배지
_STAGE_COLORS = {
    'olloai': {'1단계': '#f57921', '1.5단계': '#f59502', '2단계': '#ed1b24', '3단계': '#009ada', '4단계': '#90c320',
               '5단계': '#6357a3', '6단계': '#236736', '7단계': '#59285f', '8단계': '#63411e'},
    'cubo': {'1단계': '#dade01', '2단계': '#8dcceb', '3단계': '#fdc526', '4단계': '#f8a845'},
    'connect': {'1단계': '#38d5eb', '2단계': '#bee73e', '3단계': '#f7a61f', '4단계': '#fe7976', '5단계': '#84b1de',
                '6단계': '#ed87ae'},
    'technic': {'1단계': '#e70034', '2단계': '#ed6d00', '3단계': '#ffe900', '4단계': '#26b597', '5단계': '#10b7ee',
                '6단계': '#005099', '7단계': '#6a1685'},
    # 엑스로보는 3~6단계 교재가 모두 빨강
    'xrobo': {'1단계': '#5b7b70', '2단계': '#e8ab3c', '3단계': '#d1232a', '4단계': '#d1232a', 'XB단계': '#2d7baf',
              'SD단계': '#9aab99', '5단계': '#d1232a', 'XW단계': '#231f20', '6단계': '#d1232a'},
}


def _text_on(color):
    """배지 바탕색이 밝으면 검은 글자, 어두우면 흰 글자"""
    if not color:
        return ''
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return '#212529' if (r * 299 + g * 587 + b * 114) / 1000 > 165 else '#fff'

# 교구 전환 단계와 다음 추천 교구 (로봇 로드맵 기준)
_TRANSITIONS = {
    ('cubo', '4단계'): [('connect', '1단계'), ('olloai', '1단계')],
    ('olloai', '5단계'): [('olloai', '6단계'), ('connect', '1단계'), ('xrobo', '1단계'), ('technic', '1단계')],
    ('olloai', '8단계'): [('xrobo', '1단계'), ('technic', '1단계')],
    ('connect', '4단계'): [('olloai', '1단계'), ('xrobo', '1단계'), ('technic', '1단계')],
    ('xrobo', '6단계'): [('technic', '1단계')],
    ('technic', '7단계'): [('xrobo', '1단계')],
}
# 단계 순서대로 가지 않는 경우: 올로AI 1단계는 1.5단계를 거치지 않고 2단계로
_NEXT_STAGE = {('olloai', '1단계'): '2단계'}
# 수업시작 때 고르는 수업 시간(분)
CLASS_MINUTES = (50, 80, 90, 100)
# 로봇 1개의 기본 조립시간은 100분. 이 시간을 넘으면 도움 필요, 150분을 넘으면 집중 지도
WARN_MINUTES, CHECK_MINUTES = 100, 150
# 남은 로봇이 이 수 이하일 때 단계업할 수 있다
LEVELUP_REMAINING = 2


def stage_map():
    """{교구: [단계, ...]} (진행 순서대로)"""
    out = {key: [] for key, _ in KIT_CHOICES}
    for g in LevelUpGuide.objects.filter(robot__in=out).order_by('order', 'id'):
        if g.stage not in out[g.robot]:
            out[g.robot].append(g.stage)
    for robot, stage in KitModel.objects.values_list('robot', 'stage').distinct():
        if robot in out and stage not in out[robot]:
            out[robot].append(stage)
    for robot, order in _STAGE_ORDER.items():
        out[robot].sort(key=lambda s: order.index(s) if s in order else len(order))
    return out


def model_map():
    """{(교구, 단계): [(번호, 이름), ...]}"""
    out = {}
    for m in KitModel.objects.order_by('number'):
        out.setdefault((m.robot, m.stage), []).append((m.number, m.name))
    return out


def image_map():
    """{(교구, 단계, 로봇 이름): 사진 주소}"""
    return {(i.robot, i.stage, i.name): i.image.url for i in KitImage.objects.all()}


def save_image(robot, stage, name, upload):
    """올린 사진을 작게 줄여 저장. 그림 파일이 아니면 False."""
    try:
        picture = ImageOps.exif_transpose(Image.open(upload)).convert('RGBA')
        picture.thumbnail((600, 600))
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    flat = Image.new('RGB', picture.size, 'white')
    flat.paste(picture, mask=picture)
    data = BytesIO()
    flat.save(data, 'JPEG', quality=85)

    item = KitImage.objects.filter(robot=robot, stage=stage, name=name).first() \
        or KitImage(robot=robot, stage=stage, name=name)
    old = item.image.name
    item.image.save(f'{robot}-{uuid.uuid4().hex[:12]}.jpg', ContentFile(data.getvalue()), save=True)
    if old:
        item.image.storage.delete(old)
    return True


def delete_image(robot, stage, name):
    for item in KitImage.objects.filter(robot=robot, stage=stage, name=name):
        item.image.delete(save=False)
        item.delete()


def rename_images(robot, stage, old_names, new_names):
    """같은 자리의 이름만 고친 경우(오타 수정) 사진을 새 이름으로 옮긴다."""
    for old, new in zip(old_names, new_names):
        if old != new and old not in new_names and new not in old_names:
            if not KitImage.objects.filter(robot=robot, stage=stage, name=new).exists():
                KitImage.objects.filter(robot=robot, stage=stage, name=old).update(name=new)


def open_classes(institution):
    """지금 진도 체크할 수 있는 수업일 {부: [날짜, ...]} (오늘 수업 + 오늘 다시 연 지난 수업)"""
    today = timezone.localdate()
    out = {}
    for s in ClassSession.objects.filter(Q(date=today) | Q(opened_on=today), institution=institution).order_by('-date'):
        out.setdefault(s.division, []).append(s.date)
    return out


def kit_materials():
    """{(교구, 단계): 교구출고에 쓰는 교구}"""
    from students.views import _guide_key
    out = {}
    for m in Material.objects.filter(vendor__vendor_type__name__icontains='로봇').select_related('vendor').order_by('id'):
        key = _guide_key(m.name)
        if key:
            out.setdefault(key, m)
    return out


def register_levelup(student, robot, stage, month, user, note):
    """학생 > 단계업관리에 등록하고 교구출고에 반영. (성공 여부, 안내 문구)"""
    from robot_LvUP.views import _sync_levelup_release
    label = f'{KIT_NAMES.get(robot, robot)} {stage}'
    material = kit_materials().get((robot, stage))
    if not material:
        return False, f'{label}은(는) 교구 목록에 없어 단계업관리에 등록하지 못했습니다.'
    institution = student.division.institution

    def number(value):
        return int(value) if str(value).isdecimal() else None

    with transaction.atomic():
        old = RobotLevelUp.objects.filter(
            Q(student=student) | Q(student__isnull=True, student_name=student.name,
                                   grade=number(student.grade), class_no=number(student.class_name)),
            institution=institution, material=material).first()
        if old:
            return False, f'{student.name} 학생의 {material.name}은(는) {old.year_month} 단계업관리에 이미 등록되어 있습니다.'
        RobotLevelUp.objects.create(
            institution=institution, year_month=month, material=material, student=student,
            section=student.division.division, grade=number(student.grade), class_no=number(student.class_name),
            student_no=number(student.number), student_name=student.name, price=material.school_price or 0, note=note)
        _sync_levelup_release(institution, month, user)
    return True, f'{student.name} 학생 {material.name}을(를) {month} 단계업관리에 등록했습니다.'


def class_log(institution):
    """{부: [(수업일, 인정 분, 오늘 수업이면 수업 시간 아니면 0), ...]}
    오늘 수업은 수업시작 후 지난 시간만, 지난 수업은 수업 시간 전체를 센다."""
    now, today = timezone.now(), timezone.localdate()
    out = {}
    for s in ClassSession.objects.filter(institution=institution):
        if s.date == today:
            elapsed = max(0, int((now - s.created_at).total_seconds() // 60))
            out.setdefault(s.division, []).append((s.date, min(elapsed, s.minutes), s.minutes))
        else:
            out.setdefault(s.division, []).append((s.date, s.minutes, 0))
    return out


def absent_dates(**filters):
    """{학생id: {결석한 수업일}}"""
    out = {}
    for student_id, date in Absence.objects.filter(**filters).values_list('student_id', 'session__date'):
        out.setdefault(student_id, set()).add(date)
    return out


def build_timer(sessions, track, builds, absent=()):
    """지금 만드는 로봇에 쓴 수업 시간. 마지막 완성 다음 수업부터 센다."""
    since = track.robot_since if track else None
    last = max((b.built_on for b in builds if not b.past), default=None)
    base = live = cap = 0
    if since or last:
        for date, minutes, today_minutes in sessions:
            if date in absent or (since and date < since) or (last and date <= last):
                continue
            if today_minutes:
                live, cap = minutes, today_minutes
            else:
                base += minutes
    total = base + live
    css, label = ('btn-success', '')
    if total > CHECK_MINUTES:
        css, label = 'btn-danger', '(집중 지도)'
    elif total > WARN_MINUTES:
        css, label = 'btn-orange', '(도움 필요)'
    return {'base': base, 'live': live, 'cap': cap, 'total': total, 'css': css, 'label': label}


def levelup_stages(institution, students):
    """단계업관리 기록의 학생별 최근 로봇 교구: {학생id: (교구, 단계)}"""
    from students.views import _current_guides
    current = _current_guides(institution, students)
    guides = {g.id: (g.robot, g.stage) for g in LevelUpGuide.objects.filter(robot__in=KIT_NAMES)}
    return {sid: guides[info['id']] for sid, info in current.items() if info['id'] in guides}


def relink_builds(institution, students):
    """명단을 다시 올려 연결이 끊긴 기록을 같은 이름·학년·반 학생에게 다시 연결"""
    orphans = list(RobotBuild.objects.filter(institution=institution, student__isnull=True))
    if not orphans:
        return
    found = {}
    for st in students:
        found.setdefault((st.name, st.grade, st.class_name), []).append(st)
    taken = set(RobotBuild.objects.filter(institution=institution, student__isnull=False)
                .values_list('student_id', 'robot', 'stage', 'number'))
    for b in orphans:
        match = found.get((b.student_name, b.grade, b.class_name), [])
        if len(match) == 1 and (match[0].id, b.robot, b.stage, b.number) not in taken:
            b.student = match[0]
            b.save(update_fields=['student'])
            taken.add((match[0].id, b.robot, b.stage, b.number))


def student_state(track, builds, levelup, models, stages):
    """학생 한 명의 현재 단계와 다음 로봇.
    현재 단계: 직접 정한 단계 → 마지막 완성 기록의 단계 → 단계업관리 기록 순으로 정한다."""
    start, picked = 1, None
    if track:
        robot, stage, start, picked = track.robot, track.stage, track.start_number, track.current_number
    elif builds:
        last = max(builds, key=lambda b: (not b.past, b.built_on, b.id))
        robot, stage = last.robot, last.stage
        # 명단을 다시 올려 설정이 사라진 경우: 처음 체크한 번호 앞은 이미 만든 것으로 본다
        start = min(b.number for b in builds if b.robot == robot and b.stage == stage)
    elif levelup:
        robot, stage = levelup
    else:
        return None

    listed = models.get((robot, stage), [])
    here = [b for b in builds if b.robot == robot and b.stage == stage]
    done = {b.number for b in here}
    scored = [b for b in here if not b.past]
    last = max(scored, key=lambda b: (b.built_on, b.id)).number if scored else 0
    # 로봇 이름이 아직 등록되지 않은 단계는 번호로만 체크
    numbered = listed or [(n, f'{n}번 로봇') for n in range(1, max(done | {start, picked or 1}) + 11)]
    todo = [(n, name) for n, name in numbered if n >= start and n not in done]
    # 직접 고른 로봇 → 마지막에 만든 로봇의 다음 → 건너뛴 로봇 순서
    following = (next((item for item in numbered if item[0] == picked and picked not in done), None)
                 or next((item for item in todo if item[0] > last), None)
                 or (todo[0] if todo else None))
    finished = {n for n, _ in numbered if n in done or (n < start and not (following and n == following[0]))}
    total = len(listed)
    passed = len(finished)
    choices = [{'number': n, 'name': name, 'done': n in done} for n, name in numbered]
    locked = {b.number for b in scored}  # 점수를 준 완성 기록 (완성 기록 화면에서만 취소)

    order = stages.get(robot, [])
    next_stage = ''
    if stage in order and order.index(stage) + 1 < len(order):
        next_stage = order[order.index(stage) + 1]
    next_stage = _NEXT_STAGE.get((robot, stage), next_stage)
    transition = _TRANSITIONS.get((robot, stage), [])
    # 전환 단계가 아니면 같은 교구의 다음 단계
    recommend = transition or ([(robot, next_stage)] if next_stage else [])
    remaining = total - passed if total else None
    # 단계업관리에 등록해 두고 아직 시작하지 않은 다음 교구
    pending = bool(levelup and levelup != (robot, stage)
                   and not any((b.robot, b.stage) == levelup for b in builds)
                   and not (levelup[0] == robot and stage in order and levelup[1] in order
                            and order.index(levelup[1]) < order.index(stage)))
    return {
        'recommend': ';'.join(f'{r}|{s}' for r, s in recommend), 'remaining': remaining,
        'can_levelup': bool(recommend) and (remaining is None or remaining <= LEVELUP_REMAINING),
        'pending': pending,
        'robot': robot, 'stage': stage, 'robot_name': KIT_NAMES.get(robot, robot),
        'color': _STAGE_COLORS.get(robot, {}).get(stage, ''),
        'color_text': _text_on(_STAGE_COLORS.get(robot, {}).get(stage, '')),
        'next': following, 'total': total, 'passed': passed, 'choices': choices,
        'finished': ','.join(str(n) for n in sorted(finished)),
        'locked': ','.join(str(n) for n in sorted(locked)),
        'percent': round(passed / total * 100) if total else 0,
        'next_stage': next_stage,
        'hint': (', '.join(f'{KIT_NAMES[r]} {s}' for r, s in transition) + '(으)로 전환할 수 있습니다') if transition else '',
        'levelup': levelup if levelup and levelup != (robot, stage) else None,
        'levelup_name': f'{KIT_NAMES.get(levelup[0])} {levelup[1]}' if levelup and levelup != (robot, stage) else '',
    }
