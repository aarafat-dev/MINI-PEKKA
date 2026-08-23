"""Loopback HTTP service used by the Firefox extension."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading
import time
from typing import Any
from urllib.parse import quote, urlparse

from .ai import CLOUDFLARE_MODEL, ModelConfig, RemoteModelClient
from .headings import room_task_headings
from .models import Event
from .pairing import PairingRegistry
from .render import render_markdown
from .storage import Repository


class ApiHandler(BaseHTTPRequestHandler):
    repository: Repository
    extension_token: str
    download_tickets: dict[str, dict[str, Any]]
    download_lock: threading.Lock
    pairings: PairingRegistry

    server_version = "THMAINotes/0.6"

    def log_message(self, format: str, *args: object) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")

    def _origin(self) -> str | None:
        origin = self.headers.get("Origin", "")
        if origin.startswith("moz-extension://"):
            return origin
        if origin in {"http://127.0.0.1", "http://localhost"}:
            return origin
        return None

    def _send_json(self, status: int, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        origin = self._origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(encoded)

    def _authorized(self) -> bool:
        return self.headers.get("X-Mini-Pekka-Token", "") == self.extension_token

    def _model_config(self) -> ModelConfig:
        return ModelConfig.from_environment(self.repository.read_ai_config())

    def _ai_status(self) -> dict[str, Any]:
        try:
            return self._model_config().public_status()
        except (TypeError, ValueError):
            return {"configured": False, "provider": "", "account_id": "", "model": ""}

    @staticmethod
    def _download_filename(title: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        return f"{slug or 'tryhackme-room'}.md"

    def _create_download_ticket(self, markdown: str, title: str) -> str:
        ticket = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.download_lock:
            expired = [key for key, value in self.download_tickets.items() if value["expires_at"] <= now]
            for key in expired:
                self.download_tickets.pop(key, None)
            self.download_tickets[ticket] = {
                "markdown": markdown,
                "filename": self._download_filename(title),
                "expires_at": now + 600,
            }
        port = self.server.server_address[1]
        return f"http://127.0.0.1:{port}/v1/downloads/{ticket}"

    def _serve_download(self, ticket: str) -> None:
        now = time.monotonic()
        with self.download_lock:
            value = self.download_tickets.get(ticket)
            if value and value["expires_at"] <= now:
                self.download_tickets.pop(ticket, None)
                value = None
        if not value:
            self._send_json(404, {"error": "download ticket is invalid or expired"})
            return

        encoded = value["markdown"].encode("utf-8")
        filename = quote(value["filename"])
        self.send_response(200)
        self.send_header("Content-Type", "text/markdown; charset=utf-8")
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{filename}")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(encoded)
        finally:
            with self.download_lock:
                self.download_tickets.pop(ticket, None)

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        self._send_json(401, {"error": "missing or invalid extension token"})
        return False

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 2_000_000:
                raise ValueError("request body is too large")
            value = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid JSON request: {exc}") from exc
        if not isinstance(value, dict):
            raise ValueError("request body must be a JSON object")
        return value

    def do_OPTIONS(self) -> None:  # noqa: N802
        origin = self._origin()
        self.send_response(204 if origin else 403)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Mini-Pekka-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json(200, {"ok": True, "service": "mini-pekka"})
            return
        parts = [part for part in path.split("/") if part]
        if len(parts) == 3 and parts[:2] == ["v1", "downloads"]:
            self._serve_download(parts[2])
            return
        if not self._require_auth():
            return
        if path == "/v1/sessions/active":
            session = self.repository.active_session()
            self._send_json(200, {"session": session.to_dict() if session else None})
            return
        if path == "/v1/sessions":
            self._send_json(200, {"sessions": [item.to_dict() for item in self.repository.list_sessions()]})
            return
        if path == "/v1/ai/status":
            self._send_json(200, self._ai_status())
            return
        self._send_json(404, {"error": "route not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        parts = [part for part in path.split("/") if part]
        try:
            if len(parts) == 4 and parts[:2] == ["v1", "pairings"] and parts[3] == "claim":
                body = self._body()
                source = body.get("source") or {}
                if not isinstance(source, dict):
                    raise ValueError("terminal source must be a JSON object")
                connection = self.pairings.claim(parts[2], source)
                session = self.repository.get_session(connection.session_id)
                if session.status != "active":
                    raise ValueError("the paired room session is no longer active")
                self._send_json(200, {
                    "agent_token": connection.token,
                    "session": {"id": session.id, "title": session.title},
                    "expires_in": 43_200,
                })
                return

            if parts == ["v1", "agent", "events"]:
                token = self.headers.get("X-Mini-Pekka-Agent", "")
                connection = self.pairings.resolve(token)
                if not connection:
                    self._send_json(401, {"error": "terminal agent token is missing, invalid, or expired"})
                    return
                body = self._body()
                kind = str(body.get("kind") or "command")
                if kind != "command":
                    raise ValueError("the terminal agent may only create command events")
                hostname = connection.source.get("hostname", "terminal")
                event = Event(
                    kind="command",
                    text=str(body.get("text") or ""),
                    task=str(body.get("task") or ""),
                    source=f"terminal:{hostname}",
                    metadata={
                        "cwd": str(body.get("cwd") or ""),
                        "exit_code": int(body.get("exit_code", 0)),
                        "source_type": connection.source.get("type", "terminal"),
                        "hostname": hostname,
                        "shell": connection.source.get("shell", ""),
                    },
                )
                session = self.repository.add_event(connection.session_id, event)
                self._send_json(201, {"session": session.to_dict(), "event": event.to_dict()})
                return

            if len(parts) == 5 and parts[:3] == ["v1", "agent", "events"] and parts[4] == "output":
                token = self.headers.get("X-Mini-Pekka-Agent", "")
                connection = self.pairings.resolve(token)
                if not connection:
                    self._send_json(401, {"error": "terminal agent token is missing, invalid, or expired"})
                    return
                body = self._body()
                output = str(body.get("output") or "")
                if not output.strip():
                    raise ValueError("selected terminal output cannot be empty")
                if len(output.encode("utf-8")) > 131_072:
                    raise ValueError("selected terminal output exceeds the 128 KiB limit")
                session, event = self.repository.attach_event_output(
                    connection.session_id,
                    parts[3],
                    output,
                )
                self._send_json(200, {"session": session.to_dict(), "event": event.to_dict()})
                return

            if not self._require_auth():
                return
            body = self._body()
            if path == "/v1/ai/config":
                provider = str(body.get("provider") or "cloudflare").strip().lower()
                if provider != "cloudflare":
                    raise ValueError("the settings interface currently supports Cloudflare Workers AI")
                existing = self.repository.read_ai_config()
                token = str(body.get("api_token") or "").strip()
                if not token and existing.get("provider") == "cloudflare":
                    token = str(existing.get("token") or "")
                config = ModelConfig.cloudflare(
                    str(body.get("account_id") or existing.get("account_id") or ""),
                    token,
                    str(body.get("model") or CLOUDFLARE_MODEL),
                )
                self.repository.save_ai_config(config.to_storage())
                self._send_json(200, config.public_status())
                return

            if path == "/v1/sessions":
                headings = body.get("task_headings") or []
                if not isinstance(headings, list):
                    raise ValueError("task headings must be a JSON array")
                session = self.repository.create_session(
                    str(body.get("title") or ""),
                    url=str(body.get("url") or ""),
                    platform=str(body.get("platform") or "TryHackMe"),
                    difficulty=str(body.get("difficulty") or "Unknown"),
                )
                for heading in room_task_headings(str(item) for item in headings):
                    if heading.casefold() == session.title.casefold():
                        continue
                    session = self.repository.add_event(
                        session.id,
                        Event(kind="task", text=heading, source="firefox-auto"),
                    )
                self._send_json(201, {"session": session.to_dict()})
                return

            if path == "/v1/pairings":
                session_id = str(body.get("session_id") or "")
                session = self.repository.get_session(session_id)
                if session.status != "active":
                    raise ValueError("terminal pairing requires an active room session")
                code, expires_in = self.pairings.create(session.id, session.title)
                self._send_json(201, {"code": code, "expires_in": expires_in})
                return

            if len(parts) == 4 and parts[:2] == ["v1", "sessions"]:
                session_id, action = parts[2], parts[3]
                if action == "events":
                    event = Event(
                        kind=str(body.get("kind") or "observation"),
                        text=str(body.get("text") or ""),
                        task=str(body.get("task") or ""),
                        source=str(body.get("source") or "firefox"),
                        output=str(body.get("output") or ""),
                    )
                    session = self.repository.add_review_event(session_id, event)
                    self._send_json(201, {"session": session.to_dict(), "event": event.to_dict()})
                    return
                if action == "finish":
                    session = self.repository.finish_session(session_id)
                    self._send_json(200, {"session": session.to_dict()})
                    return
                if action == "generate":
                    session = self.repository.get_session(session_id)
                    mode = str(body.get("mode") or "template")
                    restore = bool(body.get("restore_placeholders", False))
                    if mode in {"ai", "ai_summary", "ai_full"}:
                        client = RemoteModelClient(self._model_config())
                        if mode == "ai_full":
                            result = client.generate_full(session, self.repository.read_style_profile())
                        else:
                            result = client.generate_summary(session, self.repository.read_style_profile())
                        markdown = result.placeholder_map.restore(result.markdown) if restore else result.markdown
                        download_url = self._create_download_ticket(markdown, session.title)
                        self._send_json(200, {
                            "markdown": markdown,
                            "download_url": download_url,
                            "mode": mode,
                            "model": result.model,
                            "classifications": list(result.classifications),
                        })
                        return
                    if mode != "template":
                        raise ValueError("generation mode must be template, ai_summary, or ai_full")
                    markdown, mapping = render_markdown(session, sanitize=True)
                    if restore:
                        markdown = mapping.restore(markdown)
                    download_url = self._create_download_ticket(markdown, session.title)
                    self._send_json(200, {
                        "markdown": markdown,
                        "download_url": download_url,
                        "mode": "template",
                    })
                    return
        except KeyError as exc:
            self._send_json(404, {"error": str(exc)})
            return
        except (ValueError, RuntimeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(404, {"error": "route not found"})

    def do_PATCH(self) -> None:  # noqa: N802
        if not self._require_auth():
            return
        path = urlparse(self.path).path
        parts = [part for part in path.split("/") if part]
        try:
            if len(parts) == 5 and parts[:2] == ["v1", "sessions"] and parts[3] == "events":
                body = self._body()
                session = self.repository.get_session(parts[2])
                current = next((event for event in session.events if event.id == parts[4]), None)
                if not current:
                    raise KeyError(f"unknown event: {parts[4]}")
                requested_kind = body.get("kind")
                kind = str(requested_kind).strip().lower() if requested_kind is not None else None
                requested_text = body.get("text")
                text = str(requested_text) if requested_text is not None else None
                if kind is None and text is None:
                    raise ValueError("provide an event kind or text to update")
                if current.kind == "command" or kind in {"command", "output"}:
                    raise ValueError("terminal command events cannot be reclassified")
                session, event = self.repository.update_event(
                    parts[2],
                    parts[4],
                    kind=kind,
                    text=text,
                )
                self._send_json(200, {"session": session.to_dict(), "event": event.to_dict()})
                return
        except KeyError as exc:
            self._send_json(404, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(404, {"error": "route not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._require_auth():
            return
        path = urlparse(self.path).path
        parts = [part for part in path.split("/") if part]
        try:
            if len(parts) == 5 and parts[:2] == ["v1", "sessions"] and parts[3] == "events":
                session = self.repository.delete_event(parts[2], parts[4])
                self._send_json(200, {"session": session.to_dict()})
                return
        except KeyError as exc:
            self._send_json(404, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(404, {"error": "route not found"})


def serve(repository: Repository, host: str = "127.0.0.1", port: int = 8765) -> None:
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("the companion service may only bind to a loopback address")
    handler = type(
        "ConfiguredApiHandler",
        (ApiHandler,),
        {
            "repository": repository,
            "extension_token": repository.get_or_create_token(),
            "download_tickets": {},
            "download_lock": threading.Lock(),
            "pairings": PairingRegistry(),
        },
    )
    server = ThreadingHTTPServer((host, port), handler)
    print(f"MINI-PEKKA companion listening on http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
