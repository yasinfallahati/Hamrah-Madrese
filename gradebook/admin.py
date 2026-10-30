from django.contrib import admin
from .models import Grade, GradeAssessment

admin.site.register(GradeAssessment)
admin.site.register(Grade)
