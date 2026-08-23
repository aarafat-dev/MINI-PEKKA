import json
from pathlib import Path
import struct
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ExtensionAssetTests(unittest.TestCase):
    def test_firefox_manifest_and_popup_visibility_rule(self) -> None:
        manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(manifest["name"], "MINI-PEKKA")
        self.assertEqual(manifest["version"], "0.6.1")
        self.assertEqual(manifest["action"]["default_title"], "MINI-PEKKA")
        self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], "mini-pekka@local")
        for size, relative_path in manifest["icons"].items():
            icon = (ROOT / "extension" / relative_path).read_bytes()
            self.assertEqual(icon[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", icon[16:24]), (int(size), int(size)))
        self.assertIn("background.js", manifest["background"]["scripts"])
        background = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
        self.assertIn("browser.action.setIcon", background)
        css = (ROOT / "extension" / "popup.css").read_text(encoding="utf-8")
        self.assertIn("[hidden] { display: none !important; }", css)
        self.assertIn("#1d4ed8", css)
        self.assertNotIn("#1e6a45", css)
        popup = (ROOT / "extension" / "popup.js").read_text(encoding="utf-8")
        self.assertNotIn("data:text/markdown;charset=utf-8", popup)
        self.assertNotIn("URL.revokeObjectURL", popup)
        self.assertIn("payload.download_url", popup)
        self.assertIn('api("/v1/sessions")', popup)
        self.assertIn("#new-session", popup)
        self.assertIn("/v1/pairings", popup)
        self.assertIn("./mini-pekka-terminal", popup)
        self.assertIn("task_headings", popup)
        self.assertIn('method: "DELETE"', popup)
        self.assertIn('method: "PATCH"', popup)
        html = (ROOT / "extension" / "popup.html").read_text(encoding="utf-8")
        self.assertIn('value="objective"', html)
        self.assertIn('id="event-list"', html)
        content = (ROOT / "extension" / "content.js").read_text(encoding="utf-8")
        self.assertIn("taskHeadings", content)
        self.assertIn("main h2", content)
        self.assertIn("selectedPageText", content)
        self.assertIn("numberedTasks", content)
        self.assertIn("/v1/ai/status", popup)
        self.assertIn('value="ai_summary"', html)
        self.assertIn('value="ai_full"', html)
        self.assertIn("Accept all and download", popup)
        options = (ROOT / "extension" / "options.js").read_text(encoding="utf-8")
        self.assertIn("/v1/ai/config", options)
        options_html = (ROOT / "extension" / "options.html").read_text(encoding="utf-8")
        self.assertIn('id="cloudflare-account"', options_html)
        self.assertIn('id="cloudflare-token"', options_html)


if __name__ == "__main__":
    unittest.main()
