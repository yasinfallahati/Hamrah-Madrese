from django import forms

from academics.models import SchoolClass, Subject
from .models import Homework, HomeworkSubmission


class HomeworkForm(forms.ModelForm):
    class Meta:
        model = Homework
        fields = ["title", "description", "school_class", "subject", "due_date"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, assignments, **kwargs):
        super().__init__(*args, **kwargs)
        self.assignments = assignments
        self.fields["school_class"].queryset = SchoolClass.objects.filter(
            pk__in=assignments.values("school_class_id")
        ).distinct()
        self.fields["subject"].queryset = Subject.objects.filter(
            pk__in=assignments.values("subject_id")
        ).distinct()
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean(self):
        cleaned = super().clean()
        school_class = cleaned.get("school_class")
        subject = cleaned.get("subject")
        if school_class and subject and not self.assignments.filter(
            school_class=school_class,
            subject=subject,
        ).exists():
            raise forms.ValidationError("برای این کلاس و درس تخصیص تدریس ندارید.")
        return cleaned


class HomeworkSubmissionForm(forms.ModelForm):
    class Meta:
        model = HomeworkSubmission
        fields = ["content"]
        widgets = {"content": forms.Textarea(attrs={"class": "form-control", "rows": 4})}
