# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v1.0.2: append-only egress log, boundary proof payload, no-network acceptance."""

from __future__ import annotations

import json
import urllib.error

import pytest

from tico_console import boundary, egress, providers, runtime_jobs
from fake_runtime import FakeRuntime
from test_localdata import make_data_dir
from test_providers import (
    TOKEN,
    FakeOpener,
    FakeResponse,
    _http_error,
    bearer_provider,
    load_one,
    remote_entry,
    write_providers,
)
from test_runtime_jobs import add_docs, indexed_data, write_runtime_config

QUESTIONS = [
    "What is the returns window?",
    "Which zone has express delivery in one day?",
    "When does the warehouse close on weekdays?",
]


@pytest.fixture()
def fake_runtime():
    rt = FakeRuntime()
    yield rt
    rt.close()


def test_append_and_read_roundtrip_strips_query_and_ignores_malformed(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    assert egress.record_count(str(data_dir)) == 0
    empty = egress.read_entries(str(data_dir))
    assert empty["present"] is False and empty["total"] == 0

    assert egress.append(
        data_dir, host="Catalog.Example.INVALID",
        path="/v1/models?token=SECRET-QUERY-VALUE#frag",
        purpose="provider_catalog", provider="Catalog One", outcome="ok",
        http_status=200, now="2026-12-18T12:00:00-05:00",
    ) is True
    assert egress.append(
        data_dir, host="catalog.example.invalid", path="/v1/models",
        purpose="provider_catalog", provider="Catalog One", outcome="http_error",
        http_status=500, now="2026-12-18T12:05:00-05:00",
    ) is True
    assert egress.append(
        data_dir, host="source.example.invalid", path="/api/models/demo",
        purpose="watch_source", provider="Catalog One", outcome="not_found",
        http_status=404, now="2026-12-18T12:10:00-05:00",
    ) is True
    with open(data_dir / egress.EGRESS_FILE, "a", encoding="utf-8") as handle:
        handle.write("{not json\n")
        handle.write("[1, 2, 3]\n")
    assert egress.record_count(str(data_dir)) == 5

    log = egress.read_entries(str(data_dir))
    assert log["present"] is True and log["error"] is None
    assert log["total"] == 5 and log["malformed"] == 2
    assert len(log["entries"]) == 3
    first = log["entries"][0]
    assert set(first) == {
        "time", "time_label", "host", "scheme", "path", "method", "purpose",
        "purpose_label", "provider", "outcome", "http_status",
    }
    assert first["host"] == "catalog.example.invalid"
    assert first["path"] == "/v1/models"
    assert first["method"] == "GET"
    assert "SECRET-QUERY-VALUE" not in json.dumps(log)

    destinations = egress.summarise(log["entries"])
    assert [row["host"] for row in destinations] == [
        "source.example.invalid", "catalog.example.invalid",
    ]
    catalog_row = destinations[1]
    assert catalog_row["count"] == 2
    assert catalog_row["purposes"] == ["provider_catalog"]
    assert catalog_row["providers"] == ["Catalog One"]
    assert catalog_row["first_at"] == "2026-12-18T12:00:00-05:00"
    assert catalog_row["last_at"] == "2026-12-18T12:05:00-05:00"
    assert catalog_row["last_outcome"] == "http_error"
    assert catalog_row["last_http_status"] == 500
    assert catalog_row["last_path"] == "/v1/models"
    assert catalog_row["first_at_label"].endswith("(local)")
    assert catalog_row["last_at_label"].endswith("(local)")


def test_fetch_provider_catalog_logs_one_entry_per_attempt_and_never_a_token(
    tmp_path, monkeypatch,
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    provider = bearer_provider(data_dir, monkeypatch)
    body = json.dumps({
        "models": [{"id": "synthetic-model-1"}],
        "note": "SECRET-RESPONSE-BODY-MARKER",
    }).encode("utf-8")
    result = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(FakeResponse(200, body)),
        now="2026-12-18T12:00:00-05:00", data_dir=str(data_dir),
    )
    assert result["ok"] is True
    log = egress.read_entries(str(data_dir))
    assert log["total"] == 1 and log["malformed"] == 0
    entry = log["entries"][0]
    assert entry["host"] == "catalog.example.invalid"
    assert entry["path"] == "/v1/models"
    assert entry["scheme"] == "https"
    assert entry["method"] == "GET"
    assert entry["purpose"] == egress.PURPOSE_PROVIDER_CATALOG
    assert entry["provider"] == "Catalog One"
    assert entry["outcome"] == "ok" and entry["http_status"] == 200
    raw = (data_dir / egress.EGRESS_FILE).read_text(encoding="utf-8")
    assert TOKEN not in raw
    assert "SECRET-RESPONSE-BODY-MARKER" not in raw
    assert "Authorization" not in raw
    assert "Bearer" not in raw
    assert "headers" not in raw


def test_fetch_errors_are_logged_except_token_and_config_refusals(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    provider = bearer_provider(data_dir, monkeypatch)

    def attempt(opener, now):
        return providers.fetch_provider_catalog(
            provider, opener=opener, now=now, data_dir=str(data_dir)
        )

    assert attempt(FakeOpener(error=_http_error(401)), "2026-12-18T12:00:00-05:00")["status"] == "auth_error"
    assert attempt(FakeOpener(error=providers._RedirectRefused()), "2026-12-18T12:01:00-05:00")["status"] == "redirect"
    assert attempt(
        FakeOpener(error=urllib.error.URLError(TimeoutError("timed out"))),
        "2026-12-18T12:02:00-05:00",
    )["status"] == "timeout"
    assert attempt(
        FakeOpener(error=urllib.error.URLError(OSError("synthetic unreachable"))),
        "2026-12-18T12:03:00-05:00",
    )["status"] == "unreachable"
    assert attempt(FakeOpener(FakeResponse(200, b"not json")), "2026-12-18T12:04:00-05:00")["status"] == "malformed"

    log = egress.read_entries(str(data_dir))
    assert log["total"] == 5
    assert [entry["outcome"] for entry in log["entries"]] == [
        "auth_error", "redirect", "timeout", "unreachable", "malformed",
    ]
    assert log["entries"][0]["http_status"] == 401
    assert TOKEN not in (data_dir / egress.EGRESS_FILE).read_text(encoding="utf-8")

    # A missing token is refused before any request — no log entry.
    monkeypatch.delenv("TICO_TEST_MISSING_PROVIDER_TOKEN", raising=False)
    missing = load_one(tmp_path / "missing", remote_entry(auth={
        "type": "bearer", "token_env": "TICO_TEST_MISSING_PROVIDER_TOKEN",
    }))
    result = providers.fetch_provider_catalog(
        missing, opener=FakeOpener(FakeResponse(200, b"{}")),
        data_dir=str(data_dir),
    )
    assert result["status"] == "token_missing"
    assert egress.read_entries(str(data_dir))["total"] == 5

    # A malformed base URL is refused before any request — no log entry.
    broken = dict(provider)
    broken["base_url"] = "http://catalog.example.invalid"
    result = providers.fetch_provider_catalog(
        broken, opener=FakeOpener(FakeResponse(200, b"{}")),
        data_dir=str(data_dir),
    )
    assert result["status"] == "config_error"
    assert egress.read_entries(str(data_dir))["total"] == 5

    # data_dir=None: no log is written anywhere.
    other = tmp_path / "other"
    other.mkdir()
    result = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(FakeResponse(200, json.dumps({"models": []}).encode())),
        data_dir=None,
    )
    assert result["ok"] is True
    assert not (other / egress.EGRESS_FILE).exists()


def test_fetch_provider_json_and_refresh_providers_log_their_purposes(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    provider = bearer_provider(data_dir, monkeypatch)
    result = providers.fetch_provider_json(
        provider, "/api/models/synthetic-model-1",
        opener=FakeOpener(FakeResponse(200, b'{"id": "synthetic-model-1"}')),
        now="2026-12-18T12:00:00-05:00", data_dir=str(data_dir),
        purpose=egress.PURPOSE_WATCH_SOURCE,
    )
    assert result["ok"] is True
    assert egress.read_entries(str(data_dir))["entries"][0]["purpose"] == "watch_source"
    assert egress.read_entries(str(data_dir))["entries"][0]["path"] == "/api/models/synthetic-model-1"

    refreshed = providers.refresh_providers(
        str(data_dir),
        opener=FakeOpener(FakeResponse(200, json.dumps({"models": [{"id": "m1"}]}).encode())),
        now="2026-12-18T12:05:00-05:00", purpose=egress.PURPOSE_WATCH_SUGGESTIONS,
    )
    assert refreshed["ok"] is True
    refreshed = providers.refresh_providers(
        str(data_dir),
        opener=FakeOpener(FakeResponse(200, json.dumps({"models": [{"id": "m1"}]}).encode())),
        now="2026-12-18T12:10:00-05:00",
    )
    assert refreshed["ok"] is True
    entries = egress.read_entries(str(data_dir))["entries"]
    assert [entry["purpose"] for entry in entries] == [
        "watch_source", "watch_suggestions", "provider_catalog",
    ]


def test_boundary_payload_groups_destinations_and_states_the_boundary(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    empty = boundary.boundary_payload(str(data_dir))
    assert empty["ok"] is True and empty["data_source"] == "local"
    assert empty["total_entries"] == 0 and empty["destinations"] == []
    assert empty["providers"]["enabled"] == 0
    assert empty["outbound_possible"] is False
    assert empty["log_present"] is False
    statements = empty["statements"]
    assert statements["leaves"] and statements["never_leaves"] and statements["note"]
    never_text = " ".join(statements["never_leaves"])
    assert "prompts" in never_text and "documents" in never_text
    assert "telemetry" in never_text
    assert "Nothing is sent anywhere" in statements["note"]

    write_providers(data_dir, [
        remote_entry(),
        {"label": "Disabled One", "kind": "remote_catalog",
         "base_url": "https://disabled.example.invalid", "enabled": False},
    ])
    egress.append(
        data_dir, host="catalog.example.invalid", path="/v1/models",
        purpose="provider_catalog", provider="Catalog One", outcome="ok",
        http_status=200, now="2026-12-18T12:00:00-05:00",
    )
    egress.append(
        data_dir, host="catalog.example.invalid", path="/v1/models",
        purpose="watch_suggestions", provider="Catalog One", outcome="ok",
        http_status=200, now="2026-12-18T12:30:00-05:00",
    )
    payload = boundary.boundary_payload(str(data_dir))
    assert payload["total_entries"] == 2
    assert payload["providers"]["configured"] == 2
    assert payload["providers"]["enabled"] == 1
    assert payload["providers"]["enabled_labels"] == ["Catalog One"]
    assert payload["outbound_possible"] is True
    assert len(payload["destinations"]) == 1
    dest = payload["destinations"][0]
    assert dest["host"] == "catalog.example.invalid" and dest["count"] == 2
    assert dest["purposes"] == ["provider_catalog", "watch_suggestions"]
    assert payload["recent"][0]["time"] == "2026-12-18T12:30:00-05:00"
    assert payload["recent"][1]["time"] == "2026-12-18T12:00:00-05:00"


def _ready_data(tmp_path, fake_runtime):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, fake_runtime.base_url)
    add_docs(data_dir)
    indexed_data(data_dir)
    return data_dir


def test_no_network_acceptance_requires_every_provider_disabled(tmp_path, fake_runtime):
    data_dir = _ready_data(tmp_path, fake_runtime)
    body = {"model": "demo-7b", "questions": QUESTIONS}

    write_providers(data_dir, [remote_entry()])
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(data_dir), body, no_network=True)
    assert refusal.value.code == "providers_enabled"
    assert "disabled" in refusal.value.message
    assert fake_runtime.requests == []
    assert not (data_dir / "acceptance.json").exists()

    (data_dir / "providers.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(data_dir), body, no_network=True)
    assert refusal.value.code == "providers_config_error"
    assert fake_runtime.requests == []

    write_providers(data_dir, [remote_entry(enabled=False)])
    result = runtime_jobs.run_acceptance(str(data_dir), body, no_network=True)
    assert result["ok"] is True and result["status"] == "recorded"
    block = result["no_network"]
    assert block["requested"] is True
    assert block["providers_enabled"] == 0
    assert block["providers_configured"] == 1
    assert block["outbound_requests"] == 0
    assert block["egress_entries_before"] == 0
    assert block["egress_entries_after"] == 0
    assert block["verified"] is True
    assert "no outbound request was made" in block["note"]
    assert len(fake_runtime.requests) == 3
    assert not (data_dir / egress.EGRESS_FILE).exists()
    saved = json.loads((data_dir / "acceptance.json").read_text(encoding="utf-8"))
    assert saved["results"]["demo-7b"]["no_network"]["verified"] is True

    normal = runtime_jobs.run_acceptance(str(data_dir), body)
    assert "no_network" not in normal


def test_no_network_acceptance_reports_not_verified_when_log_grows(
    tmp_path, fake_runtime, monkeypatch,
):
    data_dir = _ready_data(tmp_path, fake_runtime)
    counts = iter([5, 7])
    monkeypatch.setattr(
        runtime_jobs.egress, "record_count", lambda data_dir: next(counts)
    )
    result = runtime_jobs.run_acceptance(
        str(data_dir), {"model": "demo-7b", "questions": QUESTIONS}, no_network=True,
    )
    block = result["no_network"]
    assert block["egress_entries_before"] == 5
    assert block["egress_entries_after"] == 7
    assert block["outbound_requests"] == 2
    assert block["verified"] is False
    assert "not verified" in block["note"]
