from django import forms

from .models import SchoolClass, SchoolYear, Subject, TeachingAssignment


class StyledModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class SchoolClassForm(StyledModelForm):
    class Meta:
        model = SchoolClass
        fields = ["school_year", "name", "grade_level"]

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["school_year"].queryset = SchoolYear.objects.filter(school=school)


class SchoolYearForm(StyledModelForm):
    class Meta:
        model = SchoolYear
        fields = ["name", "start_date", "end_date", "is_active"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }


class SubjectForm(StyledModelForm):
    class Meta:
        model = Subject
        fields = ["name", "code"]


class TeachingAssignmentForm(StyledModelForm):
    class Meta:
        model = TeachingAssignment
        fields = [
            "school_year",
            "teacher",
            "subject",
            "school_class",
            "day_of_week",
            "start_time",
            "end_time",
            "notes",
        ]
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        from accounts.models import User
        from .models import SchoolYear

        self.fields["school_year"].queryset = SchoolYear.objects.filter(school=school)
        self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school)
        self.fields["subject"].queryset = Subject.objects.filter(school=school)
        self.fields["teacher"].queryset = User.objects.filter(
            school=school,
            role=User.ROLE_TEACHER,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
        )

    def clean(self):
        cleaned = super().clean()
        if not all(cleaned.get(name) for name in ("school_year", "school_class", "subject", "teacher")):
            return cleaned
        school = cleaned["school_class"].school
        if cleaned["school_year"].school_id != school.pk or cleaned["subject"].school_id != school.pk:
            raise forms.ValidationError("سال تحصیلی، درس و کلاس باید متعلق به یک مدرسه باشند.")
        return cleaned
