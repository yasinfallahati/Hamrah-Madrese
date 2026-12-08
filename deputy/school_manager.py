from django import forms
from django.contrib import messages
from django.contrib.auth.forms import SetPasswordForm, UserCreationForm
from django.db import IntegrityError, transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .feature_access import FEATURE_CHOICES
from .forms import PASSWORD_MAX_LENGTH
from .models import School, SchoolAccount, SMSSettings
from .utils import normalize_mobile
from .views import school_required


class FeatureForm(forms.Form):
    feature_flags = forms.MultipleChoiceField(
        label="دسترسی به امکانات", required=False, widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["feature_flags"].choices = FEATURE_CHOICES


class ManagerMobileForm(forms.Form):
    principal_mobile = forms.CharField(
        label="شماره موبایل مدیر مدرسه", required=False, max_length=20,
        widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "tel", "autocomplete": "tel"}),
    )

    def clean_principal_mobile(self):
        raw = self.cleaned_data["principal_mobile"]
        mobile = normalize_mobile(raw)
        if raw and not mobile:
            raise forms.ValidationError("شماره موبایل معتبر نیست.")
        return mobile


@never_cache
@require_http_methods(["GET", "POST"])
@school_required
def school_manager(request):
    if request.school_account.role != SchoolAccount.MANAGER:
        return HttpResponseForbidden("این بخش فقط برای مدیر مدرسه در دسترس است.")

    deputies = SchoolAccount.objects.filter(
        school=request.school, role=SchoolAccount.DEPUTY,
        user__is_staff=False, user__is_superuser=False,
    ).select_related("user").order_by("user__username")
    create_form = UserCreationForm(prefix="create")
    create_features = FeatureForm(prefix="create")
    sms_settings = SMSSettings.objects.filter(school=request.school).first()
    manager_mobile_form = ManagerMobileForm(prefix="manager-mobile", initial={
        "principal_mobile": sms_settings.principal_mobile if sms_settings else "",
    })
    selected = None
    access_form = None
    reset_form = None

    if request.method == "POST":
        action = request.POST.get("action")
        password_fields = {
            "create": ("create-password1", "create-password2"),
            "password": ("reset-new_password1", "reset-new_password2"),
        }.get(action, ())
        if any(len(request.POST.get(field, "")) > PASSWORD_MAX_LENGTH for field in password_fields):
            return HttpResponseBadRequest("رمز عبور از طول مجاز بیشتر است.")
        if action == "manager-mobile":
            manager_mobile_form = ManagerMobileForm(request.POST, prefix="manager-mobile")
            if manager_mobile_form.is_valid():
                mobile = manager_mobile_form.cleaned_data["principal_mobile"]
                with transaction.atomic():
                    School.objects.select_for_update().get(pk=request.school.pk)
                    cfg = SMSSettings.objects.select_for_update().filter(school=request.school).first()
                    if not mobile and cfg and cfg.send_principal_report:
                        manager_mobile_form.add_error(
                            "principal_mobile", "تا وقتی گزارش روزانه روشن است، شمارهٔ مدیر را نمی‌توان خالی گذاشت.",
                        )
                    else:
                        SMSSettings.objects.update_or_create(
                            school=request.school, defaults={"principal_mobile": mobile},
                        )
                        messages.success(request, "شماره مدیر مدرسه ذخیره شد.")
                        return redirect("school_manager")
        elif action == "create":
            create_form = UserCreationForm(request.POST, prefix="create")
            create_features = FeatureForm(request.POST, prefix="create")
            valid_features = create_features.is_valid()
            if create_form.is_valid() and valid_features:
                try:
                    with transaction.atomic():
                        user = create_form.save()
                        SchoolAccount.objects.create(
                            user=user, school=request.school, role=SchoolAccount.DEPUTY,
                            feature_flags=create_features.cleaned_data["feature_flags"],
                        )
                except IntegrityError:
                    create_form.add_error("username", "این نام کاربری در دسترس نیست.")
                else:
                    messages.success(request, "حساب معاون ایجاد شد.")
                    return redirect("school_manager")
        elif action in {"access", "password", "disable", "enable"}:
            with transaction.atomic():
                raw_id = request.POST.get("account_id", "")
                if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 18:
                    return HttpResponseBadRequest("شناسه حساب معتبر نیست.")
                selected = get_object_or_404(deputies.select_for_update(), pk=int(raw_id))
                if action == "access":
                    access_form = FeatureForm(request.POST, prefix="access")
                    if access_form.is_valid():
                        selected.feature_flags = access_form.cleaned_data["feature_flags"]
                        selected.save(update_fields=["feature_flags"])
                        messages.success(request, "دسترسی‌های معاون ذخیره شد.")
                        return redirect("school_manager")
                elif action == "password":
                    reset_form = SetPasswordForm(selected.user, request.POST, prefix="reset")
                    if reset_form.is_valid():
                        reset_form.save()
                        messages.success(request, "رمز جدید ذخیره و نشست‌های قبلی حساب نامعتبر شد.")
                        return redirect("school_manager")
                else:
                    enabled = action == "enable"
                    selected.is_active = enabled
                    selected.user.is_active = enabled
                    selected.save(update_fields=["is_active"])
                    selected.user.save(update_fields=["is_active"])
                    messages.success(request, "حساب به‌روز شد.")
                    return redirect("school_manager")
        else:
            return HttpResponseBadRequest("عملیات معتبر نیست.")
    elif request.GET.get("edit"):
        raw_id = request.GET["edit"]
        if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 18:
            return HttpResponseBadRequest("شناسه حساب معتبر نیست.")
        selected = get_object_or_404(deputies, pk=int(raw_id))

    if selected:
        granted = selected.feature_flags
        access_form = access_form if access_form is not None else FeatureForm(
            prefix="access", initial={"feature_flags": [key for key, _ in FEATURE_CHOICES] if granted is None else granted},
        )
        reset_form = reset_form if reset_form is not None else SetPasswordForm(selected.user, prefix="reset")

    return render(request, "deputy/school_manager.html", {
        "deputies": deputies, "create_form": create_form, "create_features": create_features,
        "manager_mobile_form": manager_mobile_form, "selected": selected, "access_form": access_form, "reset_form": reset_form,
    })
