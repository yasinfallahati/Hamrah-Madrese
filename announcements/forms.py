from django import forms

from academics.models import SchoolClass
from .models import Announcement


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "body", "target_scope", "target_class", "expires_at"]
        widgets = {"expires_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target_class"].queryset = SchoolClass.objects.filter(school=school).order_by("name")
        self.fields["target_class"].required = False
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean(self):
        cleaned = super().clean()
        scope, target_class = cleaned.get("target_scope"), cleaned.get("target_class")
        if scope == "class" and not target_class:
            self.add_error("target_class", "برای اطلاعیه کلاسی، انتخاب کلاس الزامی است.")
        if scope == "school" and target_class:
            self.add_error("target_class", "برای اطلاعیه کل مدرسه نباید کلاس انتخاب شود.")
        return cleaned
