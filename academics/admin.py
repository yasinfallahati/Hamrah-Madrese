from django.contrib import admin
from .models import Enrollment, LessonSession, School, SchoolClass, SchoolYear, Subject, TeachingAssignment, TimetableEntry

admin.site.register(School)
admin.site.register(SchoolYear)
admin.site.register(SchoolClass)
admin.site.register(Subject)
admin.site.register(Enrollment)
admin.site.register(TeachingAssignment)
admin.site.register(TimetableEntry)
admin.site.register(LessonSession)
