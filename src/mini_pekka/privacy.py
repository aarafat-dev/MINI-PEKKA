"""Replace sensitive values before any session data crosses the local boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Callable, Match, Pattern

from .models import Session


_PRIVATE_KEY = re.compile(
    r"-----BEGIN(?: [A-Z0-9]+)? PRIVATE KEY-----.*?-----END(?: [A-Z0-9]+)? PRIVATE KEY-----",
    re.DOTALL,
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_CTF_FLAG = re.compile(r"\b(?:THM|HTB|FLAG|PWN)\{[^}\n]+\}", re.IGNORECASE)
_IPV4 = re.compile(
    r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1?\d?\d)"
    r"(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.])"
)
_BEARER = re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([^\s\"']+)")
_COOKIE = re.compile(r"(?im)^(Cookie\s*:\s*)([^\r\n]+)$")
_PASSWORD_ARGUMENT = re.compile(r"(?i)(--?(?:password|passwd|token|api-key)(?:=|\s+))([^\s]+)")
_ASSIGNED_SECRET = re.compile(
    r'''(?ix)
    (?P<label>["']?\b(?:password|passwd|pwd|secret|token|api[_-]?key)\b["']?\s*[:=]\s*)
    (?P<quote>["']?)
    (?P<value>[^\s,;}"']+)
    (?P=quote)
    '''
)


@dataclass(slots=True)
class PlaceholderMap:
    """A local-only reversible mapping; never include it in an AI request."""

    values: dict[str, str] = field(default_factory=dict)
    _reverse: dict[tuple[str, str], str] = field(default_factory=dict)
    _counters: dict[str, int] = field(default_factory=dict)

    def token_for(self, category: str, value: str) -> str:
        key = (category, value)
        if key in self._reverse:
            return self._reverse[key]
        self._counters[category] = self._counters.get(category, 0) + 1
        token = f"<{category}_{self._counters[category]}>"
        self.values[token] = value
        self._reverse[key] = token
        return token

    def restore(self, text: str) -> str:
        result = text
        for token, original in sorted(self.values.items(), key=lambda item: len(item[0]), reverse=True):
            result = result.replace(token, original)
        return result


def _whole_match(mapping: PlaceholderMap, category: str) -> Callable[[Match[str]], str]:
    return lambda match: mapping.token_for(category, match.group(0))


def _suffix_match(
    mapping: PlaceholderMap,
    category: str,
    prefix_group: int | str,
    secret_group: int | str,
) -> Callable[[Match[str]], str]:
    def replace(match: Match[str]) -> str:
        return f"{match.group(prefix_group)}{mapping.token_for(category, match.group(secret_group))}"

    return replace


def sanitize_text(text: str, mapping: PlaceholderMap | None = None) -> tuple[str, PlaceholderMap]:
    """Sanitize text while assigning stable placeholders within one request."""

    mapping = mapping or PlaceholderMap()
    result = str(text)
    whole_patterns: tuple[tuple[Pattern[str], str], ...] = (
        (_PRIVATE_KEY, "PRIVATE_KEY"),
        (_JWT, "JWT"),
        (_AWS_KEY, "AWS_KEY"),
        (_CTF_FLAG, "FLAG"),
        (_IPV4, "IP"),
    )
    for pattern, category in whole_patterns:
        result = pattern.sub(_whole_match(mapping, category), result)

    result = _BEARER.sub(_suffix_match(mapping, "BEARER_TOKEN", 1, 2), result)
    result = _COOKIE.sub(_suffix_match(mapping, "COOKIE", 1, 2), result)
    result = _PASSWORD_ARGUMENT.sub(_suffix_match(mapping, "SECRET", 1, 2), result)

    def replace_assignment(match: Match[str]) -> str:
        quote = match.group("quote")
        token = mapping.token_for("SECRET", match.group("value"))
        return f"{match.group('label')}{quote}{token}{quote}"

    result = _ASSIGNED_SECRET.sub(replace_assignment, result)
    return result, mapping


def sanitize_session(session: Session) -> tuple[dict[str, Any], PlaceholderMap]:
    mapping = PlaceholderMap()

    def clean(value: str) -> str:
        sanitized, _ = sanitize_text(value, mapping)
        return sanitized

    return {
        "id": session.id,
        "title": clean(session.title),
        "url": clean(session.url),
        "platform": session.platform,
        "difficulty": session.difficulty,
        "status": session.status,
        "created_at": session.created_at,
        "finished_at": session.finished_at,
        "events": [
            {
                "id": event.id,
                "kind": event.kind,
                "text": clean(event.text),
                "task": clean(event.task),
                "source": event.source,
                "output": clean(event.output),
                "metadata": {
                    str(key): clean(str(value)) if isinstance(value, str) else value
                    for key, value in event.metadata.items()
                },
                "created_at": event.created_at,
            }
            for event in session.events
        ],
    }, mapping
