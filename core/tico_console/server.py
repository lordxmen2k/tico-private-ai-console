# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.server — the local console server.

Serves the console screens and their JSON API on 127.0.0.1 only. Static files
come from ``web/`` with a path-traversal guard. Every response carries a
same-origin Content-Security-Policy so the browser UI cannot call out. The
server makes no outbound calls itself. Two modules can open a connection:
``runtime.py`` only to a loopback runtime configured in
``console/data/runtime.json`` (it refuses any non-loopback host, proxy or
redirect), and ``providers.py`` only to an owner-enabled remote catalog
provider from ``console/data/providers.json`` (read-only HTTPS GET, short
timeout, proxies disabled, redirects refused, bearer token read at request
time and never returned). With no provider enabled, no outbound request is
made.

Data source
-----------
When the data directory (default ``console/data``, never committed) contains a
catalogue file, the console works in **local mode**: check records, install
verification, the deployment record, the Home status and the local-runtime jobs
are computed from actual local files. Otherwise it falls back to the labelled
synthetic fixture in ``sample_data.py``. Every response says which source it used.

Routes
------
GET  /api/health           service + version
GET  /api/licence          offline licence status + machine code (always available)
POST /api/licence/check    re-verify the licence file and fingerprint now (always available)
GET  /api/machine          live read-only probe + readiness assessment (step 1)
GET  /api/needs            the three needs + context spec (step 2)
GET  /api/catalog          catalogue with fit for this machine (step 3)
GET  /api/check-record     check record for ?model=<id> [&file=<path>] (step 4)
GET  /api/install          install plan / file verification for ?model= [&file=] (step 5)
GET  /api/deployment       deployment record for ?model= [&file=] (step 6)
GET  /api/home             local status + security & model watch (Home)
GET  /api/watch            security & model watch config, latest result, notifications
POST /api/watch/check      run the security & model watch now
GET  /api/runtime          loopback runtime configuration state
GET  /api/runtime/control  runtime running/stopped state, managed-by note, Start/Stop eligibility
POST /api/runtime/start    start the owner-configured runtime command (request body ignored)
POST /api/runtime/stop     stop only the process this console started (request body ignored)
GET  /api/chat             chat readiness for ?model= [&file=]
POST /api/chat             stream one answer (NDJSON) from the loopback runtime
GET  /api/documents        document index status
POST /api/documents/index  index a local folder of text files
POST /api/documents/ask    stream a cited answer from the indexed documents
GET  /api/benchmark        last measured result for ?model=
POST /api/benchmark        run the local 3-run speed measurement
GET  /api/acceptance       acceptance-test readiness + last recorded result
POST /api/acceptance       run the three-question acceptance test
POST /api/verify-record    recompute a record's keyed authentication tag (HMAC-SHA256)
GET  /api/providers        configured model providers (no token values, no network)
POST /api/providers/refresh fetch an enabled provider's read-only catalog and cache it
GET  /api/proof-pack       printable HTML proof pack for ?model= [&need=] [&file=]
GET  /api/licence-ledger   model licence ledger (local inventory + owner record)
GET  /api/boundary         boundary proof: outbound destinations from the egress log
POST /api/boundary/acceptance run the acceptance test with every provider disabled

Licence gate
------------
The licence is verified offline (Ed25519 signature, machine fingerprint,
version line, expiry) at start and cached until the licence file changes or
the day rolls over. When the console is unlicensed, every page and API route
is refused with a plain reason except the licence page (``/``, ``/licence``),
its static assets and its API (``GET /api/licence``, ``POST /api/licence/check``).
"""

from __future__ import annotations

import copy
import datetime
import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import (
    __version__, boundary, catalog, ledger, licensing, localdata, product,
    proofpack, providers, recordauth, runtime, runtime_control, runtime_jobs,
    sample_data, watch,
)
from .assess import assess
from .probe import collect_machine, scope_from_machine

DEFAULT_PORT = 8788
HOST = "127.0.0.1"
MAX_JSON_BODY = 64 * 1024
WEB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"
)

_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'"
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


def _fixture_runtime_payload() -> dict:
    """Response for the local-runtime routes while the console is in fixture mode."""
    message = (
        "Local mode required — synthetic fixture mode has no verified model file "
        "or local data. Create console/data/catalogue.json and verify a model first."
    )
    return {
        "sample": True,
        "mode": "fixture",
        "data_source": "fixture",
        "data_source_label": product.SOURCE_LABELS["fixture"],
        "notice": sample_data.SAMPLE_NOTICE,
        "ok": False,
        "error_code": "fixture_mode",
        "error": message,
        "configured": False,
        "feature_enabled": runtime.feature_enabled(),
        "base_url": None,
        "host_label": None,
        "runtime_model": None,
        "config_error": None,
        "runtime_notice": (
            "No runtime configured — the console is showing the synthetic fixture "
            "(console/data/catalogue.json is missing)."
        ),
        "runtime_file": runtime.RUNTIME_FILE,
        "loopback_only": True,
        "allowed_hosts": list(runtime.LOOPBACK_HOSTS),
        "allowed": False,
        "refusal": message,
        "record": None,
        "model_verified": False,
        "model_refusal": message,
        "has_index": False,
        "index": {"ready": False, "files": 0, "chunks": 0, "folder": None},
        "ask_allowed": False,
        "ask_refusal": message,
        "measured": False,
        "result": None,
        "label": "Not measured",
        "ready": False,
        "not_ready_reason": message,
        "question_count": 3,
    }


def create_server(
    port: int = DEFAULT_PORT,
    host: str = HOST,
    web_dir: str = WEB_DIR,
    probe_fn=None,
    assess_fn=assess,
    verbose: bool = False,
    data_dir: str | None = None,
    watch_scheduler: bool = False,
    licence_verifier=None,
) -> ThreadingHTTPServer:
    """Create the HTTP server. ``port=0`` lets the OS pick a free port.

    ``watch_scheduler=True`` starts the background security & model watch thread
    in local mode (the CLI passes it; tests keep it off unless they test the
    scheduler explicitly).

    ``licence_verifier`` is a test seam only: a callable ``(force=False) -> status``
    used by tests to inject a synthetic key pair and licence. The CLI never
    passes it and no request, file or environment value can set it.
    Raises ``licensing.IssuerKeyLeakError`` when an issuer private key is found
    inside the data directory.
    """
    web_root = os.path.realpath(web_dir)
    data_root = localdata.resolve_data_dir(data_dir)
    licensing.assert_no_issuer_private_key(data_root)
    if licence_verifier is None:
        licence_checker = licensing.LicenceChecker(data_root, version=__version__)
        licence_verifier = licence_checker.status
    if probe_fn is None:
        probe_fn = lambda: collect_machine(data_root)

    class Handler(BaseHTTPRequestHandler):
        server_version = f"TicoConsole/{__version__}"
        protocol_version = "HTTP/1.1"

        # -- plumbing ----------------------------------------------------- #

        def log_message(self, fmt, *args):  # noqa: D401 - stdlib signature
            if verbose:
                super().log_message(fmt, *args)

        def _security_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", _CSP)

        def _send(self, status: int, body: bytes, content_type: str,
                  extra_headers: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _text(self, status: int, text: str) -> None:
            self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

        def _not_found(self) -> None:
            self._json(404, {"error": "not_found"})

        # -- NDJSON streaming (chunked) ------------------------------------ #

        def _start_ndjson(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/x-ndjson; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self._security_headers()
            self.end_headers()

        def _write_chunk(self, payload: dict) -> None:
            data = (json.dumps(payload) + "\n").encode("utf-8")
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii"))
            self.wfile.write(data)
            self.wfile.write(b"\r\n")
            self.wfile.flush()

        def _end_chunks(self) -> None:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

        def _read_json_body(self) -> dict:
            raw_length = self.headers.get("Content-Length")
            try:
                length = int(raw_length) if raw_length is not None else 0
            except ValueError:
                raise ValueError("invalid Content-Length header") from None
            if length <= 0:
                return {}
            if length > MAX_JSON_BODY:
                raise ValueError(f"request body too large (limit {MAX_JSON_BODY} bytes)")
            raw = self.rfile.read(length)
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as error:
                raise ValueError(f"invalid JSON body: {error}") from None
            if not isinstance(obj, dict):
                raise ValueError("JSON body must be an object")
            return obj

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

        def _serve_file(self, target: str) -> None:
            try:
                with open(target, "rb") as handle:
                    body = handle.read()
            except OSError:
                return self._text(404, "Not found")
            ext = os.path.splitext(target)[1].lower()
            content_type = _CONTENT_TYPES.get(ext, "application/octet-stream")
            self._send(200, body, content_type)

        def _serve_web_file(self, name: str) -> None:
            target = self._resolve_static("/" + name)
            if target is None:
                return self._text(404, "Not found")
            return self._serve_file(target)

        def _licence_status(self, *, force: bool = False) -> dict:
            return httpd.licence_verifier(force=force)

        def _discard_body(self) -> None:
            raw_length = self.headers.get("Content-Length")
            try:
                length = int(raw_length) if raw_length is not None else 0
            except ValueError:
                return
            if 0 < length <= MAX_JSON_BODY:
                self.rfile.read(length)

        # -- GET routes ----------------------------------------------------- #

        def _handle(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

            def arg(name: str) -> str | None:
                values = query.get(name)
                return values[0] if values else None

            licence_status = self._licence_status()
            licensed = bool(licence_status.get("licensed"))
            if path == "/api/licence":
                return self._json(200, licence_status)
            if not licensed:
                if path in ("/", "/licence", "/licence.html"):
                    return self._serve_web_file("licence.html")
                if path in ("/licence.js", "/console.css"):
                    return self._serve_web_file(path.lstrip("/"))
                plain = licence_status.get("reason") or (
                    "this console is not licensed for this machine."
                )
                if path.startswith("/api/"):
                    return self._json(403, {
                        "ok": False,
                        "error_code": "unlicensed",
                        "error": "Licence required — " + plain,
                        "licence": licence_status,
                    })
                return self._text(
                    403,
                    "Licence required — " + plain
                    + " Open /licence to see the machine code for this machine.",
                )
            if path in ("/licence", "/licence.html"):
                return self._serve_web_file("licence.html")

            local = localdata.is_local_mode(data_root)
            mode = "local" if local else "fixture"

            if path == "/api/health":
                return self._json(200, {
                    "ok": True,
                    "service": "tico-console",
                    "version": __version__,
                })
            if path == "/api/machine":
                machine = probe_fn()
                scope = scope_from_machine(machine)
                in_container = scope["kind"] == "container"
                return self._json(200, {
                    "machine": machine,
                    "assessment": assess_fn(machine),
                    "scope": scope,
                    "sample": False,
                    "mode": mode,
                    "data_source": "probe",
                    "data_source_label": product.SOURCE_LABELS["probe"],
                    "notice": (
                        "LIVE PROBE — read-only facts read from this container just now "
                        "(container scope — not the host machine)."
                        if in_container else
                        "LIVE PROBE — read-only facts read from this machine just now."
                    ),
                })
            if path == "/api/needs":
                if local:
                    payload = localdata.needs_payload(data_root)
                else:
                    payload = {
                        **catalog.fixture_fields(),
                        "needs": catalog.needs(),
                        "context": catalog.context_spec(),
                        "package": sample_data.PACKAGE,
                        "client": sample_data.CLIENT,
                    }
                return self._json(200, payload)
            if path == "/api/catalog":
                machine = probe_fn()
                if local:
                    payload = localdata.catalogue_payload(
                        data_root, arg("need"), machine, arg("context")
                    )
                    payload["remote_catalogs"] = providers.remote_catalog_payload(data_root)
                else:
                    payload = catalog.catalogue(arg("need"), machine, arg("context"))
                    payload["remote_catalogs"] = providers.empty_catalog_payload()
                return self._json(200, payload)
            if path == "/api/providers":
                if local:
                    payload = providers.providers_payload(data_root)
                    payload["mode"] = mode
                    payload["sample"] = False
                    payload["data_source_label"] = product.SOURCE_LABELS["local"]
                else:
                    payload = {
                        **catalog.fixture_fields(),
                        "mode": "fixture",
                        "providers_file": providers.PROVIDERS_FILE,
                        "providers_file_present": False,
                        "config_error": None,
                        "config_errors": [],
                        "cache_error": None,
                        "providers": [],
                        "enabled_count": 0,
                        "outbound_enabled": False,
                        "notice": (
                            "Local mode required — the console is showing the synthetic fixture "
                            "(console/data/catalogue.json is missing)."
                        ),
                    }
                return self._json(200, payload)
            if path == "/api/check-record":
                model_id = arg("model")
                if model_id is None:
                    return self._not_found()
                if local:
                    record = localdata.check_record_payload(
                        data_root, model_id, probe_fn(), arg("context"),
                        file_arg=arg("file"),
                    )
                else:
                    record = catalog.check_record(
                        model_id, machine=probe_fn(), context_tokens=arg("context")
                    )
                if record is None:
                    return self._not_found()
                return self._json(200, record)
            if path == "/api/install":
                if local:
                    plan = localdata.install_payload(
                        data_root, arg("model"), arg("need"), probe_fn(),
                        arg("context"), file_arg=arg("file"),
                    )
                else:
                    plan = catalog.install_plan(
                        arg("model"), arg("need"), machine=probe_fn(),
                        context_tokens=arg("context"),
                    )
                if plan is None:
                    return self._not_found()
                return self._json(200, plan)
            if path == "/api/deployment":
                if local:
                    record = runtime_jobs.deployment_payload(
                        data_root, arg("model"), arg("need"), probe_fn(),
                        arg("context"), file_arg=arg("file"),
                    )
                else:
                    record = catalog.deployment_record(
                        arg("model"), arg("need"), probe_fn(),
                        context_tokens=arg("context"),
                    )
                if record is None:
                    return self._not_found()
                return self._json(200, record)
            if path == "/api/home":
                scheduler = getattr(httpd, "watch_scheduler", None)
                if local:
                    watch_payload = watch.watch_payload(data_root, scheduler=scheduler)
                    payload = localdata.home_payload(
                        data_root, arg("model"), probe_fn(),
                        context_tokens=arg("context"), need=arg("need"),
                        watch=watch_payload,
                    )
                    if payload is not None:
                        payload["watch"] = watch_payload
                else:
                    payload = catalog.home(
                        arg("model"), probe_fn(),
                        context_tokens=arg("context"), need=arg("need"),
                    )
                    if payload is not None:
                        payload["watch"] = watch.sample_watch_payload()
                if payload is None:
                    return self._not_found()
                return self._json(200, payload)
            if path == "/api/watch":
                scheduler = getattr(httpd, "watch_scheduler", None)
                if local:
                    payload = watch.watch_payload(data_root, scheduler=scheduler)
                    payload["mode"] = mode
                    payload["sample"] = False
                    payload["data_source_label"] = product.SOURCE_LABELS["local"]
                else:
                    payload = watch.sample_watch_payload()
                return self._json(200, payload)

            # -- local runtime status (GET) ------------------------------- #
            if path == "/api/runtime":
                if local:
                    return self._json(200, runtime_jobs.runtime_payload(data_root))
                return self._json(200, _fixture_runtime_payload())
            if path == "/api/runtime/control":
                if local:
                    return self._json(200, runtime_control.runtime_control_payload(data_root))
                return self._json(200, runtime_control.fixture_payload())
            if path == "/api/chat":
                if local:
                    return self._json(200, runtime_jobs.chat_status(
                        data_root, arg("model"), file_arg=arg("file"),
                    ))
                return self._json(200, _fixture_runtime_payload())
            if path == "/api/documents":
                if local:
                    return self._json(200, runtime_jobs.documents_status(
                        data_root, arg("model"), file_arg=arg("file"),
                    ))
                return self._json(200, _fixture_runtime_payload())
            if path == "/api/benchmark":
                if local:
                    return self._json(200, runtime_jobs.benchmark_status(
                        data_root, arg("model"), file_arg=arg("file"),
                    ))
                return self._json(200, _fixture_runtime_payload())
            if path == "/api/acceptance":
                if local:
                    return self._json(200, runtime_jobs.acceptance_status(
                        data_root, arg("model"), file_arg=arg("file"),
                    ))
                return self._json(200, _fixture_runtime_payload())
            if path == "/api/licence-ledger":
                if local:
                    return self._json(200, ledger.ledger_payload(data_root))
                payload = {
                    **catalog.fixture_fields(),
                    **copy.deepcopy(sample_data.LICENCE_LEDGER_SAMPLE),
                    "disclaimer": ledger.DISCLAIMER,
                }
                return self._json(200, payload)
            if path == "/api/boundary":
                if local:
                    return self._json(200, boundary.boundary_payload(data_root))
                payload = {
                    **catalog.fixture_fields(),
                    **copy.deepcopy(sample_data.BOUNDARY_SAMPLE),
                    "statements": copy.deepcopy(boundary.STATEMENTS),
                }
                return self._json(200, payload)
            if path == "/api/proof-pack":
                model_id = arg("model")
                if not model_id:
                    return self._not_found()
                machine = probe_fn()
                if local:
                    check = localdata.check_record_payload(
                        data_root, model_id, machine, arg("context"),
                        file_arg=arg("file"),
                    )
                    deployment = runtime_jobs.deployment_payload(
                        data_root, model_id, arg("need"), machine,
                        arg("context"), file_arg=arg("file"),
                    )
                else:
                    check = catalog.check_record(
                        model_id, machine=machine, context_tokens=arg("context")
                    )
                    deployment = catalog.deployment_record(
                        model_id, arg("need"), machine,
                        context_tokens=arg("context"),
                    )
                if check is None or deployment is None:
                    return self._not_found()
                moment = datetime.datetime.now().astimezone()
                generated_at = (
                    f"{moment.day} {moment.strftime('%b %Y, %H:%M:%S')} (local)"
                )
                pack = proofpack.render_proof_pack(
                    check_record=check,
                    deployment=deployment,
                    licence=licence_status,
                    generated_at=generated_at,
                    sample=not local,
                    sample_notice=sample_data.SAMPLE_NOTICE if not local else None,
                )
                filename = proofpack.filename(
                    model_id, deployment.get("record_id")
                )
                return self._send(
                    200, pack.encode("utf-8"), "text/html; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": (
                            f'attachment; filename="{filename}"'
                        )
                    },
                )

            if path.startswith("/api/"):
                return self._not_found()

            target = self._resolve_static(path)
            if target is None:
                return self._text(404, "Not found")
            return self._serve_file(target)

        # -- POST routes ---------------------------------------------------- #

        def _post_chat(self, body: dict) -> None:
            prepared = runtime_jobs.chat_prepare(data_root, body)
            cfg = prepared["cfg"]
            meta = prepared["meta"]
            self._start_ndjson()
            try:
                self._write_chunk({
                    "type": "meta",
                    "record": meta["record"],
                    "host_label": meta["host_label"],
                    "runtime_model": meta["runtime_model"],
                })

                def on_delta(piece: str) -> None:
                    self._write_chunk({"type": "delta", "text": piece})

                result = runtime.stream_completion(
                    cfg["base_url"], cfg["model"], prepared["messages"],
                    max_tokens=runtime_jobs.CHAT_MAX_TOKENS,
                    timeout_s=cfg["timeout_s"], on_delta=on_delta,
                )
                fields = runtime_jobs.rate_fields(result)
                self._write_chunk({
                    "type": "done",
                    **fields,
                    "answer_chars": len(result["answer"]),
                })
                self._end_chunks()
            except runtime.RuntimeCallError as error:
                try:
                    self._write_chunk({
                        "type": "error",
                        "error_code": error.kind,
                        "error": str(error),
                    })
                    self._end_chunks()
                except (BrokenPipeError, ConnectionResetError):
                    pass
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _post_ask(self, body: dict) -> None:
            prepared = runtime_jobs.ask_prepare(data_root, body)
            if prepared.get("no_support"):
                return self._json(200, runtime_jobs.no_support_payload(prepared))
            cfg = prepared["cfg"]
            meta = prepared["meta"]
            self._start_ndjson()
            try:
                self._write_chunk({
                    "type": "meta",
                    "record": meta["record"],
                    "host_label": meta["host_label"],
                    "runtime_model": meta["runtime_model"],
                    "citations": meta["citations"],
                    "index_folder": meta["index_folder"],
                    "index_chunks": meta["index_chunks"],
                    "no_matches": meta["no_matches"],
                    "best_score": meta.get("best_score"),
                    "min_score": meta.get("min_score"),
                })

                def on_delta(piece: str) -> None:
                    self._write_chunk({"type": "delta", "text": piece})

                result = runtime.stream_completion(
                    cfg["base_url"], cfg["model"], prepared["messages"],
                    max_tokens=runtime_jobs.ASK_MAX_TOKENS,
                    timeout_s=cfg["timeout_s"], on_delta=on_delta,
                )
                fields = runtime_jobs.rate_fields(result)
                answer = result["answer"]
                grounding = runtime_jobs.grounding_fields(answer, meta["citations"])
                self._write_chunk({
                    "type": "done",
                    **fields,
                    "answer_chars": len(answer),
                    "grounded": grounding["grounded"],
                    "marker_only": grounding["marker_only"],
                    "answer_status": grounding["answer_status"],
                    "cited_markers": grounding["cited_markers"],
                    "prose_words": grounding["prose_words"],
                    "min_answer_words": runtime_jobs.MIN_ANSWER_WORDS,
                    "best_score": meta.get("best_score"),
                    "min_score": meta.get("min_score"),
                })
                self._end_chunks()
            except runtime.RuntimeCallError as error:
                try:
                    self._write_chunk({
                        "type": "error",
                        "error_code": error.kind,
                        "error": str(error),
                    })
                    self._end_chunks()
                except (BrokenPipeError, ConnectionResetError):
                    pass
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _handle_post(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path == "/api/licence/check":
                self._discard_body()
                status = self._licence_status(force=True)
                return self._json(200, status)
            licence_status = self._licence_status()
            if not licence_status.get("licensed"):
                self._discard_body()
                plain = licence_status.get("reason") or (
                    "this console is not licensed for this machine."
                )
                return self._json(403, {
                    "ok": False,
                    "error_code": "unlicensed",
                    "error": "Licence required — " + plain,
                    "licence": licence_status,
                })
            local = localdata.is_local_mode(data_root)
            try:
                body = self._read_json_body()
            except ValueError as error:
                return self._json(400, {
                    "ok": False,
                    "error_code": "bad_request",
                    "error": str(error),
                })
            routes = {
                "/api/chat", "/api/documents/index", "/api/documents/ask",
                "/api/benchmark", "/api/acceptance", "/api/verify-record",
                "/api/providers/refresh", "/api/watch/check",
                "/api/runtime/start", "/api/runtime/stop",
                "/api/boundary/acceptance",
            }
            if path not in routes:
                return self._json(404, {"error": "not_found"})
            if path == "/api/watch/check":
                if not local:
                    return self._json(409, {
                        **catalog.fixture_fields(),
                        "ok": False,
                        "error_code": "fixture_mode",
                        "error": (
                            "Local mode required — the console is showing the synthetic "
                            "fixture (console/data/catalogue.json is missing)."
                        ),
                    })
                try:
                    watch.run_watch(data_root, probe_fn(), trigger="manual")
                    payload = watch.watch_payload(
                        data_root, scheduler=getattr(httpd, "watch_scheduler", None)
                    )
                except OSError as error:
                    return self._json(500, {
                        "ok": False,
                        "error_code": "storage_error",
                        "error": f"Could not write the watch result: {error}",
                    })
                payload["mode"] = "local"
                payload["sample"] = False
                payload["data_source_label"] = product.SOURCE_LABELS["local"]
                payload["ran"] = True
                return self._json(200, payload)
            if path == "/api/providers/refresh":
                if not local:
                    return self._json(409, {
                        **catalog.fixture_fields(),
                        "mode": "fixture",
                        "ok": False,
                        "error_code": "fixture_mode",
                        "error": (
                            "Local mode required — the console is showing the synthetic "
                            "fixture (console/data/catalogue.json is missing)."
                        ),
                    })
                label = body.get("provider")
                if label is not None and (not isinstance(label, str) or not label.strip()):
                    return self._json(400, {
                        "ok": False,
                        "error_code": "bad_request",
                        "error": "The 'provider' field must be a provider label string when present.",
                    })
                try:
                    result = providers.refresh_providers(
                        data_root, label.strip() if isinstance(label, str) else None
                    )
                except OSError as error:
                    return self._json(500, {
                        "ok": False,
                        "error_code": "storage_error",
                        "error": f"Could not write the provider cache: {error}",
                    })
                if not result.get("ok"):
                    code = result.get("error_code")
                    status = 404 if code == "unknown_provider" else (
                        400 if code == "providers_config_error" else 409
                    )
                    return self._json(status, result)
                return self._json(200, result)
            if not local:
                return self._json(409, _fixture_runtime_payload())
            try:
                if path == "/api/runtime/start":
                    # The request body is deliberately ignored: the command,
                    # arguments and working directory come only from the
                    # owner-configured console/data/runtime-control.json.
                    status, payload = runtime_control.start_runtime(data_root)
                    return self._json(status, payload)
                if path == "/api/runtime/stop":
                    status, payload = runtime_control.stop_runtime(data_root)
                    return self._json(status, payload)
                if path == "/api/verify-record":
                    if "record" in body and not isinstance(body.get("record"), dict):
                        return self._json(400, {
                            "ok": False,
                            "error_code": "bad_request",
                            "error": "The 'record' field must be a JSON object.",
                        })
                    record = body.get("record") if isinstance(body.get("record"), dict) else body
                    return self._json(200, recordauth.verify_record(record, data_root))
                if path == "/api/chat":
                    return self._post_chat(body)
                if path == "/api/documents/index":
                    return self._json(200, runtime_jobs.documents_index(data_root, body))
                if path == "/api/documents/ask":
                    return self._post_ask(body)
                if path == "/api/benchmark":
                    return self._json(200, runtime_jobs.run_benchmark(data_root, body))
                if path == "/api/acceptance":
                    return self._json(200, runtime_jobs.run_acceptance(data_root, body))
                if path == "/api/boundary/acceptance":
                    return self._json(200, runtime_jobs.run_acceptance(
                        data_root, body, no_network=True
                    ))
            except runtime_jobs.JobRefusal as refusal:
                return self._json(refusal.status, refusal.payload())
            except runtime.RuntimeCallError as error:
                return self._json(502, runtime_jobs.transport_refusal(error))
            except OSError as error:
                return self._json(500, {
                    "ok": False,
                    "error_code": "storage_error",
                    "error": f"Could not write a local result file: {error}",
                })
            return self._not_found()

        def do_GET(self):  # noqa: N802 - stdlib naming
            try:
                self._handle()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_HEAD(self):  # noqa: N802 - stdlib naming
            self.do_GET()

        def do_POST(self):  # noqa: N802 - stdlib naming
            try:
                self._handle_post()
            except (BrokenPipeError, ConnectionResetError):
                pass

    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.web_root = web_root
    httpd.data_root = data_root
    httpd.licence_verifier = licence_verifier
    if watch_scheduler:
        scheduler = watch.WatchScheduler(
            data_root,
            probe_fn=probe_fn,
        )
        httpd.watch_scheduler = scheduler
        scheduler.start()
        original_close = httpd.server_close

        def _close_with_scheduler():
            try:
                scheduler.stop()
            except Exception:  # noqa: BLE001 - shutdown must always close the socket
                pass
            original_close()

        httpd.server_close = _close_with_scheduler
    else:
        httpd.watch_scheduler = None
    return httpd
