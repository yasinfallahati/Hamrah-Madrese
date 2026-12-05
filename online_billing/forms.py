import re

from django import forms
from django.core.exceptions import ValidationError

from .models import OnlinePaymentRequest
from .services import normalize_reference, plan_terms


class OnlinePaymentForm(forms.Form):
    plan = forms.ChoiceField(label="پلن", choices=OnlinePaymentRequest.Plan.choices)
    days = forms.CharField(
        label="تعداد روز (فقط پلن روزانه)", required=False, max_length=3,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "placeholder": "۱ تا ۳۶۵"}),
    )
    reference = forms.CharField(
        label="کد پیگیری واریز", max_length=64,
        widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off"}),
    )

    def clean_reference(self):
        return normalize_reference(self.cleaned_data["reference"])

    def clean(self):
        data = super().clean()
        if "plan" not in data:
            return data
        raw_days = data.get("days", "")
        days = int(raw_days) if re.fullmatch(r"\d{1,3}", raw_days) else None
        try:
            data["duration_days"], data["amount_toman"] = plan_terms(data["plan"], days)
        except ValidationError as error:
            self.add_error("days", error)
        return data


class ReviewForm(forms.Form):
    verified = forms.BooleanField(label="این واریز را در حساب بانکی بررسی و تأیید کردم.", required=False)
    note = forms.CharField(label="توضیح قابل مشاهده برای معاون", required=False, max_length=500)

    def __init__(self, *args, action, **kwargs):
        super().__init__(*args, **kwargs)
        if action == "approve":
            self.fields["verified"].required = True
