"""School-level online class access. No implicit access from the base subscription."""

import re
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from deputy.models import School, SchoolAccount
from deputy.feature_access import has_school_feature

from .models import OnlineEntitlement, OnlinePaymentRequest

DAILY_AMOUNT = 200_000
DAILY_MAX_DAYS = 365
MONTHLY_AMOUNT = 1_500_000
MONTHLY_DAYS = 30


def plan_terms(plan, days):
    if plan == OnlinePaymentRequest.Plan.MONTHLY:
        return MONTHLY_DAYS, MONTHLY_AMOUNT
    if plan == OnlinePaymentRequest.Plan.DAILY and type(days) is int and 1 <= days <= DAILY_MAX_DAYS:
        return days, days * DAILY_AMOUNT
    raise ValidationError("برای پلن روزانه، تعداد روز را بین ۱ تا ۳۶۵ وارد کنید.")


def online_access_until(school):
    """Return the exclusive access end timestamp, even if it is in the past."""
    if not getattr(school, "pk", None):
        return None
    return OnlineEntitlement.objects.filter(school_id=school.pk).values_list("access_until", flat=True).first()


def has_online_access(school):
    if not getattr(school, "pk", None):
        return False
    today = timezone.localdate()
    return OnlineEntitlement.objects.filter(
        school_id=school.pk,
        school__is_active=True,
        school__approval_status=School.APPROVED,
        access_until__gt=timezone.now(),
    ).filter(
        Q(school__access_until__isnull=True) | Q(school__access_until__gte=today)
    ).exists()


def normalize_reference(value):
    # Copy/pasted tracking numbers may have Persian/Arabic digits or formatting separators.
    value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    value = re.sub(r"[\s\-]+", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{4,64}", value):
        raise ValidationError("کد پیگیری باید بین ۴ تا ۶۴ عدد یا حرف انگلیسی داشته باشد.")
    return value



@transaction.atomic
def submit_payment(school, user, *, plan, days, reference):
    account = SchoolAccount.objects.filter(
        user=user, user__is_active=True,
        school=school, is_active=True, school__is_active=True, school__approval_status=School.APPROVED,
    ).first()
    if not has_school_feature(account, "online_class") or user.is_superuser:
        raise PermissionDenied
    duration, amount_toman = plan_terms(plan, days)
    return OnlinePaymentRequest.objects.create(
        school=school, submitted_by=user, plan=plan, duration_days=duration,
        amount_toman=amount_toman, reference=normalize_reference(reference),
    )


@transaction.atomic
def review_payment(payment, reviewer, *, action, verified=False, note=""):
    """Serialize all changes for a school; final decisions never grant access twice."""
    if not reviewer.is_authenticated or not reviewer.is_active or not reviewer.is_superuser:
        raise PermissionDenied
    if action not in {"approve", "reject"}:
        raise ValidationError("اقدام نامعتبر است.")
    if action == "approve" and not verified:
        raise ValidationError("ابتدا تأیید کنید که واریز در حساب بانکی بررسی شده است.")
    # Lock a row that always exists, including for the first payment/entitlement.
    school = School.objects.select_for_update().get(pk=payment.school_id)
    payment = OnlinePaymentRequest.objects.select_for_update().get(pk=payment.pk, school=school)
    if payment.status != OnlinePaymentRequest.Status.PENDING:
        return payment, False
    now = timezone.now()
    payment.reviewed_at = now
    payment.reviewed_by = reviewer
    payment.review_note = note
    if action == "approve":
        current = online_access_until(school)
        until = max(now, current) + timedelta(days=payment.duration_days) if current else now + timedelta(days=payment.duration_days)
        OnlineEntitlement.objects.update_or_create(school=school, defaults={"access_until": until})
        payment.granted_until = until
        payment.status = OnlinePaymentRequest.Status.APPROVED
    else:
        payment.status = OnlinePaymentRequest.Status.REJECTED
    payment.save(update_fields=["reviewed_at", "reviewed_by", "review_note", "granted_until", "status"])
    return payment, True
