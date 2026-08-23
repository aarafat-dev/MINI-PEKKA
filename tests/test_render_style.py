import tempfile
from pathlib import Path
import unittest

from mini_pekka.models import Event, Session
from mini_pekka.headings import normalize_room_heading, room_task_headings
from mini_pekka.render import render_markdown
from mini_pekka.style import build_style_profile, style_prompt


class RenderAndStyleTests(unittest.TestCase):
    def test_renderer_groups_evidence_without_inventing(self) -> None:
        session = Session(title="Example", difficulty="Easy")
        session.add_event(Event(kind="objective", text="Identify the exposed service"))
        session.add_event(Event(kind="task", text="Task 2 Enumeration", source="firefox-auto"))
        session.add_event(Event(
            kind="command",
            text="nmap -sV 10.10.10.10",
            task="Enumeration",
            output="22/tcp open ssh on 10.10.10.10",
        ))
        session.add_event(Event(kind="finding", text="FTP was open", task="Enumeration"))
        session.add_event(Event(kind="lesson", text="Check anonymous FTP"))
        markdown, mapping = render_markdown(session)
        self.assertIn("### Enumeration", markdown)
        self.assertIn("## Objective", markdown)
        self.assertIn("## Room Tasks", markdown)
        self.assertIn("<summary>Selected output</summary>", markdown)
        self.assertIn("nmap -sV <IP_1>", markdown)
        self.assertIn("Check anonymous FTP", markdown)
        self.assertNotIn("10.10.10.10", markdown)
        self.assertIn("10.10.10.10", mapping.restore(markdown))

    def test_renderer_omits_empty_placeholder_sections(self) -> None:
        markdown, _ = render_markdown(Session(title="Empty Room"))
        self.assertNotIn("## Objective", markdown)
        self.assertNotIn("## Investigation", markdown)
        self.assertNotIn("## Findings", markdown)
        self.assertNotIn("## Lessons Learned", markdown)
        self.assertNotIn("[!todo]", markdown)
        self.assertNotIn("\n\n\n", markdown)

    def test_room_heading_cleanup_and_ai_summary_preserve_evidence(self) -> None:
        self.assertEqual(
            normalize_room_heading("Task 2The Invisible ManagerTask includes a deployable machine"),
            "Task 2: The Invisible Manager",
        )
        self.assertEqual(
            normalize_room_heading("Task 2: The Invisible Manager ( Task includes a deployable machine )"),
            "Task 2: The Invisible Manager",
        )
        self.assertEqual(
            room_task_headings(["Task 1Introduction", "Nested Section", "Task 2Conclusion"]),
            ["Task 1: Introduction", "Task 2: Conclusion"],
        )
        session = Session(title="Protected Evidence")
        exact = "CPU, RAM, and Linux are captured exactly.\n\nThis paragraph remains inside the evidence bullet."
        session.add_event(Event(kind="highlight", text=exact))
        markdown, _ = render_markdown(session, ai_summary="The room introduced operating-system responsibilities.")
        self.assertIn("## AI Summary", markdown)
        self.assertIn("CPU, RAM, and Linux are captured exactly.", markdown)
        self.assertIn("    This paragraph remains inside the evidence bullet.", markdown)
        self.assertIn("## Captured Context", markdown)
        self.assertIn("AI summary may be inaccurate", markdown)

    def test_style_profile_retains_structure_not_bodies(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Room.md").write_text(
                "---\ntags: [tryhackme]\nstatus: done\n---\n# Room\n## Enumeration\n"
                "TOP SECRET BODY\n```bash\nnmap target\n```\n## Lessons Learned\n[[Graph]]\n",
                encoding="utf-8",
            )
            profile = build_style_profile(root)
        encoded = str(profile)
        self.assertEqual(profile["note_count"], 1)
        self.assertIn("Enumeration", encoded)
        self.assertNotIn("TOP SECRET BODY", encoded)
        self.assertIn("Common headings", style_prompt(profile))


if __name__ == "__main__":
    unittest.main()
