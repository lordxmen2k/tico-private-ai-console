# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Container smoke check: console server + loopback test stub in one container.

Run from ``core/`` (inside the container or on the host)::

    python tests/container_smoke.py

Creates a synthetic local data directory in a temporary folder, starts the
test stub (``fake_runtime.FakeRuntime``) on ``127.0.0.1``, starts the real
console server with ``python -m tico_console`` on ``127.0.0.1``, then drives
the HTTP API behind the Chat, Document search, Speed measurement, Acceptance
test and Deployment screens. Nothing leaves loopback; no real runtime or model
file is used.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(CORE))
sys.path.insert(0, str(TESTS))

from fake_runtime import DEFAULT_ANSWER, FakeRuntime  # noqa: E402
from test_localdata import make_data_dir  # noqa: E402
from test_runtime_jobs import THREE_QUESTIONS, add_docs, write_runtime_config  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _request(url, method="GET", body=None, timeout=30):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def _json(url, method="GET", body=None):
    status, raw = _request(url, method, body)
    return status, json.loads(raw)


def _ndjson(url, body):
    status, raw = _request(url, "POST", body)
    return status, [json.loads(line) for line in raw.splitlines() if line.strip()]


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="tico-container-smoke-"))
    data_dir = make_data_dir(work)
    add_docs(data_dir)
    stub = FakeRuntime(sleep_s=0.0)
    write_runtime_config(data_dir, stub.base_url)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    server = subprocess.Popen(
        [
            sys.executable, "-m", "tico_console",
            "--host", "127.0.0.1", "--port", str(port),
            "--data-dir", str(data_dir), "--no-open",
        ],
        cwd=str(CORE), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    checks: list[str] = []

    def check(name, condition, detail=""):
        checks.append(name)
        print(("PASS " if condition else "FAIL ") + name + (f" — {detail}" if detail else ""))
        if not condition:
            raise AssertionError(name + (f": {detail}" if detail else ""))

    output = ""
    try:
        deadline = time.monotonic() + 20
        health = None
        while time.monotonic() < deadline:
            if server.poll() is not None:
                break
            try:
                status, health = _json(base + "/api/health")
                if status == 200 and health.get("ok"):
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("console answers /api/health over loopback",
              bool(health and health.get("ok") is True), health)

        status, html = _request(base + "/")
        check("UI index served with all screens",
              status == 200 and 'data-screen="chat"' in html and 'data-screen="acceptance"' in html)

        status, machine_payload = _json(base + "/api/machine")
        machine_scope = (machine_payload.get("machine") or {}).get("scope") or {}
        api_scope = machine_payload.get("scope") or {}
        assessment = machine_payload.get("assessment") or {}
        check("machine check API reports container scope",
              status == 200 and machine_scope.get("kind") == "container"
              and machine_scope.get("in_container") is True
              and str(machine_scope.get("reason") or "").startswith("container marker")
              and api_scope.get("kind") == "container"
              and (assessment.get("scope") or {}).get("kind") == "container"
              and "CONTAINER ONLY" in str(assessment.get("label") or "")
              and "container" in str(machine_payload.get("notice") or "").lower()
              and "host" in str(machine_scope.get("warning") or "").lower(),
              machine_scope.get("reason"))
        status, app_js = _request(base + "/app.js")
        check("UI index reports container scope",
              status == 200 and 'id="scopeBanner"' in html
              and "CONTAINER SCOPE" in app_js and "container view" in app_js)

        status, runtime_state = _json(base + "/api/runtime?model=demo-7b")
        check("runtime configured on loopback stub",
              status == 200 and runtime_state.get("configured") is True
              and runtime_state.get("loopback_only") is True,
              runtime_state.get("host_label"))
        status, chat_state = _json(base + "/api/chat?model=demo-7b")
        check("chat ready with verified synthetic model",
              status == 200 and chat_state.get("allowed") is True)

        status, events = _ndjson(base + "/api/chat", {
            "model": "demo-7b", "question": "What is private AI?",
        })
        done = events[-1] if events else {}
        deltas = "".join(event.get("text", "") for event in events if event.get("type") == "delta")
        check("chat stream done with usage",
              status == 200 and done.get("type") == "done"
              and done.get("completion_tokens") == 12 and deltas == DEFAULT_ANSWER)

        status, indexed = _json(base + "/api/documents/index", "POST", {"folder": "docs"})
        check("documents indexed",
              status == 200 and indexed.get("ok") is True
              and len(indexed.get("indexed") or []) == 3)
        status, docs_state = _json(base + "/api/documents?model=demo-7b")
        check("document ask ready",
              status == 200 and docs_state.get("ask_allowed") is True
              and docs_state.get("min_answer_words") == 3)
        status, events = _ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
        meta = events[0] if events else {}
        done = events[-1] if events else {}
        check("document ask grounded with citation",
              status == 200 and meta.get("type") == "meta" and bool(meta.get("citations"))
              and done.get("grounded") is True and done.get("cited_markers") == [1]
              and done.get("marker_only") is False)

        status, bench = _json(base + "/api/benchmark", "POST", {"model": "demo-7b"})
        check("benchmark measured (3 runs)",
              status == 200 and bench.get("ok") is True and bench.get("measured") is True
              and len(bench.get("runs") or []) == 3
              and bench.get("summary", {}).get("decode_tps_median") is not None)

        status, accept = _json(base + "/api/acceptance", "POST", {
            "model": "demo-7b", "questions": THREE_QUESTIONS,
        })
        check("acceptance recorded (3 grounded answers)",
              status == 200 and accept.get("ok") is True
              and accept.get("status") == "recorded"
              and len(accept.get("questions") or []) == 3
              and all(question.get("grounded") for question in accept["questions"]))

        status, record = _json(base + "/api/deployment?model=demo-7b&need=documents&context=8000")
        check("deployment record shows measured + recorded acceptance",
              status == 200 and record.get("blocked") is False
              and record.get("measured", {}).get("measured") is True
              and record.get("acceptance", {}).get("status") == "recorded"
              and record.get("data", {}).get("indexed") is True)

        check("stub received loopback runtime calls",
              len(stub.requests) >= 8
              and all(item["path"] == "/v1/chat/completions" for item in stub.requests),
              len(stub.requests))
    finally:
        server.terminate()
        try:
            output, _ = server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            output, _ = server.communicate()
        stub.close()
        shutil.rmtree(work, ignore_errors=True)

    print("container smoke OK — " + str(len(checks)) + " checks passed")
    if output.strip():
        print("--- console output ---")
        print(output.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
