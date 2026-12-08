"""What is happening in a school on one day: the board of classes and bells, and what needs a look.

The deputy's dashboard and the teacher's day are both built from here.
"""
from collections import Counter, defaultdict
from datetime import time, timedelta

from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from .models import (
    AccountingEntry,
    Announcement,
    Attendance,
    AttendanceSubmission,
    SchoolClass,
    SMSLog,
    StudentExit,
    StudentNote,
    TimetableSlot,
    WEEKDAY_CHOICES,
    weekday_index,
)
from .utils import fa_number, jalali, jalali_display
from .substitutions import effective_teacher_slots
from .substitution_models import TeacherSubstitution

ALERT_BELOW_RATE = 85
GOOD_RATE = 92
MAX_LISTED_MISSING = 6
MAX_LISTED_MIDDAY = 4
# Validated for colour blindness; the charts also list every name and number beside them.
SHARE_COLORS = ["#0a9a8c", "#2a62b0", "#b0931f", "#8a6fd8", "#2fa4dc", "#d55ea3"]


def default_bell(bells, now):
    """The bell in progress, or the next one; after the last bell, the last one."""
    for bell in bells:
        if now < bell.end_time:
            return bell
    return bells[-1]


def _timing(bell, day, today, now):
    if day > today:
        return "upcoming"
    if day < today or bell is None or now >= bell.end_time:
        return "past"
    return "current" if now >= bell.start_time else "upcoming"


def _ring(rate):
    """How a circular attendance gauge draws this percentage."""
    if rate is None:
        return {"ring_dash": "0 100", "ring_tone": "none"}
    tone = "good" if rate >= GOOD_RATE else ("warn" if rate >= ALERT_BELOW_RATE else "bad")
    return {"ring_dash": f"{rate} {100 - rate}", "ring_tone": tone}


def sheet_url(klass_id, day, bell):
    url = f"{reverse('attendance')}?class={klass_id}&date={jalali(day)}"
    return f"{url}&bell={bell.pk}" if bell else url


def _join_numbers(numbers):
    numbers = [fa_number(number) for number in numbers]
    return " و ".join(filter(None, ["، ".join(numbers[:-1]), numbers[-1]]))


def _board(school, day, today, now):
    bells = list(school.bells.all())
    classes = list(SchoolClass.objects.filter(school=school).annotate(
        size=Count("students", filter=Q(students__is_active=True)),
    ))
    slots = {
        (slot.school_class_id, slot.bell_id): slot
        for slot in TimetableSlot.objects.filter(
            school_class__school=school, weekday=weekday_index(day),
        ).select_related("assignment__subject", "teacher__user", "bell")
    }
    sheets = {
        (sheet.school_class_id, sheet.bell_id): sheet
        for sheet in AttendanceSubmission.objects.filter(school=school, date=day)
    }
    records = list(Attendance.objects.filter(school=school, date=day).select_related("student__school_class", "bell"))
    tally = defaultdict(lambda: {"absent": 0, "late": 0})
    for record in records:
        key = (record.student.school_class_id, record.bell_id, record.approved)
        tally[key][record.status] += 1
    # Records from before the school defined its bells have no bell of their own.
    columns = [*bells, None] if bells and any(record.bell_id is None for record in records) else (bells or [None])

    def cell(klass, bell):
        bell_id = bell.pk if bell else None
        sheet, slot = sheets.get((klass.pk, bell_id)), slots.get((klass.pk, bell_id))
        final = tally[(klass.pk, bell_id, True)]
        waiting = tally[(klass.pk, bell_id, False)]
        timing = _timing(bell, day, today, now)
        info = {
            "url": sheet_url(klass.pk, day, bell), "bell": bell, "absent": final["absent"], "late": final["late"],
            "subject": slot.assignment.subject.name if slot else "",
            "teacher": (slot.teacher.user.get_full_name() or slot.teacher.user.username) if slot else "",
            "klass": klass,
        }
        if (sheet and sheet.status == AttendanceSubmission.APPROVED) or final["absent"] or final["late"]:
            return {**info, "state": "done"}
        if sheet and sheet.status == AttendanceSubmission.PENDING:
            return {**info, "state": "pending", "absent": waiting["absent"], "late": waiting["late"]}
        if sheet:
            return {**info, "state": "returned"}
        if slot:
            return {**info, "state": {"past": "missing", "current": "now", "upcoming": "upcoming"}[timing]}
        return {**info, "state": "free" if bell else "none"}

    rows = []
    for klass in classes:
        cells = [cell(klass, bell) for bell in columns]
        done = [c for c in cells if c["state"] == "done"]
        rate = None
        if done and klass.size:
            rate = round(100 * (1 - sum(c["absent"] for c in done) / (klass.size * len(done))))
        rows.append({"klass": klass, "cells": cells, "rate": rate})

    first_bell = {}
    for (class_id, bell_id), slot in slots.items():
        number = slot.bell.number
        first_bell[class_id] = min(first_bell.get(class_id, number), number)
    return {
        "bells": bells, "columns": columns, "rows": rows, "records": records, "has_bells": bool(bells),
        "first_bell": first_bell,
    }


def _share(pairs):
    """Label and count pairs as slices of a donut; beyond six, the smallest fold into one slice.

    Colours follow the position in the school's own order, so a bell keeps its colour on every chart.
    """
    if len(pairs) > len(SHARE_COLORS):
        keep = sorted(sorted(pairs, key=lambda pair: -pair[1])[:len(SHARE_COLORS) - 1], key=pairs.index)
        pairs = [*keep, ("سایر", sum(pair[1] for pair in pairs if pair not in keep))]
    total = sum(pair[1] for pair in pairs)
    return {
        "total": total,
        "slices": [
            {"label": label, "n": n, "pct": round(100 * n / total), "color": SHARE_COLORS[index]}
            for index, (label, n) in enumerate(pairs) if n
        ],
    }


def _board_chart(board):
    """Absences per class as columns split by bell; a part of a column opens that bell's sheet."""
    rows, columns = board["rows"], board["columns"]
    last = len(SHARE_COLORS) - 1
    groups = [[index] for index in range(len(columns))]
    if len(groups) > len(SHARE_COLORS):  # the colours never repeat, so the last bells share one
        groups = [*groups[:last], list(range(last, len(columns)))]

    def absent(cell):
        return cell["absent"] if cell["state"] == "done" else 0

    series = []
    for position, indexes in enumerate(groups):
        bell = columns[indexes[0]]
        series.append({
            "label": ("زنگ‌های بعدی" if len(indexes) > 1 else (str(bell) if bell else "کل روز")),
            "color": SHARE_COLORS[position],
            "data": [sum(absent(row["cells"][index]) for index in indexes) for row in rows],
            "urls": [row["cells"][indexes[0]]["url"] for row in rows],
        })
    totals = [sum(absent(cell) for cell in row["cells"]) for row in rows]
    return {
        "labels": [row["klass"].name for row in rows],
        "rates": [row["rate"] for row in rows],
        "totals": [total if any(c["state"] == "done" for c in row["cells"]) else None for total, row in zip(totals, rows)],
        "series": series,
        "has_absences": any(totals),
        "has_final": any(c["state"] == "done" for row in rows for c in row["cells"]),
    }


def _trend(school, day, today, board):
    last = min(day, today)
    start = last - timedelta(days=6)
    days = [start + timedelta(days=i) for i in range(7)]
    counts = {d: {Attendance.ABSENT: 0, Attendance.LATE: 0} for d in days}
    period = Attendance.objects.filter(school=school, approved=True, date__range=(start, last))
    for record_date, status, n in period.values_list("date", "status").annotate(n=Count("id")):
        counts[record_date][status] = n

    sizes = {row["klass"].pk: row["klass"].size for row in board["rows"]}
    expected = defaultdict(int)
    sheets = AttendanceSubmission.objects.filter(
        school=school, status=AttendanceSubmission.APPROVED, date__range=(start, last),
    ).values_list("school_class_id", "date")
    for class_id, sheet_date in sheets:
        expected[sheet_date] += sizes.get(class_id, 0)
    students = sum(sizes.values())

    rings = []
    for d in days:
        absent = counts[d][Attendance.ABSENT]
        rate = None
        if expected[d]:
            rate = max(round(100 * (1 - absent / expected[d])), 0)
        elif not board["has_bells"] and students and (absent or counts[d][Attendance.LATE]):
            rate = max(round(100 * (1 - absent / students)), 0)
        rings.append({"weekday": jalali(d, "%A"), "date": jalali(d), "rate": rate, "absent": absent, "is_day": d == day, **_ring(rate)})

    by_class = Counter(period.filter(status=Attendance.ABSENT).values_list("student__school_class_id", flat=True))
    by_bell = Counter(period.filter(status=Attendance.ABSENT, bell__isnull=False).values_list("bell_id", flat=True))
    return {
        "days": [jalali(d, "%m/%d") for d in days],
        "day_vals": [counts[d][Attendance.ABSENT] for d in days],
        "week_abs": [counts[d][Attendance.ABSENT] for d in days],
        "week_late": [counts[d][Attendance.LATE] for d in days],
        "rings": rings,
        "class_share": _share([(row["klass"].name, by_class[row["klass"].pk]) for row in board["rows"]]),
        "bell_share": _share([(str(bell), by_bell[bell.pk]) for bell in board["bells"]]),
    }


def teachers_now(school, day, now):
    """Where each teacher is in the bell in progress, or the next bell between lessons."""
    bells = list(school.bells.all())
    slots = list(TimetableSlot.objects.filter(school_class__school=school, weekday=weekday_index(day)).select_related(
        "assignment__subject", "school_class", "teacher__user", "bell",
    ))
    if not bells or not slots:
        return None
    current = next((bell for bell in bells if bell.start_time <= now < bell.end_time), None)
    upcoming = next((bell for bell in bells if bell.start_time > now), None)
    if current:
        shown, caption = current, f"الان {current}، {current.time_range}"
    elif upcoming:
        shown, caption = upcoming, f"{upcoming} ساعت {fa_number(f'{upcoming.start_time:%H:%M}')} شروع می‌شود"
    else:
        shown, caption = bells[-1], "زنگ‌های امروز تمام شده؛ جای دبیرها در زنگ آخر"
    following = next((bell for bell in bells if bell.number > shown.number), None)
    replacements = {
        row.slot_id: row.substitute for row in TeacherSubstitution.objects.filter(
            slot_id__in=[slot.pk for slot in slots], date=day, substitute__school=school,
            substitute__is_active=True, substitute__user__is_active=True,
        ).select_related("substitute__user")
    }
    by_key = {(replacements.get(slot.pk, slot.teacher).pk, slot.bell_id): slot for slot in slots}
    teachers = {replacements.get(slot.pk, slot.teacher).pk: replacements.get(slot.pk, slot.teacher) for slot in slots}
    rows = []
    for teacher_id, teacher in teachers.items():
        name = teacher.user.get_full_name() or teacher.user.username
        rows.append({
            "name": name,
            "shown": by_key.get((teacher_id, shown.pk)),
            "next": by_key.get((teacher_id, following.pk)) if following else None,
        })
    rows.sort(key=lambda row: (row["shown"] is None, row["shown"].school_class.order if row["shown"] else 0, row["name"]))
    return {"caption": caption, "shown_bell": shown, "next_bell": following, "rows": rows}


def _absent_students(records):
    """Who was absent or late that day, the most missed bells first."""
    students = {}
    for record in records:
        if not record.approved:
            continue
        row = students.setdefault(record.student_id, {"student": record.student, "absent": [], "late": []})
        row[record.status].append(record.bell.number if record.bell else None)
    rows = []
    for row in students.values():
        rows.append({**row, "absent_bells": _join_numbers(sorted(n for n in row["absent"] if n)) if any(row["absent"]) else "",
                     "late_bells": _join_numbers(sorted(n for n in row["late"] if n)) if any(row["late"]) else ""})
    rows.sort(key=lambda r: (-len(r["absent"]), -len(r["late"]), r["student"].last_name))
    return rows


def _midday_absences(board, absent_rows, exited):
    """Students present at their class's first bell who were missing later, with no exit recorded."""
    if not board["has_bells"]:
        return []
    fallback = board["bells"][0].number
    final_first = set()
    for row in board["rows"]:
        first = board["first_bell"].get(row["klass"].pk, fallback)
        if any(c["state"] == "done" and c["bell"] and c["bell"].number == first for c in row["cells"]):
            final_first.add(row["klass"].pk)
    found = []
    for row in absent_rows:
        student = row["student"]
        first = board["first_bell"].get(student.school_class_id, fallback)
        numbers = [n for n in row["absent"] if n]
        if numbers and first not in numbers and student.school_class_id in final_first and student.pk not in exited:
            found.append(row)
    return found


def _attention(board, absent_rows, midday, failed_sms):
    cells = [cell for row in board["rows"] for cell in row["cells"]]
    items = []
    pending = sum(cell["state"] == "pending" for cell in cells)
    if pending:
        items.append({
            "tone": "pending", "title": f"{fa_number(pending)} برگه منتظر تأیید شماست",
            "meta": "پیامک غیبت‌ها بعد از تأیید فرستاده می‌شود.", "url": reverse("attendance_approvals"),
        })
    missing = [cell for cell in cells if cell["state"] == "missing"]
    for cell in missing[:MAX_LISTED_MISSING]:
        items.append({
            "tone": "missing",
            "title": f"زنگ {fa_number(cell['bell'].number)} {cell['klass'].name} ثبت نشده",
            "meta": "، ".join(filter(None, [cell["subject"], cell["teacher"]])),
            "url": cell["url"],
        })
    if len(missing) > MAX_LISTED_MISSING:
        items.append({"tone": "missing", "title": f"و {fa_number(len(missing) - MAX_LISTED_MISSING)} برگهٔ ثبت‌نشدهٔ دیگر", "meta": "", "url": ""})
    for row in midday[:MAX_LISTED_MIDDAY]:
        student = row["student"]
        items.append({
            "tone": "repeat",
            "title": f"{student.full_name} بعد از زنگ اول نبوده",
            "meta": f"{student.school_class.name}، غایب در زنگ {row['absent_bells']}",
            "url": f"{reverse('records')}?class={student.school_class_id}",
        })
    if len(midday) > MAX_LISTED_MIDDAY:
        items.append({
            "tone": "repeat", "title": f"و {fa_number(len(midday) - MAX_LISTED_MIDDAY)} دانش‌آموز دیگر",
            "meta": "فهرست کامل غایبان در همین بخش است.", "url": "",
        })
    if failed_sms:
        items.append({
            "tone": "failed", "title": f"{fa_number(failed_sms)} پیامک ارسال نشد",
            "meta": "علت هر کدام در گزارش پیامک‌ها آمده است.", "url": reverse("sms"),
        })
    return items, pending, len(missing)


def _feed(school, day, sms_count):
    """The day's events in order; those without a clock time come last."""
    items = [
        {"time": exit_row.time, "kind": "exit", "title": f"خروج {exit_row.student.full_name}",
         "meta": f"{exit_row.student.school_class.name}، {exit_row.reason}"}
        for exit_row in StudentExit.objects.filter(school=school, date=day).select_related("student__school_class")
    ]
    for announcement in Announcement.objects.filter(school=school, created_at__date=day):
        items.append({
            "time": timezone.localtime(announcement.created_at).time(), "kind": "announcement",
            "title": "اطلاعیه برای اولیا", "meta": announcement.text[:90],
        })
    for note in StudentNote.objects.filter(school=school, date=day).select_related("student"):
        created = timezone.localtime(note.created_at)
        items.append({
            "time": created.time() if created.date() == day else time.min, "kind": "note",
            "title": f"یادداشت برای {note.student.full_name}", "meta": note.text[:90],
        })
    items.sort(key=lambda item: item["time"])
    received = school.accounting_entries.filter(date=day, kind=AccountingEntry.INCOME).aggregate(total=Sum("amount"))["total"]
    if sms_count:
        items.append({"time": None, "kind": "sms", "title": f"{fa_number(sms_count)} پیامک برای اولیا", "meta": ""})
    if received:
        items.append({"time": None, "kind": "money", "title": "دریافتی این روز", "meta": "", "amount": received})
    return items


def _verdict(day, today, board, rate, pending, missing, midday, failed):
    is_today = day == today
    has_data = any(cell["state"] == "done" for row in board["rows"] for cell in row["cells"])
    if day > today:
        return {"tone": "idle", "title": "این روز هنوز نرسیده است."}
    if not has_data:
        title = "هنوز برگه‌ای برای امروز تأیید نشده است." if is_today else "برای این روز برگه‌ای ثبت نشده است."
        tone = "watch" if pending or missing else "idle"
        return {"tone": tone, "title": title}
    when = "امروز" if is_today else "در این روز"
    title = f"{when} {fa_number(rate)}٪ دانش‌آموزان سر کلاس بوده‌اند."
    tone = "alert" if rate < ALERT_BELOW_RATE else ("watch" if pending or missing or midday or failed else "good")
    return {"tone": tone, "title": title}


def _hero(rate, late_total, expected):
    """The large gauge of the day: present, late and absent as parts of one circle."""
    if rate is None:
        return {"rate": None, "segments": []}
    late = min(round(100 * late_total / expected), 100 - rate) if expected else 0
    start, segments = 0, []
    for kind, value in (("present", rate), ("late", late), ("absent", 100 - rate - late)):
        if value:
            segments.append({"kind": kind, "value": value, "dash": f"{value} {100 - value}", "offset": -start})
        start += value
    return {"rate": rate, "segments": segments}


def school_day(school, day, today, now):
    """Everything the dashboard shows for one day of a school."""
    board = _board(school, day, today, now)
    records = board["records"]
    absent_rows = _absent_students(records)
    absent = len({r.student_id for r in records if r.approved and r.status == Attendance.ABSENT})
    late = len({r.student_id for r in records if r.approved and r.status == Attendance.LATE})
    absent_total = sum(1 for r in records if r.approved and r.status == Attendance.ABSENT)
    logs = SMSLog.objects.filter(school=school, created_at__date=day)
    failed_sms = logs.filter(status="failed").count()
    sms_count = logs.exclude(status="failed").count()
    exits = StudentExit.objects.filter(school=school, date=day).count()
    exited = set(StudentExit.objects.filter(school=school, date=day).values_list("student_id", flat=True))
    midday = _midday_absences(board, absent_rows, exited)
    attention, pending, missing = _attention(board, absent_rows, midday, failed_sms)

    done_cells = [cell for row in board["rows"] for cell in row["cells"] if cell["state"] == "done"]
    students = sum(row["klass"].size for row in board["rows"])
    if board["has_bells"]:
        expected = sum(cell["klass"].size for cell in done_cells)
        rate = round(100 * (1 - absent_total / expected)) if expected else None
    else:
        rate = round(100 * (1 - absent / max(students, 1)))
        expected = students
    late_total = sum(1 for r in records if r.approved and r.status == Attendance.LATE)
    planned = sum(1 for row in board["rows"] for cell in row["cells"] if cell["state"] != "free")
    return {
        "board": board,
        "board_chart": _board_chart(board),
        "verdict": _verdict(day, today, board, rate, pending, missing, len(midday), failed_sms),
        "teachers_now": teachers_now(school, day, now) if day == today else None,
        "rate": rate,
        "absent": absent,
        "absent_total": absent_total,
        "late": late,
        "exits": exits,
        "done_sheets": len(done_cells),
        "planned_sheets": planned,
        "pending_sheets": pending,
        "attention": attention,
        "missing_sheets": missing,
        "midday_students": len(midday),
        "failed_sms": failed_sms,
        "feed": _feed(school, day, sms_count),
        "absent_rows": absent_rows,
        "trend": _trend(school, day, today, board),
        "hero": _hero(rate, late_total, expected),
        "students": students,
    }


def week_grid(slots, bells, show):
    """A weekly table of slots as rows of days; `show` turns a slot into the text of its cell."""
    by_key = {(slot.weekday, slot.bell_id): slot for slot in slots}
    return [
        {"label": label, "cells": [show(by_key[(weekday, bell.pk)]) if (weekday, bell.pk) in by_key else "" for bell in bells]}
        for weekday, label in WEEKDAY_CHOICES
    ]


def teacher_day(account, school, day, today, now):
    """A teacher's lessons on one day with the state of each sheet."""
    bells = list(school.bells.all())
    slots = list(
        effective_teacher_slots(account, day).select_related("assignment__subject", "school_class", "bell")
    )
    sheets = {
        (sheet.school_class_id, sheet.bell_id): sheet
        for sheet in AttendanceSubmission.objects.filter(school=school, date=day, bell__isnull=False)
    }
    lessons = []
    for slot in slots:
        sheet = sheets.get((slot.school_class_id, slot.bell_id))
        lessons.append({
            "slot": slot,
            "timing": _timing(slot.bell, day, today, now),
            "sheet": sheet,
            "url": f"{reverse('teacher_attendance')}?class={slot.school_class_id}&date={jalali(day)}&bell={slot.bell_id}",
        })
    week_slots = TimetableSlot.objects.filter(teacher=account).select_related("assignment__subject", "school_class")
    week = week_grid(week_slots, bells, lambda slot: f"{slot.school_class.name}، {slot.assignment.subject.name}")
    return {"bells": bells, "lessons": lessons, "week": week, "can_record": day <= today}


def principal_report_text(school, day, now):
    """A short daily text for the principal about the school's day so far."""
    data = school_day(school, day, day, now)
    chart = data["board_chart"]
    worst = max(zip(chart["totals"], chart["labels"]), key=lambda pair: pair[0] or 0, default=(None, ""))
    rate = f"{fa_number(data['rate'])}٪" if data["rate"] is not None else "—"
    lines = [
        f"گزارش {school.name[:40]}",
        jalali_display(day, include_weekday=True),
        f"حضور {rate}، غایب {fa_number(data['absent'])}، تأخیر {fa_number(data['late'])}",
        f"خروج {fa_number(data['exits'])}، یادداشت انضباطی {fa_number(StudentNote.objects.filter(school=school, date=day).count())}",
    ]
    if data["missing_sheets"] or data["pending_sheets"]:
        lines.append(f"برگهٔ ثبت‌نشده {fa_number(data['missing_sheets'])}، منتظر تأیید {fa_number(data['pending_sheets'])}")
    if worst[0]:
        lines.append(f"بیشترین غیبت: {worst[1]} ({fa_number(worst[0])})")
    lines.append("همیار مدرسه")
    return "\n".join(lines)
