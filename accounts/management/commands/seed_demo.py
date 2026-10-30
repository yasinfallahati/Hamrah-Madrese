import os

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User, TeacherProfile, StudentProfile
from academics.models import School, SchoolYear, SchoolClass, Subject, Enrollment, TeachingAssignment, TimetableEntry, LessonSession
from attendance.models import Attendance
from gradebook.models import GradeAssessment, Grade
from homework.models import Homework, HomeworkSubmission
from announcements.models import Announcement, AnnouncementRead
from messaging.models import SMSLog


class Command(BaseCommand):
    help = "Create demo data for development only."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            help="Password used for all demo accounts. Can also be set through DEMO_PASSWORD.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data is disabled unless DEBUG=True.")
        if School.objects.exists():
            self.stdout.write(self.style.WARNING("Demo data already exists. Nothing created."))
            return
        demo_password = options.get("password") or os.getenv("DEMO_PASSWORD")
        if not demo_password:
            raise CommandError("Set DEMO_PASSWORD or pass --password to create demo accounts.")

        school = School.objects.create(name="مدرسه نمونه", code="S001", address="تهران")
        school_year = SchoolYear.objects.create(name="1405-1406", start_date="2026-09-01", end_date="2027-06-30", is_active=True, school=school)
        class_a = SchoolClass.objects.create(name="دهم A", school=school, school_year=school_year)
        class_b = SchoolClass.objects.create(name="یازدهم A", school=school, school_year=school_year)
        math = Subject.objects.create(name="ریاضی", school=school, code="MATH")
        physics = Subject.objects.create(name="فیزیک", school=school, code="PHYS")

        deputy = User.objects.create_user(username="deputy_demo", password=demo_password, role=User.ROLE_DEPUTY, account_status=User.ACCOUNT_ACTIVE, is_active=True, school=school)
        teacher1 = User.objects.create_user(username="teacher_math", password=demo_password, role=User.ROLE_TEACHER, account_status=User.ACCOUNT_ACTIVE, is_active=True, school=school)
        teacher2 = User.objects.create_user(username="teacher_phys", password=demo_password, role=User.ROLE_TEACHER, account_status=User.ACCOUNT_ACTIVE, is_active=True, school=school)
        TeacherProfile.objects.create(user=teacher1, specialty="ریاضی", school=school)
        TeacherProfile.objects.create(user=teacher2, specialty="فیزیک", school=school)

        student_user1 = User.objects.create_user(username="student_ali", password=demo_password, role=User.ROLE_STUDENT, account_status=User.ACCOUNT_ACTIVE, is_active=True, school=school)
        student_user2 = User.objects.create_user(username="student_nazli", password=demo_password, role=User.ROLE_STUDENT, account_status=User.ACCOUNT_ACTIVE, is_active=True, school=school)
        StudentProfile.objects.create(user=student_user1, student_id="ST-001", guardian_phone="09120000000", school=school, school_class=class_a)
        StudentProfile.objects.create(user=student_user2, student_id="ST-002", guardian_phone="09120000001", school=school, school_class=class_a)

        Enrollment.objects.create(student=student_user1, school_class=class_a, school_year=school_year)
        Enrollment.objects.create(student=student_user2, school_class=class_a, school_year=school_year)

        assignment1 = TeachingAssignment.objects.create(
            school=school,
            school_year=school_year,
            teacher=teacher1,
            subject=math,
            school_class=class_a,
            day_of_week="sat",
            start_time="08:00:00",
            end_time="09:30:00",
        )
        assignment2 = TeachingAssignment.objects.create(
            school=school,
            school_year=school_year,
            teacher=teacher2,
            subject=physics,
            school_class=class_a,
            day_of_week="sun",
            start_time="09:30:00",
            end_time="11:00:00",
        )
        TimetableEntry.objects.create(assignment=assignment1)
        TimetableEntry.objects.create(assignment=assignment2)

        lesson_session = LessonSession.objects.create(
            school=school,
            school_class=class_a,
            subject=math,
            teacher=teacher1,
            session_date=timezone.now().date(),
            start_time="08:00:00",
            end_time="09:30:00",
            created_by=teacher1,
        )
        Attendance.objects.create(student=student_user1, lesson_session=lesson_session, status="present", recorded_by=teacher1)
        Attendance.objects.create(student=student_user2, lesson_session=lesson_session, status="absent", recorded_by=teacher1)

        assessment = GradeAssessment.objects.create(title="آزمون میان‌ترم", subject=math, school_class=class_a, assessment_type="exam", assessment_date=timezone.now().date(), max_score=20, created_by=teacher1)
        Grade.objects.create(student=student_user1, assessment=assessment, score=18)
        Grade.objects.create(student=student_user2, assessment=assessment, score=14)

        homework = Homework.objects.create(title="تمرین فصل اول", description="حل تمرینات 1 تا 5", subject=math, school_class=class_a, teacher=teacher1, due_date=timezone.now().date())
        HomeworkSubmission.objects.create(homework=homework, student=student_user1, content="حل شد", status="submitted")

        Announcement.objects.create(
            school=school,
            title="اطلاعیه مهم",
            body="جلسه اولیای دانش‌آموزان در روز شنبه برگزار می‌شود.",
            target_scope="school",
            created_by=deputy,
            published_at=timezone.now(),
        )

        SMSLog.objects.create(
            school=school,
            phone_number="09120000000",
            message_type="absence",
            message="نمونه ثبت شبیه‌سازی پیامک غیبت",
            status="simulated",
            sent_at=timezone.now(),
            provider_message_id="",
        )

        self.stdout.write(self.style.SUCCESS("Demo data created successfully."))
