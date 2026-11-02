from django.contrib import admin

from .models import (
    Announcement,
    Attendance,
    AttendanceSubmission,
    School,
    SchoolAccount,
    SchoolClass,
    SchoolSubject,
    SMSLog,
    SMSSettings,
    Student,
    TeachingAssignment,
)

# Grades and report cards belong to each school's deputy, so they are not registered here.
for m in (
    School,
    SchoolAccount,
    SchoolClass,
    SchoolSubject,
    TeachingAssignment,
    Student,
    AttendanceSubmission,
    Attendance,
    Announcement,
    SMSLog,
    SMSSettings,
):
    admin.site.register(m)
