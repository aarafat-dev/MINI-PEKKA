"""Serializable domain models for recorded learning sessions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


EVENT_KINDS = {
    "command",
    "finding",
    "highlight",
    "lesson",
    "objective",
    "observation",
    "output",
    "question",
    "task",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass(slots=True)
class Event:
    kind: str
    text: str
    task: str = ""
    source: str = "manual"
    output: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)
    id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self) -> None:
        self.kind = self.kind.strip().lower()
        if self.kind not in EVENT_KINDS:
            allowed = ", ".join(sorted(EVENT_KINDS))
            raise ValueError(f"unsupported event kind {self.kind!r}; expected one of: {allowed}")
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("event text cannot be empty")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Event":
        return cls(
            id=str(value.get("id") or uuid4().hex),
            kind=str(value["kind"]),
            text=str(value["text"]),
            task=str(value.get("task") or ""),
            source=str(value.get("source") or "manual"),
            output=str(value.get("output") or ""),
            metadata=dict(value.get("metadata") or {}),
            created_at=str(value.get("created_at") or utc_now()),
        )


@dataclass(slots=True)
class Session:
    title: str
    url: str = ""
    platform: str = "TryHackMe"
    difficulty: str = "Unknown"
    status: str = "active"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    finished_at: str = ""
    events: list[Event] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self) -> None:
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("session title cannot be empty")

    def add_event(self, event: Event) -> None:
        self.events.append(event)
        self.updated_at = utc_now()

    def finish(self) -> None:
        self.status = "completed"
        self.finished_at = utc_now()
        self.updated_at = self.finished_at

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["events"] = [event.to_dict() for event in self.events]
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Session":
        return cls(
            id=str(value.get("id") or uuid4().hex),
            title=str(value["title"]),
            url=str(value.get("url") or ""),
            platform=str(value.get("platform") or "TryHackMe"),
            difficulty=str(value.get("difficulty") or "Unknown"),
            status=str(value.get("status") or "active"),
            created_at=str(value.get("created_at") or utc_now()),
            updated_at=str(value.get("updated_at") or utc_now()),
            finished_at=str(value.get("finished_at") or ""),
            events=[Event.from_dict(item) for item in value.get("events", [])],
        )
