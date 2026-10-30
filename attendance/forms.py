from django import forms

from academics.models import TeachingAssignment


class LessonSessionForm(forms.Form):
    assignment = forms.ModelChoiceField(
        queryset=TeachingAssignment.objects.none(),
        label="تخصیص تدریس",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    session_date = forms.DateField(
        label="تاریخ جلسه",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )

    def __init__(self, *args, assignments, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignment"].queryset = assignments.select_related(
            "school_class", "subject", "school_year"
        )

    def clean(self):
        cleaned = super().clean()
        assignment = cleaned.get("assignment")
        session_date = cleaned.get("session_date")
        if assignment and session_date:
            if not assignment.school_year.start_date <= session_date <= assignment.school_year.end_date:
                self.add_error("session_date", "تاریخ جلسه باید در بازه سال تحصیلی باشد.")
            weekday = session_date.isoweekday()
            weekday_key = {6: "sat", 7: "sun", 1: "mon", 2: "tue", 3: "wed", 4: "thu"}.get(weekday)
            if weekday_key != assignment.day_of_week:
                self.add_error("session_date", "تاریخ انتخابی با روز برنامه هفتگی این کلاس مطابقت ندارد.")
        return cleaned
