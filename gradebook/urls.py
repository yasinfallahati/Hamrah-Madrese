from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.grade_dashboard, name='grade_dashboard'),
    path('assessment/create/', views.create_assessment, name='create_assessment'),
    path('assessment/<int:assessment_id>/grade/', views.create_grade, name='create_grade'),
    path('my/', views.student_grades, name='student_grades'),
]
