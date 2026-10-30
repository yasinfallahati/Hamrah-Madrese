from django import forms

from academics.models import SchoolClass, Subject
from .models import GradeAssessment


class GradeAssessmentForm(forms.ModelForm):
    class Meta:
        model = GradeAssessment
        fields = ["title", "subject", "school_class", "assessment_type", "assessment_date", "max_score"]
        widgets = {"assessment_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, assignments, **kwargs):
        super().__init__(*args, **kwargs)
        self.assignments = assignments
        self.fields["subject"].queryset = Subject.objects.filter(
            pk__in=assignments.values("subject_id")
        ).distinct()
        self.fields["school_class"].queryset = SchoolClass.objects.filter(
            pk__in=assignments.values("school_class_id")
        ).distinct()
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean(self):
        cleaned = super().clean()
        subject = cleaned.get("subject")
        school_class = cleaned.get("school_class")
        if subject and school_class:
            teacher_assigns_pair = self.assignments.filter(subject=subject, school_class=school_class).exists()
            if not teacher_assigns_pair:
                raise forms.ValidationError("برای این کلاس و درس تخصیص تدریس ندارید.")
        if cleaned.get("max_score") is not None and cleaned["max_score"] <= 0:
            self.add_error("max_score", "حداکثر نمره باید بزرگ‌تر از صفر باشد.")
        return cleaned


class GradeEntryForm(forms.Form):
    score = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=0,
        required=False,
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
    )
