from django.contrib import admin

from .models import (
    Announcement,
    Attendance,
    AttendanceSubmission,
    GradeAssessment,
    ReportCard,
    ReportCardItem,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolRegistration,
    SchoolSubject,
    SMSLog,
    SMSSettings,
    Student,
    StudentGrade,
    TeachingAssignment,
)

for m in (
    School,
    SchoolAccount,
    SchoolClass,
    SchoolSubject,
    TeachingAssignment,
    Student,
    AttendanceSubmission,
    Attendance,
    GradeAssessment,
    StudentGrade,
    ReportCard,
    ReportCardItem,
    Announcement,
    SMSLog,
    SMSSettings,
):
    admin.site.register(m)
