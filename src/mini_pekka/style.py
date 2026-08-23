"""Read-only extraction of structural style signals from an Obsidian folder."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_FENCE = re.compile(r"^```([A-Za-z0-9_+-]*)\s*$", re.MULTILINE)
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)


def _frontmatter_keys(text: str) -> list[str]:
    match = _FRONTMATTER.match(text)
    if not match:
        return []
    result: list[str] = []
    for line in match.group(1).splitlines():
        key = line.split(":", 1)[0].strip()
        if key and not line.startswith((" ", "\t", "-")):
            result.append(key)
    return result


def build_style_profile(vault_folder: Path) -> dict[str, Any]:
    """Aggregate formatting signals without retaining note bodies or secrets."""

    folder = vault_folder.expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"not a directory: {folder}")

    headings: Counter[str] = Counter()
    heading_levels: Counter[str] = Counter()
    frontmatter: Counter[str] = Counter()
    code_languages: Counter[str] = Counter()
    note_count = 0
    callout_notes = 0
    wiki_link_notes = 0
    horizontal_rule_notes = 0

    for path in folder.rglob("*.md"):
        if "_Graph Nodes" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        note_count += 1
        for marks, heading in _HEADING.findall(text):
            normalized = re.sub(r"^\d+(?:\.\d+)*[.)]?\s*[-–—:]?\s*", "", heading).strip()
            normalized = re.sub(r"[^\w &/+.-]", "", normalized).strip()
            if normalized:
                headings[normalized] += 1
            heading_levels[str(len(marks))] += 1
        frontmatter.update(_frontmatter_keys(text))
        code_languages.update(language or "plain" for language in _FENCE.findall(text))
        callout_notes += int("> [!" in text)
        wiki_link_notes += int("[[" in text and "]]" in text)
        horizontal_rule_notes += int("\n---\n" in text)

    if not note_count:
        raise ValueError(f"no Markdown room notes found in {folder}")

    return {
        "source": str(folder),
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "note_count": note_count,
        "common_headings": [
            {"heading": heading, "count": count}
            for heading, count in headings.most_common(24)
        ],
        "heading_levels": dict(heading_levels.most_common()),
        "frontmatter_keys": [key for key, _ in frontmatter.most_common()],
        "code_languages": [language for language, _ in code_languages.most_common(12)],
        "uses_callouts": callout_notes / note_count >= 0.25,
        "uses_wikilinks": wiki_link_notes / note_count >= 0.25,
        "uses_horizontal_rules": horizontal_rule_notes / note_count >= 0.25,
        "privacy": "This profile contains aggregate structure only; note bodies are not retained.",
    }


def style_prompt(profile: dict[str, Any]) -> str:
    if not profile:
        return "Use clear Obsidian Markdown with concise evidence-grounded sections."
    headings = ", ".join(item["heading"] for item in profile.get("common_headings", [])[:12])
    frontmatter = ", ".join(profile.get("frontmatter_keys", [])[:12])
    return (
        "Match this aggregate Obsidian style without copying old note content. "
        f"Common headings: {headings or 'not available'}. "
        f"Frontmatter keys: {frontmatter or 'not available'}. "
        f"Use callouts: {bool(profile.get('uses_callouts'))}. "
        f"Use wiki-links: {bool(profile.get('uses_wikilinks'))}."
    )

