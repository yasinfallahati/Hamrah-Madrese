"""Release notes for users, read from CHANGELOG.md so the changelog stays the single source.

A version section looks like:

    ## 2.2.0 — 2026-11-14

    > One-line summary: shown on the "what's new" page and texted to principals.

    ### قابلیت‌های تازه

    - **Title:** what changed.

Only the feature sections are public; bug fixes are counted and deploy notes stay internal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from django.conf import settings
from django.contrib.staticfiles import finders

from .utils import fa_number

HEADING = re.compile(r"^## (\d+\.\d+\.\d+)(?:\s+—\s+(.+?))?\s*$")
ITEM = re.compile(r"^- (?:\*\*(.+?)\*\*\s*)?(.*)$")
PUBLIC_SECTIONS = ("قابلیت‌های تازه", "تغییرات مهم")
FIX_SECTION = "رفع باگ‌ها"


@dataclass
class Release:
    version: str
    date: date | None = None
    summary: str = ""
    items: list = field(default_factory=list)  # (title, text) pairs
    fixes: int = 0

    @property
    def video(self):
        """Static path of this version's promo video, when one was rendered."""
        path = f"videos/releases/v{self.version}.mp4"
        return path if finders.find(path) else ""

    @property
    def poster(self):
        path = f"videos/releases/v{self.version}.jpg"
        return path if finders.find(path) else ""


def _plain(text):
    """Markdown code spans read as plain text on the page and in texts."""
    return re.sub(r"`([^`]*)`", r"\1", text)


def _item(line):
    match = ITEM.match(line)
    title, text = _plain(match.group(1) or "").strip(), _plain(match.group(2)).strip()
    return title.rstrip(":：").strip(), text


def parse(text):
    releases, current, section = [], None, None
    for raw in text.splitlines():
        line = raw.strip()
        heading = HEADING.match(line)
        if heading:
            current = Release(version=heading.group(1))
            try:
                current.date = date.fromisoformat((heading.group(2) or "").strip())
            except ValueError:
                current.date = None
            releases.append(current)
            section = None
            continue
        if current is None:
            continue
        if line.startswith("### "):
            section = line[4:].strip()
        elif line.startswith("> ") and not current.items and not section:
            current.summary = _plain(line[2:]).strip()
        elif line.startswith("- "):
            # Old versions list their changes without a section heading; those are features too.
            if section is None or section in PUBLIC_SECTIONS:
                current.items.append(_item(line))
            elif section == FIX_SECTION:
                current.fixes += 1
    return releases


_cache = {}


def releases():
    """All versions, newest first. Re-read only when CHANGELOG.md changes."""
    path = settings.BASE_DIR / "CHANGELOG.md"
    stamp = path.stat().st_mtime
    if _cache.get("stamp") != stamp:
        _cache.update(stamp=stamp, releases=parse(path.read_text(encoding="utf-8")))
    return _cache["releases"]


SITE_ADDRESS = "schoolhelper.ir/whats-new/"


def sms_text(release):
    return f"همیار مدرسه به نسخهٔ {fa_number(release.version)} به‌روز شد.\n{release.summary}\nجزئیات: {SITE_ADDRESS}"


def current():
    """The running version's notes, or None when CHANGELOG has no section for it."""
    return next((r for r in releases() if r.version == settings.APP_VERSION), None)
