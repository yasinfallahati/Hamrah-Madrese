from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.attendance_dashboard, name='attendance_dashboard'),
    path('session/create/', views.create_lesson_session, name='create_lesson_session'),
    path('mark/<int:session_id>/', views.mark_attendance, name='mark_attendance'),
    path('my/', views.student_attendance, name='student_attendance'),
]
