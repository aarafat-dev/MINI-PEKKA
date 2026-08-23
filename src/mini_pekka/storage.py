"""Local JSON storage with atomic writes and an extension authentication token."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
import secrets
from typing import Any

from .models import EVENT_KINDS, Event, Session, utc_now


@dataclass(frozen=True, slots=True)
class AppPaths:
    root: Path

    @classmethod
    def default(cls) -> "AppPaths":
        configured = os.environ.get("MINI_PEKKA_DATA_DIR")
        root = Path(configured).expanduser() if configured else Path.home() / ".local" / "share" / "mini-pekka"
        return cls(root=root)

    @property
    def sessions(self) -> Path:
        return self.root / "sessions"

    @property
    def training_pairs(self) -> Path:
        return self.root / "training-pairs"

    @property
    def config(self) -> Path:
        return self.root / "config.json"

    @property
    def style_profile(self) -> Path:
        return self.root / "style-profile.json"


class Repository:
    def __init__(self, paths: AppPaths | None = None) -> None:
        self.paths = paths or AppPaths.default()
        self.paths.sessions.mkdir(parents=True, exist_ok=True)
        self.paths.training_pairs.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write_json(path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(path)

    def _session_path(self, session_id: str) -> Path:
        if not session_id or not session_id.isalnum():
            raise ValueError("invalid session id")
        return self.paths.sessions / f"{session_id}.json"

    def create_session(
        self,
        title: str,
        *,
        url: str = "",
        platform: str = "TryHackMe",
        difficulty: str = "Unknown",
    ) -> Session:
        active = self.active_session()
        if active:
            raise ValueError(f"finish the active session first: {active.title} ({active.id})")
        session = Session(title=title, url=url, platform=platform, difficulty=difficulty)
        self.save_session(session)
        return session

    def save_session(self, session: Session) -> None:
        self._write_json(self._session_path(session.id), session.to_dict())

    def get_session(self, session_id: str) -> Session:
        path = self._session_path(session_id)
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise KeyError(f"unknown session: {session_id}") from exc
        return Session.from_dict(value)

    def list_sessions(self) -> list[Session]:
        sessions: list[Session] = []
        for path in self.paths.sessions.glob("*.json"):
            try:
                sessions.append(Session.from_dict(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        return sorted(sessions, key=lambda item: item.updated_at, reverse=True)

    def active_session(self) -> Session | None:
        return next((session for session in self.list_sessions() if session.status == "active"), None)

    def add_event(self, session_id: str, event: Event) -> Session:
        session = self.get_session(session_id)
        if session.status != "active":
            raise ValueError("cannot add events to a completed session")
        session.add_event(event)
        self.save_session(session)
        return session

    def add_review_event(self, session_id: str, event: Event) -> Session:
        """Add manual evidence while reviewing either an active or completed session."""

        session = self.get_session(session_id)
        session.add_event(event)
        self.save_session(session)
        return session

    def finish_session(self, session_id: str) -> Session:
        session = self.get_session(session_id)
        session.finish()
        self.save_session(session)
        return session

    def delete_event(self, session_id: str, event_id: str) -> Session:
        session = self.get_session(session_id)
        retained = [event for event in session.events if event.id != event_id]
        if len(retained) == len(session.events):
            raise KeyError(f"unknown event: {event_id}")
        session.events = retained
        session.updated_at = utc_now()
        self.save_session(session)
        return session

    def attach_event_output(self, session_id: str, event_id: str, output: str) -> tuple[Session, Event]:
        session = self.get_session(session_id)
        event = next((item for item in session.events if item.id == event_id), None)
        if not event:
            raise KeyError(f"unknown event: {event_id}")
        if event.kind != "command":
            raise ValueError("terminal output can only be attached to a command event")
        event.output = output.rstrip()
        session.updated_at = utc_now()
        self.save_session(session)
        return session, event

    def update_event(
        self,
        session_id: str,
        event_id: str,
        *,
        kind: str | None = None,
        text: str | None = None,
    ) -> tuple[Session, Event]:
        session = self.get_session(session_id)
        event = next((item for item in session.events if item.id == event_id), None)
        if not event:
            raise KeyError(f"unknown event: {event_id}")
        if kind is not None:
            normalized = kind.strip().lower()
            if normalized not in EVENT_KINDS:
                raise ValueError(f"unsupported event kind: {kind}")
            event.kind = normalized
        if text is not None:
            normalized_text = text.strip()
            if not normalized_text:
                raise ValueError("event text cannot be empty")
            if len(normalized_text.encode("utf-8")) > 131_072:
                raise ValueError("event text exceeds the 128 KiB limit")
            event.text = normalized_text
        session.updated_at = utc_now()
        self.save_session(session)
        return session, event

    def update_event_kind(self, session_id: str, event_id: str, kind: str) -> tuple[Session, Event]:
        return self.update_event(session_id, event_id, kind=kind)

    def get_or_create_token(self) -> str:
        config = self.read_config()
        token = str(config.get("extension_token") or "")
        if token:
            return token
        token = secrets.token_urlsafe(32)
        config["extension_token"] = token
        self._write_json(self.paths.config, config)
        try:
            self.paths.config.chmod(0o600)
        except OSError:
            pass
        return token

    def read_config(self) -> dict[str, Any]:
        try:
            value = json.loads(self.paths.config.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {}

    def read_ai_config(self) -> dict[str, Any]:
        value = self.read_config().get("ai") or {}
        return dict(value) if isinstance(value, dict) else {}

    def save_ai_config(self, value: dict[str, Any]) -> None:
        config = self.read_config()
        config["ai"] = dict(value)
        self._write_json(self.paths.config, config)

    def read_style_profile(self) -> dict[str, Any]:
        try:
            value = json.loads(self.paths.style_profile.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {}

    def save_style_profile(self, profile: dict[str, Any]) -> None:
        self._write_json(self.paths.style_profile, profile)

    def save_training_pair(self, session_id: str, value: dict[str, Any]) -> Path:
        path = self.paths.training_pairs / f"{session_id}.json"
        self._write_json(path, value)
        return path

    def list_training_pairs(self) -> list[dict[str, Any]]:
        pairs: list[dict[str, Any]] = []
        for path in sorted(self.paths.training_pairs.glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(value, dict):
                pairs.append(value)
        return pairs
