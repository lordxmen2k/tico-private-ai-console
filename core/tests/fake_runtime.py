# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""A tiny loopback stand-in for a local runtime. Used only by the tests.

It listens on 127.0.0.1 with an ephemeral port and implements the console's
runtime contract (POST /v1/chat/completions) in several modes so tests can
check streaming, usage reports, plain failures and redirects without any
external service.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_ANSWER = "Local answers stay on this machine [1]. Checked against the sources [2]."
DEFAULT_USAGE = {"prompt_tokens": 42, "completion_tokens": 12, "total_tokens": 54}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # noqa: D401 - silence test server
        pass

    def do_POST(self):  # noqa: N802 - stdlib naming
        state = self.server.fake
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body = {}
        state.requests.append({
            "path": self.path,
            "body": body,
            "headers": {key.lower(): value for key, value in self.headers.items()},
        })
        mode = state.mode
        if mode == "slow":
            time.sleep(state.sleep_s)
        if mode == "http_error":
            data = json.dumps({"error": {"message": "model not loaded"}}).encode("utf-8")
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.com/v1/chat/completions")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if mode == "json":
            payload = {
                "choices": [{
                    "message": {"role": "assistant", "content": state.answer},
                    "finish_reason": "stop",
                }],
            }
            if state.usage is not None:
                payload["usage"] = state.usage
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # Default: Server-Sent Events, chunked.
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def chunk(payload) -> None:
            text = payload if isinstance(payload, str) else json.dumps(payload)
            raw_line = f"data: {text}\n\n".encode("utf-8")
            self.wfile.write(f"{len(raw_line):X}\r\n".encode("ascii"))
            self.wfile.write(raw_line)
            self.wfile.write(b"\r\n")
            self.wfile.flush()

        try:
            if mode == "error_event":
                chunk({"error": {"message": "out of memory"}})
                chunk("[DONE]")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return
            if mode != "empty":
                for piece in state.pieces:
                    chunk({"choices": [{"delta": {"content": piece}}]})
                    time.sleep(state.sleep_s)
            final = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
            if state.usage is not None and not state.usage_only_final:
                final["usage"] = state.usage
            chunk(final)
            if state.usage is not None and state.usage_only_final:
                chunk({"choices": [], "usage": state.usage})
            chunk("[DONE]")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


class FakeRuntime:
    """Start ``FakeRuntime()``; call ``close()`` in teardown."""

    def __init__(self, *, answer: str = DEFAULT_ANSWER, usage=DEFAULT_USAGE,
                 mode: str = "sse", sleep_s: float = 0.01, pieces: list[str] | None = None,
                 usage_only_final: bool = False):
        self.answer = answer
        self.usage = usage
        self.mode = mode
        self.usage_only_final = usage_only_final
        self.sleep_s = sleep_s
        if pieces is None:
            words = answer.split(" ")
            third = max(1, len(words) // 3)
            pieces = [
                " ".join(words[:third]) + " ",
                " ".join(words[third:third * 2]) + " ",
                " ".join(words[third * 2:]),
            ]
            pieces = [piece for piece in pieces if piece.strip()]
        self.pieces = pieces or [answer]
        self.requests: list[dict] = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.fake = self
        self.host, self.port = self.httpd.server_address
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
