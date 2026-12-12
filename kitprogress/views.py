import re

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from students.models import Student
from students.views import _get_accessible_institutions, apply_teacher_filter
from teachers.models import TeachingInstitution

from . import services, stats
from .models import (DELAY_CHOICES, KIT_CHOICES, KIT_NAMES, ROBOT_KEYS, Absence, ClassSession, KitModel, RobotBuild,
                     StudentTrack)


def _can_manage(user, institution):
    return user.is_staff or institution.teacher_id == user.id


def _active_students(institution):
    students = list(Student.objects.filter(division__institution=institution)
                    .exclude(division__division__icontains='미수강').select_related('division', 'kit_track'))

    def number(value):
        return (0, int(value)) if value.isdigit() else (1, 0)

    students.sort(key=lambda s: (s.division.division, number(s.grade), number(s.class_name), number(s.number), s.name))
    return students


def _state_of(student, stages, models):
    builds = list(student.robot_builds.all())
    levelup = services.levelup_stages(student.division.institution, [student]).get(student.id)
    return services.student_state(getattr(student, 'kit_track', None), builds, levelup, models, stages)


@login_required
def institution_list(request):
    institutions, teachers, sel_teacher = apply_teacher_filter(request, _get_accessible_institutions(request.user))
    return render(request, 'kitprogress/institution_list.html', {
        'institutions': institutions, 'teachers': teachers, 'sel_teacher': sel_teacher,
    })


def _rank_progress(students, stages):
    """진도순 순위: 교구(로드맵 순서) → 단계 → 완료한 로봇 수가 앞선 학생부터. 교구가 없으면 맨 뒤."""
    def key(st):
        if not st.state:
            return (1, 0, 0, 0)
        order = stages.get(st.state['robot'], [])
        step = order.index(st.state['stage']) if st.state['stage'] in order else 0
        return (0, -ROBOT_KEYS.index(st.state['robot']), -step, -st.state['passed'])

    # 진도가 같으면 같은 순위 (화면에서 번호순으로 보이도록)
    ranks = {value: rank for rank, value in enumerate(sorted({key(st) for st in students}))}
    for st in students:
        st.progress_rank = ranks[key(st)]


@login_required
def board(request, institution_id):
    """학교별 진도 체크 화면"""
    institution = get_object_or_404(TeachingInstitution, id=institution_id)
    if not _can_manage(request.user, institution):
        return HttpResponseForbidden("접근 권한이 없습니다.")

    students = _active_students(institution)
    services.relink_builds(institution, students)
    builds = {}
    for b in RobotBuild.objects.filter(student__in=students):
        builds.setdefault(b.student_id, []).append(b)
    levelups = services.levelup_stages(institution, students)
    models, stages = services.model_map(), services.stage_map()
    images = services.image_map()

    today = timezone.localdate()
    log = services.class_log(institution)
    absences = services.absent_dates(session__institution=institution)
    divisions = {}
    for st in students:
        mine = builds.get(st.id, [])
        st.state = services.student_state(getattr(st, 'kit_track', None), mine, levelups.get(st.id), models, stages)
        if st.state and st.state['next']:
            st.robot_image = images.get((st.state['robot'], st.state['stage'], st.state['next'][1]))
        st.timer = services.build_timer(log.get(st.division.division, []), getattr(st, 'kit_track', None), mine,
                                        absences.get(st.id, ()))
        scored = [b for b in mine if not b.past]
        st.month_count = sum(1 for b in scored if (b.built_on.year, b.built_on.month) == (today.year, today.month))
        st.last_build = max(scored, key=lambda b: (b.built_on, b.id)) if scored else None
        # 검사순: 마지막 검사(완성 체크)일. 한 번도 없으면 0 → 가장 오래된 쪽
        st.check_day = st.last_build.built_on.toordinal() if st.last_build else 0
        st.checked_today = bool(st.last_build and st.last_build.built_on == today)
        divisions.setdefault(st.division.division, []).append(st)

    _rank_progress(students, stages)
    opened = services.open_classes(institution)
    # 수업 시간 기본값: 그 부의 지난 수업 → 학교의 지난 수업
    sessions = ClassSession.objects.filter(institution=institution).order_by('date', 'created_at')
    recent = dict(sessions.values_list('division', 'minutes'))
    latest = sessions.last()
    default_minutes = latest.minutes if latest else None
    groups = []
    for name, members in divisions.items():
        dates = opened.get(name, [])
        for st in members:
            away = absences.get(st.id, set())
            st.attendance = [(d, d in away) for d in dates]
            st.class_dates = ','.join(d.isoformat() for d in dates if d not in away)
            st.absent = bool(dates) and not st.class_dates
            st.class_minutes = recent.get(name, default_minutes)
        groups.append({'name': name, 'students': members, 'dates': dates, 'today': today in dates})
    month_classes = ClassSession.objects.filter(institution=institution, date__year=today.year, date__month=today.month)
    today_checks = RobotBuild.objects.filter(institution=institution, built_on=today, past=False).order_by(
        'division', 'grade', 'class_name', 'student_name', 'created_at')

    return render(request, 'kitprogress/board.html', {
        'today_checks': today_checks,
        'institution': institution,
        'groups': groups,
        'month_classes': month_classes,
        'material_data': {f'{robot}|{stage}': [m.name, m.school_price or 0]
                          for (robot, stage), m in services.kit_materials().items()},
        'kit_names': KIT_NAMES,
        'today': today,
        'kit_choices': KIT_CHOICES,
        'stage_data': stages,
        'model_data': {f'{robot}|{stage}': items for (robot, stage), items in models.items()},
        'minute_choices': services.CLASS_MINUTES,
        'delay_choices': DELAY_CHOICES,
        'default_minutes': default_minutes,
    })


def _posted_date(value):
    """보낸 날짜. 비었거나 잘못됐거나 미래면 오늘."""
    today = timezone.localdate()
    try:
        return min(parse_date(value) or today, today)
    except ValueError:
        return today


def _start_timers(institution, students, date):
    """완성 기록도 시작일도 없는 학생은 이 수업부터 조립시간을 센다."""
    waiting = [s for s in students if not (hasattr(s, 'kit_track') and s.kit_track.robot_since)]
    builds = {}
    for b in RobotBuild.objects.filter(student__in=waiting):
        builds.setdefault(b.student_id, []).append(b)
    levelups = services.levelup_stages(institution, waiting)
    models, stages = services.model_map(), services.stage_map()
    for st in waiting:
        mine = builds.get(st.id, [])
        if any(not b.past for b in mine):
            continue
        track = getattr(st, 'kit_track', None)
        state = services.student_state(track, mine, levelups.get(st.id), models, stages)
        if not state:
            continue
        if track:
            StudentTrack.objects.filter(pk=track.pk).update(robot_since=date)
        else:
            numbers = [b.number for b in mine if (b.robot, b.stage) == (state['robot'], state['stage'])]
            StudentTrack.objects.create(student=st, robot=state['robot'], stage=state['stage'],
                                        start_number=min(numbers, default=1), robot_since=date)


@require_POST
@login_required
def start_class(request, institution_id):
    """수업시작: 부·날짜별 수업 1회 기록"""
    institution = get_object_or_404(TeachingInstitution, id=institution_id)
    if not _can_manage(request.user, institution):
        return HttpResponseForbidden("접근 권한이 없습니다.")
    names = {s.division.division for s in _active_students(institution)}
    chosen = sorted(names & set(request.POST.getlist('division')))
    back = reverse('kitprogress:board', args=[institution.id])
    if not chosen:
        messages.error(request, "수업을 시작할 부를 선택해주세요.")
        return redirect(back)

    date = _posted_date(request.POST.get('date', ''))
    minutes = request.POST.get('minutes', '')
    if minutes not in [str(m) for m in services.CLASS_MINUTES]:
        messages.error(request, "수업 시간을 선택해주세요.")
        return redirect(back)
    minutes = int(minutes)
    for name in chosen:
        ClassSession.objects.update_or_create(
            institution=institution, division=name, date=date,
            defaults={'opened_on': timezone.localdate(), 'minutes': minutes},
            create_defaults={'opened_on': timezone.localdate(), 'minutes': minutes, 'started_by': request.user})
    _start_timers(institution, [s for s in _active_students(institution) if s.division.division in chosen], date)
    messages.success(request, f"{', '.join(chosen)} {date.month}/{date.day} 수업({minutes}분)을 시작했습니다.")
    student = request.POST.get('student', '')
    return redirect(back + (f'#s{student}' if student.isdecimal() else ''))


@require_POST
@login_required
def cancel_class(request, session_id):
    """잘못 누른 수업시작 취소 (그날 완성 기록이 없을 때만)"""
    session = get_object_or_404(ClassSession.objects.select_related('institution'), id=session_id)
    if not _can_manage(request.user, session.institution):
        return HttpResponseForbidden("접근 권한이 없습니다.")
    label = f"{session.division} {session.date.month}/{session.date.day} 수업"
    if RobotBuild.objects.filter(institution=session.institution, division=session.division, built_on=session.date, past=False).exists():
        messages.warning(request, f"{label}은 완성 기록이 있어 취소할 수 없습니다. 완성 체크를 먼저 취소해주세요.")
    else:
        session.delete()
        messages.success(request, f"{label}을 취소했습니다.")
    return redirect('kitprogress:board', institution_id=session.institution_id)


def _back(student):
    return redirect(reverse('kitprogress:board', args=[student.division.institution_id]) + f'#s{student.id}')


def _student_for(request, student_id):
    student = get_object_or_404(Student.objects.select_related('division__institution'), id=student_id)
    return student if _can_manage(request.user, student.division.institution) else None


@require_POST
@login_required
def complete(request, student_id):
    """다음 로봇 완성 체크"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")

    state = _state_of(student, services.stage_map(), services.model_map())
    # 화면에 보였던 로봇과 지금 차례가 다르면(두 번 누름, 다른 기기에서 체크) 저장하지 않는다
    expected = (request.POST.get('robot'), request.POST.get('stage'), request.POST.get('number'))
    if not state or not state['next'] or expected != (state['robot'], state['stage'], str(state['next'][0])):
        messages.warning(request, f"{student.name} 학생의 진도가 이미 바뀌었습니다. 다시 확인해주세요.")
        return _back(student)

    accuracy = request.POST.get('accuracy', '')
    upgrade = request.POST.get('upgrade', '')
    if accuracy not in ('1', '2', '3', '4', '5') or upgrade not in ('0', '1', '2', '3', '4', '5'):
        messages.error(request, "정확도와 업그레이드를 선택해주세요.")
        return _back(student)
    attitude, parts_care = _star_value(request.POST.get('attitude')), _star_value(request.POST.get('parts_care'))
    if attitude is None or parts_care is None:
        messages.error(request, "태도와 부품 관리 별점을 확인해주세요.")
        return _back(student)
    note = ' '.join(request.POST.get('note', '').split())[:100]
    built_on = _posted_date(request.POST.get('built_on', ''))
    # 수업시작을 누른 수업일에만 체크
    if built_on not in services.open_classes(student.division.institution).get(student.division.division, []):
        messages.warning(request, f"{student.division.division} 수업시작을 먼저 눌러주세요.")
        return _back(student)

    if Absence.objects.filter(student=student, session__date=built_on).exists():
        messages.warning(request, f"{student.name} 학생은 결석으로 체크되어 있습니다. 결석을 먼저 해제해주세요.")
        return _back(student)

    # 이 로봇에 걸린 시간 (완성한 수업일까지)
    log = services.class_log(student.division.institution).get(student.division.division, [])
    minutes = services.build_timer(
        [row for row in log if row[0] <= built_on], getattr(student, 'kit_track', None), list(student.robot_builds.all()),
        services.absent_dates(student=student).get(student.id, ()))['total']
    reason = request.POST.get('delay_reason', '')
    if minutes <= services.WARN_MINUTES or reason not in dict(DELAY_CHOICES):
        reason = ''

    number, name = state['next']
    try:
        with transaction.atomic():
            RobotBuild.objects.create(
                institution=student.division.institution, student=student, student_name=student.name,
                grade=student.grade, class_name=student.class_name, division=student.division.division,
                robot=state['robot'], stage=state['stage'], number=number, name=name,
                built_on=built_on, accuracy=int(accuracy), upgrade=int(upgrade), checked_by=request.user,
                attitude=attitude, parts_care=parts_care, note=note,
                minutes=minutes or None, delay_reason=reason,
            )
            if hasattr(student, 'kit_track'):
                StudentTrack.objects.filter(student=student).update(current_number=None)
            else:
                StudentTrack.objects.create(student=student, robot=state['robot'], stage=state['stage'])
    except IntegrityError:
        messages.warning(request, f"{student.name} 학생의 {name}은(는) 이미 체크되어 있습니다.")
        return _back(student)
    messages.success(request, f"{student.name} 학생 '{name}' 완성 체크했습니다.")
    return _back(student)


@require_POST
@login_required
def toggle_absent(request, student_id):
    """열려 있는 수업의 결석 체크 / 해제"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    institution, division = student.division.institution, student.division.division
    date = _posted_date(request.POST.get('date', ''))
    session = ClassSession.objects.filter(institution=institution, division=division, date=date).first()
    if not session or date not in services.open_classes(institution).get(division, []):
        messages.warning(request, f"{division} 수업시작을 먼저 눌러주세요.")
        return _back(student)
    label = f"{student.name} 학생 {date.month}/{date.day}"
    removed, _ = Absence.objects.filter(session=session, student=student).delete()
    if removed:
        messages.success(request, f"{label} 결석을 해제했습니다.")
    elif student.robot_builds.filter(built_on=date, past=False).exists():
        messages.warning(request, f"{label}에는 완성 기록이 있어 결석 처리할 수 없습니다.")
    else:
        Absence.objects.get_or_create(session=session, student=student)
        messages.success(request, f"{label} 결석 처리했습니다.")
    return _back(student)


@require_POST
@login_required
def set_track(request, student_id):
    """교구·단계 정하기 (시작, 다음 단계, 교구 전환)"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    robot = request.POST.get('robot', '')
    stage = request.POST.get('stage', '')
    start = request.POST.get('start_number', '1')
    stages = services.stage_map()
    if stage not in stages.get(robot, []):
        messages.error(request, "교구와 단계를 선택해주세요.")
        return _back(student)
    month = request.POST.get('month', '')
    register = request.POST.get('register') == 'on'
    if register and not _MONTH.fullmatch(month):
        messages.error(request, "단계업 등록 월을 선택해주세요.")
        return _back(student)
    state = _state_of(student, stages, services.model_map())
    changed = not state or (state['robot'], state['stage']) != (robot, stage)
    StudentTrack.objects.update_or_create(student=student, defaults={
        'robot': robot, 'stage': stage, 'current_number': None, 'robot_since': timezone.localdate(),
        'start_number': min(max(int(start), 1), 200) if start.isdecimal() else 1,
    })
    messages.success(request, f"{student.name} 학생을 {KIT_NAMES[robot]} {stage}(으)로 정했습니다.")
    if register and changed:
        _register(request, student, robot, stage, month, '진도관리 교구변경')
    return _back(student)


_MONTH = re.compile(r'20\d\d-(0[1-9]|1[0-2])')


def _register(request, student, robot, stage, month, note):
    done, text = services.register_levelup(student, robot, stage, month, request.user, note)
    (messages.success if done else messages.warning)(request, text)


@require_POST
@login_required
def levelup(request, student_id):
    """단계업: 다음 교구를 단계업관리에 등록 (지금 단계는 그대로 이어서 만든다)"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    stages = services.stage_map()
    state = _state_of(student, stages, services.model_map())
    robot, stage = request.POST.get('robot', ''), request.POST.get('stage', '')
    month = request.POST.get('month', '')
    if not state or (request.POST.get('from_robot'), request.POST.get('from_stage')) != (state['robot'], state['stage']):
        messages.warning(request, f"{student.name} 학생의 진도가 이미 바뀌었습니다. 다시 확인해주세요.")
    elif not state['can_levelup']:
        messages.warning(request, f"{student.name} 학생은 아직 단계업할 수 없습니다.")
    elif stage not in stages.get(robot, []) or (robot, stage) == (state['robot'], state['stage']) or not _MONTH.fullmatch(month):
        messages.error(request, "다음 교구와 등록 월을 선택해주세요.")
    else:
        # 단계업 기록만으로 지금 단계가 바뀌지 않도록 현재 단계를 저장해 둔다
        numbers = student.robot_builds.filter(robot=state['robot'], stage=state['stage']).values_list('number', flat=True)
        StudentTrack.objects.get_or_create(student=student, defaults={
            'robot': state['robot'], 'stage': state['stage'], 'start_number': min(numbers, default=1)})
        _register(request, student, robot, stage, month, '진도관리 단계업')
    return _back(student)


@require_POST
@login_required
def pick_robot(request, student_id):
    """지금 단계에서 만들고 있는 로봇 바꾸기"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    state = _state_of(student, services.stage_map(), services.model_map())
    number = request.POST.get('number', '')
    choice = next((c for c in state['choices'] if str(c['number']) == number and not c['done']), None) if state else None
    if not choice or (request.POST.get('robot'), request.POST.get('stage')) != (state['robot'], state['stage']):
        messages.warning(request, f"{student.name} 학생의 진도가 이미 바뀌었습니다. 다시 확인해주세요.")
        return _back(student)
    track, _ = StudentTrack.objects.get_or_create(
        student=student, defaults={'robot': state['robot'], 'stage': state['stage'], 'start_number': 1})
    track.current_number = choice['number']
    if not state['next'] or choice['number'] != state['next'][0]:
        track.robot_since = timezone.localdate()
    track.save()
    messages.success(request, f"{student.name} 학생이 만드는 로봇을 '{choice['name']}'(으)로 바꿨습니다.")
    return _back(student)


@require_POST
@login_required
def past_check(request, student_id):
    """진도관리를 쓰기 전에 만든 로봇 체크 (점수·수업시작 없이 완료만)"""
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    state = _state_of(student, services.stage_map(), services.model_map())
    if not state or (request.POST.get('robot'), request.POST.get('stage')) != (state['robot'], state['stage']):
        messages.warning(request, f"{student.name} 학생의 진도가 이미 바뀌었습니다. 다시 확인해주세요.")
        return redirect('kitprogress:student_history', student_id=student.id)

    picked = set(request.POST.getlist('number'))
    names = {c['number']: c['name'] for c in state['choices'] if str(c['number']) in picked}
    mine = RobotBuild.objects.filter(student=student, robot=state['robot'], stage=state['stage'])
    with transaction.atomic():
        mine.filter(past=True).exclude(number__in=names).delete()
        have = set(mine.values_list('number', flat=True))
        RobotBuild.objects.bulk_create(
            RobotBuild(institution=student.division.institution, student=student, student_name=student.name,
                       grade=student.grade, class_name=student.class_name, division=student.division.division,
                       robot=state['robot'], stage=state['stage'], number=number, name=name,
                       past=True, checked_by=request.user)
            for number, name in names.items() if number not in have)
        # '시작할 로봇'으로 건너뛴 것은 이제 체크한 기록이 대신한다
        defaults = {'robot': state['robot'], 'stage': state['stage'], 'start_number': 1, 'current_number': None}
        if state['next'] and state['next'][0] in names:  # 만들던 로봇이 완료되면 다음 로봇은 새로 센다
            defaults['robot_since'] = timezone.localdate()
        StudentTrack.objects.update_or_create(student=student, defaults=defaults)
    messages.success(request, f"{student.name} 학생의 완료 로봇을 저장했습니다.")
    return redirect('kitprogress:student_history', student_id=student.id)


@login_required
def student_history(request, student_id):
    student = _student_for(request, student_id)
    if not student:
        return HttpResponseForbidden("접근 권한이 없습니다.")
    institution = student.division.institution
    builds = list(student.robot_builds.all())

    months = []
    for ym in sorted({b.built_on.strftime('%Y-%m') for b in builds if not b.past}, reverse=True)[:6]:
        first, after, _ = stats.month_range(ym, timezone.localdate())
        row = next((r for r in stats.monthly_stats([institution.id], first, after) if r['student_id'] == student.id), None)
        if row:
            months.append({'month': ym, **row})

    state = _state_of(student, services.stage_map(), services.model_map())
    robots, timer = [], None
    if state:
        images = services.image_map()
        here = {b.number: b for b in builds if (b.robot, b.stage) == (state['robot'], state['stage'])}
        finished = set(state['finished'].split(','))
        for c in state['choices']:
            robots.append({**c, 'image': images.get((state['robot'], state['stage'], c['name'])),
                           'build': here.get(c['number']), 'checked': str(c['number']) in finished,
                           'current': bool(state['next']) and c['number'] == state['next'][0]})
        if state['next']:
            timer = services.build_timer(services.class_log(institution).get(student.division.division, []),
                                         getattr(student, 'kit_track', None), builds,
                                         services.absent_dates(student=student).get(student.id, ()))
    return render(request, 'kitprogress/student_history.html', {
        'student': student, 'institution': institution, 'builds': builds, 'months': months,
        'state': state, 'robots': robots, 'timer': timer,
        'absences': Absence.objects.filter(student=student).select_related('session').order_by('-session__date')[:20],
    })


def _star_value(raw):
    """태도·부품 관리 별점: 비어 있으면 기본값 5, 1~5가 아니면 None"""
    raw = (raw or '5').strip()
    return int(raw) if raw in ('1', '2', '3', '4', '5') else None


@require_POST
@login_required
def update_build(request, build_id):
    """완성한 로봇의 정확도·업그레이드 점수 수정"""
    build = get_object_or_404(RobotBuild.objects.select_related('institution'), id=build_id)
    if not _can_manage(request.user, build.institution):
        return HttpResponseForbidden("접근 권한이 없습니다.")
    back = (redirect('kitprogress:student_history', student_id=build.student_id) if build.student_id
            else redirect('kitprogress:board', institution_id=build.institution_id))
    accuracy = request.POST.get('accuracy', '')
    upgrade = request.POST.get('upgrade', '')
    if build.past or accuracy not in ('1', '2', '3', '4', '5') or upgrade not in ('0', '1', '2', '3', '4', '5'):
        messages.error(request, "점수를 수정하지 못했습니다. 정확도와 업그레이드를 확인해주세요.")
        return back
    attitude, parts_care = _star_value(request.POST.get('attitude')), _star_value(request.POST.get('parts_care'))
    if attitude is None or parts_care is None:
        messages.error(request, "태도와 부품 관리 별점을 확인해주세요.")
        return back
    build.accuracy, build.upgrade = int(accuracy), int(upgrade)
    build.attitude, build.parts_care = attitude, parts_care
    build.note = ' '.join(request.POST.get('note', '').split())[:100]
    build.save(update_fields=['accuracy', 'upgrade', 'attitude', 'parts_care', 'note'])
    messages.success(request, f"'{build.name}' 기록을 수정했습니다. (정확도 {build.accuracy}점, 업그레이드 별 {build.upgrade}개, 태도 {build.attitude}점, 부품 관리 {build.parts_care}점)")
    return back


@require_POST
@login_required
def delete_build(request, build_id):
    """잘못 체크한 기록 취소"""
    build = get_object_or_404(RobotBuild.objects.select_related('institution'), id=build_id)
    if not _can_manage(request.user, build.institution):
        return HttpResponseForbidden("접근 권한이 없습니다.")
    student_id = build.student_id
    build.delete()
    messages.success(request, f"'{build.name}' 완성 체크를 취소했습니다.")
    if student_id:
        return redirect('kitprogress:student_history', student_id=student_id)
    return redirect('kitprogress:board', institution_id=build.institution_id)


@login_required
def ranking(request):
    """월간 보상 대상: 빠른 학생·정확한 학생·업그레이드 많이 한 학생·집중력"""
    accessible = _get_accessible_institutions(request.user)
    institutions = list(accessible)
    selected = request.GET.get('institution', '')
    chosen = next((i for i in institutions if str(i.id) == selected), None)
    ids = [chosen.id] if chosen else [i.id for i in institutions]
    first, after, month = stats.month_range(request.GET.get('month', ''), timezone.localdate())
    rows = stats.monthly_stats(ids, first, after)
    rows.sort(key=lambda r: (r['institution'].name, r['division'], -r['count'], r['name']))

    boards = [
        {'title': '스피드 빌더', 'sub': '빠르게, 그리고 끝까지 집중',
         'rule': '이달 로봇 2개 이상 완성한 학생 중 (제작속도 점수 + 집중력) ÷ 2 가 높은 순', 'icon': 'bi-lightning-charge-fill', 'color': 'warning', 'unit': '점',
         'items': stats.top(rows, 'speedfocus', stats.MIN_BUILDS)},
        {'title': '모범 엔지니어', 'sub': '바른 태도 + 부품 정리의 달인',
         'rule': '이달 2개 이상 완성하고 태도·부품 관리 별점이 기록된 학생 중 두 별점 평균이 높은 순', 'icon': 'bi-person-gear', 'color': 'info', 'unit': '점',
         'items': stats.top(rows, 'manner', stats.MIN_BUILDS)},
        {'title': '완벽 조립왕', 'sub': '조립이 가장 정확한 학생',
         'rule': '이달 로봇 2개 이상 완성한 학생 중 정확도 평균이 높은 순', 'icon': 'bi-gem', 'color': 'success', 'unit': '점',
         'items': stats.top(rows, 'accuracy', stats.MIN_BUILDS)},
        {'title': '튜닝 마스터', 'sub': '업그레이드를 가장 많이 한 학생',
         'rule': '이달 1개 이상 완성한 학생 중 업그레이드 별 합계가 많은 순', 'icon': 'bi-wrench-adjustable', 'color': 'primary', 'unit': '점',
         'items': stats.top(rows, 'upgrade')},
    ]
    return render(request, 'kitprogress/ranking.html', {
        'institutions': institutions, 'chosen': chosen, 'month': month,
        'boards': boards, 'rows': rows, 'min_builds': stats.MIN_BUILDS,
    })


def _save_photos(request, robot, stage):
    """로봇별로 고른 사진 + 파일 이름의 번호(또는 로봇 이름)로 맞추는 여러 장 올리기"""
    names = dict(services.model_map().get((robot, stage), []))
    uploads, unmatched = {}, []
    for upload in request.FILES.getlist('bulk'):
        stem = upload.name.rsplit('.', 1)[0].strip()
        digits = re.match(r'\d+', stem)
        number = next((n for n, name in names.items() if name == stem), int(digits.group()) if digits else None)
        if number in names:
            uploads[number] = upload
        else:
            unmatched.append(upload.name)

    removed = 0
    for number, name in names.items():
        if request.POST.get(f'remove_{number}'):
            services.delete_image(robot, stage, name)
            removed += 1
        if f'photo_{number}' in request.FILES:
            uploads[number] = request.FILES[f'photo_{number}']

    saved = 0
    for number, upload in uploads.items():
        if services.save_image(robot, stage, names[number], upload):
            saved += 1
        else:
            unmatched.append(upload.name)
    messages.success(request, f"{KIT_NAMES[robot]} {stage} 사진 {saved}장 저장, {removed}장 삭제했습니다.")
    if unmatched:
        messages.warning(request, f"저장하지 못한 파일: {', '.join(unmatched[:10])} "
                                  "(그림 파일인지, 이름이 로봇 번호로 시작하는지 확인해주세요)")


@staff_member_required
def curriculum(request):
    """교구·단계별 로봇 이름·사진 등록 (관리자)"""
    stages = services.stage_map()
    robot = request.POST.get('robot') or request.GET.get('robot') or 'connect'
    if robot not in stages:
        robot = 'connect'

    if request.method == 'POST':
        stage = request.POST.get('stage', '').strip()[:30]
        if stage and request.POST.get('action') == 'photos':
            _save_photos(request, robot, stage)
        elif stage:
            names = [line.strip()[:80] for line in request.POST.get('names', '').splitlines() if line.strip()][:200]
            old_names = [name for _, name in services.model_map().get((robot, stage), [])]
            with transaction.atomic():
                services.rename_images(robot, stage, old_names, names)
                KitModel.objects.filter(robot=robot, stage=stage).delete()
                KitModel.objects.bulk_create(
                    KitModel(robot=robot, stage=stage, number=i, name=name) for i, name in enumerate(names, 1))
            messages.success(request, f"{KIT_NAMES[robot]} {stage} 로봇 {len(names)}개를 저장했습니다.")
        return redirect(f"{reverse('kitprogress:curriculum')}?robot={robot}")

    models = services.model_map()
    images = services.image_map()
    blocks = []
    for stage in stages[robot]:
        robots = [{'number': n, 'name': name, 'image': images.get((robot, stage, name))}
                  for n, name in models.get((robot, stage), [])]
        blocks.append({'stage': stage, 'names': '\n'.join(r['name'] for r in robots), 'robots': robots,
                       'count': len(robots), 'photos': sum(1 for r in robots if r['image'])})
    return render(request, 'kitprogress/curriculum.html', {
        'robot': robot, 'robot_name': KIT_NAMES[robot], 'kit_choices': KIT_CHOICES, 'blocks': blocks,
    })
