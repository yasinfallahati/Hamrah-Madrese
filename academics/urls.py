from django.urls import path

from . import views

urlpatterns = [
    path('dashboard/', views.school_dashboard, name='school_dashboard'),
    path('timetable/', views.timetable_view, name='timetable_view'),
    path('manage/', views.manage_academics, name='manage_academics'),
    path('assignments/<int:assignment_id>/delete/', views.delete_assignment, name='delete_assignment'),
]
