"""월간 제작속도·정확도·태도·부품 관리·업그레이드·집중력 계산

- 수업 횟수: 그달에 같은 학교·같은 부에서 수업시작을 누른 날짜 수
  (수업시작 기능이 생기기 전 기록은 완성 체크가 있던 날짜로 센다)
- 결석으로 체크한 날은 그 학생의 수업 횟수에서 뺀다
- 제작속도: 완성 로봇 수 ÷ 수업 횟수 (그달에 처음 시작한 학생은 시작한 날부터)
- 태도·부품 관리: 그달 완성 기록의 별점 평균 (별점이 없는 이전 기록은 뺀다)
- 번개 메이커 점수: (속도 점수 + 집중력) ÷ 2, 모범 엔지니어 점수: (태도 + 부품 관리) ÷ 2
- 집중력: 정확도 60% + 속도 40% (속도는 수업 1회당 1개면 80점, 1.25개 이상이면 100점)
"""
from collections import defaultdict
from datetime import date

from .models import Absence, ClassSession, RobotBuild

MIN_BUILDS = 2  # 속도·정확도·태도·부품 관리·집중력 순위에 들어가려면 필요한 완성 수


def _avg(values):
    values = [v for v in values if v]
    return round(sum(values) / len(values), 1) if values else 0


def month_range(value, today):
    """'2026-12' → (그달 1일, 다음 달 1일, '2026-12'). 값이 이상하면 이번 달."""
    try:
        year, month = (int(x) for x in value.split('-'))
        first = date(year, month, 1)
        if not 2000 <= year <= 2100:
            raise ValueError
    except (ValueError, AttributeError):
        first = date(today.year, today.month, 1)
    after = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return first, after, first.strftime('%Y-%m')


def _who(build):
    if build.student_id:
        return build.student_id
    return (build.institution_id, build.student_name, build.grade, build.class_name)


def monthly_stats(institution_ids, first, after):
    """그달 완성 기록이 있는 학생별 통계 목록"""
    builds = list(RobotBuild.objects.filter(institution_id__in=institution_ids, built_on__gte=first, built_on__lt=after, past=False)
                  .select_related('institution', 'student__division'))
    class_days = defaultdict(set)
    by_student = defaultdict(list)
    for b in builds:
        class_days[(b.institution_id, b.division)].add(b.built_on)
        by_student[_who(b)].append(b)
    for c in ClassSession.objects.filter(institution_id__in=institution_ids, date__gte=first, date__lt=after):
        class_days[(c.institution_id, c.division)].add(c.date)
    absent = defaultdict(set)
    for student_id, day in Absence.objects.filter(
            session__institution_id__in=institution_ids, session__date__gte=first, session__date__lt=after
    ).values_list('student_id', 'session__date'):
        absent[student_id].add(day)
    started_before = set()
    for b in RobotBuild.objects.filter(institution_id__in=institution_ids, built_on__lt=first, past=False):
        started_before.add(_who(b))

    rows = []
    for who, items in by_student.items():
        latest = max(items, key=lambda b: (b.built_on, b.id))
        days = set()
        for b in items:
            days |= class_days[(b.institution_id, b.division)]
        if who not in started_before:
            start = min(b.built_on for b in items)
            days = {d for d in days if d >= start}
        days -= absent.get(latest.student_id, set()) - {b.built_on for b in items}
        count = len(items)
        rate = count / max(len(days), 1)
        accuracy = sum(b.accuracy for b in items) / count
        speed_score = min(100, round(rate * 80))
        attitude, parts_care = _avg(b.attitude for b in items), _avg(b.parts_care for b in items)
        manner = round(sum(v for v in (attitude, parts_care) if v) / max(1, sum(1 for v in (attitude, parts_care) if v)), 1)
        focus = round(accuracy / 5 * 60 + speed_score * 0.4)
        rows.append({
            'student_id': latest.student_id,
            'name': latest.student_name,
            'grade': latest.grade,
            'class_name': latest.class_name,
            'division': latest.student.division.division if latest.student else latest.division,
            'institution': latest.institution,
            'count': count,
            'class_days': len(days),
            'rate': round(rate, 2),
            'accuracy': round(accuracy, 1),
            'attitude': attitude,
            'parts_care': parts_care,
            'manner': manner,
            'speedfocus': round((speed_score + focus) / 2),
            'upgrade': sum(b.upgrade for b in items),
            'focus': focus,
        })
    return rows


def top(rows, key, min_builds=1, limit=3):
    """상위 limit위까지 (동점은 같은 순위로 함께 표시)"""
    pool = [r for r in rows if r['count'] >= min_builds and r[key] > 0]
    pool.sort(key=lambda r: (-r[key], -r['count'], r['name']))
    out, rank = [], 0
    for i, r in enumerate(pool, 1):
        if not out or r[key] != out[-1]['value']:
            if i > limit:
                break
            rank = i
        out.append({'rank': rank, 'value': r[key], 'row': r})
    return out
