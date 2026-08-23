"""Deterministic Obsidian Markdown renderer used without AI and as a fallback."""

from __future__ import annotations

from collections import defaultdict
import re
from typing import Iterable

from .models import Event, Session
from .headings import room_task_headings
from .privacy import PlaceholderMap, sanitize_session


def _yaml(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _fence(text: str) -> str:
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _bullet(text: str, prefix: str = "") -> str:
    return f"- {prefix}{text.replace(chr(10), chr(10) + '    ')}"


def _bullets(events: Iterable[Event]) -> list[str]:
    result: list[str] = []
    for event in events:
        result.append(_bullet(event.text))
        if event.output:
            fence = _fence(event.output)
            result.extend(["", f"{fence}text", event.output, fence])
    return result


def _append_command(lines: list[str], event: Event) -> None:
    fence = _fence(event.text)
    lines.extend([f"{fence}shell", event.text, fence, ""])
    cwd = event.metadata.get("cwd", "")
    exit_code = event.metadata.get("exit_code", "")
    details = []
    if cwd:
        details.append(f"cwd: `{cwd}`")
    if exit_code != "":
        details.append(f"exit: `{exit_code}`")
    if details:
        lines.extend([f"> {' · '.join(details)}", ""])
    if event.output:
        output_fence = _fence(event.output)
        lines.extend([
            "<details>",
            "<summary>Selected output</summary>",
            "",
            f"{output_fence}text",
            event.output,
            output_fence,
            "",
            "</details>",
            "",
        ])


def render_markdown(
    session: Session,
    *,
    sanitize: bool = True,
    ai_summary: str = "",
) -> tuple[str, PlaceholderMap]:
    """Return a useful evidence-grounded draft and its local placeholder map."""

    mapping = PlaceholderMap()
    working = session
    if sanitize:
        value, mapping = sanitize_session(session)
        working = Session.from_dict(value)

    by_kind: dict[str, list[Event]] = defaultdict(list)
    for event in working.events:
        by_kind[event.kind].append(event)

    created = working.created_at[:10]
    lines: list[str] = [
        "---",
        f"title: {_yaml(working.title)}",
        f"platform: {_yaml(working.platform)}",
        f"room: {_yaml(working.title)}",
        f"difficulty: {_yaml(working.difficulty)}",
        f"status: {_yaml(working.status)}",
        f"date: {_yaml(created)}",
        "tags: [tryhackme, cybersecurity, writeup]",
        "---",
        "",
        f"# {working.title}",
        "",
        "> [!info] Session",
        f"> **Platform:** {working.platform}  ",
        f"> **Difficulty:** {working.difficulty}  ",
        f"> **Source:** {working.url or 'Not recorded'}",
        "",
    ]

    if ai_summary.strip():
        lines.extend(["## AI Summary", "", ai_summary.strip(), ""])

    if by_kind["objective"]:
        lines.extend(["## Objective", "", *_bullets(by_kind["objective"]), ""])

    if by_kind["task"]:
        automatic = [event.text for event in by_kind["task"] if event.source == "firefox-auto"]
        manual = [event for event in by_kind["task"] if event.source != "firefox-auto"]
        task_lines = [f"- {heading}" for heading in room_task_headings(automatic)]
        task_lines.extend(_bullets(manual))
        lines.extend(["## Room Tasks", "", *task_lines, ""])

    if by_kind["question"]:
        lines.extend(["## Questions", "", *_bullets(by_kind["question"]), ""])

    commands = by_kind["command"]
    if commands:
        lines.extend(["## Investigation", ""])
        grouped_commands: dict[str, list[Event]] = defaultdict(list)
        for event in commands:
            grouped_commands[event.task or "Commands"].append(event)
        for task, events in grouped_commands.items():
            lines.extend([f"### {task}", ""])
            for event in events:
                _append_command(lines, event)

    findings = by_kind["finding"] + by_kind["observation"]
    if findings:
        lines.extend(["## Findings", ""])
        for event in findings:
            prefix = f"**{event.task}:** " if event.task else ""
            lines.append(_bullet(event.text, prefix))
        lines.append("")

    if by_kind["highlight"]:
        lines.extend(["## Captured Context", "", *_bullets(by_kind["highlight"]), ""])

    if by_kind["lesson"]:
        lines.extend(["## Lessons Learned", "", *_bullets(by_kind["lesson"]), ""])

    warning = (
        "The AI summary may be inaccurate; captured evidence below is preserved for verification."
        if ai_summary.strip()
        else "This draft organizes recorded evidence but does not infer unrecorded steps."
    )
    lines.extend([
        "> [!warning] Review before publishing",
        f"> {warning}",
        "",
        "## Graph Links",
        "",
        "- [[TryHackMe]]",
        "",
    ])
    markdown = "\n".join(lines)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).rstrip() + "\n"
    return markdown, mapping
