# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v1.0.2: server routes for proof pack, licence ledger and boundary proof."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import egress
from tico_console.server import create_server
from licence_testkit import licensed_verifier
from fake_runtime import FakeRuntime
from test_localdata import MODEL_BYTES, make_data_dir, machine, sha256
from test_providers import remote_entry, write_providers
from test_runtime_jobs import add_docs, indexed_data, write_runtime_config

QUESTIONS = [
    "What is the returns window?",
    "Which zone has express delivery in one day?",
    "When does the warehouse close on weekdays?",
]


class _ServerThread:
    def __init__(self, httpd):
        self.httpd = httpd
        self.thread = threading.Thread(target=httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        host, port = self.httpd.server_address[0], self.httpd.server_address[1]
        return f"http://{host}:{port}", self.httpd

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def request(url, *, method="GET", payload=None, timeout=15):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def request_json(url, **kwargs):
    status, headers, body = request(url, **kwargs)
    return status, json.loads(body.decode("utf-8")), headers


@pytest.fixture()
def fake_runtime():
    rt = FakeRuntime()
    yield rt
    rt.close()


def make_server(data_dir, *, verifier=None):
    return create_server(
        port=0,
        probe_fn=lambda: machine(),
        data_dir=str(data_dir),
        licence_verifier=verifier or licensed_verifier(),
    )


def test_local_ledger_route_and_owner_restriction_flag(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "model-licences.json").write_text(json.dumps({
        "version": 1,
        "models": {"demo-7b": {
            "licence_name": "Synthetic Research Terms",
            "terms": "Research use only (synthetic).",
            "restricts_commercial_use": True,
        }},
    }), encoding="utf-8")
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, payload, _headers = request_json(base + "/api/licence-ledger")
    assert status == 200
    assert payload["ok"] is True and payload["data_source"] == "local"
    assert payload["sample"] is False
    assert payload["owner_file"]["present"] is True
    assert "is legal advice" in payload["disclaimer"]
    row = payload["models"][0]
    assert row["sha256"] == sha256(MODEL_BYTES)
    assert row["restriction"] == "restricts"
    assert "RESTRICTS COMMERCIAL USE" in row["restriction_label"]
    assert row["licence_name"] == "Synthetic Research Terms"


def test_fixture_ledger_and_boundary_routes_are_labelled_sample(tmp_path):
    data_dir = tmp_path / "empty-data"
    data_dir.mkdir()
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, ledger_payload, _headers = request_json(base + "/api/licence-ledger")
        assert status == 200
        assert ledger_payload["sample"] is True
        assert ledger_payload["mode"] == "fixture"
        assert ledger_payload["data_source"] == "fixture"
        assert ledger_payload["data_source_label"]
        assert "SAMPLE DATA" in ledger_payload["notice"]
        assert len(ledger_payload["models"]) == 3
        assert any(row["restriction"] == "restricts" for row in ledger_payload["models"])
        assert "is legal advice" in ledger_payload["disclaimer"]

        status, boundary_payload, _headers = request_json(base + "/api/boundary")
        assert status == 200
        assert boundary_payload["sample"] is True
        assert boundary_payload["mode"] == "fixture"
        assert "SAMPLE DATA" in boundary_payload["notice"]
        assert boundary_payload["destinations"][0]["host"] == "catalog.example.invalid"
        assert boundary_payload["statements"]["leaves"]
        assert boundary_payload["statements"]["never_leaves"]
        assert boundary_payload["statements"]["note"]


def test_local_boundary_route_reads_egress_log_only(tmp_path):
    data_dir = make_data_dir(tmp_path)
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, payload, _headers = request_json(base + "/api/boundary")
        assert status == 200
        assert payload["ok"] is True and payload["data_source"] == "local"
        assert payload["sample"] is False
        assert payload["log_file"] == "egress-log.jsonl"
        assert payload["log_present"] is False
        assert payload["total_entries"] == 0
        assert payload["destinations"] == []
        assert payload["providers"]["enabled"] == 0
        assert payload["outbound_possible"] is False

        egress.append(
            data_dir, host="catalog.example.invalid", path="/v1/models",
            purpose="provider_catalog", provider="Catalog One", outcome="ok",
            http_status=200, now="2026-12-18T12:00:00-05:00",
        )
        egress.append(
            data_dir, host="source.example.invalid", path="/api/models/demo-7b",
            purpose="watch_source", provider="Catalog One", outcome="not_found",
            http_status=404, now="2026-12-18T12:05:00-05:00",
        )
        status, payload, _headers = request_json(base + "/api/boundary")
        assert status == 200
        assert payload["log_present"] is True
        assert payload["total_entries"] == 2
        assert payload["malformed_lines"] == 0
        assert [row["host"] for row in payload["destinations"]] == [
            "source.example.invalid", "catalog.example.invalid",
        ]
        assert payload["recent"][0]["purpose"] == "watch_source"
        raw = json.dumps({"destinations": payload["destinations"],
                          "recent": payload["recent"]})
        assert "Authorization" not in raw and "Bearer" not in raw
        assert "token" not in raw.lower() and "headers" not in raw.lower()


def test_boundary_acceptance_route_requires_providers_disabled_and_reports_zero_outbound(
    tmp_path, fake_runtime,
):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, fake_runtime.base_url)
    add_docs(data_dir)
    indexed_data(data_dir)

    write_providers(data_dir, [remote_entry()])
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, payload, _headers = request_json(
            base + "/api/boundary/acceptance", method="POST",
            payload={"model": "demo-7b", "questions": QUESTIONS},
        )
        assert status == 409
        assert payload["ok"] is False
        assert payload["error_code"] == "providers_enabled"
        assert "disabled" in payload["error"]
        assert fake_runtime.requests == []
        assert not (data_dir / "acceptance.json").exists()

        write_providers(data_dir, [remote_entry(enabled=False)])
        status, payload, _headers = request_json(
            base + "/api/boundary/acceptance", method="POST",
            payload={"model": "demo-7b", "questions": QUESTIONS},
        )
        assert status == 200, payload
        assert payload["ok"] is True and payload["status"] == "recorded"
        block = payload["no_network"]
        assert block["requested"] is True
        assert block["providers_enabled"] == 0
        assert block["outbound_requests"] == 0
        assert block["verified"] is True
        assert len(fake_runtime.requests) == 3
        assert not (data_dir / egress.EGRESS_FILE).exists()
        saved = json.loads((data_dir / "acceptance.json").read_text(encoding="utf-8"))
        assert saved["results"]["demo-7b"]["no_network"]["verified"] is True

        status, after, _headers = request_json(base + "/api/boundary")
        assert status == 200 and after["total_entries"] == 0


def test_fixture_boundary_acceptance_refuses_with_fixture_mode(tmp_path):
    data_dir = tmp_path / "empty-data"
    data_dir.mkdir()
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, payload, _headers = request_json(
            base + "/api/boundary/acceptance", method="POST", payload={},
        )
        assert status == 409
        assert payload["error_code"] == "fixture_mode"


def test_proof_pack_route_returns_printable_attachment_with_record_hash_and_tags(
    tmp_path, monkeypatch,
):
    monkeypatch.setenv("TICO_CONSOLE_RECORD_KEY", "synthetic-record-key-123456")
    data_dir = make_data_dir(tmp_path)
    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, headers, body = request(
            base + "/api/proof-pack?model=demo-7b&need=documents&context=8000"
        )
    assert status == 200
    lowered = {key.lower(): value for key, value in headers.items()}
    assert lowered["content-type"].startswith("text/html")
    disposition = lowered["content-disposition"]
    assert disposition.startswith('attachment; filename="proof-pack-demo-7b-DR-LOCAL-')
    assert disposition.endswith('.html"')
    html = body.decode("utf-8")
    assert html.startswith("<!DOCTYPE html>")
    for forbidden in ("<script", "<link", "http://", "https://", "@import", "url("):
        assert forbidden not in html, forbidden
    for needle in (
        "Demo Local 7B", sha256(MODEL_BYTES), "TEST-BOX",
        "LIC-TEST-0001", "Synthetic Customer (test)",
        "A matching tag proves the record was made with the record key and has not changed",
        "It does not prove who made it",
        "--verify-record", "/api/verify-record",
        "No network connection is needed",
    ):
        assert needle in html, needle
    assert html.count("AUTHENTICATED") >= 2
    assert "&quot;tag&quot;:" in html

    with _ServerThread(make_server(data_dir)) as (base, _httpd):
        status, payload, _headers = request_json(base + "/api/proof-pack?model=unknown-model")
        assert status == 404 and payload["error"] == "not_found"


def test_proof_pack_route_blocked_model_and_fixture_sample(tmp_path):
    blocked_dir = make_data_dir(tmp_path / "blocked", pin="bad")
    with _ServerThread(make_server(blocked_dir)) as (base, _httpd):
        status, _headers, body = request(
            base + "/api/proof-pack?model=demo-7b&need=documents&context=8000"
        )
        assert status == 200
        html = body.decode("utf-8")
        assert "BLOCKED" in html and "NOT A DEPLOYMENT RECORD YET" in html
        assert "<script" not in html

    fixture_dir = tmp_path / "fixture-data"
    fixture_dir.mkdir()
    with _ServerThread(make_server(fixture_dir)) as (base, _httpd):
        status, headers, body = request(
            base + "/api/proof-pack?model=kestrel-3.5-4b&need=documents&context=8000"
        )
        assert status == 200
        html = body.decode("utf-8")
        assert "(SAMPLE)" in html and "SAMPLE DATA" in html
        assert "Kestrel 3.5 4B" in html
        assert "<script" not in html and "https://" not in html
        status, payload, _headers = request_json(base + "/api/proof-pack?model=nope")
        assert status == 404


def test_unlicensed_server_refuses_record_routes(tmp_path):
    data_dir = make_data_dir(tmp_path)

    def unlicensed(force=False):
        return {"licensed": False, "reason": "test licence missing for this machine."}

    with _ServerThread(make_server(data_dir, verifier=unlicensed)) as (base, _httpd):
        for route in ("/api/licence-ledger", "/api/boundary",
                      "/api/proof-pack?model=demo-7b"):
            status, payload, _headers = request_json(base + route)
            assert status == 403, (route, status)
            assert payload["error_code"] == "unlicensed"
        status, payload, _headers = request_json(
            base + "/api/boundary/acceptance", method="POST", payload={},
        )
        assert status == 403 and payload["error_code"] == "unlicensed"
