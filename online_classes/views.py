import json
import re
import unicodedata
from uuid import UUID

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_POST, require_safe

from deputy.models import SchoolAccount

from . import rtc
from .models import Lesson, TeacherRoom
from .services import (
    MAX_STUDENTS, TOKEN_TTL, access_deadline, admission_code, close_lesson, is_current, teacher_allowed,
)

_PROOF = "online_class_participant"
_PROOF_SALT = "online-classes.participant.v1"
_TEACHER_ACTIONS = {"start", "end", "moderate"}
_STUDENT_ACTIONS = {"admit", "hand", "sync"}
_ACTIONS = _TEACHER_ACTIONS | _STUDENT_ACTIONS | {"state", "token"}


def _owner(request, teacher):
    return request.user.is_authenticated and request.user.pk == teacher.user_id and teacher.role == SchoolAccount.TEACHER


def _participant(request, lesson):
    if not lesson:
        return None
    try:
        value = signing.loads(request.session.get(_PROOF, ""), salt=_PROOF_SALT, max_age=7200)
        if value["lesson"] != lesson.id.hex:
            return None
        return lesson.participants.filter(pk=UUID(value["id"])).first()
    except (signing.BadSignature, KeyError, ValueError, TypeError):
        return None


def _active_lesson(room, allowed, now):
    lesson = room.lessons.filter(closed_at__isnull=True).first()
    if lesson and not is_current(lesson, room.teacher, allowed, now):
        close_lesson(lesson)
        return None
    return lesson


def _error(message, status=400):
    return JsonResponse({"ok": False, "error": message}, status=status)


def _state(role, lesson, participant, allowed):
    is_teacher = role == "teacher"
    admitted = bool(lesson and (is_teacher or participant))
    data = {"ok": True, "role": role, "active": bool(lesson), "admitted": admitted,
            "allowed": allowed, "rtc_configured": rtc.configured(), "participants": []}
    if lesson:
        data["ends_at"] = lesson.ends_at.isoformat()
        if is_teacher:
            data["admission_code"] = admission_code(lesson)
            data["participants"] = [
                {"identity": p.identity, "name": p.display_name, "hand_raised": p.hand_raised,
                 "microphone": p.microphone, "camera": p.camera}
                for p in lesson.participants.order_by("joined_at")
            ]
        elif participant:
            data.update(identity=participant.identity, microphone=participant.microphone,
                        camera=participant.camera, hand_raised=participant.hand_raised)
    return data


def _rooms():
    return TeacherRoom.objects.select_related("teacher__user", "teacher__school")


def _show(request, room):
    teacher = room.teacher
    owner = _owner(request, teacher)
    allowed = teacher_allowed(teacher)
    with transaction.atomic():
        TeacherRoom.objects.select_for_update().get(pk=room.pk)
        lesson = _active_lesson(room, allowed, timezone.now())
    participant = _participant(request, lesson)
    return render(request, "online_classes/classroom.html", {
        "role": "teacher" if owner else "student", "room": room, "lesson": lesson,
        "join_url": request.build_absolute_uri(reverse("online_classes:join", kwargs={"slug": room.slug})),
        "api_url": reverse("online_classes:api", kwargs={"slug": room.slug}),
        "allowed": allowed, "rtc_configured": rtc.configured(), "admitted": bool(lesson and (owner or participant)),
        "admission_code": admission_code(lesson) if owner and lesson else "", "error": "",
    })


@login_required
@require_safe
@never_cache
@ensure_csrf_cookie
def teacher(request):
    account = SchoolAccount.objects.select_related("school", "user").filter(
        user=request.user, role=SchoolAccount.TEACHER,
    ).first()
    if account is None:
        raise PermissionDenied
    room, _ = TeacherRoom.objects.get_or_create(teacher=account)
    return _show(request, _rooms().get(pk=room.pk))


@require_safe
@never_cache
@ensure_csrf_cookie
def join(request, slug):
    return _show(request, get_object_or_404(_rooms(), slug=slug))


@require_POST
@csrf_protect
@never_cache
def api(request, slug):
    if request.content_type != "application/json":
        return _error("درخواست باید JSON باشد.", 415)
    try:
        if int(request.META.get("CONTENT_LENGTH") or "0") > 4096:
            return _error("درخواست بیش از اندازه بزرگ است.", 413)
        payload = json.loads(request.body)
        action = payload.get("action") if isinstance(payload, dict) else None
    except (ValueError, RecursionError):
        return _error("درخواست نامعتبر است.")
    if not isinstance(action, str) or action not in _ACTIONS:
        return _error("درخواست نامعتبر است.")

    with transaction.atomic():
        room = get_object_or_404(_rooms().select_for_update(of=("self",)), slug=slug)
        teacher = room.teacher
        owner = _owner(request, teacher)
        role = "teacher" if owner else "student"
        if (action in _TEACHER_ACTIONS and not owner) or (action in _STUDENT_ACTIONS and owner):
            return _error("اجازهٔ این کار را ندارید.", 403)
        allowed = teacher_allowed(teacher)
        now = timezone.now()
        lesson = _active_lesson(room, allowed, now)
        participant = None if owner else _participant(request, lesson)
        if action == "state":
            return JsonResponse(_state(role, lesson, participant, allowed))
        if not allowed and action != "end":
            return _error("دسترسی کلاس آنلاین این مدرسه فعال نیست.", 403)
        if not rtc.configured() and action != "end":
            return _error("سرویس صوت و تصویر هنوز پیکربندی نشده است.", 503)
        if action == "start" and not lesson:
            ends_at = access_deadline(now, teacher)
            if (ends_at - now).total_seconds() < 5:
                return _error("دسترسی مدرسه تا چند لحظهٔ دیگر پایان می‌یابد.", 403)
            lesson = Lesson(room=room, school=teacher.school, ends_at=ends_at)
            try:
                rtc.create_room(lesson)
            except rtc.RTCError:
                return _error("ارتباط با سرویس صوت و تصویر برقرار نشد.", 503)
            lesson.save()
        elif action == "end":
            if not lesson:
                # Repeated requests can finish a close that previously failed upstream.
                lesson = room.lessons.filter(school_id=teacher.school_id, rtc_closed=False).order_by("-started_at").first()
            if lesson and not close_lesson(lesson):
                return _error("کلاس بسته شد اما قطع ارتباط صوت و تصویر هنوز تأیید نشده است.", 503)
            return JsonResponse(_state(role, None, None, allowed))
        elif not lesson:
            return _error("در حال حاضر کلاس فعالی وجود ندارد.", 409)
        elif action == "admit":
            name = payload.get("name")
            code = payload.get("code")
            if not isinstance(name, str) or not isinstance(code, str):
                return _error("نام و کد کلاس را وارد کنید.")
            name = " ".join(name.split())
            if not name or len(name) > 60 or any(
                unicodedata.category(c).startswith("C") and c != "\u200c" for c in name
            ):
                return _error("نام باید بین ۱ تا ۶۰ نویسه باشد.")
            code = code.strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{16}", code) or not constant_time_compare(code, admission_code(lesson)):
                return _error("کد ورود کلاس نادرست است.", 403)
            if not participant:
                if lesson.participants.count() >= MAX_STUDENTS:
                    return _error("ظرفیت کلاس تکمیل شده است.", 409)
                participant = lesson.participants.create(display_name=name)
                request.session[_PROOF] = signing.dumps(
                    {"lesson": lesson.id.hex, "id": participant.id.hex}, salt=_PROOF_SALT,
                )
        elif action == "moderate":
            identity = payload.get("participant")
            microphone, camera = payload.get("microphone"), payload.get("camera")
            if (not isinstance(identity, str) or not re.fullmatch(r"student-[a-f0-9]{32}", identity)
                    or type(microphone) is not bool or type(camera) is not bool):
                return _error("درخواست دسترسی نامعتبر است.")
            target = lesson.participants.filter(pk=UUID(identity[8:])).first()
            if not target:
                return _error("دانش‌آموز در این کلاس نیست.", 404)
            try:
                rtc.moderate(lesson, target.identity, microphone, camera)
            except rtc.RTCError:
                return _error("تغییر دسترسی انجام نشد. دوباره تلاش کنید.", 503)
            target.microphone, target.camera = microphone, camera
            if microphone or camera:
                target.hand_raised = False
            target.save(update_fields=["microphone", "camera", "hand_raised"])
        elif action in {"hand", "sync", "token"} and not (owner or participant):
            return _error("ابتدا با کد به کلاس وارد شوید.", 403)
        elif action == "hand":
            if type(payload.get("raised")) is not bool:
                return _error("وضعیت دست نامعتبر است.")
            participant.hand_raised = payload["raised"]
            participant.save(update_fields=["hand_raised"])
        elif action == "sync" and (participant.microphone or participant.camera):
            try:
                rtc.moderate(lesson, participant.identity, participant.microphone, participant.camera)
            except rtc.RTCError:
                return _error("همگام‌سازی دسترسی انجام نشد. دوباره تلاش کنید.", 503)
        elif action == "token":
            issued_at = timezone.now()
            ttl = min(TOKEN_TTL, int((min(lesson.ends_at, access_deadline(issued_at, teacher)) - issued_at).total_seconds()))
            if ttl < 1:
                return _error("زمان کلاس به پایان رسیده است.", 409)
            identity = f"teacher-{teacher.pk}" if owner else participant.identity
            name = (teacher.user.get_full_name() or "دبیر") if owner else participant.display_name
            try:
                token = rtc.token(lesson, identity, name, ttl, teacher=owner)
            except rtc.RTCError:
                return _error("اتصال به کلاس ممکن نشد.", 503)
            return JsonResponse(dict(_state(role, lesson, participant, allowed), token=token, token_ttl=ttl,
                                     identity=identity, livekit_url=settings.LIVEKIT_URL))
        return JsonResponse(_state(role, lesson, participant, allowed))
