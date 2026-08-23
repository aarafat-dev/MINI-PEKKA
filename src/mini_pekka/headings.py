"""Normalize room-outline headings captured from dynamic training pages."""

from __future__ import annotations

import re
from typing import Iterable


_DEPLOYABLE_BADGE = re.compile(
    r"\s*\(?\s*Task includes a deployable machine\s*\)?\s*$",
    re.IGNORECASE,
)
_NUMBERED_TASK = re.compile(r"^Task\s*(\d+)\s*[:.\-–—]?\s*(.*)$", re.IGNORECASE)


def normalize_room_heading(value: str) -> str:
    heading = " ".join(str(value).split()).strip()
    heading = _DEPLOYABLE_BADGE.sub("", heading).strip()
    match = _NUMBERED_TASK.fullmatch(heading)
    if not match:
        return heading
    number, title = match.groups()
    return f"Task {number}: {title}" if title else f"Task {number}"


def room_task_headings(values: Iterable[str], limit: int = 40) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        heading = normalize_room_heading(value)
        key = heading.casefold()
        if not heading or key in seen:
            continue
        seen.add(key)
        cleaned.append(heading)
        if len(cleaned) == limit:
            break
    numbered = [heading for heading in cleaned if _NUMBERED_TASK.fullmatch(heading)]
    return numbered or cleaned
