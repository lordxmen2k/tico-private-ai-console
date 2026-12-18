# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.server — the local console server.

Serves the Machine check screen and its JSON API on 127.0.0.1 only.
GET/HEAD only; static files come from ``web/`` with a path-traversal guard.
No outbound network calls are made by the server itself.
"""

from __future__ import annotations

import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .assess import assess
from .probe import collect_machine

DEFAULT_PORT = 8788
HOST = "127.0.0.1"
WEB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"
)

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}


def create_server(
    port: int = DEFAULT_PORT,
    host: str = HOST,
    web_dir: str = WEB_DIR,
    probe_fn=collect_machine,
    assess_fn=assess,
    verbose: bool = False,
) -> ThreadingHTTPServer:
    """Create the HTTP server. ``port=0`` lets the OS pick a free port."""
    web_root = os.path.realpath(web_dir)

    class Handler(BaseHTTPRequestHandler):
        server_version = f"TicoConsole/{__version__}"
        protocol_version = "HTTP/1.1"

        # -- plumbing ----------------------------------------------------- #

        def log_message(self, fmt, *args):  # noqa: D401 - stdlib signature
            if verbose:
                super().log_message(fmt, *args)

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _text(self, status: int, text: str) -> None:
            self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

        # -- static files -------------------------------------------------- #

        def _resolve_static(self, url_path: str) -> str | None:
            rel = url_path.lstrip("/") or "index.html"
            if "\x00" in rel:
                return None
            try:
                candidate = os.path.realpath(os.path.join(web_root, *rel.split("/")))
            except (OSError, ValueError):
                return None
            if candidate != web_root and not candidate.startswith(web_root + os.sep):
                return None
            return candidate if os.path.isfile(candidate) else None

        # -- routes --------------------------------------------------------- #

        def _handle(self) -> None:
            path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)

            if path == "/api/health":
                return self._json(200, {
                    "ok": True,
                    "service": "tico-console",
                    "version": __version__,
                })
            if path == "/api/machine":
                machine = probe_fn()
                return self._json(200, {"machine": machine, "assessment": assess_fn(machine)})
            if path.startswith("/api/"):
                return self._json(404, {"error": "not_found"})

            target = self._resolve_static(path)
            if target is None:
                return self._text(404, "Not found")
            try:
                with open(target, "rb") as handle:
                    body = handle.read()
            except OSError:
                return self._text(404, "Not found")
            ext = os.path.splitext(target)[1].lower()
            content_type = _CONTENT_TYPES.get(ext, "application/octet-stream")
            self._send(200, body, content_type)

        def do_GET(self):  # noqa: N802 - stdlib naming
            try:
                self._handle()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_HEAD(self):  # noqa: N802 - stdlib naming
            self.do_GET()

    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.web_root = web_root
    return httpd
