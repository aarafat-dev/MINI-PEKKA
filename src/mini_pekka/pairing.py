"""Short-lived pairing codes and terminal-agent credentials."""

from __future__ import annotations

from dataclasses import dataclass
import secrets
import threading
import time
from typing import Any


_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


@dataclass(frozen=True, slots=True)
class AgentConnection:
    token: str
    session_id: str
    session_title: str
    source: dict[str, str]
    expires_at: float


class PairingRegistry:
    """In-memory capability registry; restarting the companion invalidates it."""

    def __init__(self) -> None:
        self._pairings: dict[str, dict[str, Any]] = {}
        self._agents: dict[str, AgentConnection] = {}
        self._lock = threading.Lock()

    @staticmethod
    def normalize_code(code: str) -> str:
        return "".join(character for character in code.upper() if character.isalnum())

    def _cleanup(self, now: float) -> None:
        for code in [key for key, value in self._pairings.items() if value["expires_at"] <= now]:
            self._pairings.pop(code, None)
        for token in [key for key, value in self._agents.items() if value.expires_at <= now]:
            self._agents.pop(token, None)

    def create(self, session_id: str, session_title: str, lifetime_seconds: int = 600) -> tuple[str, int]:
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            while True:
                raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
                if raw not in self._pairings:
                    break
            self._pairings[raw] = {
                "session_id": session_id,
                "session_title": session_title,
                "expires_at": now + lifetime_seconds,
            }
        return f"{raw[:4]}-{raw[4:]}", lifetime_seconds

    def claim(self, code: str, source: dict[str, str], lifetime_seconds: int = 43_200) -> AgentConnection:
        normalized = self.normalize_code(code)
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            pairing = self._pairings.pop(normalized, None)
            if not pairing:
                raise ValueError("pairing code is invalid, expired, or already used")
            token = secrets.token_urlsafe(32)
            connection = AgentConnection(
                token=token,
                session_id=str(pairing["session_id"]),
                session_title=str(pairing["session_title"]),
                source={str(key): str(value) for key, value in source.items()},
                expires_at=now + lifetime_seconds,
            )
            self._agents[token] = connection
            return connection

    def resolve(self, token: str) -> AgentConnection | None:
        now = time.monotonic()
        with self._lock:
            self._cleanup(now)
            return self._agents.get(token)

