import tempfile
import stat
from pathlib import Path
import unittest

from mini_pekka.models import Event
from mini_pekka.storage import AppPaths, Repository


class RepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.repository = Repository(AppPaths(Path(self.temporary.name)))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_session_lifecycle(self) -> None:
        session = self.repository.create_session("Test Room", url="https://tryhackme.com/room/test")
        self.repository.add_event(session.id, Event(kind="finding", text="FTP allows anonymous access"))
        loaded = self.repository.get_session(session.id)
        self.assertEqual(loaded.events[0].text, "FTP allows anonymous access")
        completed = self.repository.finish_session(session.id)
        self.assertEqual(completed.status, "completed")
        self.assertIsNone(self.repository.active_session())

    def test_only_one_session_can_be_active(self) -> None:
        self.repository.create_session("First")
        with self.assertRaisesRegex(ValueError, "finish the active session"):
            self.repository.create_session("Second")

    def test_token_is_stable(self) -> None:
        first = self.repository.get_or_create_token()
        second = self.repository.get_or_create_token()
        self.assertEqual(first, second)
        self.assertGreater(len(first), 30)

    def test_command_output_and_event_deletion(self) -> None:
        session = self.repository.create_session("Review Room")
        command = Event(kind="command", text="nmap target")
        self.repository.add_event(session.id, command)
        updated, attached = self.repository.attach_event_output(
            session.id,
            command.id,
            "22/tcp open ssh\n",
        )
        self.assertEqual(attached.output, "22/tcp open ssh")
        self.assertEqual(updated.events[0].output, "22/tcp open ssh")

        self.repository.finish_session(session.id)
        reviewed = self.repository.delete_event(session.id, command.id)
        self.assertEqual(reviewed.events, [])
        with self.assertRaisesRegex(KeyError, "unknown event"):
            self.repository.delete_event(session.id, command.id)

    def test_completed_event_can_be_reclassified_during_review(self) -> None:
        session = self.repository.create_session("Classification Room")
        event = Event(kind="objective", text="Explanatory reference text")
        self.repository.add_event(session.id, event)
        self.repository.finish_session(session.id)
        updated, changed = self.repository.update_event(
            session.id,
            event.id,
            kind="highlight",
            text="Corrected explanatory reference text",
        )
        self.assertEqual(changed.kind, "highlight")
        self.assertEqual(updated.events[0].text, "Corrected explanatory reference text")
        reviewed = self.repository.add_review_event(
            session.id,
            Event(kind="objective", text="Understand the role of an operating system"),
        )
        self.assertEqual(reviewed.status, "completed")
        self.assertEqual(reviewed.events[-1].kind, "objective")

    def test_ai_configuration_is_private_and_preserves_extension_token(self) -> None:
        extension_token = self.repository.get_or_create_token()
        self.repository.save_ai_config({
            "provider": "cloudflare",
            "token": "private-provider-token",
            "model": "@cf/openai/gpt-oss-20b",
        })
        self.assertEqual(self.repository.get_or_create_token(), extension_token)
        self.assertEqual(self.repository.read_ai_config()["token"], "private-provider-token")
        mode = stat.S_IMODE(self.repository.paths.config.stat().st_mode)
        self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
