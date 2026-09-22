import tempfile
from pathlib import Path
import unittest

from bytetrace.agent import AgentClient, _bash_rcfile
from bytetrace.pairing import PairingRegistry


class PairingAndAgentTests(unittest.TestCase):
    def test_pairing_code_is_one_time(self) -> None:
        registry = PairingRegistry()
        code, expires_in = registry.create("session-1", "Room One")
        self.assertEqual(expires_in, 600)
        connection = registry.claim(code.lower(), {"hostname": "kali"})
        self.assertEqual(connection.session_id, "session-1")
        self.assertEqual(registry.resolve(connection.token), connection)
        with self.assertRaisesRegex(ValueError, "already used"):
            registry.claim(code, {"hostname": "other"})

    def test_agent_client_rejects_non_loopback_server(self) -> None:
        with self.assertRaisesRegex(ValueError, "loopback"):
            AgentClient("https://example.com")

    def test_bash_hook_has_explicit_privacy_controls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rcfile = _bash_rcfile(
                "/usr/bin/python3",
                root / ".bashrc",
                root / "errors.log",
                root / "history",
                root / "last-event",
                "Example Room",
            )
        self.assertIn("HISTCONTROL", rcfile)
        self.assertIn("ignorespace", rcfile)
        self.assertIn("bytetrace-pause", rcfile)
        self.assertIn("bytetrace-resume", rcfile)
        self.assertIn("bytetrace-task", rcfile)
        self.assertIn("bytetrace-output", rcfile)
        self.assertIn("BYTETRACE_LAST_EVENT_FILE", rcfile)
        self.assertIn("builtin history 1", rcfile)
        self.assertNotIn("trap DEBUG", rcfile)


if __name__ == "__main__":
    unittest.main()
