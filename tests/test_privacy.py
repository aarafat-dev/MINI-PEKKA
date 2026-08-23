import unittest

from mini_pekka.models import Event, Session
from mini_pekka.privacy import sanitize_session, sanitize_text


class PrivacyTests(unittest.TestCase):
    def test_sensitive_values_are_stable_and_reversible_locally(self) -> None:
        raw = "nmap 10.10.2.4 then curl 10.10.2.4; flag THM{private-value}"
        sanitized, mapping = sanitize_text(raw)
        self.assertNotIn("10.10.2.4", sanitized)
        self.assertNotIn("private-value", sanitized)
        self.assertEqual(sanitized.count("<IP_1>"), 2)
        self.assertEqual(mapping.restore(sanitized), raw)

    def test_session_sanitization_covers_output_and_credentials(self) -> None:
        session = Session(title="Private Room")
        session.add_event(Event(
            kind="command",
            text="curl -H 'Authorization: Bearer secret-token' http://10.1.2.3",
            output="password=hunter2\nCookie: session=abc123",
        ))
        value, mapping = sanitize_session(session)
        encoded = str(value)
        self.assertNotIn("secret-token", encoded)
        self.assertNotIn("hunter2", encoded)
        self.assertNotIn("abc123", encoded)
        self.assertNotIn("10.1.2.3", encoded)
        self.assertTrue(mapping.values)


if __name__ == "__main__":
    unittest.main()

