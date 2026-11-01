from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.SchoolLoginView.as_view(), name="login"),
    path("school-registration/", views.school_registration, name="school_registration"),
    path("account/", views.account_settings, name="account_settings"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("management/", views.school_management, name="school_management"),
    path(
        "management/registrations/<int:pk>/<str:action>/",
        views.review_school_registration,
        name="review_school_registration",
    ),
    path(
        "management/schools/<int:pk>/",
        views.platform_school_detail,
        name="platform_school_detail",
    ),
    path(
        "management/grades/<int:pk>/edit/",
        views.platform_grade_edit,
        name="platform_grade_edit",
    ),
    path(
        "management/report-card-items/<int:pk>/edit/",
        views.platform_report_card_score_edit,
        name="platform_report_card_score_edit",
    ),
    path("management/schools/<int:pk>/toggle/", views.toggle_school, name="toggle_school"),
    path("management/accounts/<int:pk>/toggle/", views.toggle_school_account, name="toggle_school_account"),
    path("teachers/", views.teachers, name="teachers"),
    path("teachers/<int:pk>/toggle/", views.toggle_teacher_account, name="toggle_teacher_account"),
    path("teachers/attendance/", views.teacher_attendance, name="teacher_attendance"),
    path("teachers/assignments/<int:assignment_id>/grades/", views.teacher_grades, name="teacher_grades"),
    path("attendance/approvals/", views.attendance_approvals, name="attendance_approvals"),
    path(
        "attendance/approvals/<int:pk>/<str:action>/",
        views.attendance_approval_action,
        name="attendance_approval_action",
    ),
    path("students/", views.students, name="students"),
    path("students/add/", views.student_edit, name="student_add"),
    path("students/<int:pk>/", views.student_edit, name="student_edit"),
    path("students/import/", views.import_view, name="student_import"),
    path("students/template.xlsx", views.import_template, name="student_template"),
    path("classes/add/", views.class_add, name="class_add"),
    path("classes/<int:pk>/delete/", views.class_delete, name="class_delete"),
    path("attendance/", views.attendance, name="attendance"),
    path("records/", views.records, name="records"),
    path("sms/", views.sms_panel, name="sms"),
    path("sms/gateway/", views.sms_gateway, name="sms_gateway"),
    path("announcements/", views.announcements, name="announcements"),
    path("students/<int:student_id>/report-card/", views.report_card_issue, name="report_card_issue"),
    path("report-cards/<int:report_card_id>/", views.report_card_print, name="report_card_print"),
    path("report-cards/<int:report_card_id>/word/", views.report_card_docx, name="report_card_docx"),
    path("backup/", views.backup, name="backup"),
]
