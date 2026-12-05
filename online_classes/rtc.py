"""Server-only LiveKit calls; never expose project credentials or a moderator grant."""
import logging
from math import ceil
from urllib.parse import urlsplit, urlunsplit

from asgiref.sync import async_to_sync
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


class RTCError(Exception):
    pass


def configured():
    url = urlsplit(getattr(settings, "LIVEKIT_URL", ""))
    return bool(url.scheme in {"ws", "wss"} and url.netloc
                and getattr(settings, "LIVEKIT_API_KEY", "")
                and getattr(settings, "LIVEKIT_API_SECRET", ""))


def _service_url():
    explicit = getattr(settings, "LIVEKIT_API_URL", "")
    if explicit:
        return explicit
    url = urlsplit(settings.LIVEKIT_URL)
    return urlunsplit(("https" if url.scheme == "wss" else "http", url.netloc, url.path, "", ""))


def token(lesson, identity, name, ttl, *, teacher=False):
    from datetime import timedelta

    from livekit import api

    try:
        return (
            api.AccessToken(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET)
            .with_identity(identity).with_name(name).with_ttl(timedelta(seconds=ttl))
            .with_grants(api.VideoGrants(
                room_join=True, room=lesson.rtc_name, can_subscribe=True,
                can_publish=teacher, can_publish_data=False,
                can_publish_sources=["microphone", "camera"] if teacher else [],
            )).to_jwt()
        )
    except Exception as exc:
        logger.warning("LiveKit could not issue a classroom token (%s).", type(exc).__name__)
        raise RTCError from exc


async def _room_call(operation, payload, *, ignore_absent=False):
    from aiohttp import ClientTimeout
    from livekit import api

    try:
        async with api.LiveKitAPI(
            _service_url(), settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET, timeout=ClientTimeout(total=4)
        ) as lk:
            return await getattr(lk.room, operation)(payload)
    except Exception as exc:
        if ignore_absent and getattr(exc, "code", None) == "not_found":
            return None
        logger.warning("LiveKit classroom operation %s failed (%s).", operation, type(exc).__name__)
        raise RTCError from exc


def create_room(lesson):
    from livekit import api

    # Rooms must survive gaps in attendance when upstream automatic creation is disabled.
    remaining = max(1, ceil((lesson.ends_at - timezone.now()).total_seconds()))
    async_to_sync(_room_call)("create_room", api.CreateRoomRequest(
        name=lesson.rtc_name, max_participants=81, empty_timeout=remaining, departure_timeout=remaining,
    ))


def close_room(lesson):
    from livekit import api

    async_to_sync(_room_call)("delete_room", api.DeleteRoomRequest(room=lesson.rtc_name), ignore_absent=True)


def moderate(lesson, identity, microphone, camera):
    from livekit import api

    sources = []
    if microphone:
        sources.append(api.TrackSource.MICROPHONE)
    if camera:
        sources.append(api.TrackSource.CAMERA)
    async_to_sync(_room_call)(
        "update_participant",
        api.UpdateParticipantRequest(
            room=lesson.rtc_name,
            identity=identity,
            permission=api.ParticipantPermission(
                can_subscribe=True, can_publish=bool(sources), can_publish_sources=sources, can_publish_data=False,
            ),
        ),
        ignore_absent=True,
    )
