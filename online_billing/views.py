from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from deputy.models import PlatformSettings
from deputy.views import allow_expired, deputy_only, platform_admin_required, school_required
from online_classes import rtc

from .forms import OnlinePaymentForm, ReviewForm
from .models import OnlinePaymentRequest
from .services import (
    DAILY_AMOUNT, DAILY_MAX_DAYS, MONTHLY_AMOUNT, MONTHLY_DAYS, has_online_access, online_access_until,
    review_payment, submit_payment,
)


def _live_media_configured():
    """Configuration notice only; filing a transfer does not require LiveKit."""
    try:
        return rtc.configured() and (settings.DEBUG or urlsplit(settings.LIVEKIT_URL).scheme == "wss")
    except ValueError:
        return False


@never_cache
@school_required
@allow_expired
@deputy_only
@require_http_methods(["GET", "HEAD", "POST"])
def plans(request):
    config = PlatformSettings.get()
    purchase_enabled = getattr(settings, "ONLINE_CLASS_PAYMENTS_ENABLED", False)
    accepts_payments = bool(purchase_enabled and (config.card_number or config.card_image or config.sheba))
    form = OnlinePaymentForm(request.POST if request.method == "POST" else None, initial={
        "plan": OnlinePaymentRequest.Plan.DAILY, "days": 1,
    })
    if request.method == "POST" and accepts_payments and form.is_valid():
        try:
            submit_payment(
                request.school, request.user, plan=form.cleaned_data["plan"],
                days=form.cleaned_data["duration_days"], reference=form.cleaned_data["reference"],
            )
        except IntegrityError:
            if not OnlinePaymentRequest.objects.filter(reference=form.cleaned_data["reference"]).exists():
                raise
            form.add_error("reference", "امکان ثبت این کد وجود ندارد. اگر قبلاً واریز را ثبت کرده‌اید، سابقه را بررسی کنید.")
        else:
            messages.success(request, "واریز ثبت شد. کلاس آنلاین پس از بررسی و تأیید مدیر سامانه فعال می‌شود.")
            return redirect("online_billing:plans")
    payments = OnlinePaymentRequest.objects.filter(school=request.school)
    history = Paginator(payments, 20).get_page(request.GET.get("page"))
    return render(request, "online_billing/plans.html", {
        "form": form,
        "site": config if accepts_payments else None,
        "support_phone": config.support_phone,
        "accepts_payments": accepts_payments,
        "purchase_enabled": purchase_enabled,
        "live_media_configured": _live_media_configured(),
        "selected_amount": (
            (form.cleaned_data.get("amount_toman") if form.is_bound else DAILY_AMOUNT)
            if accepts_payments else None
        ),
        "daily_amount": DAILY_AMOUNT,
        "daily_max_days": DAILY_MAX_DAYS,
        "monthly_amount": MONTHLY_AMOUNT,
        "monthly_days": MONTHLY_DAYS,
        "active": has_online_access(request.school),
        "active_until": online_access_until(request.school),
        "history": history,
        "pending_count": payments.filter(status=OnlinePaymentRequest.Status.PENDING).count(),
    })


@never_cache
@platform_admin_required
@require_safe
def review_list(request):
    status = request.GET.get("status", OnlinePaymentRequest.Status.PENDING)
    if status not in OnlinePaymentRequest.Status.values:
        status = OnlinePaymentRequest.Status.PENDING
    payments = OnlinePaymentRequest.objects.filter(status=status).select_related("school")
    page = Paginator(payments, 30).get_page(request.GET.get("page"))
    return render(request, "online_billing/review.html", {
        "status": status, "choices": OnlinePaymentRequest.Status.choices, "payments": page,
        "live_media_configured": _live_media_configured(),
    })


@never_cache
@platform_admin_required
@require_POST
def review(request, pk, action):
    if action not in {"approve", "reject"}:
        raise Http404
    payment = get_object_or_404(OnlinePaymentRequest, pk=pk)
    form = ReviewForm(request.POST, action=action)
    if form.is_valid():
        _, changed = review_payment(
            payment, request.user, action=action, verified=form.cleaned_data["verified"], note=form.cleaned_data["note"],
        )
        if not changed:
            messages.info(request, "این پرداخت قبلاً بررسی شده است.")
        elif action == "approve":
            messages.success(request, "واریز تأیید شد و مدت خریداری‌شده به اشتراک کلاس آنلاین اضافه شد.")
        else:
            messages.success(request, "درخواست پرداخت رد شد؛ دسترسی تغییری نکرد.")
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect("online_billing:review_list")
