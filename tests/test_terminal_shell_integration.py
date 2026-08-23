from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from mini_pekka.pairing import PairingRegistry
from mini_pekka.service import ApiHandler
from mini_pekka.storage import AppPaths, Repository


class TerminalShellIntegrationTests(unittest.TestCase):
    def test_bash_session_captures_commands_and_respects_private_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = Repository(AppPaths(root / "data"))
            session = repository.create_session("Shell Room")
            registry = PairingRegistry()
            code, _ = registry.create(session.id, session.title)
            handler = type(
                "TerminalTestApiHandler",
                (ApiHandler,),
                {
                    "repository": repository,
                    "extension_token": "extension-token",
                    "download_tickets": {},
                    "download_lock": threading.Lock(),
                    "pairings": registry,
                },
            )
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                environment = os.environ.copy()
                environment["HOME"] = str(root / "home")
                environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
                (root / "home").mkdir()
                selected_output = root / "selected-output.txt"
                command = [
                    sys.executable,
                    "-m",
                    "mini_pekka",
                    "--data-dir",
                    str(root / "agent-data"),
                    "terminal",
                    code,
                    "--server-url",
                    f"http://127.0.0.1:{server.server_port}",
                ]
                process = subprocess.Popen(
                    ["script", "-q", "-e", "-c", shlex.join(command), "/dev/null"],
                    text=True,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=environment,
                )
                time.sleep(0.4)
                assert process.stdin is not None
                for line in (
                    "mini-pekka-task Enumeration",
                    "echo captured-command",
                    f"printf '22/tcp open ssh\\n' > {shlex.quote(str(selected_output))}",
                    f"mini-pekka-output {shlex.quote(str(selected_output))}",
                    " echo private-command",
                    "mini-pekka-pause",
                    "echo paused-command",
                    "mini-pekka-resume",
                    "false",
                    "exit",
                ):
                    process.stdin.write(line + "\n")
                    process.stdin.flush()
                    time.sleep(0.55)
                stdout, stderr = process.communicate(timeout=15)
                completed = SimpleNamespace(
                    returncode=process.returncode,
                    stdout=stdout,
                    stderr=stderr,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertIn(completed.returncode, {0, 1}, completed.stderr)
            recorded = repository.get_session(session.id).events
            commands = [event.text for event in recorded]
            agent_log_path = root / "agent-data" / "runtime" / "terminal-agent-errors.log"
            agent_log = agent_log_path.read_text(encoding="utf-8") if agent_log_path.exists() else ""
            debug = f"stdout={completed.stdout!r}\nstderr={completed.stderr!r}\nagent_log={agent_log!r}\ncommands={commands!r}"
            self.assertIn("echo captured-command", commands, debug)
            self.assertIn("false", commands)
            self.assertNotIn("echo private-command", commands)
            self.assertNotIn("echo paused-command", commands)
            self.assertTrue(all(not command.startswith("mini-pekka-") for command in commands))
            captured = next(event for event in recorded if event.text == "echo captured-command")
            failed = next(event for event in recorded if event.text == "false")
            output_command = next(event for event in recorded if event.text.startswith("printf '22/tcp"))
            self.assertEqual(captured.task, "Enumeration")
            self.assertEqual(output_command.output, "22/tcp open ssh")
            self.assertEqual(failed.metadata["exit_code"], 1)


if __name__ == "__main__":
    unittest.main()
