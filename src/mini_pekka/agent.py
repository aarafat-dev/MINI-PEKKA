"""Local terminal client and safe Bash history hook."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class AgentClient:
    def __init__(self, server_url: str, timeout_seconds: int = 3) -> None:
        self.server_url = server_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        parsed = urlparse(self.server_url)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("the terminal MVP only connects to the loopback companion")

    def _post(self, path: str, body: dict[str, Any], token: str = "") -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["X-Mini-Pekka-Agent"] = token
        request = Request(
            self.server_url + path,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                value = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(detail).get("error", detail)
            except json.JSONDecodeError:
                message = detail
            raise RuntimeError(f"companion rejected the terminal request: {message}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"could not reach the local companion: {exc}") from exc
        if not isinstance(value, dict):
            raise RuntimeError("companion returned an invalid terminal response")
        return value

    def claim(self, code: str, source: dict[str, str]) -> dict[str, Any]:
        normalized = "".join(character for character in code.upper() if character.isalnum())
        if len(normalized) != 8:
            raise ValueError("pairing code must contain eight letters or digits")
        return self._post(f"/v1/pairings/{normalized}/claim", {"source": source})

    def record(
        self,
        token: str,
        command: str,
        *,
        cwd: str,
        exit_code: int,
        task: str = "",
    ) -> dict[str, Any]:
        return self._post(
            "/v1/agent/events",
            {
                "kind": "command",
                "text": command,
                "task": task,
                "cwd": cwd,
                "exit_code": exit_code,
            },
            token,
        )

    def attach_output(self, token: str, event_id: str, output: str) -> dict[str, Any]:
        return self._post(
            f"/v1/agent/events/{event_id}/output",
            {"output": output},
            token,
        )


def _bash_rcfile(
    python: str,
    bashrc: Path,
    error_log: Path,
    history_file: Path,
    last_event_file: Path,
    room_title: str,
) -> str:
    python_value = shlex.quote(python)
    bashrc_value = shlex.quote(str(bashrc))
    log_value = shlex.quote(str(error_log))
    history_value = shlex.quote(str(history_file))
    last_event_value = shlex.quote(str(last_event_file))
    prompt_title = room_title.replace("\\", "\\\\").replace("'", "")[:36]
    return f"""# Generated for one MINI-PEKKA terminal session.
if [[ -f {bashrc_value} ]]; then
  source {bashrc_value}
fi

export HISTCONTROL="${{HISTCONTROL:+${{HISTCONTROL}}:}}ignorespace"
export HISTFILE={history_value}
export HISTFILESIZE=10000
export HISTSIZE=10000
builtin history -c
builtin history -r "$HISTFILE"
export MINI_PEKKA_CAPTURE=1
export MINI_PEKKA_TASK=""
export MINI_PEKKA_LAST_EVENT_FILE={last_event_value}
__MINI_PEKKA_LAST_HISTORY_ID=0

mini-pekka-pause() {{ export MINI_PEKKA_CAPTURE=0; : > "$MINI_PEKKA_LAST_EVENT_FILE"; printf 'MINI-PEKKA command capture paused.\\n'; }}
mini-pekka-resume() {{ export MINI_PEKKA_CAPTURE=1; : > "$MINI_PEKKA_LAST_EVENT_FILE"; printf 'MINI-PEKKA command capture resumed.\\n'; }}
mini-pekka-task() {{ export MINI_PEKKA_TASK="$*"; : > "$MINI_PEKKA_LAST_EVENT_FILE"; printf 'MINI-PEKKA task: %s\\n' "${{MINI_PEKKA_TASK:-unassigned}}"; }}
mini-pekka-output() {{
  if [[ $# -ne 1 || ! -f "$1" ]]; then
    printf 'Usage: mini-pekka-output FILE (attach FILE to the preceding captured command)\\n' >&2
    return 2
  fi
  local __mini_pekka_event_id
  __mini_pekka_event_id="$(<"$MINI_PEKKA_LAST_EVENT_FILE")"
  if [[ -z "$__mini_pekka_event_id" ]]; then
    printf 'No preceding captured command is available for output.\\n' >&2
    return 2
  fi
  if {python_value} -m mini_pekka.agent output --event-id "$__mini_pekka_event_id" < "$1" 2>>{log_value}; then
    : > "$MINI_PEKKA_LAST_EVENT_FILE"
    printf 'Selected output attached.\\n'
  else
    printf 'Could not attach selected output; see {log_value}.\\n' >&2
    return 1
  fi
}}

__mini_pekka_capture_command() {{
  local __mini_pekka_status=$?
  local __mini_pekka_history_id="${{HISTCMD:-0}}"
  if [[ "$MINI_PEKKA_CAPTURE" != "1" || "$__mini_pekka_history_id" == "$__MINI_PEKKA_LAST_HISTORY_ID" ]]; then
    return "$__mini_pekka_status"
  fi
  __MINI_PEKKA_LAST_HISTORY_ID="$__mini_pekka_history_id"
  local __mini_pekka_command
  local __mini_pekka_history_line
  __mini_pekka_history_line="$(HISTTIMEFORMAT= builtin history 1 2>/dev/null)" || return "$__mini_pekka_status"
  if [[ "$__mini_pekka_history_line" =~ ^[[:space:]]*[0-9]+[[:space:]]+(.*)$ ]]; then
    __mini_pekka_command="${{BASH_REMATCH[1]}}"
  else
    return "$__mini_pekka_status"
  fi
  if [[ -z "$__mini_pekka_command" || "$__mini_pekka_command" == mini-pekka-* ]]; then
    return "$__mini_pekka_status"
  fi
  printf '%s' "$__mini_pekka_command" | {python_value} -m mini_pekka.agent record \
    --cwd "$PWD" --exit-code "$__mini_pekka_status" --task "${{MINI_PEKKA_TASK:-}}" 2>>{log_value}
  return "$__mini_pekka_status"
}}

if declare -p PROMPT_COMMAND 2>/dev/null | command grep -q 'declare -a'; then
  PROMPT_COMMAND=(__mini_pekka_capture_command "${{PROMPT_COMMAND[@]}}")
else
  PROMPT_COMMAND="__mini_pekka_capture_command${{PROMPT_COMMAND:+;$PROMPT_COMMAND}}"
fi
PS1='[MINI-PEKKA:{prompt_title}] '"${{PS1:-\\u@\\h:\\w\\$ }}"
"""


def run_terminal(code: str, server_url: str, data_dir: Path, shell: str = "/bin/bash") -> int:
    shell_path = shutil.which(shell) if "/" not in shell else shell
    if not shell_path or Path(shell_path).name != "bash":
        raise ValueError("the first terminal recorder supports Bash only")

    client = AgentClient(server_url)
    source = {"type": "local-shell", "hostname": socket.gethostname(), "shell": "bash"}
    claimed = client.claim(code, source)
    token = str(claimed["agent_token"])
    room_title = str(claimed["session"]["title"])

    runtime_dir = data_dir / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    error_log = runtime_dir / "terminal-agent-errors.log"
    bashrc = Path.home() / ".bashrc"
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="terminal-",
        suffix=".history",
        dir=runtime_dir,
        delete=False,
    ) as history_handle:
        history_path = Path(history_handle.name)
    history_path.chmod(0o600)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="terminal-",
        suffix=".last-event",
        dir=runtime_dir,
        delete=False,
    ) as last_event_handle:
        last_event_path = Path(last_event_handle.name)
    last_event_path.chmod(0o600)
    rc_text = _bash_rcfile(
        sys.executable,
        bashrc,
        error_log,
        history_path,
        last_event_path,
        room_title,
    )

    environment = os.environ.copy()
    package_root = str(Path(__file__).resolve().parents[1])
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = package_root + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
    environment["MINI_PEKKA_AGENT_TOKEN"] = token
    environment["MINI_PEKKA_SERVER_URL"] = server_url

    print(f"Connected terminal to: {room_title}")
    print("Commands entered in this Bash session will be recorded after you press Enter.")
    print("Use mini-pekka-task NAME, mini-pekka-output FILE, mini-pekka-pause, mini-pekka-resume, or prefix a private command with one space.")
    print("Run exit when you are done. Password prompts and keystrokes are not recorded.\n")

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="terminal-",
        suffix=".bashrc",
        dir=runtime_dir,
        delete=False,
    ) as handle:
        handle.write(rc_text)
        rc_path = Path(handle.name)
    try:
        return subprocess.call([shell_path, "--rcfile", str(rc_path), "-i"], env=environment)
    finally:
        rc_path.unlink(missing_ok=True)
        history_path.unlink(missing_ok=True)
        last_event_path.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m mini_pekka.agent")
    subcommands = parser.add_subparsers(dest="command_name", required=True)
    record = subcommands.add_parser("record")
    record.add_argument("--cwd", required=True)
    record.add_argument("--exit-code", required=True, type=int)
    record.add_argument("--task", default="")
    output = subcommands.add_parser("output")
    output.add_argument("--event-id", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command_name == "record":
        last_event_path_value = os.environ.get("MINI_PEKKA_LAST_EVENT_FILE", "")
        last_event_path = Path(last_event_path_value) if last_event_path_value else None
        if last_event_path:
            last_event_path.write_text("", encoding="utf-8")
        command = sys.stdin.read()
        if not command.strip():
            return 0
        token = os.environ.get("MINI_PEKKA_AGENT_TOKEN", "")
        server_url = os.environ.get("MINI_PEKKA_SERVER_URL", "http://127.0.0.1:8765")
        if not token:
            print("terminal agent token is missing", file=sys.stderr)
            return 1
        try:
            payload = AgentClient(server_url).record(
                token,
                command,
                cwd=args.cwd,
                exit_code=args.exit_code,
                task=args.task,
            )
        except (ValueError, RuntimeError) as exc:
            print(exc, file=sys.stderr)
            return 1
        if last_event_path:
            last_event_path.write_text(str(payload["event"]["id"]), encoding="utf-8")
            last_event_path.chmod(0o600)
        return 0
    if args.command_name == "output":
        raw_output = sys.stdin.buffer.read(131_073)
        if len(raw_output) > 131_072:
            print("selected terminal output exceeds the 128 KiB limit", file=sys.stderr)
            return 1
        output_text = raw_output.decode("utf-8", errors="replace")
        if not output_text.strip():
            print("selected terminal output cannot be empty", file=sys.stderr)
            return 1
        token = os.environ.get("MINI_PEKKA_AGENT_TOKEN", "")
        server_url = os.environ.get("MINI_PEKKA_SERVER_URL", "http://127.0.0.1:8765")
        if not token:
            print("terminal agent token is missing", file=sys.stderr)
            return 1
        try:
            AgentClient(server_url).attach_output(token, args.event_id, output_text)
        except (ValueError, RuntimeError) as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
