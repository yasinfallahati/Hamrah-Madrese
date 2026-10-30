from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('accounts/login/', views.login_view, name='login'),
    path('accounts/login/deputy/', views.deputy_password_login, name='deputy_password_login'),
    path('accounts/logout/', views.logout_view, name='logout'),
    path('accounts/register/teacher/', views.teacher_register, name='teacher_register'),
    path('accounts/register/student/', views.student_register, name='student_register'),
    path('accounts/dashboard/', views.dashboard, name='dashboard'),
    path('accounts/deputy/dashboard/', views.deputy_dashboard, name='deputy_dashboard'),
    path('accounts/deputy/teachers/', views.teacher_approval, name='teacher_approval'),
    path('accounts/deputy/teachers/manage/', views.teacher_list, name='teacher_list'),
    path('accounts/deputy/teachers/<int:teacher_id>/status/', views.set_teacher_status, name='set_teacher_status'),
    path('accounts/deputy/teachers/<int:teacher_id>/approve/', views.approve_teacher, name='approve_teacher'),
    path('accounts/deputy/teachers/<int:teacher_id>/reject/', views.reject_teacher, name='reject_teacher'),
    path('accounts/teacher/dashboard/', views.teacher_dashboard, name='teacher_dashboard'),
    path('accounts/student/dashboard/', views.student_dashboard, name='student_dashboard'),
    path('accounts/deputy/students/', views.student_list, name='student_list'),
    path('accounts/deputy/students/create/', views.create_student, name='create_student'),
    path('accounts/deputy/students/<int:student_id>/edit/', views.edit_student, name='edit_student'),
    path('accounts/deputy/students/<int:student_id>/status/', views.set_student_status, name='set_student_status'),
    path('accounts/deputy/classes/<int:class_id>/students/', views.class_students, name='class_students'),
    path('accounts/deputy/classes/<int:class_id>/students/import/', views.import_class_students, name='import_class_students'),
    path('accounts/deputy/students/<int:student_id>/set-password/', views.set_student_initial_password, name='set_student_initial_password'),
    path('accounts/deputy/students/import-template/', views.student_import_template, name='student_import_template'),
]
