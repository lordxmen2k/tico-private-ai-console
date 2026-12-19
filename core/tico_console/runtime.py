# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.runtime — the single, removable local-runtime switch.

The console stays fully offline unless the operator creates ``runtime.json`` in
the data directory::

    {"base_url": "http://127.0.0.1:11434", "model": "<runtime model id>"}

Even then the console may only talk to a runtime on a loopback address
(``127.0.0.1``, ``::1`` or ``localhost``). Every request URL is checked against
that rule, HTTP proxies are disabled, redirects are refused and nothing is ever
retried.

Keep the switch easy to remove
------------------------------
Set ``RUNTIME_FEATURE = False`` below to disable the whole feature without
deleting anything: every screen then reports "No runtime configured" and every
runtime endpoint refuses. To remove the feature entirely, delete this module
plus the ``/api/runtime``, ``/api/chat``, ``/api/documents*``, ``/api/benchmark``
and ``/api/acceptance`` routes (and the matching screens in ``web/``).

HTTP contract (loopback only)
-----------------------------
POST {base_url}/v1/chat/completions
    Request:  {"model": "<id>", "messages": [...], "stream": true, "max_tokens": N,
               "stream_options": {"include_usage": true}}
    Response: Server-Sent Events — ``data: {"choices":[{"delta":{"content":"..."}}]}``
              lines, an optional ``usage`` object (``prompt_tokens``,
              ``completion_tokens``, ``total_tokens``) — on the final chunk or on a
              usage-only chunk with an empty ``choices`` list, which is how
              chat-completions servers answer ``stream_options.include_usage`` —
              and ``data: [DONE]``. A plain JSON answer with
              ``choices[0].message.content`` is accepted as a fallback. No API
              key or other credential is sent.
POST {base_url}/v1/chat/completions with ``"stream": false`` is never sent.

``stream_options.include_usage`` is sent because some chat-completions servers
omit token usage from a streamed answer unless the request asks for it; without
it a real runtime reports no token counts and the speed measurement can only
show timings, not tokens/sec.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

# Single switch: set to False for a fully offline build.
RUNTIME_FEATURE = True

RUNTIME_FILE = "runtime.json"
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
DEFAULT_TIMEOUT_S = 120.0
MIN_TIMEOUT_S = 1.0
MAX_TIMEOUT_S = 600.0
MAX_BODY_BYTES = 4 * 1024 * 1024
CHAT_PATH = "/v1/chat/completions"


class RuntimeCallError(Exception):
    """A plain failure talking to the loopback runtime. Never retried."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message


# --------------------------------------------------------------------------- #
# The switch + configuration
# --------------------------------------------------------------------------- #

def feature_enabled() -> bool:
    return bool(RUNTIME_FEATURE)


def loopback_error(url: str) -> str | None:
    """Return why ``url`` is not a safe loopback URL, or ``None`` when it is."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError as error:
        return f"invalid URL ({error})"
    if parts.scheme not in ("http", "https"):
        return f"scheme '{parts.scheme or '(none)'}' is not allowed (only http or https on loopback)"
    host = (parts.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        return (
            f"host '{host or '(none)'}' is not loopback "
            "(allowed: 127.0.0.1, ::1, localhost)"
        )
    if parts.username is not None or parts.password is not None:
        return "credentials in the URL are not allowed"
    if parts.query or parts.fragment:
        return "query strings and fragments are not allowed in the runtime base_url"
    try:
        parts.port
    except ValueError:
        return "invalid port"
    return None


def _refused(notice: str, error: str | None = None) -> dict:
    return {
        "configured": False,
        "feature_enabled": bool(RUNTIME_FEATURE),
        "base_url": None,
        "model": None,
        "host_label": None,
        "timeout_s": DEFAULT_TIMEOUT_S,
        "config_error": error,
        "notice": notice,
        "runtime_file": RUNTIME_FILE,
    }


def load_runtime_config(data_dir: str) -> dict:
    """Read ``runtime.json``. Absent means "No runtime configured" — nothing invented."""
    if not RUNTIME_FEATURE:
        return _refused(
            "No runtime configured — runtime features are disabled in this build "
            "(RUNTIME_FEATURE = False)."
        )
    path = os.path.join(data_dir, RUNTIME_FILE)
    if not os.path.isfile(path):
        return _refused(
            "No runtime configured — create console/data/runtime.json with a "
            "loopback base_url and a model id."
        )
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
    except OSError as error:
        msg = f"could not read runtime.json: {error}"
        return _refused(f"No runtime configured — {msg}", msg)
    except (ValueError, UnicodeDecodeError) as error:
        msg = f"invalid JSON in runtime.json: {error}"
        return _refused(f"No runtime configured — {msg}", msg)
    if not isinstance(obj, dict):
        msg = "runtime.json must contain a JSON object"
        return _refused(f"No runtime configured — {msg}", msg)

    base_url = obj.get("base_url")
    model = obj.get("model")
    if not isinstance(base_url, str) or not base_url.strip():
        msg = "runtime.json needs a 'base_url' string"
        return _refused(f"No runtime configured — {msg}", msg)
    if not isinstance(model, str) or not model.strip():
        msg = "runtime.json needs a 'model' string"
        return _refused(f"No runtime configured — {msg}", msg)

    url = base_url.strip().rstrip("/")
    problem = loopback_error(url)
    if problem:
        msg = f"Refused: runtime base_url {problem}."
        return _refused(f"No runtime configured — {msg}", msg)

    timeout_s = DEFAULT_TIMEOUT_S
    raw_timeout = obj.get("timeout_s")
    if isinstance(raw_timeout, (int, float)) and not isinstance(raw_timeout, bool):
        timeout_s = float(min(MAX_TIMEOUT_S, max(MIN_TIMEOUT_S, raw_timeout)))

    parts = urllib.parse.urlsplit(url)
    return {
        "configured": True,
        "feature_enabled": bool(RUNTIME_FEATURE),
        "base_url": url,
        "model": model.strip(),
        "host_label": parts.netloc,
        "timeout_s": timeout_s,
        "config_error": None,
        "notice": None,
        "runtime_file": RUNTIME_FILE,
    }


# --------------------------------------------------------------------------- #
# Loopback-only transport (no proxies, no redirects, no retries)
# --------------------------------------------------------------------------- #

class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise RuntimeCallError(
            "refused",
            f"Refused: the runtime answered with a redirect ({code}) — redirects are not followed.",
        )


def _opener():
    # ProxyHandler({}) disables every proxy (environment or system), so the
    # request can only reach the loopback host named in the validated URL.
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _RefuseRedirect(),
    )


def _origin(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def require_loopback(url: str) -> None:
    problem = loopback_error(url)
    if problem:
        raise RuntimeCallError("refused", f"Refused: {problem}.")


def _post(url: str, payload: dict, timeout_s: float):
    require_loopback(url)
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
        },
    )
    try:
        return _opener().open(request, timeout=timeout_s)
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read(600).decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001 - best-effort error detail only
            detail = ""
        message = f"Runtime refused the request: HTTP {error.code}"
        if detail:
            message += f" — {detail}"
        raise RuntimeCallError("http", message) from None
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            raise RuntimeCallError(
                "timeout", f"Runtime request timed out after {timeout_s:g} s."
            ) from None
        raise RuntimeCallError(
            "connect",
            f"Could not reach the runtime at {_origin(url)} ({reason}). "
            "Is the runtime running on this machine?",
        ) from None
    except TimeoutError:
        raise RuntimeCallError(
            "timeout", f"Runtime request timed out after {timeout_s:g} s."
        ) from None


def probe_endpoint(base_url: str, timeout_s: float = 1.5, opener=None) -> dict:
    """Check whether a loopback runtime endpoint is answering right now.

    One read-only GET to ``{base_url}/v1/models`` with proxies disabled and
    redirects refused. Any HTTP response — including 4xx — means something is
    listening on the loopback address. A refused connection, timeout or
    non-loopback address returns ``reachable: False``. Never raises.
    """
    base = str(base_url or "").rstrip("/")
    url = base + "/v1/models"
    problem = loopback_error(url)
    if problem:
        return {
            "reachable": False,
            "status": None,
            "detail": f"not a loopback runtime URL ({problem})",
        }
    request = urllib.request.Request(
        url, method="GET", headers={"Accept": "application/json"},
    )
    try:
        response = (opener or _opener()).open(request, timeout=timeout_s)
    except urllib.error.HTTPError as error:
        return {
            "reachable": True,
            "status": int(error.code),
            "detail": f"endpoint answered HTTP {error.code}",
        }
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            return {
                "reachable": False,
                "status": None,
                "detail": f"no answer within {timeout_s:g} s",
            }
        return {
            "reachable": False,
            "status": None,
            "detail": f"could not connect ({reason})",
        }
    except RuntimeCallError as error:
        if error.kind == "refused":
            return {
                "reachable": True,
                "status": None,
                "detail": "endpoint answered with a redirect (not followed)",
            }
        return {"reachable": False, "status": None, "detail": error.message}
    except TimeoutError:
        return {
            "reachable": False,
            "status": None,
            "detail": f"no answer within {timeout_s:g} s",
        }
    except OSError as error:
        return {
            "reachable": False,
            "status": None,
            "detail": f"could not connect ({error})",
        }
    try:
        status = getattr(response, "status", None) or 200
        try:
            response.read(512)
        except Exception:  # noqa: BLE001 - the status is all that matters
            pass
    finally:
        try:
            response.close()
        except Exception:  # noqa: BLE001 - closing is best-effort
            pass
    return {
        "reachable": True,
        "status": int(status),
        "detail": f"endpoint answered HTTP {status}",
    }


def _error_text(value) -> str:
    if isinstance(value, dict):
        message = value.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
        return json.dumps(value)[:300]
    return str(value)[:300]


def normalize_usage(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None

    def as_int(value):
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        return None

    usage = {
        "prompt_tokens": as_int(raw.get("prompt_tokens")),
        "completion_tokens": as_int(raw.get("completion_tokens")),
        "total_tokens": as_int(raw.get("total_tokens")),
    }
    if all(value is None for value in usage.values()):
        return None
    return usage


def _result(answer: str, usage, ttft_ms, total_ms: float, chunks: int,
            finish_reason, streamed: bool) -> dict:
    return {
        "answer": answer,
        "usage": usage,
        "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
        "total_ms": round(total_ms, 1),
        "chunks": chunks,
        "finish_reason": finish_reason,
        "streamed": streamed,
    }


def stream_completion(base_url: str, model: str, messages: list[dict],
                      max_tokens: int = 256,
                      timeout_s: float = DEFAULT_TIMEOUT_S,
                      on_delta=None) -> dict:
    """POST one chat completion to the loopback runtime and read the answer.

    Returns the full answer, the runtime's usage report (or ``None`` when it
    sent none), time to first token and total time (ms). ``on_delta`` receives
    each streamed text piece as it arrives. Raises ``RuntimeCallError`` on any
    failure — there is no retry and no silent fallback to another host.
    """
    base = str(base_url).rstrip("/")
    url = base + CHAT_PATH
    payload = {
        "model": str(model),
        "messages": list(messages),
        "stream": True,
        "max_tokens": int(max_tokens),
        "stream_options": {"include_usage": True},
    }
    started = time.perf_counter()
    response = _post(url, payload, timeout_s)
    parts: list[str] = []
    usage = None
    ttft_ms = None
    chunks = 0
    finish_reason = None
    streamed = True
    try:
        content_type = (response.headers.get("Content-Type") or "").lower()
        if "application/json" in content_type and "event-stream" not in content_type:
            streamed = False
            raw = response.read(MAX_BODY_BYTES + 1)
            if len(raw) > MAX_BODY_BYTES:
                raise RuntimeCallError("protocol", "Runtime answer exceeded the size limit.")
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise RuntimeCallError("protocol", "Runtime returned invalid JSON.") from None
            if not isinstance(obj, dict):
                raise RuntimeCallError("protocol", "Runtime returned an unexpected JSON value.")
            if obj.get("error"):
                raise RuntimeCallError("protocol", f"Runtime error: {_error_text(obj['error'])}")
            usage = normalize_usage(obj.get("usage"))
            for choice in obj.get("choices") or []:
                if not isinstance(choice, dict):
                    continue
                message = choice.get("message") or {}
                piece = message.get("content")
                if isinstance(piece, str) and piece:
                    parts.append(piece)
                    chunks += 1
                    if on_delta:
                        on_delta(piece)
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
            total_ms = (time.perf_counter() - started) * 1000.0
            text = "".join(parts)
            if not text.strip():
                raise RuntimeCallError("protocol", "Runtime returned no answer text.")
            return _result(text, usage, None, total_ms, chunks, finish_reason, streamed)

        for raw_line in response:
            if time.perf_counter() - started > timeout_s + 5.0:
                raise RuntimeCallError("timeout", f"Runtime request timed out after {timeout_s:g} s.")
            line = raw_line.decode("utf-8", "replace").strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("error"):
                raise RuntimeCallError("protocol", f"Runtime error: {_error_text(obj['error'])}")
            if isinstance(obj.get("usage"), dict):
                usage = normalize_usage(obj["usage"])
            for choice in obj.get("choices") or []:
                if not isinstance(choice, dict):
                    continue
                delta = choice.get("delta") or {}
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    if ttft_ms is None:
                        ttft_ms = (time.perf_counter() - started) * 1000.0
                    parts.append(piece)
                    chunks += 1
                    if on_delta:
                        on_delta(piece)
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
    except RuntimeCallError:
        raise
    except TimeoutError:
        raise RuntimeCallError(
            "timeout", f"Runtime request timed out after {timeout_s:g} s."
        ) from None
    except OSError as error:
        raise RuntimeCallError("connect", f"Lost the connection to the runtime: {error}") from None
    finally:
        try:
            response.close()
        except Exception:  # noqa: BLE001 - closing is best-effort
            pass

    total_ms = (time.perf_counter() - started) * 1000.0
    text = "".join(parts)
    if not text.strip():
        raise RuntimeCallError("protocol", "Runtime returned no answer text.")
    return _result(text, usage, ttft_ms, total_ms, chunks, finish_reason, streamed)


def complete(base_url: str, model: str, messages: list[dict],
             max_tokens: int = 256,
             timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Non-interactive completion (benchmark, document answers, acceptance)."""
    return stream_completion(
        base_url, model, messages, max_tokens=max_tokens, timeout_s=timeout_s, on_delta=None
    )
