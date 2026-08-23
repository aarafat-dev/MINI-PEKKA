"""Create and export reviewed, sanitized fine-tuning examples."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from .ai import SYSTEM_PROMPT, build_user_prompt
from .models import Session
from .privacy import sanitize_session, sanitize_text
from .storage import Repository
from .style import style_prompt


def create_pair(session: Session, corrected_markdown: str, profile: dict[str, Any]) -> dict[str, Any]:
    if len(corrected_markdown.strip()) < 80:
        raise ValueError("corrected note is too short to be a useful approved example")
    sanitized_session, mapping = sanitize_session(session)
    sanitized_note, _ = sanitize_text(corrected_markdown, mapping)
    return {
        "schema_version": 1,
        "session_id": session.id,
        "approved_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "input": sanitized_session,
        "style": style_prompt(profile),
        "output": sanitized_note.strip() + "\n",
        "privacy": "Sanitized placeholders only; reversible mapping intentionally omitted.",
    }


def _messages(pair: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(pair["input"], str(pair.get("style") or ""))},
        {"role": "assistant", "content": pair["output"]},
    ]


def _is_validation(session_id: str, ratio: float) -> bool:
    bucket = int(hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF
    return bucket < ratio


def export_jsonl(repository: Repository, output: Path, validation_ratio: float = 0.2) -> tuple[int, int]:
    if not 0 <= validation_ratio < 1:
        raise ValueError("validation ratio must be between 0 (inclusive) and 1 (exclusive)")
    pairs = repository.list_training_pairs()
    if not pairs:
        raise ValueError("no approved training pairs are available")

    training: list[str] = []
    validation: list[str] = []
    for pair in pairs:
        row = json.dumps({"messages": _messages(pair)}, ensure_ascii=False)
        target = validation if _is_validation(str(pair["session_id"]), validation_ratio) else training
        target.append(row)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(training) + ("\n" if training else ""), encoding="utf-8")
    validation_path = output.with_name(f"{output.stem}.validation{output.suffix or '.jsonl'}")
    validation_path.write_text("\n".join(validation) + ("\n" if validation else ""), encoding="utf-8")
    return len(training), len(validation)
