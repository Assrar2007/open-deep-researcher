"""Loopback-only HTTP server and JSON API."""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .providers import OpenAICompatibleProvider, ProviderError, Settings, TavilySearchProvider
from .workflow import ResearchRegistry, brief_from_payload, create_brief, validate_request


LOGGER = logging.getLogger("open_researcher")
STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_REQUEST_BYTES = 48 * 1024
RUN_ID_PATTERN = re.compile(r"^[0-9a-f-]{36}$")


def create_registry(settings: Settings) -> ResearchRegistry:
    return ResearchRegistry(
        TavilySearchProvider(settings.tavily_api_key),
        OpenAICompatibleProvider(
            settings.model_api_key, settings.model_base_url, settings.model_name
        ),
        settings.limits,
    )


def _public_settings(settings: Settings) -> dict[str, object]:
    return {
        "search_configured": settings.search_configured,
        "model_configured": settings.model_configured,
        "model_name": settings.model_name,
        "search_provider": "Tavily Search",
        "model_provider": "OpenAI-compatible API",
        "privacy": "Research questions and retrieved excerpts are sent to the configured providers.",
        "limits": {
            "max_searches": settings.limits.max_searches,
            "max_sources": settings.limits.max_sources,
            "max_run_seconds": settings.limits.max_run_seconds,
            "max_model_calls": settings.limits.max_model_calls,
            "max_active_runs": 1,
        },
    }


def origin_port_matches_local(origin, port: int) -> bool:
    origin_port = origin.port
    return origin_port in {None, port}


def make_handler(settings: Settings, registry: ResearchRegistry):
    class ResearchHandler(BaseHTTPRequestHandler):
        server_version = "OpenResearcher/1.0"

        def log_message(self, format_string: str, *args: object) -> None:
            # Research prompts, source URLs, and provider responses are not written to request logs.
            return

        def _send(self, status: int, body: object, content_type: str = "application/json; charset=utf-8") -> None:
            encoded = (
                json.dumps(body, ensure_ascii=False).encode("utf-8")
                if content_type.startswith("application/json")
                else body
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(encoded)

        def _read_json(self) -> dict:
            origin = self.headers.get("Origin")
            if origin:
                parsed_origin = urlsplit(origin)
                origin_host = (parsed_origin.hostname or "").lower()
                host_header = (self.headers.get("Host") or "").split(":", 1)[0].lower()
                loopback_origin = (
                    parsed_origin.scheme == "http"
                    and origin_host in {"127.0.0.1", "localhost"}
                    and origin_port_matches_local(origin=parsed_origin, port=self.server.server_port)
                )
                hosted_origin = (
                    parsed_origin.scheme in {"http", "https"}
                    and origin_host == host_header
                    and not origin_host.endswith((".local", ".internal", ".localhost"))
                )
                safe_origin = (
                    not parsed_origin.username
                    and not parsed_origin.password
                    and parsed_origin.path in {"", "/"}
                    and not parsed_origin.query
                    and not parsed_origin.fragment
                )
                if not (safe_origin and (loopback_origin or hosted_origin)):
                    raise ValueError("Cross-origin requests are not accepted.")
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("Chunked request bodies are not accepted.")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValueError("Invalid request size.") from None
            if length < 0 or length > MAX_REQUEST_BYTES:
                raise ValueError("Request body exceeds the 48 KB limit.")
            try:
                payload = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ValueError("Request body must be valid JSON.") from None
            if not isinstance(payload, dict):
                raise ValueError("Request body must be a JSON object.")
            return payload

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/api/config":
                self._send(200, _public_settings(settings))
                return
            if path == "/healthz":
                self._send(200, {"status": "ok"})
                return
            if path.startswith("/api/runs/"):
                run_id = path.removeprefix("/api/runs/")
                if not RUN_ID_PATTERN.fullmatch(run_id):
                    self._send(400, {"error": "Invalid research run ID."})
                    return
                run_payload = registry.snapshot(run_id)
                if run_payload is None:
                    self._send(404, {"error": "Research run not found. It may have expired when the server restarted."})
                    return
                self._send(200, run_payload)
                return
            if path in {"/", "/index.html"}:
                self._serve_static("index.html")
                return
            if path in {"/app.js", "/styles.css"}:
                self._serve_static(path[1:])
                return
            self._send(404, {"error": "Not found."})

        def _serve_static(self, filename: str) -> None:
            file_path = STATIC_DIR / filename
            try:
                content = file_path.read_bytes()
            except OSError:
                self._send(500, {"error": "Application assets are unavailable."})
                return
            mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            self._send(200, content, f"{mime}; charset=utf-8")

        def do_POST(self) -> None:
            try:
                payload = self._read_json()
                path = urlsplit(self.path).path
                if path == "/api/brief":
                    request = validate_request(payload)
                    if not settings.model_configured:
                        raise ProviderError(
                            "The language model is not configured. Set OPENAI_API_KEY or use a local model."
                        )
                    brief = create_brief(request, registry.model)
                    self._send(200, {"brief": asdict(brief)})
                    return
                if path == "/api/runs":
                    if not settings.search_configured:
                        raise ProviderError(
                            "Web search is not configured. Set TAVILY_API_KEY and restart the app."
                        )
                    if not settings.model_configured:
                        raise ProviderError(
                            "The language model is not configured. Set OPENAI_API_KEY or use a local model."
                        )
                    brief = brief_from_payload(payload)
                    run = registry.start(brief)
                    self._send(202, registry.snapshot(run.id))
                    return
                match = re.fullmatch(r"/api/runs/([0-9a-f-]{36})/(pause|resume|cancel)", path)
                if match:
                    run_id, action = match.groups()
                    registry.control(run_id, action)
                    self._send(200, registry.snapshot(run_id))
                    return
                self._send(404, {"error": "Not found."})
            except ProviderError as error:
                LOGGER.warning("Provider request could not be completed (%s).", type(error).__name__)
                self._send(503, {"error": str(error)})
            except KeyError as error:
                self._send(404, {"error": str(error).strip("'")})
            except ValueError as error:
                status = 409 if (
                    str(error).startswith("Cannot ")
                    or str(error).startswith("A research run is already active")
                ) else 400
                self._send(status, {"error": str(error)})

    return ResearchHandler


def serve() -> None:
    settings = Settings.from_env()
    address = os.environ.get("HOST", "127.0.0.1").strip()
    if address not in {"127.0.0.1", "localhost", "0.0.0.0", "::"}:
        raise ValueError("HOST must be 127.0.0.1, localhost, 0.0.0.0, or ::.")
    raw_port = os.environ.get("PORT")
    try:
        port = int(raw_port) if raw_port is not None else 8765
    except ValueError:
        raise ValueError("PORT must be an integer between 0 and 65535.") from None
    if not 0 <= port <= 65535:
        raise ValueError("PORT must be an integer between 0 and 65535.")
    handler = make_handler(settings, create_registry(settings))
    try:
        server = ThreadingHTTPServer((address, port), handler)
    except OSError:
        if raw_port is not None:
            raise
        LOGGER.warning("Default port 8765 is unavailable; selecting an available local port.")
        server = ThreadingHTTPServer((address, 0), handler)
    server.daemon_threads = True
    LOGGER.info("Open Researcher listening on http://%s:%s", address, server.server_port)
    LOGGER.info(
        "Providers: search=%s, model=%s",
        "configured" if settings.search_configured else "not configured",
        "configured" if settings.model_configured else "not configured",
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("Server stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    serve()
