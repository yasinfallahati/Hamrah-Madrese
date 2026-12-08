from datetime import date

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import AttendanceSubmission, School, SchoolAccount, TimetableSlot, weekday_index
from .substitution_models import TeacherSubstitution


def effective_teacher_slots(account, day):
    """The teacher's actual responsibility for this date (not a permanent assignment)."""
    changes = TeacherSubstitution.objects.filter(
        date=day, slot__school_class__school_id=account.school_id,
        substitute__school_id=account.school_id, substitute__is_active=True,
        substitute__user__is_active=True, substitute__role=SchoolAccount.TEACHER,
    )
    incoming = changes.filter(substitute=account, bell_id=F("slot__bell_id")).values("slot_id")
    return TimetableSlot.objects.filter(
        school_class__school_id=account.school_id, weekday=weekday_index(day),
    ).filter(Q(pk__in=incoming) | (Q(teacher=account) & ~Q(pk__in=changes.values("slot_id"))))



def eligible_teachers(slot, day):
    school_id = slot.school_class.school_id
    overlapping = {
        "bell__start_time__lt": slot.bell.end_time,
        "bell__end_time__gt": slot.bell.start_time,
    }
    # Conservatively keep all permanent bookings unavailable, even if an
    # existing substitution has temporarily removed one.
    booked = TimetableSlot.objects.filter(
        school_class__school_id=school_id, weekday=weekday_index(day), **overlapping,
    ).values("teacher_id")
    substitutes = TeacherSubstitution.objects.filter(
        slot__school_class__school_id=school_id, date=day, **overlapping,
    ).values("substitute_id")
    return SchoolAccount.objects.filter(
        school_id=school_id, role=SchoolAccount.TEACHER, is_active=True, user__is_active=True,
    ).exclude(Q(pk=slot.teacher_id) | Q(pk__in=booked) | Q(pk__in=substitutes)).select_related("user").order_by("user__username")


def manage_substitutions(request):
    # Local import avoids cycle when deputy views use effective_teacher_slots.
    from .views import deputy_only, school_required
    return school_required(deputy_only(_manage))(request)


@require_http_methods(["GET", "POST"])
def _manage(request):
    value = (request.POST if request.method == "POST" else request.GET)
    try:
        day = date.fromisoformat(value.get("date", timezone.localdate().isoformat()))
    except ValueError:
        day = timezone.localdate()
        if request.method == "POST":
            messages.error(request, "تاریخ معتبر نیست.")
            return redirect("teacher_substitutions")
    slots = TimetableSlot.objects.filter(
        school_class__school=request.school, bell__school=request.school, weekday=weekday_index(day),
    ).select_related("teacher__user", "school_class", "assignment__subject", "bell")
    changed = TeacherSubstitution.objects.filter(
        slot__school_class__school=request.school, date=day,
    ).select_related("substitute__user", "slot__school_class", "bell").order_by("bell__number")
    chosen = None
    if value.get("slot"):
        if not value["slot"].isascii() or not value["slot"].isdigit() or len(value["slot"]) > 18:
            return redirect("teacher_substitutions")
        chosen = get_object_or_404(slots, pk=value["slot"])
    if request.method == "POST":
        dest = f"{reverse('teacher_substitutions')}?date={day.isoformat()}"
        if day < timezone.localdate() or chosen is None:
            messages.error(request, "فقط برای امروز یا روزهای آینده می‌شود دبیر جایگزین تعیین کرد.")
            return redirect(dest)
        try:
            with transaction.atomic():
                # Serialize decisions for this school and recheck availability after locking.
                School.objects.select_for_update().get(pk=request.school.pk)
                chosen = get_object_or_404(slots.select_for_update(of=("self",)), pk=chosen.pk)
                if AttendanceSubmission.objects.filter(
                    school=request.school, school_class=chosen.school_class, date=day, bell=chosen.bell,
                    status__in=(AttendanceSubmission.PENDING, AttendanceSubmission.APPROVED),
                ).exists():
                    messages.error(request, "برگهٔ این زنگ ارسال شده است؛ جایگزینی پس از ارسال برگه تغییر نمی‌کند.")
                    return redirect(dest)
                if value.get("action") == "cancel":
                    changed.filter(slot=chosen).delete()
                    messages.success(request, "جایگزینی لغو شد.")
                elif value.get("action") == "assign" and not changed.filter(slot=chosen).exists():
                    raw = value.get("substitute", "")
                    candidate = eligible_teachers(chosen, day).filter(pk=raw).first() if raw.isascii() and raw.isdigit() and len(raw) < 19 else None
                    if candidate is None:
                        messages.error(request, "این دبیر در این زمان آزاد نیست.")
                    else:
                        TeacherSubstitution.objects.create(
                            slot=chosen, date=day, bell=chosen.bell, substitute=candidate,
                            approved_by=request.school_account,
                        )
                        messages.success(request, "دبیر جایگزین برای همین زنگ ثبت شد.")
                else:
                    messages.error(request, "درخواست معتبر نیست یا برای این زنگ جایگزین ثبت شده است.")
        except IntegrityError:
            messages.error(request, "این زنگ یا دبیر هم‌زمان رزرو شد؛ دوباره بررسی کنید.")
        return redirect(dest)
    return render(request, "deputy/substitutions.html", {
        "date_iso": day.isoformat(), "slots": slots, "chosen": chosen, "changes": changed,
        "candidates": eligible_teachers(chosen, day) if chosen else (),
        "editable": day >= timezone.localdate(),
    })
