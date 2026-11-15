"""Create a complete demo school for trying the panel: classes, teachers, a weekly timetable and a month of records.

It never sends anything: the demo school's SMS is off, so every text is only logged, and parent numbers are fake.
"""
import random
import secrets
from datetime import datetime, time, timedelta

import jdatetime
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from deputy.models import (
    AccessRequest,
    AccountingEntry,
    Announcement,
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    School,
    SchoolAccount,
    SchoolBell,
    SchoolClass,
    SchoolSubject,
    SMSLog,
    SMSSettings,
    Student,
    StudentExit,
    StudentGrade,
    StudentNote,
    TeachingAssignment,
    TimetableSlot,
    weekday_index,
)
from deputy.utils import fa_number, fill_template, jalali

DEMO_CODE = "DEMOSCHOOL"
DEMO_NAME = "مدرسهٔ دموی همیار"
DEPUTY_USERNAME = "demo_deputy"
HISTORY_DAYS = 35
FRIDAY = 6

BELLS = [
    (1, time(8, 0), time(9, 15)),
    (2, time(9, 30), time(10, 45)),
    (3, time(11, 0), time(12, 15)),
    (4, time(12, 30), time(13, 30)),
]
CLASSES = ["هفتم الف", "هفتم ب", "هشتم الف", "هشتم ب", "نهم الف"]
STUDENTS_PER_CLASS = 16
# (first name, last name, subjects with lessons per week)
TEACHERS = [
    ("مریم", "بازیار", [("فارسی", 4), ("عربی", 2)]),
    ("رضا", "احمدی", [("ریاضی", 5)]),
    ("سارا", "کریمی", [("علوم تجربی", 4)]),
    ("حسین", "موسوی", [("زبان انگلیسی", 3)]),
    ("زهرا", "رحیمی", [("مطالعات اجتماعی", 2)]),
    ("علی", "نوری", [("پیام‌های آسمان", 1)]),
    ("نرگس", "صادقی", [("فرهنگ و هنر", 1), ("کار و فناوری", 1)]),
    ("امید", "جعفری", [("ورزش", 1)]),
]
FIRST_NAMES = [
    "آرش", "نیما", "هادی", "سینا", "امیر", "رضا", "مهدی", "علی", "پارسا", "کیان", "بردیا", "سهیل", "طاها", "یاسین",
    "محمد", "حسام", "دانیال", "آرین", "شایان", "مبین",
]
LAST_NAMES = [
    "رضایی", "کاظمی", "توکلی", "محمدی", "حسینی", "کریمی", "نوری", "صادقی", "احمدی", "بهرامی", "شریفی", "اکبری",
    "قاسمی", "مرادی", "یوسفی", "جعفری", "طاهری", "زارعی", "رستمی", "فلاحی",
]


class Command(BaseCommand):
    help = "Create a demo school with classes, teachers, a timetable, grades and a month of attendance."

    def add_arguments(self, parser):
        parser.add_argument("--password", help="Password for all demo accounts; a random one is printed when omitted.")
        parser.add_argument("--reset", action="store_true", help="Delete the existing demo school first.")

    def handle(self, *args, password, reset, **options):
        existing = School.objects.filter(code=DEMO_CODE).first()
        if existing and not reset:
            raise CommandError("مدرسهٔ دمو از قبل وجود دارد؛ برای ساخت دوباره --reset را بزنید.")
        password = password or secrets.token_urlsafe(9)
        self.random = random.Random(1405)
        self.texted_today = set()
        self.today = timezone.localdate()
        with transaction.atomic():
            if existing:
                self._delete(existing)
            self._build(password)
        self.stdout.write(self.style.SUCCESS(f"{DEMO_NAME} ساخته شد."))
        self.stdout.write(f"معاون: {DEPUTY_USERNAME}")
        self.stdout.write(f"دبیرها: demo_teacher1 تا demo_teacher{len(TEACHERS)}")
        self.stdout.write(f"رمز همهٔ حساب‌ها: {password}")

    def _delete(self, school):
        users = list(get_user_model().objects.filter(school_account__school=school))
        Attendance.objects.filter(school=school).delete()
        AttendanceSubmission.objects.filter(school=school).delete()
        Student.objects.filter(school=school).delete()  # classes protect their students
        school.delete()
        for user in users:
            user.delete()

    def _user(self, username, first_name, last_name, password):
        users = get_user_model().objects
        if users.filter(username=username).exists():
            raise CommandError(f"نام کاربری {username} قبلاً استفاده شده است.")
        return users.create_user(username=username, password=password, first_name=first_name, last_name=last_name)

    def _build(self, password):
        school = School.objects.create(
            name=DEMO_NAME, code=DEMO_CODE, approval_status=School.APPROVED, is_active=True, uses_platform_sms=False,
        )
        # As old as its made-up history, so the two-week parent report has a finished period to show.
        School.objects.filter(pk=school.pk).update(created_at=timezone.now() - timedelta(days=HISTORY_DAYS))
        school.refresh_from_db()
        self.school = school
        self.settings = SMSSettings.get(school)
        self.deputy = SchoolAccount.objects.create(
            user=self._user(DEPUTY_USERNAME, "پریسا", "مرادی", password), school=school, role=SchoolAccount.DEPUTY,
        )
        self.bells = [SchoolBell.objects.create(school=school, number=n, start_time=s, end_time=e) for n, s, e in BELLS]
        self.classes = [SchoolClass.objects.create(school=school, name=name, order=i) for i, name in enumerate(CLASSES)]
        self._make_students()
        self._make_teachers(password)
        self._make_timetable()
        for days_ago in range(HISTORY_DAYS, 0, -1):
            self._past_day(self.today - timedelta(days=days_ago))
        self._today()
        self._grades()
        self._accounting()

    def _make_students(self):
        self.students = {}
        number = 0
        for klass in self.classes:
            names = self.random.sample([(f, l) for f in FIRST_NAMES for l in LAST_NAMES], STUDENTS_PER_CLASS)
            rows = []
            for first, last in names:
                number += 1
                rows.append(Student.objects.create(
                    school=self.school, school_class=klass, first_name=first, last_name=last,
                    parent_mobile=f"0900{number:07d}",
                ))
            self.students[klass.pk] = rows
        # Two brothers in different classes share a parent, for the family debt text.
        Student.objects.filter(pk=self.students[self.classes[1].pk][0].pk).update(
            parent_mobile=self.students[self.classes[0].pk][0].parent_mobile,
            last_name=self.students[self.classes[0].pk][0].last_name,
        )
        for klass in self.classes:
            self.students[klass.pk] = list(Student.objects.filter(school_class=klass).order_by("pk"))
        # A few students who are often away, so the "most absent" list means something.
        self.often_away = {klass.pk: self.students[klass.pk][3:5] for klass in self.classes}

    def _make_teachers(self, password):
        self.teachers = []
        self.assignments = {}
        self.weekly = {}
        for index, (first, last, subjects) in enumerate(TEACHERS, 1):
            account = SchoolAccount.objects.create(
                user=self._user(f"demo_teacher{index}", first, last, password),
                school=self.school, role=SchoolAccount.TEACHER, mobile=f"090000002{index:02d}",
            )
            self.teachers.append(account)
            for name, per_week in subjects:
                subject = SchoolSubject.objects.create(school=self.school, name=name)
                self.weekly[subject.pk] = per_week
                for klass in self.classes:
                    assignment = TeachingAssignment.objects.create(school_account=account, school_class=klass, subject=subject)
                    self.assignments[(klass.pk, subject.pk)] = assignment

    def _make_timetable(self):
        """Fill each class's week without ever putting a teacher in two classes at once."""
        busy = set()
        self.slots = {}
        for klass in self.classes:
            remaining = {
                assignment: self.weekly[subject_id]
                for (class_id, subject_id), assignment in self.assignments.items() if class_id == klass.pk
            }
            for weekday in range(6):
                today_subjects = set()
                for bell in self.bells:
                    free = [a for a, left in remaining.items() if left and (a.school_account_id, weekday, bell.pk) not in busy]
                    if not free:
                        continue
                    free.sort(key=lambda a: (a.subject_id in today_subjects, -remaining[a], a.pk))
                    assignment = free[0]
                    remaining[assignment] -= 1
                    today_subjects.add(assignment.subject_id)
                    busy.add((assignment.school_account_id, weekday, bell.pk))
                    self.slots[(klass.pk, weekday, bell.pk)] = TimetableSlot.objects.create(
                        assignment=assignment, bell=bell, weekday=weekday,
                    )

    def _sheet(self, klass, day, bell, slot, absent=(), late=(), approved=True):
        sheet = AttendanceSubmission.objects.create(
            school=self.school, school_class=klass, teacher_id=slot.teacher_id, date=day, bell=bell,
            status=AttendanceSubmission.APPROVED if approved else AttendanceSubmission.PENDING,
            approved_by=self.deputy.user if approved else None,
            approved_at=timezone.now() if approved else None,
        )
        records = []
        for student, status in [*((s, Attendance.ABSENT) for s in absent), *((s, Attendance.LATE) for s in late)]:
            records.append(Attendance.objects.create(
                school=self.school, student=student, submission=sheet, approved=approved, date=day, bell=bell, status=status,
            ))
        # As if the teacher saved the sheet a quarter of an hour into the bell.
        saved_at = timezone.make_aware(datetime.combine(day, bell.start_time) + timedelta(minutes=15))
        Attendance.objects.filter(submission=sheet).update(created_at=saved_at)
        for record in records:
            record.created_at = saved_at
        return records

    def _past_day(self, day):
        weekday = weekday_index(day)
        if weekday == FRIDAY:
            return
        for klass in self.classes:
            pupils = self.students[klass.pk]
            away_all_day = [s for s in self.often_away[klass.pk] if self.random.random() < 0.18]
            if self.random.random() < 0.25:
                away_all_day.append(self.random.choice(pupils))
            for bell in self.bells:
                slot = self.slots.get((klass.pk, weekday, bell.pk))
                if not slot:
                    continue
                absent = {*away_all_day}
                if self.random.random() < 0.2:
                    absent.add(self.random.choice(pupils))
                late = set()
                if bell.number == 1 and self.random.random() < 0.5:
                    late.add(self.random.choice(pupils))
                self._sheet(klass, day, bell, slot, absent, late - absent)

    def _today(self):
        """A school day in progress: two bells final, the third partly waiting for approval."""
        day = self.today
        weekday = weekday_index(day)
        if weekday == FRIDAY:
            return
        first, second, third = self.bells[:3]
        for index, klass in enumerate(self.classes):
            pupils = self.students[klass.pk]
            # One class has a bad day, and one student is missing from bell after bell.
            absent = {0: pupils[:2], 1: pupils[2:3], 2: pupils[4:9], 3: [], 4: pupils[6:8]}[index]
            late = {0: pupils[5:6], 1: [], 2: pupils[10:11], 3: pupils[7:9], 4: []}[index]
            for bell in (first, second):
                slot = self.slots.get((klass.pk, weekday, bell.pk))
                if slot:
                    sheet_late = late if bell == first else []
                    # Two students of one class came to the first bell and then disappeared.
                    extra = pupils[12:14] if index == 3 and bell == second else []
                    for record in self._sheet(klass, day, bell, slot, [*absent, *extra], sheet_late):
                        self._log_sms(record)
            slot = self.slots.get((klass.pk, weekday, third.pk))
            if slot and index <= 1:
                self._sheet(klass, day, third, slot, pupils[:1], [], approved=False)
            elif slot and index == 2:
                for record in self._sheet(klass, day, third, slot, absent[:3], []):
                    self._log_sms(record)
        SMSLog.objects.create(
            school=self.school, phone="09000000000", message="پیامک نمونهٔ ناموفق", kind="absent", status="failed",
            provider="mock", error="شماره در پنل پیامکی پذیرفته نشد.",
        )
        for klass, index, at, reason in ((self.classes[1], 8, time(10, 50), "مراجعه به پزشک"), (self.classes[4], 9, time(11, 40), "درخواست ولی")):
            student = self.students[klass.pk][index]
            record = StudentExit.objects.create(
                school=self.school, student=student, date=day, time=at, reason=reason, created_by=self.deputy.user,
            )
            text = fill_template(
                self.settings.exit_template, name=student.full_name, klass=klass.name, date=jalali(day),
                time=fa_number(at.strftime("%H:%M")), reason=reason,
            )
            SMSLog.objects.create(
                school=self.school, phone=student.parent_mobile, message=text, kind="exit", status="simulated",
                provider="mock", student=student, student_exit=record,
            )
        for student, text in (
            (self.students[self.classes[0].pk][6], "در زنگ تفریح با هم‌کلاسی درگیر شد؛ با ولی تماس گرفته شود."),
            (self.students[self.classes[2].pk][11], "با تلفن همراه سر کلاس بود و گوشی تا پایان روز نزد معاونت ماند."),
        ):
            StudentNote.objects.create(school=self.school, student=student, date=day, text=text, created_by=self.deputy.user)
        StudentNote.objects.create(
            school=self.school, student=self.students[self.classes[1].pk][5], date=day - timedelta(days=4),
            text="بدون اجازه کلاس را ترک کرد.", created_by=self.deputy.user,
        )
        AccessRequest.objects.create(
            school=self.school, teacher=self.teachers[1], school_class=self.classes[0],
            reason="اصلاح نمرهٔ آزمون آبان که اشتباه وارد شده بود.",
        )
        SMSSettings.objects.filter(school=self.school).update(send_principal_report=True, principal_mobile="09000000099")
        Announcement.objects.create(school=self.school, text="جلسهٔ اولیا و مربیان پنجشنبه ساعت ۱۰ در سالن اجتماعات برگزار می‌شود.", recipients=80)

    def _log_sms(self, record):
        """Log the parent's one text of the day, as the real approval would."""
        if record.status != Attendance.ABSENT or record.student_id in self.texted_today:
            return
        self.texted_today.add(record.student_id)
        text = fill_template(
            self.settings.absent_template, name=record.student.full_name, klass=record.student.school_class.name,
            date=jalali(record.date),
        )
        SMSLog.objects.create(
            school=self.school, phone=record.student.parent_mobile, message=text, kind="absent", status="simulated",
            provider="mock", student=record.student, attendance=record,
        )

    def _grades(self):
        for assignment in TeachingAssignment.objects.filter(school_account__school=self.school):
            for title in ("پرسش کلاسی مهر", "آزمون آبان"):
                assessment = GradeAssessment.objects.create(assignment=assignment, title=title)
                StudentGrade.objects.bulk_create([
                    StudentGrade(assessment=assessment, student=student, score=round(self.random.uniform(11, 20) * 4) / 4)
                    for student in self.students[assignment.school_class_id]
                ])

    def _accounting(self):
        now = jdatetime.date.fromgregorian(date=self.today)
        rows = []
        for back in range(12):
            year, month = now.year, now.month - back
            while month < 1:
                month, year = month + 12, year - 1
            day = min(jdatetime.date(year, month, 10).togregorian(), self.today)
            rows.append(AccountingEntry(school=self.school, kind="income", title="کمک اولیا", amount=self.random.randint(30, 80) * 1_000_000, date=day, category="کمک مردمی"))
            for title, category, low, high in (("حقوق نیروهای خدماتی", "حقوق", 25, 35), ("قبض برق و گاز", "قبوض", 5, 12), ("نوشت‌افزار", "آموزشی", 2, 8)):
                rows.append(AccountingEntry(school=self.school, kind="expense", title=title, amount=self.random.randint(low, high) * 1_000_000, date=day, category=category))
        AccountingEntry.objects.bulk_create(rows)
        for pupils in self.students.values():
            for student in pupils:
                AccountingEntry.objects.create(school=self.school, kind="charge", student=student, title="شهریهٔ مهر", amount=4_500_000, date=self.today - timedelta(days=40))
                paid = self.random.choice([4_500_000, 4_500_000, 3_000_000, 1_500_000, 0])
                if paid:
                    AccountingEntry.objects.create(school=self.school, kind="income", student=student, title="پرداخت شهریه", amount=paid, date=self.today - timedelta(days=self.random.randint(0, 25)), category="شهریه")
