import json
from http.server import ThreadingHTTPServer
import tempfile
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mini_pekka.service import ApiHandler
from mini_pekka.ai import ModelResult
from mini_pekka.pairing import PairingRegistry
from mini_pekka.privacy import PlaceholderMap
from mini_pekka.storage import AppPaths, Repository


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        repository = Repository(AppPaths(Path(self.temporary.name)))
        self.repository = repository
        handler = type(
            "TestApiHandler",
            (ApiHandler,),
            {
                "repository": repository,
                "extension_token": "test-token",
                "download_tickets": {},
                "download_lock": threading.Lock(),
                "pairings": PairingRegistry(),
            },
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temporary.cleanup()

    def request(self, path: str, *, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
        encoded = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(
            self.base_url + path,
            method=method,
            data=encoded,
            headers={
                "Content-Type": "application/json",
                "X-Mini-Pekka-Token": "test-token",
                "Origin": "moz-extension://unit-test",
            },
        )
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_extension_workflow(self) -> None:
        status, created = self.request(
            "/v1/sessions",
            method="POST",
            body={
                "title": "API Room",
                "url": "https://tryhackme.com/room/api",
                "task_headings": ["Task 1 Introduction", "Task 2 Enumeration", "API Room", "Task 1 Introduction"],
            },
        )
        self.assertEqual(status, 201)
        session_id = created["session"]["id"]
        self.assertEqual(len(created["session"]["events"]), 2)
        self.assertEqual(created["session"]["events"][0]["text"], "Task 1: Introduction")
        self.assertTrue(all(item["source"] == "firefox-auto" for item in created["session"]["events"]))

        status, event = self.request(
            f"/v1/sessions/{session_id}/events",
            method="POST",
            body={"kind": "finding", "text": "Service at 10.20.30.40 was reachable"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(len(event["session"]["events"]), 3)

        status, pairing = self.request(
            "/v1/pairings",
            method="POST",
            body={"session_id": session_id},
        )
        self.assertEqual(status, 201)
        self.assertRegex(pairing["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")

        status, claimed = self.request(
            f"/v1/pairings/{pairing['code']}/claim",
            method="POST",
            body={"source": {"type": "local-shell", "hostname": "kali", "shell": "bash"}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(claimed["session"]["id"], session_id)

        agent_request = Request(
            self.base_url + "/v1/agent/events",
            method="POST",
            data=json.dumps({
                "kind": "command",
                "text": "nmap -sV 10.20.30.40",
                "task": "Enumeration",
                "cwd": "/home/kali/room",
                "exit_code": 0,
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Mini-Pekka-Agent": claimed["agent_token"],
            },
        )
        with urlopen(agent_request, timeout=3) as response:
            captured = json.loads(response.read().decode("utf-8"))
        self.assertEqual(captured["event"]["source"], "terminal:kali")
        self.assertEqual(captured["event"]["metadata"]["exit_code"], 0)
        self.assertEqual(len(captured["session"]["events"]), 4)

        output_request = Request(
            self.base_url + f"/v1/agent/events/{captured['event']['id']}/output",
            method="POST",
            data=json.dumps({"output": "22/tcp open ssh at 10.20.30.40\n"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Mini-Pekka-Agent": claimed["agent_token"],
            },
        )
        with urlopen(output_request, timeout=3) as response:
            attached = json.loads(response.read().decode("utf-8"))
        self.assertEqual(attached["event"]["output"], "22/tcp open ssh at 10.20.30.40")

        status, reclassified = self.request(
            f"/v1/sessions/{session_id}/events/{event['event']['id']}",
            method="PATCH",
            body={"kind": "highlight", "text": "Corrected service finding"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(reclassified["event"]["kind"], "highlight")
        self.assertEqual(reclassified["event"]["text"], "Corrected service finding")

        deleted_id = created["session"]["events"][0]["id"]
        status, deleted = self.request(
            f"/v1/sessions/{session_id}/events/{deleted_id}",
            method="DELETE",
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(deleted["session"]["events"]), 3)

        status, generated = self.request(
            f"/v1/sessions/{session_id}/generate",
            method="POST",
            body={"mode": "template"},
        )
        self.assertEqual(status, 200)
        self.assertIn("<IP_1>", generated["markdown"])
        self.assertNotIn("10.20.30.40", generated["markdown"])
        self.assertIn("<summary>Selected output</summary>", generated["markdown"])
        self.assertIn("## Captured Context", generated["markdown"])
        self.assertNotIn("[!todo]", generated["markdown"])
        self.assertTrue(generated["download_url"].startswith(self.base_url + "/v1/downloads/"))

        with urlopen(generated["download_url"], timeout=3) as response:
            downloaded = response.read().decode("utf-8")
            self.assertEqual(response.headers.get_content_type(), "text/markdown")
            self.assertIn("attachment;", response.headers["Content-Disposition"])
        self.assertEqual(downloaded, generated["markdown"])

        with self.assertRaises(HTTPError) as reused:
            urlopen(generated["download_url"], timeout=3)
        self.assertEqual(reused.exception.code, 404)

    def test_token_is_required(self) -> None:
        request = Request(self.base_url + "/v1/sessions", method="GET")
        with self.assertRaises(HTTPError) as raised:
            urlopen(request, timeout=3)
        self.assertEqual(raised.exception.code, 401)

    def test_cloudflare_ai_configuration_status_never_returns_token(self) -> None:
        account_id = "b" * 32
        provider_token = "cloudflare-token-value-that-is-long-enough"
        status, configured = self.request(
            "/v1/ai/config",
            method="POST",
            body={
                "provider": "cloudflare",
                "account_id": account_id,
                "api_token": provider_token,
                "model": "@cf/openai/gpt-oss-20b",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(configured["configured"])
        self.assertNotIn("token", configured)

        status, public = self.request("/v1/ai/status")
        self.assertEqual(status, 200)
        self.assertEqual(public["account_id"], account_id)
        self.assertNotIn(provider_token, json.dumps(public))
        self.assertEqual(self.repository.read_ai_config()["token"], provider_token)

    def test_full_draft_api_returns_reviewable_classifications(self) -> None:
        self.repository.save_ai_config({
            "provider": "mock",
            "base_url": "http://127.0.0.1:9999",
            "model": "mock-full",
            "token": "mock-token",
        })
        _, created = self.request(
            "/v1/sessions",
            method="POST",
            body={"title": "Full API Room"},
        )
        session_id = created["session"]["id"]
        _, captured = self.request(
            f"/v1/sessions/{session_id}/events",
            method="POST",
            body={"kind": "objective", "text": "Explanatory context"},
        )
        decision = {
            "event_id": captured["event"]["id"],
            "from_kind": "objective",
            "to_kind": "highlight",
            "confidence": 0.95,
            "reason": "This is explanatory context.",
            "applied": True,
        }
        markdown = "---\ntitle: \"Full API Room\"\n---\n\n# Full API Room\n"
        fake_result = ModelResult(
            markdown=markdown,
            placeholder_map=PlaceholderMap(),
            model="mock-full",
            classifications=(decision,),
        )
        with patch("mini_pekka.service.RemoteModelClient") as client:
            client.return_value.generate_full.return_value = fake_result
            status, generated = self.request(
                f"/v1/sessions/{session_id}/generate",
                method="POST",
                body={"mode": "ai_full"},
            )
        self.assertEqual(status, 200)
        self.assertEqual(generated["mode"], "ai_full")
        self.assertEqual(generated["classifications"], [decision])
        self.assertTrue(generated["download_url"].startswith(self.base_url))


if __name__ == "__main__":
    unittest.main()
