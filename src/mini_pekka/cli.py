"""Command-line entry point for recording, generating, and curating notes."""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import sys

from . import __version__
from .agent import run_terminal
from .ai import CLOUDFLARE_MODEL, ModelConfig, RemoteModelClient
from .models import EVENT_KINDS, Event
from .render import render_markdown
from .service import serve
from .storage import AppPaths, Repository
from .style import build_style_profile
from .training import create_pair, export_jsonl


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mini-pekka",
        description="Capture TryHackMe work locally and generate evidence-grounded Obsidian notes.",
    )
    parser.add_argument("--data-dir", type=Path, help="local application data directory")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command_name", required=True)

    start = commands.add_parser("start", help="start a room session")
    start.add_argument("title")
    start.add_argument("--url", default="")
    start.add_argument("--platform", default="TryHackMe")
    start.add_argument("--difficulty", default="Unknown")

    add = commands.add_parser("add", help="add an event to an active session")
    add.add_argument("session_id")
    add.add_argument("kind", choices=sorted(EVENT_KINDS))
    add.add_argument("text")
    add.add_argument("--task", default="")
    add.add_argument("--output-file", type=Path)

    finish = commands.add_parser("finish", help="mark a session completed")
    finish.add_argument("session_id")

    show = commands.add_parser("show", help="show one session as JSON")
    show.add_argument("session_id")

    commands.add_parser("list", help="list recorded sessions")

    generate = commands.add_parser("generate", help="generate Markdown from a session")
    generate.add_argument("session_id")
    generate.add_argument(
        "--mode",
        choices=("template", "ai_summary", "ai_full", "ai"),
        default="template",
    )
    generate.add_argument("-o", "--output", type=Path)
    generate.add_argument(
        "--restore-private",
        action="store_true",
        help="restore local placeholders in the private output; review before sharing",
    )

    profile = commands.add_parser("profile-vault", help="learn aggregate style without retaining note bodies")
    profile.add_argument("vault_folder", type=Path)

    pair = commands.add_parser("approve-pair", help="approve a corrected note as a sanitized training pair")
    pair.add_argument("session_id")
    pair.add_argument("corrected_note", type=Path)

    export = commands.add_parser("export-dataset", help="export approved pairs as chat JSONL")
    export.add_argument("output", type=Path)
    export.add_argument("--validation-ratio", type=float, default=0.2)

    server = commands.add_parser("serve", help="run the Firefox companion service on loopback")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8765)

    terminal = commands.add_parser("terminal", help="pair and open a command-recording Bash session")
    terminal.add_argument("pairing_code")
    terminal.add_argument("--server-url", default="http://127.0.0.1:8765")
    terminal.add_argument("--shell", default="/bin/bash")

    commands.add_parser("token", help="print the Firefox extension token")

    configure_ai = commands.add_parser("configure-ai", help="configure a zero-cost MINI-PEKKA provider")
    configure_ai.add_argument("account_id", help="Cloudflare account ID")
    configure_ai.add_argument("--model", default=CLOUDFLARE_MODEL)
    commands.add_parser("ai-status", help="show AI configuration without revealing its token")
    return parser


def _repository(data_dir: Path | None) -> Repository:
    return Repository(AppPaths(data_dir.expanduser().resolve())) if data_dir else Repository()


def _write_or_print(markdown: str, output: Path | None) -> None:
    if not output:
        sys.stdout.write(markdown)
        return
    output = output.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(markdown, encoding="utf-8")
    print(f"Created {output}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repository = _repository(args.data_dir)

    try:
        if args.command_name == "start":
            session = repository.create_session(
                args.title,
                url=args.url,
                platform=args.platform,
                difficulty=args.difficulty,
            )
            print(session.id)
            return 0

        if args.command_name == "add":
            output = ""
            if args.output_file:
                output = args.output_file.expanduser().read_text(encoding="utf-8")
            event = Event(kind=args.kind, text=args.text, task=args.task, output=output, source="cli")
            repository.add_event(args.session_id, event)
            print(event.id)
            return 0

        if args.command_name == "finish":
            session = repository.finish_session(args.session_id)
            print(f"Completed {session.title}")
            return 0

        if args.command_name == "show":
            print(json.dumps(repository.get_session(args.session_id).to_dict(), indent=2, ensure_ascii=False))
            return 0

        if args.command_name == "list":
            for session in repository.list_sessions():
                print(f"{session.id}\t{session.status}\t{session.title}")
            return 0

        if args.command_name == "generate":
            session = repository.get_session(args.session_id)
            if args.mode in {"ai", "ai_summary", "ai_full"}:
                client = RemoteModelClient(ModelConfig.from_environment(repository.read_ai_config()))
                if args.mode == "ai_full":
                    result = client.generate_full(session, repository.read_style_profile())
                    for decision in result.classifications:
                        if decision["applied"]:
                            print(
                                f"MINI-PEKKA: {decision['from_kind']} -> {decision['to_kind']} "
                                f"({decision['confidence']:.0%}): {decision['reason']}",
                                file=sys.stderr,
                            )
                else:
                    result = client.generate_summary(session, repository.read_style_profile())
                markdown = result.placeholder_map.restore(result.markdown) if args.restore_private else result.markdown
            else:
                markdown, mapping = render_markdown(session, sanitize=True)
                if args.restore_private:
                    markdown = mapping.restore(markdown)
            _write_or_print(markdown, args.output)
            return 0

        if args.command_name == "profile-vault":
            profile = build_style_profile(args.vault_folder)
            repository.save_style_profile(profile)
            print(json.dumps(profile, indent=2, ensure_ascii=False))
            return 0

        if args.command_name == "approve-pair":
            session = repository.get_session(args.session_id)
            corrected = args.corrected_note.expanduser().read_text(encoding="utf-8")
            value = create_pair(session, corrected, repository.read_style_profile())
            path = repository.save_training_pair(session.id, value)
            print(f"Saved sanitized approved pair to {path}")
            return 0

        if args.command_name == "export-dataset":
            training, validation = export_jsonl(repository, args.output.expanduser(), args.validation_ratio)
            print(f"Exported {training} training and {validation} validation examples")
            return 0

        if args.command_name == "serve":
            serve(repository, host=args.host, port=args.port)
            return 0

        if args.command_name == "terminal":
            return run_terminal(
                args.pairing_code,
                args.server_url,
                repository.paths.root,
                shell=args.shell,
            )

        if args.command_name == "token":
            print(repository.get_or_create_token())
            return 0

        if args.command_name == "configure-ai":
            token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
            if not token:
                token = getpass.getpass("Cloudflare Workers AI API token (input hidden): ").strip()
            config = ModelConfig.cloudflare(args.account_id, token, args.model)
            repository.save_ai_config(config.to_storage())
            print(f"Configured MINI-PEKKA with {config.model} on the Cloudflare Free plan.")
            return 0

        if args.command_name == "ai-status":
            try:
                config = ModelConfig.from_environment(repository.read_ai_config())
            except ValueError:
                print("MINI-PEKKA AI is not configured.")
                return 1
            print(f"MINI-PEKKA AI: {config.provider} / {config.model}")
            return 0
    except (OSError, UnicodeError, ValueError, KeyError, RuntimeError) as exc:
        parser.error(str(exc))
    return 2
