"""Two-week progress reports: a short text per student for the parent, sent after the deputy approves."""

from collections import Counter, defaultdict
from datetime import date, timedelta

from django.db.models import Avg, Count

from .models import (
    Attendance,
    ProgressReport,
    SMSSettings,
    Student,
    StudentExit,
    StudentGrade,
    StudentNote,
)
from .utils import fa_number, fill_template, jalali, score_text

PERIOD = timedelta(days=14)
# Periods run Saturday to the second Friday, counted from this Saturday at the start of the 1405 school year.
ANCHOR = date(2026, 9, 19)
PROGRESS_PLACEHOLDERS = ("name", "klass", "start", "end", "summary")


def last_period(today):
    """The latest two-week period that has ended before `today`."""
    passed = (today - ANCHOR).days // PERIOD.days
    start = ANCHOR + PERIOD * (passed - 1)
    return start, start + PERIOD - timedelta(days=1)


def due_report(school, today):
    """The report for the last finished period, made the first time someone asks after it ends.

    An older report the deputy never decided on is set aside; parents get only the latest one.
    """
    if not SMSSettings.get(school).send_progress_report:
        return None
    start, end = last_period(today)
    if school.created_at.date() > end:
        return None
    report, created = ProgressReport.objects.get_or_create(school=school, start_date=start, defaults={"end_date": end})
    if created:
        ProgressReport.objects.filter(
            school=school, status=ProgressReport.PENDING, start_date__lt=start,
        ).update(status=ProgressReport.SKIPPED)
    return report


def student_rows(school, start, end):
    """Each active student's numbers for the period, in class order."""
    days = {"date__gte": start, "date__lte": end}
    absences = Attendance.objects.filter(
        school=school, status=Attendance.ABSENT, approved=True, **days,
    ).values_list("student_id", "date", "bell_id")
    absent_days, absent_bells = defaultdict(set), Counter()
    for student_id, day, bell_id in absences:
        absent_days[student_id].add(day)
        if bell_id:
            absent_bells[student_id] += 1
    lates = Counter(Attendance.objects.filter(
        school=school, status=Attendance.LATE, approved=True, **days,
    ).values_list("student_id", flat=True))
    exits = Counter(StudentExit.objects.filter(school=school, **days).values_list("student_id", flat=True))
    notes = Counter(StudentNote.objects.filter(school=school, **days).values_list("student_id", flat=True))
    grades = {
        row["student_id"]: row
        for row in StudentGrade.objects.filter(
            student__school=school, created_at__date__gte=start, created_at__date__lte=end,
        ).values("student_id").annotate(avg=Avg("score"), count=Count("pk"))
    }
    rows = []
    for student in Student.objects.filter(school=school, is_active=True).select_related("school_class"):
        grade = grades.get(student.pk)
        rows.append({
            "student": student,
            "absent_days": len(absent_days[student.pk]),
            "absent_bells": absent_bells[student.pk],
            "lates": lates[student.pk],
            "exits": exits[student.pk],
            "notes": notes[student.pk],
            "grade_avg": grade["avg"] if grade else None,
            "grade_count": grade["count"] if grade else 0,
        })
    return rows


def summary_text(row):
    """One line such as «غیبت ۲ روز (۵ زنگ)، تأخیر ۱، میانگین ۳ نمره ۱۷٫۵»."""
    parts = []
    if row["absent_days"]:
        bells = f" ({fa_number(row['absent_bells'])} زنگ)" if row["absent_bells"] else ""
        parts.append(f"غیبت {fa_number(row['absent_days'])} روز{bells}")
    else:
        parts.append("بدون غیبت")
    if row["lates"]:
        parts.append(f"تأخیر {fa_number(row['lates'])}")
    if row["exits"]:
        parts.append(f"خروج از مدرسه {fa_number(row['exits'])}")
    if row["notes"]:
        parts.append(f"تذکر انضباطی {fa_number(row['notes'])}")
    if row["grade_count"]:
        avg = score_text(round(row["grade_avg"], 1)).replace(".", "٫")
        parts.append(f"میانگین {fa_number(row['grade_count'])} نمره {fa_number(avg)}")
    return "، ".join(parts)


def message(template, row, start, end):
    student = row["student"]
    return fill_template(
        template, name=student.full_name, klass=student.school_class.name,
        start=jalali(start), end=jalali(end), summary=summary_text(row),
    )
