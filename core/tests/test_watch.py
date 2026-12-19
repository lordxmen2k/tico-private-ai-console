# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Security & model watch: every check, failure path, scheduler and API.

All names are synthetic: runtime "Render Runtime" (executable render-rt),
provider "Catalog One" at catalog.example.invalid, model ids demo-7b /
remote-demo / newer-14b, advisory ids ADV-EXAMPLE-*. No real advisory
identifier, provider, model or token appears in this file.
"""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from tico_console import localdata, product, providers, sample_data, watch
from tico_console.server import create_server
from licence_testkit import licensed_verifier

TOKEN = "synth-watch-token-ABCDEF1234567890"
ENV_NAME = "TICO_TEST_WATCH_TOKEN"
BASE = "https://catalog.example.invalid"
NOW = "2026-12-19T12:00:00-05:00"
NOW2 = "2026-12-19T12:30:00-05:00"
GM = 1024 ** 3
GOOD_MODEL = b"GGUF\x03\x00\x00\x00" + b"synthetic watch test weights payload " * 16


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

class FakeResponse:
    def __init__(self, status=200, body=b""):
        self.status = status
        self._body = body
        self.closed = False

    def read(self, amount=-1):
        if amount is None or amount < 0:
            return self._body
        return self._body[:amount]

    def close(self):
        self.closed = True


class FailingReadResponse(FakeResponse):
    def read(self, amount=-1):
        raise OSError("connection dropped mid-read")


class FakeOpener:
    def __init__(self, response=None, error=None, routes=None):
        self.response = response
        self.error = error
        self.routes = dict(routes or {})
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        url = request.full_url
        if url in self.routes:
            route = self.routes[url]
            if isinstance(route, Exception):
                raise route
            return route
        if self.error is not None:
            raise self.error
        return self.response


def json_body(doc):
    return json.dumps(doc).encode("utf-8")


def write_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def http_error(code, url=BASE + "/v1/models"):
    return urllib.error.HTTPError(url, code, "error", {}, io.BytesIO(b""))


def machine(vram_mb=12282, ram_gb=63.7, free_gb=5591.5):
    return {
        "captured_at": "2026-12-18T13:00:00-05:00",
        "hostname": "TEST-BOX",
        "system": "Contoso OS",
        "supported": True,
        "os": {"name": "Contoso OS 11", "version": "10.0.26300", "arch": "x64"},
        "cpu": {"model": "Local CPU (x64)", "logical_cores": 28},
        "memory_gb": ram_gb,
        "gpus": [{
            "name": "RenderGPU RX 4070 SUPER",
            "vram_mb": vram_mb,
            "vram_gb": round(vram_mb / 1024, 1),
            "driver": "32.0.16.1060",
        }] if vram_mb else [],
        "disks": [{"mount": "D:\\", "free_gb": free_gb, "total_gb": 7451.9}],
        "runtime_detection": {
            "configured": False,
            "status": "not_configured",
            "reason": "test fixture",
            "entries": [],
            "message": "Runtime detection is not configured in this build (test fixture).",
        },
        "os_updates": {
            "supported": True,
            "state": "none",
            "state_label": "OK",
            "count": 0,
            "summary": "No security updates pending",
            "source": "apt",
            "reason": None,
            "packages": [],
            "list_command": "apt list --upgradable",
            "install_command": "sudo apt-get update && sudo apt-get upgrade",
            "read_only": True,
            "checked_at": "2026-12-18T13:00:00-05:00",
            "sample": False,
        },
        "elevated": False,
    }


def configured_machine(runtimes):
    data = machine()
    data["runtime_detection"] = {
        "configured": True,
        "status": "configured",
        "reason": "probe.json configured",
        "message": " · ".join(
            f"{item['label']}: {'found' if item['found'] else 'not found'}"
            for item in runtimes
        ),
        "entries": runtimes,
    }
    return data


def remote_entry(**overrides):
    entry = {
        "label": "Catalog One",
        "kind": "remote_catalog",
        "base_url": BASE,
        "models_path": "/v1/models",
        "timeout_s": 4,
        "auth": {"type": "none"},
        "enabled": True,
    }
    entry.update(overrides)
    return entry


def write_providers(data_dir, entries):
    write_json(data_dir / "providers.json", {"version": 1, "providers": entries})
    return data_dir


def load_enabled(data_dir):
    loaded, info = providers.load_providers(str(data_dir))
    assert info["error"] is None, info
    return [
        item for item in loaded
        if item["enabled"] and item["kind"] == "remote_catalog"
    ]


def provider_dict(**overrides):
    entry = {
        "label": "Catalog One",
        "kind": "remote_catalog",
        "base_url": BASE,
        "models_path": "/v1/models",
        "timeout_s": 4.0,
        "auth": {"type": "none"},
        "enabled": True,
    }
    entry.update(overrides)
    return entry


def make_data_dir(tmp_path, *, catalogue_extra=None, pin="good",
                  write_model=True, model_bytes=GOOD_MODEL):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True, exist_ok=True)
    if write_model:
        (data_dir / "models" / "demo-7b.gguf").write_bytes(model_bytes)
    model = {
        "id": "demo-7b",
        "name": "Demo Local 7B",
        "quant": "Q4_K_M",
        "size_gb": 2.0,
        "params_b": 7.0,
        "active_b": 7.0,
        "architecture": "dense",
        "fit_mode": "gpu_only",
        "kv_gb_per_1k": 0.05,
        "licence": "Apache-2.0",
        "licence_note": "Synthetic test fixture licence note",
        "file": "models/demo-7b.gguf",
        "needs": ["chat", "documents"],
        "ref_decode_tps": 60.0,
        "ref_vram_gb": 12.0,
    }
    if catalogue_extra:
        model.update(catalogue_extra)
    write_json(data_dir / "catalogue.json", {"version": 1, "models": [model]})
    if pin == "good":
        write_json(data_dir / "pins.json", {
            "version": 1,
            "pins": {"demo-7b": {
                "sha256": hashlib.sha256(model_bytes).hexdigest(),
                "size_bytes": len(model_bytes),
            }},
        })
    elif pin == "bad":
        write_json(data_dir / "pins.json", {
            "version": 1,
            "pins": {"demo-7b": {
                "sha256": "0" * 64,
                "size_bytes": len(model_bytes),
            }},
        })
    elif pin == "empty":
        write_json(data_dir / "pins.json", {"version": 1, "pins": {}})
    elif pin == "malformed":
        (data_dir / "pins.json").write_text("{not json", encoding="utf-8")
    return data_dir


def source_provider_dir(tmp_path, **entry_overrides):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    write_providers(data_dir, [remote_entry(**entry_overrides)])
    return data_dir


def source_model(model_id="demo-7b", provider="Catalog One",
                 path="/api/models/remote-demo", source_model_id="remote-demo"):
    return {
        "id": model_id,
        "source": {
            "provider": provider,
            "path": path,
            "model_id": source_model_id,
        },
    }


def wait_for(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def request_json(url, method="GET", payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@contextlib.contextmanager
def local_server(data_dir, machine_obj, **kwargs):
    httpd = create_server(
        port=0, probe_fn=lambda: machine_obj, data_dir=str(data_dir),
        licence_verifier=kwargs.pop("licence_verifier", licensed_verifier()), **kwargs
    )
    host, port = httpd.server_address
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{port}", httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


# --------------------------------------------------------------------------- #
# Configuration: watch.json
# --------------------------------------------------------------------------- #

def test_watch_config_missing_file_uses_defaults_with_warning(tmp_path):
    config, info = watch.load_watch_config(str(tmp_path))
    assert config == {"version": 1, "enabled": True, "interval_minutes": 60}
    assert info["present"] is False
    assert info["error"] is None
    assert any("watch.json not present" in text for text in info["warnings"])


def test_watch_config_valid_file(tmp_path):
    write_json(tmp_path / "watch.json", {
        "version": 1, "enabled": False, "interval_minutes": 15,
    })
    config, info = watch.load_watch_config(str(tmp_path))
    assert config == {"version": 1, "enabled": False, "interval_minutes": 15}
    assert info["present"] is True
    assert info["error"] is None
    assert info["warnings"] == []


@pytest.mark.parametrize("interval", [1, 1440])
def test_watch_config_accepts_interval_boundaries(tmp_path, interval):
    write_json(tmp_path / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": interval,
    })
    config, info = watch.load_watch_config(str(tmp_path))
    assert config["interval_minutes"] == interval
    assert info["warnings"] == []


@pytest.mark.parametrize("bad_interval", [0, 1441, -5, 1.5, "60", True, None])
def test_watch_config_invalid_interval_falls_back(tmp_path, bad_interval):
    write_json(tmp_path / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": bad_interval,
    })
    config, info = watch.load_watch_config(str(tmp_path))
    assert config["interval_minutes"] == 60
    assert any("interval_minutes" in text for text in info["warnings"])


def test_watch_config_invalid_enabled_falls_back(tmp_path):
    write_json(tmp_path / "watch.json", {
        "version": 1, "enabled": "yes", "interval_minutes": 30,
    })
    config, info = watch.load_watch_config(str(tmp_path))
    assert config["enabled"] is True
    assert config["interval_minutes"] == 30
    assert any("enabled" in text for text in info["warnings"])


def test_watch_config_invalid_json_reports_error_and_defaults(tmp_path):
    (tmp_path / "watch.json").write_text("{broken", encoding="utf-8")
    config, info = watch.load_watch_config(str(tmp_path))
    assert config == {"version": 1, "enabled": True, "interval_minutes": 60}
    assert info["present"] is True
    assert "invalid JSON in watch.json" in info["error"]


def test_watch_config_non_object_reports_error(tmp_path):
    write_json(tmp_path / "watch.json", [1, 2, 3])
    config, info = watch.load_watch_config(str(tmp_path))
    assert config == {"version": 1, "enabled": True, "interval_minutes": 60}
    assert "must contain a JSON object" in info["error"]


def test_watch_config_no_data_dir_reports_error():
    config, info = watch.load_watch_config(None)
    assert config["enabled"] is True
    assert info["error"] == "no data directory"


def test_watch_config_unreadable_file_reports_error(tmp_path, monkeypatch):
    write_json(tmp_path / "watch.json", {"version": 1})
    real_open = builtins.open

    def failing_open(file, *args, **kwargs):
        if str(file).endswith(watch.WATCH_FILE):
            raise OSError("permission denied")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", failing_open)
    config, info = watch.load_watch_config(str(tmp_path))
    assert config["enabled"] is True
    assert "could not read watch.json" in info["error"]


# --------------------------------------------------------------------------- #
# Owner-supplied advisory list: advisories.json
# --------------------------------------------------------------------------- #

def test_advisories_missing_file_means_no_list(tmp_path):
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert info["present"] is False
    assert info["error"] is None
    assert info["count"] == 0


def test_advisories_no_data_dir():
    entries, info = watch.load_advisories(None)
    assert entries is None
    assert info["error"] == "no data directory"


def test_advisories_invalid_json_reports_error(tmp_path):
    (tmp_path / "advisories.json").write_text("{no", encoding="utf-8")
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert info["present"] is True
    assert "invalid JSON in advisories.json" in info["error"]


def test_advisories_non_list_document_reports_error(tmp_path):
    write_json(tmp_path / "advisories.json", {"advisories": "wrong"})
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert "'advisories' list" in info["error"]


def test_advisories_too_large_is_refused(tmp_path):
    (tmp_path / "advisories.json").write_bytes(
        b" " * (watch.MAX_ADVISORIES_BYTES + 16)
    )
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert "too large" in info["error"]


def test_advisories_entries_are_validated_and_normalised(tmp_path):
    write_json(tmp_path / "advisories.json", {"advisories": [
        "not an object",
        {},
        {"id": "", "runtime": "Render Runtime"},
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
        {"id": "ADV-EXAMPLE-0002", "runtime": ""},
        {"id": "ADV-EXAMPLE-0003", "runtime": "Render Runtime",
         "affected_versions": ""},
        {"id": "ADV-EXAMPLE-0004", "runtime": "Render Runtime",
         "affected_versions": 5},
        {"id": "ADV-EXAMPLE-0010", "runtime": " Render Runtime ",
         "affected_versions": ">=1.0.0 <2.0.0", "severity": "HIGH",
         "summary": "  synthetic summary  ", "fixed_in": "2.0.0"},
        {"id": "ADV-EXAMPLE-0011", "runtime": "Render Runtime"},
    ]})
    entries, info = watch.load_advisories(str(tmp_path))
    assert info["present"] is True
    assert info["error"] is None
    assert info["skipped"] == 6
    assert info["count"] == 3
    assert entries[0] == {
        "id": "ADV-EXAMPLE-0001",
        "runtime": "Render Runtime",
        "affected_versions": "*",
        "severity": "unspecified",
        "summary": "",
        "fixed_in": None,
    }
    assert entries[1] == {
        "id": "ADV-EXAMPLE-0010",
        "runtime": "Render Runtime",
        "affected_versions": ">=1.0.0 <2.0.0",
        "severity": "high",
        "summary": "synthetic summary",
        "fixed_in": "2.0.0",
    }
    assert entries[2] == {
        "id": "ADV-EXAMPLE-0011",
        "runtime": "Render Runtime",
        "affected_versions": "*",
        "severity": "unspecified",
        "summary": "",
        "fixed_in": None,
    }


def test_advisories_accepts_top_level_list(tmp_path):
    write_json(tmp_path / "advisories.json", [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    entries, info = watch.load_advisories(str(tmp_path))
    assert info["count"] == 1
    assert entries[0]["affected_versions"] == "*"


def test_advisories_empty_list_is_not_configured(tmp_path):
    write_json(tmp_path / "advisories.json", {"advisories": []})
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert info["present"] is True
    assert info["error"] is None
    assert info["count"] == 0


def test_advisories_all_invalid_entries_returns_none(tmp_path):
    write_json(tmp_path / "advisories.json", {"advisories": [{"bad": True}]})
    entries, info = watch.load_advisories(str(tmp_path))
    assert entries is None
    assert info["present"] is True
    assert info["skipped"] == 1
    assert info["count"] == 0


# --------------------------------------------------------------------------- #
# Version parsing and comparator matching
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text, expected", [
    ("1.2.3", (1, 2, 3)),
    ("1.2", (1, 2)),
    ("Render Runtime 2.3.1 (build 7)", (2, 3, 1)),
    ("no version here", None),
    ("", None),
    (None, None),
    (123, None),
])
def test_parse_version(text, expected):
    assert watch.parse_version(text) == expected


@pytest.mark.parametrize("version, expression, expected", [
    ("2.3.1", "*", True),
    ("2.3.1", "", True),
    ("2.3.1", ">=2.0.0 <2.5.0", True),
    ("2.3.1", ">=2.0.0, <2.5.0", True),
    ("2.3.1", ">=2.0.0 <2.3.0", False),
    ("2.3.1", ">=2.3.1", True),
    ("2.3.0", "<=2.3", True),
    ("2.3.1", "<=2.3", False),
    ("2.3.1", ">2.3.1", False),
    ("2.3.1", "<2.3.2", True),
    ("2.3.1", "=2.3.1", True),
    ("2.3.1", "==2.3.1", True),
    ("2.3.1", "!=2.3.1", False),
    ("2.3.1", "!=2.4.0", True),
    ("2.0", "=2.0.0", True),
    ("2.3.1", "not-a-version", False),
    ("no-version", "*", False),
])
def test_version_matches(version, expression, expected):
    assert watch.version_matches(version, expression) is expected


# --------------------------------------------------------------------------- #
# Check 1 — model file integrity
# --------------------------------------------------------------------------- #

def test_integrity_pin_error_is_error_state(tmp_path):
    check = watch.check_integrity(str(tmp_path), None, "invalid JSON in pins.json")
    assert check["key"] == "integrity"
    assert check["state"] == "error"
    assert "invalid JSON in pins.json" in check["summary"]
    assert check["items"] == []
    assert check["is"] and check["is_not"]


def test_integrity_missing_pins_is_not_configured(tmp_path):
    check = watch.check_integrity(str(tmp_path), None, None)
    assert check["state"] == "not_configured"
    assert "No hash pins recorded" in check["summary"]


def test_integrity_empty_pins_is_not_configured(tmp_path):
    check = watch.check_integrity(str(tmp_path), {}, None)
    assert check["state"] == "not_configured"
    assert "pins.json contains no pins" in check["summary"]


def test_integrity_recheck_oserror_is_error_state(tmp_path):
    def boom(data_dir):
        raise OSError("disk unreadable")

    check = watch.check_integrity(str(tmp_path), {"demo-7b": {}}, None, recheck_fn=boom)
    assert check["state"] == "error"
    assert "Could not run the re-check: disk unreadable" in check["summary"]


def test_integrity_report_not_written_is_error_state(tmp_path):
    def not_written(data_dir):
        return {"written": False, "error": "insufficient permissions"}

    check = watch.check_integrity(
        str(tmp_path), {"demo-7b": {}}, None, recheck_fn=not_written
    )
    assert check["state"] == "error"
    assert "insufficient permissions" in check["summary"]


def test_integrity_report_written_without_error_reason(tmp_path):
    def not_written(data_dir):
        return {"written": False}

    check = watch.check_integrity(
        str(tmp_path), {"demo-7b": {}}, None, recheck_fn=not_written
    )
    assert check["state"] == "error"
    assert "unknown error" in check["summary"]


def test_integrity_all_match(tmp_path):
    def ok_report(data_dir):
        return {
            "written": True,
            "run_at_label": "19 Dec 2026, 12:00:00 (local)",
            "results": [{
                "model_id": "demo-7b", "model_name": "Demo Local 7B",
                "file": "models/demo-7b.gguf", "status": "match", "ok": True,
                "reason": None,
            }],
        }

    check = watch.check_integrity(
        str(tmp_path), {"demo-7b": {}}, None, recheck_fn=ok_report
    )
    assert check["state"] == "ok"
    assert "1 of 1 pinned model file(s) match" in check["summary"]
    assert check["items"][0]["ok"] is True
    assert "size and SHA-256 match the pin" in check["items"][0]["text"]


def test_integrity_failed_entry_is_bad_state(tmp_path):
    def bad_report(data_dir):
        return {
            "written": True,
            "results": [{
                "model_id": "demo-7b", "model_name": "Demo Local 7B",
                "file": "models/demo-7b.gguf", "status": "changed", "ok": False,
                "reason": "Hash differs from the pin.",
            }],
        }

    check = watch.check_integrity(
        str(tmp_path), {"demo-7b": {}}, None, recheck_fn=bad_report
    )
    assert check["state"] == "bad"
    assert "1 of 1 pinned model file(s) changed or missing" in check["summary"]
    assert check["items"][0]["ok"] is False
    assert "Hash differs from the pin." in check["items"][0]["text"]
    assert check["items"][0]["status"] == "changed"


def test_integrity_failed_entry_default_reason(tmp_path):
    def bad_report(data_dir):
        return {
            "written": True,
            "results": [{"model_id": "demo-7b", "status": "changed", "ok": False}],
        }

    check = watch.check_integrity(
        str(tmp_path), {"demo-7b": {}}, None, recheck_fn=bad_report
    )
    assert "failed re-check" in check["items"][0]["text"]


def test_integrity_real_recheck_match_tamper_and_missing(tmp_path):
    data_dir = make_data_dir(tmp_path)
    pins, error = localdata.load_pins(str(data_dir))
    assert error is None
    check = watch.check_integrity(str(data_dir), pins, None)
    assert check["state"] == "ok"
    assert check["items"][0]["status"] == "match"
    assert check["items"][0]["ok"] is True

    (data_dir / "models" / "demo-7b.gguf").write_bytes(GOOD_MODEL + b"tamper")
    changed = watch.check_integrity(str(data_dir), pins, None)
    assert changed["state"] == "bad"
    assert "changed or missing" in changed["summary"]
    assert changed["items"][0]["status"] == "changed"
    assert changed["items"][0]["ok"] is False
    assert changed["items"][0]["reason"]

    (data_dir / "models" / "demo-7b.gguf").unlink()
    missing = watch.check_integrity(str(data_dir), pins, None)
    assert missing["state"] == "bad"
    assert missing["items"][0]["status"] == "missing"


# --------------------------------------------------------------------------- #
# Check 2 — load safety
# --------------------------------------------------------------------------- #

def test_load_safety_no_targets(tmp_path):
    check = watch.check_load_safety(str(tmp_path), None, None)
    assert check["key"] == "load_safety"
    assert check["state"] == "not_configured"
    assert "nothing to inspect" in check["summary"]
    assert check["is_not"]


def test_load_safety_empty_models_and_pins(tmp_path):
    check = watch.check_load_safety(str(tmp_path), [], {})
    assert check["state"] == "not_configured"


def test_load_safety_gguf_is_ok(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "demo-7b.gguf").write_bytes(GOOD_MODEL)
    check = watch.check_load_safety(
        str(data_dir), [{"id": "demo-7b", "file": "models/demo-7b.gguf"}], None
    )
    assert check["state"] == "ok"
    assert "All 1 inspected model file(s) are GGUF" in check["summary"]
    assert check["items"][0]["state"] == "ok"
    assert check["items"][0]["weights_only"] is True


def test_load_safety_pickle_is_bad(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "bad.gguf").write_bytes(b"\x80\x04pickle payload")
    check = watch.check_load_safety(
        str(data_dir), [{"id": "bad", "file": "models/bad.gguf"}], None
    )
    assert check["state"] == "bad"
    assert "pickle or executable" in check["summary"]
    assert check["items"][0]["state"] == "bad"
    assert "PICKLE format detected" in check["items"][0]["text"]


def test_load_safety_bin_extension_is_pickle(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "weights.bin").write_bytes(b"plain bytes")
    check = watch.check_load_safety(
        str(data_dir), [{"id": "weights", "file": "models/weights.bin"}], None
    )
    assert check["state"] == "bad"
    assert check["items"][0]["format"] == "Pickle"


def test_load_safety_pe_and_elf_are_bad(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "pe.gguf").write_bytes(b"MZ\x90\x00synthetic")
    (data_dir / "models" / "elf.gguf").write_bytes(b"\x7fELF\x02\x01synthetic")
    check = watch.check_load_safety(str(data_dir), [
        {"id": "pe", "file": "models/pe.gguf"},
        {"id": "elf", "file": "models/elf.gguf"},
    ], None)
    assert check["state"] == "bad"
    assert "2 of 2 inspected model file(s)" in check["summary"]
    texts = " ".join(item["text"] for item in check["items"])
    assert "PE executable detected" in texts
    assert "ELF executable detected" in texts


def test_load_safety_zip_is_warn(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "archive.gguf").write_bytes(b"PK\x03\x04synthetic")
    check = watch.check_load_safety(
        str(data_dir), [{"id": "archive", "file": "models/archive.gguf"}], None
    )
    assert check["state"] == "warn"
    assert "unrecognised or archive format" in check["summary"]
    assert check["items"][0]["state"] == "warn"
    assert "ZIP archive detected" in check["items"][0]["text"]


def test_load_safety_unknown_format_is_warn(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "mystery.gguf").write_bytes(b"ABCDsynthetic")
    check = watch.check_load_safety(
        str(data_dir), [{"id": "mystery", "file": "models/mystery.gguf"}], None
    )
    assert check["state"] == "warn"
    assert "format not recognised" in check["items"][0]["text"]


def test_load_safety_missing_files_only_is_warn(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    check = watch.check_load_safety(
        str(data_dir), [{"id": "ghost", "file": "models/ghost.gguf"}], None
    )
    assert check["state"] == "warn"
    assert "None of the 1 listed model file(s) exist on disk" in check["summary"]
    assert check["items"][0]["state"] == "missing"
    assert "file not found" in check["items"][0]["text"]


def test_load_safety_gguf_plus_missing_is_warn(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "demo-7b.gguf").write_bytes(GOOD_MODEL)
    check = watch.check_load_safety(str(data_dir), [
        {"id": "demo-7b", "file": "models/demo-7b.gguf"},
        {"id": "ghost", "file": "models/ghost.gguf"},
    ], None)
    assert check["state"] == "warn"
    assert "1 listed file(s) are missing" in check["summary"]


def test_load_safety_bad_dominates_warn(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "demo-7b.gguf").write_bytes(GOOD_MODEL)
    (data_dir / "models" / "archive.gguf").write_bytes(b"PK\x03\x04synthetic")
    (data_dir / "models" / "bad.gguf").write_bytes(b"\x80\x04pickle")
    check = watch.check_load_safety(str(data_dir), [
        {"id": "demo-7b", "file": "models/demo-7b.gguf"},
        {"id": "archive", "file": "models/archive.gguf"},
        {"id": "bad", "file": "models/bad.gguf"},
    ], None)
    assert check["state"] == "bad"


def test_load_safety_uses_pins_when_model_not_in_catalogue(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "pinned-only.gguf").write_bytes(GOOD_MODEL)
    check = watch.check_load_safety(str(data_dir), [], {"pinned-only": {}})
    assert check["state"] == "ok"
    assert check["items"][0]["model_id"] == "pinned-only"


# --------------------------------------------------------------------------- #
# Runtime detection + Check 3 — runtime advisories
# --------------------------------------------------------------------------- #

def test_detect_runtime_versions_unconfigured_machine():
    result = watch.detect_runtime_versions(machine())
    assert result["configured"] is False
    assert result["runtimes"] == []


def test_detect_runtime_versions_reads_versions_and_skips_not_found():
    calls = []

    def resolver(name):
        calls.append(name)
        return "C:/synthetic/bin/render-rt.exe"

    def runner(path):
        return 0, "Render Runtime 2.3.1 (build 7)"

    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
            {"label": "Missing Runtime", "executable": "missing-rt", "found": False},
        ]),
        version_runner=runner, executable_resolver=resolver,
    )
    assert result["configured"] is True
    assert calls == ["render-rt"]
    assert result["runtimes"][0]["version"] == "2.3.1"
    assert result["runtimes"][0]["error"] is None
    assert result["runtimes"][0]["version_text"] == "Render Runtime 2.3.1 (build 7)"
    assert result["runtimes"][1]["found"] is False
    assert result["runtimes"][1]["error"] == "not found on PATH"


def test_detect_runtime_versions_resolver_returns_none():
    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
        ]),
        executable_resolver=lambda name: None,
        version_runner=lambda path: (0, "unused"),
    )
    assert result["runtimes"][0]["version"] is None
    assert result["runtimes"][0]["error"] == "executable not found on PATH"


def test_detect_runtime_versions_resolver_oserror():
    def resolver(name):
        raise OSError("permission denied")

    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
        ]),
        executable_resolver=resolver,
        version_runner=lambda path: (0, "unused"),
    )
    assert "could not resolve executable: permission denied" in result["runtimes"][0]["error"]


def test_detect_runtime_versions_runner_raises():
    def runner(path):
        raise RuntimeError("cannot execute")

    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
        ]),
        executable_resolver=lambda name: "C:/synthetic/bin/render-rt.exe",
        version_runner=runner,
    )
    assert "could not read version: cannot execute" in result["runtimes"][0]["error"]


def test_detect_runtime_versions_runner_without_version_number():
    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
        ]),
        executable_resolver=lambda name: "C:/synthetic/bin/render-rt.exe",
        version_runner=lambda path: (1, "no version in this output"),
    )
    item = result["runtimes"][0]
    assert item["version"] is None
    assert "no version number in --version output (exit 1)" == item["error"]


def test_detect_runtime_versions_two_part_version():
    result = watch.detect_runtime_versions(
        configured_machine([
            {"label": "Render Runtime", "executable": "render-rt", "found": True},
        ]),
        executable_resolver=lambda name: "C:/synthetic/bin/render-rt.exe",
        version_runner=lambda path: (0, "Render Runtime 2.3"),
    )
    assert result["runtimes"][0]["version"] == "2.3"


def test_run_version_command_executes_without_shell():
    code, output = watch._run_version_command(sys.executable)
    assert code == 0
    assert "python" in output.lower()


def write_advisories(data_dir, entries):
    write_json(data_dir / "advisories.json", {"advisories": entries})
    return data_dir


def run_advisories(data_dir, machine_obj, *, version="2.3.1",
                   resolver=lambda name: "C:/synthetic/bin/render-rt.exe",
                   runner=None):
    if runner is None:
        def runner(path):
            return 0, f"Render Runtime {version}"
    return watch.check_advisories(
        str(data_dir), machine_obj, version_runner=runner,
        executable_resolver=resolver,
    )


def test_advisories_no_list_is_not_configured(tmp_path):
    check = run_advisories(tmp_path, configured_machine([]))
    assert check["key"] == "advisories"
    assert check["state"] == "not_configured"
    assert "No advisory list configured" in check["summary"]
    assert "Not a live vulnerability database" in check["is_not"]


def test_advisories_invalid_file_is_error_state(tmp_path):
    (tmp_path / "advisories.json").write_text("{broken", encoding="utf-8")
    check = run_advisories(tmp_path, configured_machine([]))
    assert check["state"] == "error"
    assert "advisories.json could not be used" in check["summary"]


def test_advisories_no_usable_entries_is_not_configured(tmp_path):
    write_advisories(tmp_path, [{"bad": True}])
    check = run_advisories(tmp_path, configured_machine([]))
    assert check["state"] == "not_configured"
    assert "Advisory list has no usable entries" in check["summary"]


def test_advisories_runtime_detection_not_configured(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    check = run_advisories(tmp_path, machine())
    assert check["state"] == "not_configured"
    assert "Runtime detection is not configured" in check["summary"]


def test_advisories_only_runtime_not_found(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    check = run_advisories(tmp_path, configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": False},
    ]))
    assert check["state"] == "not_configured"
    assert "was found on PATH" in check["summary"]
    assert check["items"][0]["state"] == "not_found"
    assert "not found on PATH" in check["items"][0]["text"]


def test_advisories_runtime_version_unreadable_is_warn(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(
        tmp_path, machine_obj,
        runner=lambda path: (0, "no version number here"),
    )
    assert check["state"] == "warn"
    assert "Runtime version could not be read for Render Runtime" in check["summary"]
    assert check["items"][0]["state"] == "warn"
    assert "advisories cannot be compared" in check["items"][0]["text"]


def test_advisories_succeeded_runner_but_missing_entry_error(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(
        tmp_path, machine_obj,
        resolver=lambda name: None,
    )
    assert check["state"] == "warn"
    assert "Runtime version could not be read for Render Runtime" in check["summary"]
    assert "executable not found on PATH" in check["items"][0]["text"]


def test_advisories_no_listing_for_runtime_is_ok(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Another Render Runtime",
         "affected_versions": "*"},
    ])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "ok"
    assert "no advisory in the owner-supplied list for this runtime" in check["items"][0]["text"]
    assert "No matching advisory for Render Runtime 2.3.1" in check["summary"]


def test_advisories_version_outside_range_is_ok(tmp_path):
    write_advisories(tmp_path, [{
        "id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime",
        "affected_versions": ">=3.0.0", "severity": "high",
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "ok"
    assert "1 advisories" in check["summary"]
    assert "no matching advisory (1 listed for this runtime)" in check["items"][0]["text"]


def test_advisories_high_severity_match_is_bad(tmp_path):
    write_advisories(tmp_path, [{
        "id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime",
        "affected_versions": ">=2.0.0 <2.5.0", "severity": "high",
        "summary": "Synthetic high-severity issue", "fixed_in": "2.5.0",
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "bad"
    assert "ADV-EXAMPLE-0001 (high) on Render Runtime 2.3.1" in check["summary"]
    item = check["items"][0]
    assert item["state"] == "bad"
    assert item["advisory_id"] == "ADV-EXAMPLE-0001"
    assert item["severity"] == "high"
    assert "Synthetic high-severity issue" in item["text"]
    assert "Fixed in 2.5.0." in item["text"]


def test_advisories_critical_severity_match_is_bad(tmp_path):
    write_advisories(tmp_path, [{
        "id": "ADV-EXAMPLE-0002", "runtime": "Render Runtime",
        "severity": "CRITICAL", "summary": "Synthetic critical issue",
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "bad"
    assert check["items"][0]["severity"] == "critical"
    assert "no summary provided" not in check["items"][0]["text"]
    assert "Fixed in" not in check["items"][0]["text"]


@pytest.mark.parametrize("severity", ["low", "medium", "unspecified"])
def test_advisories_low_severity_match_is_warn(tmp_path, severity):
    write_advisories(tmp_path, [{
        "id": "ADV-EXAMPLE-0003", "runtime": "Render Runtime",
        "severity": severity,
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "warn"
    assert check["items"][0]["state"] == "warn"
    assert "no summary provided" in check["items"][0]["text"]


def test_advisories_high_and_low_matches_worst_state_wins(tmp_path):
    write_advisories(tmp_path, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime",
         "affected_versions": ">=2.0.0", "severity": "low",
         "summary": "Synthetic low issue"},
        {"id": "ADV-EXAMPLE-0002", "runtime": "Render Runtime",
         "affected_versions": "<=2.4.0", "severity": "critical",
         "summary": "Synthetic critical issue"},
    ])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "bad"
    assert "2 advisory match(es)" in check["summary"]
    states = [item["state"] for item in check["items"]]
    assert states == ["warn", "bad"]


def test_advisories_runtime_label_match_is_case_insensitive(tmp_path):
    write_advisories(tmp_path, [{
        "id": "ADV-EXAMPLE-0004", "runtime": "render runtime",
        "affected_versions": "*", "severity": "low",
        "summary": "Synthetic case test",
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "warn"
    assert check["items"][0]["advisory_id"] == "ADV-EXAMPLE-0004"


def test_advisories_skipped_invalid_entries_are_noted(tmp_path):
    write_advisories(tmp_path, [
        {"bad": True},
        {"id": "ADV-EXAMPLE-0005", "runtime": "Other Runtime",
         "affected_versions": "*"},
    ])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    check = run_advisories(tmp_path, machine_obj)
    assert check["state"] == "ok"
    assert "(1 invalid advisory entry skipped.)" in check["summary"]


# --------------------------------------------------------------------------- #
# Model source extraction (check 4 helpers)
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("doc, licence, revision", [
    ({"license": "mit"}, "mit", None),
    ({"licence": {"id": "cc-by-4.0"}}, "cc-by-4.0", None),
    ({"license": {"name": "apache-2.0"}}, "apache-2.0", None),
    ({"license": {"label": "bsd-3-clause"}}, "bsd-3-clause", None),
    ({"cardData": {"license": "apache-2.0"}}, "apache-2.0", None),
    ({"card_data": {"licence": "mit"}}, "mit", None),
    ({"metadata": {"license": ["a", "b"]}}, "a, b", None),
    ({"commit": "deadbeef"}, None, "deadbeef"),
    ({"revision": "r1"}, None, "r1"),
    ({"commit_sha": "c0ffee"}, None, "c0ffee"),
    ({"cardData": {"license": "MIT", "sha": "abc123"}}, "MIT", "abc123"),
])
def test_source_snapshot_extracts_licence_and_revision(doc, licence, revision):
    snapshot = watch._extract_source_snapshot(doc, "fallback-id")
    assert snapshot["licence"] == licence
    assert snapshot["revision"] == revision


def test_source_snapshot_defaults_and_model_id():
    snapshot = watch._extract_source_snapshot({}, "fallback-id")
    assert snapshot == {
        "model_id": "fallback-id",
        "licence": None,
        "revision": None,
        "last_modified": None,
        "seen_at": None,
    }
    named = watch._extract_source_snapshot(
        {"name": "remote-name", "lastModified": "2026-11-01T00:00:00Z"},
        "fallback-id",
    )
    assert named["model_id"] == "remote-name"
    assert named["last_modified"] == "2026-11-01T00:00:00Z"


# --------------------------------------------------------------------------- #
# Check 4 — model source status
# --------------------------------------------------------------------------- #

SOURCE_DOC = {
    "id": "remote-demo",
    "license": "apache-2.0",
    "sha": "abc123",
    "lastModified": "2026-11-01T00:00:00Z",
}
SOURCE_URL = BASE + "/api/models/remote-demo"


def test_source_status_providers_error(tmp_path):
    previous = {"Catalog One:remote-demo": {"status": "ok"}}
    check, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        previous, [], "invalid providers.json", opener=FakeOpener(),
    )
    assert check["state"] == "error"
    assert "providers.json could not be used: invalid providers.json" in check["summary"]
    assert check["network"] is True
    assert sources == previous
    assert sources is not previous


def test_source_status_off_when_no_provider_enabled(tmp_path):
    check, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [], None, opener=FakeOpener(),
    )
    assert check["state"] == "off"
    assert "Network checks are off" in check["summary"]
    assert check["network"] is True
    assert sources == {}


def test_source_status_no_source_targets(tmp_path):
    check, sources = watch.check_source_status(
        str(tmp_path), None, [{"id": "demo-7b"}], {"model": "demo-7b"},
        {}, [provider_dict()], None, opener=FakeOpener(),
    )
    assert check["state"] == "not_configured"
    assert "'source': {'provider', 'path'}" in check["summary"]
    assert sources == {}


def test_source_status_malformed_source_is_ignored(tmp_path):
    check, sources = watch.check_source_status(
        str(tmp_path), None,
        [{"id": "demo-7b", "source": "not-a-dict"}],
        {"model": "demo-7b"}, {}, [provider_dict()], None, opener=FakeOpener(),
    )
    assert check["state"] == "not_configured"


def test_source_status_provider_not_enabled_is_skipped(tmp_path):
    data_dir = tmp_path / "data"
    write_providers(data_dir, [remote_entry(label="Other Catalog")])
    enabled = load_enabled(data_dir)
    check, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, enabled, None, opener=FakeOpener(),
    )
    assert check["state"] == "warn"
    assert check["items"][0]["state"] == "skipped"
    assert "provider Catalog One is not an enabled remote catalog" in check["summary"]
    assert sources == {}


def test_source_status_first_look_is_ok_and_stores_snapshot(tmp_path):
    opener = FakeOpener(FakeResponse(200, json_body(SOURCE_DOC)))
    check, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None, opener=opener, now=NOW,
    )
    assert check["state"] == "ok"
    assert "source page exists (first look)" in check["summary"]
    assert "licence apache-2.0" in check["summary"]
    assert "revision abc123" in check["summary"]
    item = check["items"][0]
    assert item["state"] == "ok"
    assert item["licence"] == "apache-2.0"
    assert item["revision"] == "abc123"
    assert item["last_modified"] == "2026-11-01T00:00:00Z"
    key = "Catalog One:remote-demo"
    assert key in sources
    entry = sources[key]
    assert entry["status"] == "ok"
    assert entry["provider"] == "Catalog One"
    assert entry["model_id"] == "remote-demo"
    assert entry["path"] == "/api/models/remote-demo"
    assert entry["last_attempt_at"] == NOW
    assert entry["last_look_at"] == NOW
    assert entry["error"] is None
    assert entry["last_good"]["licence"] == "apache-2.0"
    assert entry["last_good"]["revision"] == "abc123"
    assert entry["last_good"]["seen_at"] == NOW
    assert len(opener.requests) == 1
    assert opener.requests[0].full_url == SOURCE_URL
    assert opener.requests[0].get_method() == "GET"


def test_source_status_unchanged_second_look(tmp_path):
    first_opener = FakeOpener(FakeResponse(200, json_body(SOURCE_DOC)))
    _check1, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None, opener=first_opener, now=NOW,
    )
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(SOURCE_DOC))), now=NOW2,
    )
    assert check["state"] == "ok"
    assert "source unchanged since the last look" in check["summary"]
    assert check["items"][0]["changes"] == []
    assert updated["Catalog One:remote-demo"]["last_good"]["seen_at"] == NOW2
    # last_attempt_at advances; the prior snapshot stays as last_good untouched
    assert updated["Catalog One:remote-demo"]["last_look_at"] == NOW2


def test_source_status_licence_change_is_warn(tmp_path):
    _check1, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(SOURCE_DOC))), now=NOW,
    )
    changed_doc = {**SOURCE_DOC, "license": "mit"}
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(changed_doc))), now=NOW2,
    )
    assert check["state"] == "warn"
    assert "licence changed from apache-2.0 to mit" in check["summary"]
    item = check["items"][0]
    assert item["state"] == "changed"
    assert item["changes"] == [{
        "field": "licence", "from": "apache-2.0", "to": "mit",
    }]
    assert updated["Catalog One:remote-demo"]["last_good"]["licence"] == "mit"


def test_source_status_revision_change_is_warn(tmp_path):
    _check1, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(SOURCE_DOC))), now=NOW,
    )
    changed_doc = {**SOURCE_DOC, "sha": "def456"}
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(changed_doc))), now=NOW2,
    )
    assert check["state"] == "warn"
    assert "revision changed from abc123 to def456" in check["summary"]
    assert check["items"][0]["changes"] == [{
        "field": "revision", "from": "abc123", "to": "def456",
    }]


def test_source_status_404_is_bad_and_shows_last_good(tmp_path):
    _check1, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(SOURCE_DOC))), now=NOW,
    )
    opener = FakeOpener(error=http_error(404, SOURCE_URL))
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None, opener=opener, now=NOW2,
    )
    assert check["state"] == "bad"
    assert "HTTP 404" in check["summary"]
    assert "Showing the last good result from 2026-12-19T12:00:00-05:00" in check["summary"]
    assert "licence apache-2.0, revision abc123" in check["summary"]
    item = check["items"][0]
    assert item["state"] == "missing"
    assert item["http_status"] == 404
    entry = updated["Catalog One:remote-demo"]
    assert entry["status"] == "missing"
    assert entry["last_good"]["licence"] == "apache-2.0"
    assert entry["last_attempt_at"] == NOW2


def test_source_status_404_without_previous_good(tmp_path):
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(error=http_error(404, SOURCE_URL)), now=NOW,
    )
    assert check["state"] == "bad"
    assert "No previous good result is stored." in check["summary"]
    entry = updated["Catalog One:remote-demo"]
    assert entry["status"] == "missing"
    assert "last_good" not in entry


def test_source_status_error_is_error_state_and_keeps_last_good(tmp_path):
    _check1, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(SOURCE_DOC))), now=NOW,
    )
    opener = FakeOpener(error=urllib.error.URLError("connection refused"))
    check, updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None, opener=opener, now=NOW2,
    )
    assert check["state"] == "error"
    assert "could not check source" in check["summary"]
    assert "connection refused" in check["summary"]
    assert "Showing the last good result" in check["summary"]
    item = check["items"][0]
    assert item["state"] == "error"
    entry = updated["Catalog One:remote-demo"]
    assert entry["status"] == "error"
    assert entry["error"]
    assert entry["last_good"]["licence"] == "apache-2.0"


def test_source_status_redacts_bearer_token_from_error(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_NAME, TOKEN)
    provider = provider_dict(auth={"type": "bearer", "token_env": ENV_NAME})
    timeout_error = urllib.error.URLError(
        f"Bearer {TOKEN} was rejected"
    )
    check, _sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider], None,
        opener=FakeOpener(error=timeout_error), now=NOW,
    )
    assert check["state"] == "error"
    assert TOKEN not in json.dumps(check)
    assert "[redacted]" in check["summary"]


def test_source_status_runtime_model_selects_only_its_source(tmp_path):
    models = [
        source_model("other-model", path="/api/models/other-remote",
                     source_model_id="other-remote"),
        source_model("demo-7b", path="/api/models/remote-demo",
                     source_model_id="remote-demo"),
    ]
    opener = FakeOpener(FakeResponse(200, json_body(SOURCE_DOC)))
    check, sources = watch.check_source_status(
        str(tmp_path), None, models, {"model": "demo-7b"},
        {}, [provider_dict()], None, opener=opener, now=NOW,
    )
    assert check["state"] == "ok"
    assert len(opener.requests) == 1
    assert opener.requests[0].full_url == SOURCE_URL
    assert list(sources.keys()) == ["Catalog One:remote-demo"]


def test_source_status_caps_to_five_targets_when_no_runtime_model(tmp_path):
    models = [
        source_model(f"model-{index}", path=f"/api/models/remote-{index}",
                     source_model_id=f"remote-{index}")
        for index in range(7)
    ]
    opener = FakeOpener(FakeResponse(200, json_body(SOURCE_DOC)))
    check, sources = watch.check_source_status(
        str(tmp_path), None, models, {}, {}, [provider_dict()], None,
        opener=opener, now=NOW,
    )
    assert check["state"] == "ok"
    assert len(opener.requests) == 5
    assert len(sources) == 5


def test_source_status_no_licence_or_revision_is_not_stated(tmp_path):
    doc = {"id": "remote-demo"}
    check, sources = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        {}, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(doc))), now=NOW,
    )
    assert check["state"] == "ok"
    assert "licence not stated, revision not stated" in check["summary"]
    check2, _updated = watch.check_source_status(
        str(tmp_path), None, [source_model()], {"model": "demo-7b"},
        sources, [provider_dict()], None,
        opener=FakeOpener(FakeResponse(200, json_body(doc))), now=NOW2,
    )
    assert check2["state"] == "ok"
    assert "source unchanged since the last look" in check2["summary"]


def test_source_status_worst_state_across_targets(tmp_path):
    models = [
        source_model("first", path="/api/models/remote-first",
                     source_model_id="remote-first"),
        source_model("second", path="/api/models/remote-second",
                     source_model_id="remote-second"),
    ]
    routes = {
        BASE + "/api/models/remote-first": FakeResponse(200, json_body(SOURCE_DOC)),
        BASE + "/api/models/remote-second": http_error(
            404, BASE + "/api/models/remote-second"
        ),
    }
    check, sources = watch.check_source_status(
        str(tmp_path), None, models, {"model": "missing-runtime"},
        {}, [provider_dict()], None, opener=FakeOpener(routes=routes), now=NOW,
    )
    assert check["state"] == "bad"
    assert check["items"][0]["state"] == "ok"
    assert check["items"][1]["state"] == "missing"
    assert set(sources) == {
        "Catalog One:remote-first", "Catalog One:remote-second",
    }


def test_source_status_error_dominates_ok(tmp_path):
    models = [
        source_model("first", path="/api/models/remote-first",
                     source_model_id="remote-first"),
        source_model("second", path="/api/models/remote-second",
                     source_model_id="remote-second"),
    ]
    routes = {
        BASE + "/api/models/remote-first": FakeResponse(200, json_body(SOURCE_DOC)),
        BASE + "/api/models/remote-second": urllib.error.URLError("offline"),
    }
    check, _sources = watch.check_source_status(
        str(tmp_path), None, models, {"model": "missing-runtime"},
        {}, [provider_dict()], None, opener=FakeOpener(routes=routes), now=NOW,
    )
    assert check["state"] == "error"


# --------------------------------------------------------------------------- #
# Provider URL + fetch_provider_json (read-only source fetch)
# --------------------------------------------------------------------------- #

def test_provider_url_builds_path_on_the_same_host():
    assert providers.provider_url(provider_dict(), "/api/models/remote-demo") == SOURCE_URL
    trailing = provider_dict(base_url=BASE + "/")
    assert providers.provider_url(trailing, "/api/models/remote-demo") == SOURCE_URL


@pytest.mark.parametrize("bad_path", [
    "", "v1/models", "//evil.example/x", "https://evil.example/x",
    "/a?x=1", "/a#fragment", "/a\\b", "/a\nb", "/a\x00b",
])
def test_provider_url_refuses_unsafe_paths(bad_path):
    with pytest.raises(providers.ProviderConfigError):
        providers.provider_url(provider_dict(), bad_path)


def test_provider_url_requires_https():
    with pytest.raises(providers.ProviderConfigError):
        providers.provider_url(
            provider_dict(base_url="http://catalog.example.invalid"), "/v1/models"
        )


def test_provider_url_refuses_user_information():
    with pytest.raises(providers.ProviderConfigError):
        providers.provider_url(
            provider_dict(base_url="https://user:pass@catalog.example.invalid"),
            "/v1/models",
        )


def test_fetch_provider_json_requires_remote_catalog_kind():
    fake = FakeOpener(FakeResponse(200, json_body({"id": "x"})))
    result = providers.fetch_provider_json(
        provider_dict(kind="local_runtime"), "/api/models/x", opener=fake
    )
    assert result["ok"] is False
    assert result["status"] == "config_error"
    assert "not a remote catalog" in result["error"]
    assert fake.requests == []


def test_fetch_provider_json_token_missing_makes_no_request(monkeypatch):
    monkeypatch.delenv(ENV_NAME, raising=False)
    fake = FakeOpener(FakeResponse(200, json_body({"id": "x"})))
    result = providers.fetch_provider_json(
        provider_dict(auth={"type": "bearer", "token_env": ENV_NAME}),
        "/api/models/x", opener=fake,
    )
    assert result["ok"] is False
    assert result["status"] == "token_missing"
    assert ENV_NAME in result["error"]
    assert fake.requests == []


def test_fetch_provider_json_invalid_path_is_config_error():
    fake = FakeOpener(FakeResponse(200, json_body({"id": "x"})))
    result = providers.fetch_provider_json(
        provider_dict(), "//evil.example/x", opener=fake
    )
    assert result["status"] == "config_error"
    assert "single /" in result["error"]
    assert fake.requests == []


def test_fetch_provider_json_sends_bearer_token_only_to_provider(monkeypatch):
    monkeypatch.setenv(ENV_NAME, TOKEN)
    response = FakeResponse(200, json_body({"id": "remote-demo"}))
    fake = FakeOpener(response)
    result = providers.fetch_provider_json(
        provider_dict(auth={"type": "bearer", "token_env": ENV_NAME}),
        "/api/models/remote-demo", opener=fake, now=NOW,
    )
    assert result["ok"] is True
    assert result["status"] == "ok"
    assert result["http_status"] == 200
    assert result["doc"] == {"id": "remote-demo"}
    assert result["error"] is None
    assert result["fetched_at"] == NOW
    assert TOKEN not in json.dumps(result)
    request = fake.requests[0]
    assert request.full_url == SOURCE_URL
    assert request.get_method() == "GET"
    assert request.get_header("Authorization") == "Bearer " + TOKEN
    assert response.closed is True


def test_fetch_provider_json_404_is_not_found():
    response = FakeResponse(404, b"")
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/missing",
        opener=FakeOpener(response),
    )
    assert result["ok"] is False
    assert result["status"] == "not_found"
    assert result["http_status"] == 404
    assert result["doc"] is None
    assert "404" in result["error"]
    assert response.closed is True


def test_fetch_provider_json_http_error_from_exception():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=http_error(500, SOURCE_URL)),
    )
    assert result["ok"] is False
    assert result["status"] == "http_error"
    assert result["http_status"] == 500
    assert "HTTP 500" in result["error"]


def test_fetch_provider_json_http_404_from_exception():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=http_error(404, SOURCE_URL)),
    )
    assert result["status"] == "not_found"
    assert result["http_status"] == 404


def test_fetch_provider_json_non_200_response_object():
    response = FakeResponse(503, b"")
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(response),
    )
    assert result["status"] == "http_error"
    assert result["http_status"] == 503
    assert response.closed is True


def test_fetch_provider_json_redirect_is_refused():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=providers._RedirectRefused()),
    )
    assert result["status"] == "redirect"
    assert "redirects are not followed" in result["error"]


def test_fetch_provider_json_url_error_timeout():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=urllib.error.URLError(TimeoutError("slow"))),
    )
    assert result["status"] == "timeout"
    assert "timed out" in result["error"]


def test_fetch_provider_json_url_error_unreachable():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=urllib.error.URLError("name resolution failed")),
    )
    assert result["status"] == "unreachable"
    assert "name resolution failed" in result["error"]


def test_fetch_provider_json_direct_timeout_error():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=TimeoutError("slow")),
    )
    assert result["status"] == "timeout"


def test_fetch_provider_json_direct_oserror():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(error=OSError("socket closed")),
    )
    assert result["status"] == "unreachable"
    assert "socket closed" in result["error"]


def test_fetch_provider_json_read_failure_closes_response():
    response = FailingReadResponse(200, b"{}")
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(response),
    )
    assert result["status"] == "unreachable"
    assert "connection dropped mid-read" in result["error"]
    assert response.closed is True


def test_fetch_provider_json_oversized_body_is_malformed():
    response = FakeResponse(200, b"x" * (providers.MAX_RESPONSE_BYTES + 1))
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(response),
    )
    assert result["status"] == "malformed"
    assert "too large" in result["error"]


def test_fetch_provider_json_invalid_json_is_malformed():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(FakeResponse(200, b"{not json")),
    )
    assert result["status"] == "malformed"
    assert "not valid JSON" in result["error"]


def test_fetch_provider_json_non_object_json_is_malformed():
    result = providers.fetch_provider_json(
        provider_dict(), "/api/models/remote-demo",
        opener=FakeOpener(FakeResponse(200, b"[1, 2]")),
    )
    assert result["status"] == "malformed"
    assert "JSON is not an object" in result["error"]


def test_fetch_provider_json_redacts_token_in_unreachable_error(monkeypatch):
    monkeypatch.setenv(ENV_NAME, TOKEN)
    result = providers.fetch_provider_json(
        provider_dict(auth={"type": "bearer", "token_env": ENV_NAME}),
        "/api/models/remote-demo",
        opener=FakeOpener(error=urllib.error.URLError(f"bad Bearer {TOKEN} header")),
    )
    assert result["status"] == "unreachable"
    assert TOKEN not in json.dumps(result)
    assert "[redacted]" in result["error"]


# --------------------------------------------------------------------------- #
# Catalog extraction: new fields through cache-backed payload
# --------------------------------------------------------------------------- #

def test_catalog_entries_expose_licence_dates_and_size(tmp_path):
    data_dir = write_providers(tmp_path / "data", [remote_entry()])
    body = json_body({"data": [{
        "id": "remote-demo",
        "license": {"name": "apache-2.0"},
        "size_bytes": 4 * GM,
        "createdAt": "2026-11-01T00:00:00Z",
        "lastModified": "2026-12-01T00:00:00Z",
    }]})
    opener = FakeOpener(FakeResponse(200, body))
    payload = providers.refresh_providers(str(data_dir), opener=opener, now=NOW)
    assert payload["ok"] is True
    model = payload["remote_catalogs"]["models"][0]
    assert model["id"] == "remote-demo"
    assert model["licence"] == "apache-2.0"
    assert model["size_bytes"] == 4 * GM
    assert model["size_gb"] == 4.0
    assert model["created_at"] == "2026-11-01T00:00:00Z"
    assert model["last_modified"] == "2026-12-01T00:00:00Z"
    # Cached view still carries the fields after a cache reload.
    cached = providers.remote_catalog_payload(str(data_dir), now=NOW)
    cached_model = cached["models"][0]
    assert cached_model["licence"] == "apache-2.0"
    assert cached_model["size_gb"] == 4.0
    assert cached_model["last_modified"] == "2026-12-01T00:00:00Z"


# --------------------------------------------------------------------------- #
# Check 5 — newer-model suggestions
# --------------------------------------------------------------------------- #

CURRENT_MODEL = {
    "id": "demo-7b",
    "name": "Demo Local 7B",
    "released_at": "2026-11-01T00:00:00Z",
    "source": None,
}


def catalog_entry(model_id, size_gb=None, date="2026-12-01T00:00:00Z", **extra):
    entry = {"id": model_id}
    if size_gb is not None:
        entry["size"] = int(size_gb * GM)
    if date is not None:
        entry["lastModified"] = date
    entry.update(extra)
    return entry


def suggestions_dir(tmp_path, entries, **entry_overrides):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    write_providers(data_dir, [remote_entry(**entry_overrides)])
    opener = FakeOpener(FakeResponse(200, json_body({"data": entries})))
    return data_dir, opener


def run_suggestions(data_dir, opener, *, machine_obj=None, models=None,
                    runtime_cfg=None, sources_state=None):
    enabled = load_enabled(data_dir)
    return watch.check_suggestions(
        str(data_dir), machine_obj or machine(),
        models if models is not None else [CURRENT_MODEL],
        runtime_cfg if runtime_cfg is not None else {"model": "demo-7b"},
        sources_state or {}, enabled, None, opener=opener, now=NOW,
    )


def test_suggestions_off_when_no_provider_enabled(tmp_path):
    check = watch.check_suggestions(
        str(tmp_path), machine(), [CURRENT_MODEL], {"model": "demo-7b"},
        {}, [], None, opener=FakeOpener(), now=NOW,
    )
    assert check["key"] == "suggestions"
    assert check["state"] == "off"
    assert "Network checks are off" in check["summary"]
    assert check["network"] is True
    assert "Not a download" in check["is_not"]


def test_suggestions_providers_error(tmp_path):
    check = watch.check_suggestions(
        str(tmp_path), machine(), [CURRENT_MODEL], {"model": "demo-7b"},
        {}, [], "broken providers.json", opener=FakeOpener(), now=NOW,
    )
    assert check["state"] == "error"
    assert "providers.json could not be used" in check["summary"]


def test_suggestions_no_baseline_date_is_not_configured(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-14b", 4.0),
    ])
    models = [{"id": "demo-7b", "name": "Demo Local 7B"}]
    check = run_suggestions(data_dir, opener, models=models)
    assert check["state"] == "not_configured"
    assert "No release date is recorded for the current model" in check["summary"]
    assert check["items"][0]["state"] == "ok"
    assert "catalog refreshed" in check["items"][0]["text"]


def test_suggestions_refresh_failure_without_cache_is_error(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    write_providers(data_dir, [remote_entry()])
    opener = FakeOpener(error=urllib.error.URLError("provider is down"))
    enabled = load_enabled(data_dir)
    check = watch.check_suggestions(
        str(data_dir), machine(), [CURRENT_MODEL], {"model": "demo-7b"},
        {}, enabled, None, opener=opener, now=NOW,
    )
    assert check["state"] == "error"
    assert "Could not refresh the provider catalog" in check["summary"]
    assert "Provider unreachable: provider is down" in check["summary"]
    assert check["items"][0]["state"] == "unreachable"


def test_suggestions_refresh_failure_with_cache_warns_and_uses_cache(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    write_providers(data_dir, [remote_entry()])
    write_json(data_dir / "provider-cache.json", {
        "version": 1,
        "providers": {
            "Catalog One": {
                "label": "Catalog One",
                "status": "ok",
                "error": None,
                "http_status": 200,
                "fetched_at": "2026-12-18T12:00:00-05:00",
                "last_attempt_at": "2026-12-18T12:00:00-05:00",
                "models": [{
                    "id": "newer-14b",
                    "size_bytes": 4 * GM,
                    "last_modified": "2026-12-01T00:00:00Z",
                }],
            },
        },
    })
    opener = FakeOpener(error=urllib.error.URLError("provider is down"))
    enabled = load_enabled(data_dir)
    check = watch.check_suggestions(
        str(data_dir), machine(), [CURRENT_MODEL], {"model": "demo-7b"},
        {}, enabled, None, opener=opener, now=NOW,
    )
    assert check["state"] == "warn"
    assert "Some provider checks failed" in check["summary"]
    assert "Catalog One (Provider unreachable: provider is down)" in check["summary"]
    assert "1 newer model(s) fit this machine: newer-14b" in check["summary"]
    assert "Nothing was downloaded" in check["summary"]
    suggestions = [item for item in check["items"] if item.get("id")]
    assert [item["id"] for item in suggestions] == ["newer-14b"]
    assert suggestions[0]["fits"] == "gpu"
    assert "Fits GPU memory" in suggestions[0]["reason"]
    assert "within 12 GB GPU memory" in suggestions[0]["reason"]
    assert "5591.5 GB free disk" in suggestions[0]["reason"]


def test_suggestions_fit_gpu_reports_plain_reason(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-14b", 4.0, licence={"name": "apache-2.0"},
                      name="ignored-name"),
    ])
    check = run_suggestions(data_dir, opener)
    assert check["state"] == "ok"
    assert "1 newer model(s) fit this machine: newer-14b" in check["summary"]
    assert "the console keeps using demo-7b" in check["summary"]
    suggestion = [item for item in check["items"] if item.get("id")][0]
    assert suggestion["name"] == "newer-14b"
    assert suggestion["provider"] == "Catalog One"
    assert suggestion["updated_at"] == "2026-12-01T00:00:00Z"
    assert suggestion["size_gb"] == 4.0
    assert suggestion["licence"] == "apache-2.0"
    assert suggestion["fits"] == "gpu"
    assert suggestion["reason"] == (
        "Fits GPU memory: 4 GB model + 1.5 GB headroom = 5.5 GB, within "
        "12 GB GPU memory; 5591.5 GB free disk."
    )
    assert "Nothing was downloaded" in suggestion["text"] or "Fits GPU" in suggestion["text"]


def test_suggestions_fit_ram_only_reports_cpu_offload(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-24b", 8.0),
    ])
    check = run_suggestions(
        data_dir, opener,
        machine_obj=machine(vram_mb=4096, ram_gb=16.0, free_gb=100.0),
    )
    assert check["state"] == "ok"
    suggestion = [item for item in check["items"] if item.get("id")][0]
    assert suggestion["fits"] == "ram"
    assert "Fits system RAM only" in suggestion["reason"]
    assert "within 16 GB RAM but above 4 GB GPU memory" in suggestion["reason"]
    assert "CPU offload only" in suggestion["reason"]


def test_suggestions_gpu_boundary_is_inclusive(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("boundary-model", 4.0),
    ])
    check = run_suggestions(
        data_dir, opener,
        machine_obj=machine(vram_mb=5632, ram_gb=1.0, free_gb=100.0),
    )
    suggestion = [item for item in check["items"] if item.get("id")][0]
    assert suggestion["id"] == "boundary-model"
    assert suggestion["fits"] == "gpu"


def test_suggestions_disk_short_is_excluded(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-14b", 4.0),
    ])
    check = run_suggestions(
        data_dir, opener,
        machine_obj=machine(vram_mb=12282, ram_gb=63.7, free_gb=3.0),
    )
    assert check["state"] == "ok"
    assert "No newer model fits this machine" in check["summary"]
    assert "disk short 1" in check["summary"]
    assert [item for item in check["items"] if item.get("id")] == []


def test_suggestions_too_large_is_excluded(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("giant-model", 10.0),
    ])
    check = run_suggestions(
        data_dir, opener,
        machine_obj=machine(vram_mb=4096, ram_gb=8.0, free_gb=100.0),
    )
    assert check["state"] == "ok"
    assert "too large 1" in check["summary"]
    assert [item for item in check["items"] if item.get("id")] == []


def test_suggestions_filters_private_gated_old_no_date_no_size_and_current(tmp_path):
    current = {
        "id": "demo-7b",
        "name": "Demo Local 7B",
        "released_at": "2026-11-01T00:00:00Z",
        "source": {
            "provider": "Catalog One",
            "path": "/api/models/remote-demo",
            "model_id": "remote-demo",
        },
    }
    entries = [
        catalog_entry("demo-7b", 2.0, "2026-12-09T00:00:00Z"),  # current
        catalog_entry("remote-demo", 2.0, "2026-12-09T00:00:00Z"),  # current source id
        catalog_entry("private-one", 4.0, private=True),
        catalog_entry("gated-one", 4.0, gated=True),
        catalog_entry("gated-string", 4.0, gated="auto"),
        catalog_entry("old-one", 4.0, "2026-10-01T00:00:00Z"),
        catalog_entry("same-date", 4.0, "2026-11-01T00:00:00Z"),
        catalog_entry("no-date-one", 4.0, date=None),
        catalog_entry("no-size-one", None, "2026-12-05T00:00:00Z"),
    ]
    data_dir, opener = suggestions_dir(tmp_path, entries)
    check = run_suggestions(data_dir, opener, models=[current])
    assert check["state"] == "ok"
    assert [item["id"] for item in check["items"] if item.get("id")] == []
    assert "No newer model fits this machine" in check["summary"]
    assert "private 1" in check["summary"]
    assert "gated 2" in check["summary"]
    assert "no date 1" in check["summary"]
    assert "not newer 2" in check["summary"]
    assert "no size 1" in check["summary"]
    assert f"checked {len(entries)} catalog entries" in check["summary"]


def test_suggestions_gated_false_and_private_false_are_accepted(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("open-one", 4.0, "2026-12-01T00:00:00Z",
                      gated=False, private=False),
        catalog_entry("fits-one", 4.0, "2026-12-02T00:00:00Z",
                      gated=False, private=False),
    ])
    check = run_suggestions(data_dir, opener)
    assert check["state"] == "ok"
    ids = [item["id"] for item in check["items"] if item.get("id")]
    assert ids == ["fits-one", "open-one"]


def test_suggestions_sorted_newest_first_and_capped_at_five(tmp_path):
    entries = [
        catalog_entry(f"fit-{index}", 4.0, f"2026-12-0{index}T00:00:00Z")
        for index in range(1, 8)
    ]
    data_dir, opener = suggestions_dir(tmp_path, entries)
    check = run_suggestions(data_dir, opener)
    assert check["state"] == "ok"
    ids = [item["id"] for item in check["items"] if item.get("id")]
    assert ids == ["fit-7", "fit-6", "fit-5", "fit-4", "fit-3"]
    assert len(ids) == watch.MAX_SUGGESTIONS
    assert "5 newer model(s) fit this machine" in check["summary"]


def test_suggestions_uses_created_at_and_safetensors_size(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [{
        "id": "st-model",
        "safetensors": {"total": int(3 * GM)},
        "createdAt": "2026-12-02T00:00:00Z",
    }])
    check = run_suggestions(data_dir, opener)
    suggestion = [item for item in check["items"] if item.get("id")][0]
    assert suggestion["id"] == "st-model"
    assert suggestion["size_gb"] == 3.0
    assert suggestion["updated_at"] == "2026-12-02T00:00:00Z"
    assert "Fits GPU memory" in suggestion["reason"]


def test_suggestions_baseline_from_source_last_good(tmp_path):
    current = {
        "id": "demo-7b",
        "name": "Demo Local 7B",
        "source": {
            "provider": "Catalog One",
            "path": "/api/models/remote-demo",
            "model_id": "remote-demo",
        },
    }
    sources_state = {
        "Catalog One:remote-demo": {
            "status": "ok",
            "last_good": {
                "licence": "apache-2.0",
                "revision": "r1",
                "last_modified": "2026-11-01T00:00:00Z",
            },
        },
    }
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-after-source", 4.0, "2026-11-05T00:00:00Z"),
        catalog_entry("older-model", 4.0, "2026-10-01T00:00:00Z"),
    ])
    check = run_suggestions(
        data_dir, opener, models=[current], sources_state=sources_state,
    )
    ids = [item["id"] for item in check["items"] if item.get("id")]
    assert ids == ["newer-after-source"]


def test_suggestions_baseline_from_catalog_entry_for_current_model(tmp_path):
    current = {"id": "demo-7b", "name": "Demo Local 7B"}
    data_dir, opener = suggestions_dir(tmp_path, [
        {"id": "demo-7b", "lastModified": "2026-11-01T00:00:00Z"},
        catalog_entry("newer-model", 4.0, "2026-12-01T00:00:00Z"),
    ])
    check = run_suggestions(data_dir, opener, models=[current])
    ids = [item["id"] for item in check["items"] if item.get("id")]
    assert ids == ["newer-model"]


def test_suggestions_unknown_runtime_model_keeps_configured_name(tmp_path):
    data_dir, opener = suggestions_dir(tmp_path, [
        catalog_entry("newer-model", 4.0),
    ])
    check = run_suggestions(
        data_dir, opener, runtime_cfg={"model": "other-runtime-model"},
    )
    assert check["state"] == "ok"
    assert "the console keeps using other-runtime-model" in check["summary"]


# --------------------------------------------------------------------------- #
# run_watch orchestration, storage and notifications
# --------------------------------------------------------------------------- #

def test_run_watch_local_only_writes_result_with_timestamps(tmp_path):
    data_dir = make_data_dir(
        tmp_path, catalogue_extra={"released_at": "2026-11-01T00:00:00Z"}
    )
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)
    assert result["version"] == 1
    assert result["checked_at"] == NOW
    assert "2026" in result["checked_at_label"]
    assert "(local)" in result["checked_at_label"]
    assert result["trigger"] == "manual"
    assert result["network_checks"] == "off"
    assert result["network_message"] == watch.NETWORK_MESSAGE_OFF
    assert list(result["checks"].keys()) == list(watch.CHECK_ORDER)
    assert result["checks"]["integrity"]["state"] == "ok"
    assert result["checks"]["load_safety"]["state"] == "ok"
    assert result["checks"]["advisories"]["state"] == "not_configured"
    assert result["checks"]["source_status"]["state"] == "off"
    assert result["checks"]["suggestions"]["state"] == "off"
    assert result["checks"]["os_updates"]["state"] == "ok"
    assert result["checks"]["os_updates"]["summary"] == "No security updates pending"
    assert "List: apt list --upgradable" in [item["text"] for item in result["checks"]["os_updates"]["items"]]
    assert result["sources"] == {}
    assert result["next_check_at"] == "2026-12-19T13:00:00-05:00"
    assert "(local)" in result["next_check_at_label"]
    assert result["config"] == {"enabled": True, "interval_minutes": 60}
    assert any("watch.json not present" in text for text in result["config_warnings"])
    assert result["sample"] is False

    notifications = result["notifications"]
    assert len(notifications) == 7
    assert [item["key"] for item in notifications] == [
        "check:integrity", "check:load_safety", "check:advisories",
        "check:source_status", "check:suggestions", "check:os_updates",
        "check:network",
    ]
    assert notifications[0]["level"] == "ok"
    assert notifications[0]["title"] == "Model file integrity — OK"
    assert notifications[0]["body"] == result["checks"]["integrity"]["summary"]
    assert notifications[0]["at"] == NOW
    assert notifications[0]["at_label"] == result["checked_at_label"]
    assert notifications[0]["first_seen_at"] == NOW
    assert notifications[2]["level"] == "info"
    assert notifications[3]["level"] == "info"
    assert notifications[5]["title"] == "OS security updates — OK"
    assert notifications[5]["body"] == "No security updates pending"
    assert notifications[6]["title"] == "Network checks are off"
    assert notifications[6]["body"] == watch.NETWORK_MESSAGE_OFF
    assert notifications[6]["category"] == "network"

    stored = data_dir / "watch-result.json"
    assert stored.is_file()
    assert watch.load_result(str(data_dir)) == result


def test_run_watch_second_run_preserves_first_seen_and_older_notifications(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="good")
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": False, "interval_minutes": 15,
    })
    write_json(data_dir / "watch-result.json", {
        "version": 1,
        "notifications": [
            {
                "key": "check:integrity",
                "at": "2026-12-18T10:00:00-05:00",
                "at_label": "18 Dec 2026, 10:00:00 (local)",
                "first_seen_at": "2026-12-01T09:00:00-05:00",
                "level": "ok", "category": "integrity",
                "title": "old title", "body": "old body",
            },
            {
                "key": "legacy:item",
                "at": "2026-11-30T10:00:00-05:00",
                "at_label": "30 Nov 2026, 10:00:00 (local)",
                "first_seen_at": "2026-11-30T10:00:00-05:00",
                "level": "info", "category": "legacy",
                "title": "Legacy note", "body": "older note kept",
            },
        ],
    })
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW2)
    assert result["config"] == {"enabled": False, "interval_minutes": 15}
    assert result["next_check_at"] is None
    assert result["next_check_at_label"] is None
    assert result["config_warnings"] == []
    notifications = result["notifications"]
    assert len(notifications) == 8
    integrity = notifications[0]
    assert integrity["key"] == "check:integrity"
    assert integrity["at"] == NOW2
    assert integrity["at_label"] == result["checked_at_label"]
    assert integrity["first_seen_at"] == "2026-12-01T09:00:00-05:00"
    assert integrity["title"] == "Model file integrity — OK"
    assert notifications[-1]["key"] == "legacy:item"
    assert notifications[-1]["title"] == "Legacy note"


def test_run_watch_ignores_corrupt_previous_result(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "watch-result.json").write_text("{not json", encoding="utf-8")
    assert watch.load_result(str(data_dir)) is None
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)
    assert result["checks"]["integrity"]["state"] == "ok"
    assert watch.load_result(str(data_dir)) == result


def test_run_watch_corrupt_watch_config_is_recorded_as_warning(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "watch.json").write_text("{broken", encoding="utf-8")
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)
    assert result["config"] == {"enabled": True, "interval_minutes": 60}
    assert len(result["config_warnings"]) == 1
    assert "invalid JSON in watch.json" in result["config_warnings"][0]
    assert result["next_check_at"] == "2026-12-19T13:00:00-05:00"


def test_run_watch_write_failure_raises_oserror(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)

    def boom(data_dir_arg, result):
        raise OSError("disk full")

    monkeypatch.setattr(watch, "save_result", boom)
    with pytest.raises(OSError, match="disk full"):
        watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)


def test_run_watch_with_advisories_and_runtime_detection(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_advisories(data_dir, [{
        "id": "ADV-EXAMPLE-0007", "runtime": "Render Runtime",
        "affected_versions": ">=2.0.0 <2.5.0", "severity": "high",
        "summary": "Synthetic advisory summary", "fixed_in": "2.5.0",
    }])
    machine_obj = configured_machine([
        {"label": "Render Runtime", "executable": "render-rt", "found": True},
    ])
    result = watch.run_watch(
        str(data_dir), machine_obj, trigger="manual", now=NOW,
        version_runner=lambda path: (0, "Render Runtime 2.3.1"),
        executable_resolver=lambda name: "C:/synthetic/bin/render-rt.exe",
    )
    recommend = result["checks"]["advisories"]
    assert recommend["state"] == "bad"
    assert "ADV-EXAMPLE-0007" in recommend["summary"]
    advisory_notification = [
        item for item in result["notifications"] if item["key"] == "check:advisories"
    ][0]
    assert advisory_notification["level"] == "bad"
    assert "ADV-EXAMPLE-0007" in advisory_notification["body"]


def test_run_watch_with_enabled_provider_runs_network_checks_and_persists_sources(tmp_path):
    data_dir = make_data_dir(
        tmp_path,
        catalogue_extra={
            "released_at": "2026-11-01T00:00:00Z",
            "source": {
                "provider": "Catalog One",
                "path": "/api/models/demo-7b",
                "model_id": "demo-7b",
            },
        },
    )
    write_providers(data_dir, [remote_entry()])
    write_json(data_dir / "runtime.json", {
        "base_url": "http://127.0.0.1:19999", "model": "demo-7b",
    })
    catalog_route = BASE + "/v1/models"
    source_route = BASE + "/api/models/demo-7b"
    catalog_body = json_body({"data": [catalog_entry("newer-14b", 4.0,
                                                     "2026-12-05T00:00:00Z")]})
    source_body = json_body({
        "id": "demo-7b", "license": "apache-2.0", "sha": "abc123",
        "lastModified": "2026-11-01T00:00:00Z",
    })
    opener = FakeOpener(routes={
        catalog_route: FakeResponse(200, catalog_body),
        source_route: FakeResponse(200, source_body),
    })
    result = watch.run_watch(
        str(data_dir), machine(), trigger="schedule", now=NOW, opener=opener,
    )
    assert result["trigger"] == "schedule"
    assert result["network_checks"] == "on"
    assert result["network_message"] == watch.NETWORK_MESSAGE_ON
    assert result["checks"]["source_status"]["state"] == "ok"
    assert "source page exists (first look)" in result["checks"]["source_status"]["summary"]
    assert result["checks"]["suggestions"]["state"] == "ok"
    assert "1 newer model(s) fit this machine: newer-14b" in result["checks"]["suggestions"]["summary"]
    assert "the console keeps using demo-7b" in result["checks"]["suggestions"]["summary"]
    source_state = result["sources"]["Catalog One:demo-7b"]
    assert source_state["last_good"]["licence"] == "apache-2.0"
    assert source_state["last_good"]["revision"] == "abc123"
    # Source status runs before suggestions, so the source page is fetched first.
    assert [request.full_url for request in opener.requests] == [
        source_route, catalog_route,
    ]
    assert all(request.get_method() == "GET" for request in opener.requests)
    network_notice = [
        item for item in result["notifications"] if item["key"] == "check:network"
    ][0]
    assert network_notice["title"] == "Network checks are on"
    assert network_notice["body"] == watch.NETWORK_MESSAGE_ON

    # Second run: source licence changed; previous sources come from the stored result.
    opener2 = FakeOpener(routes={
        catalog_route: FakeResponse(200, catalog_body),
        source_route: FakeResponse(200, json_body({
            "id": "demo-7b", "license": "mit", "sha": "abc123",
            "lastModified": "2026-11-01T00:00:00Z",
        })),
    })
    result2 = watch.run_watch(
        str(data_dir), machine(), trigger="schedule", now=NOW2, opener=opener2,
    )
    assert result2["checks"]["source_status"]["state"] == "warn"
    assert "licence changed from apache-2.0 to mit" in result2["checks"]["source_status"]["summary"]
    assert result2["sources"]["Catalog One:demo-7b"]["last_good"]["licence"] == "mit"
    assert "newer-14b" in result2["checks"]["suggestions"]["summary"]
    changed_notice = [
        item for item in result2["notifications"] if item["key"] == "check:source_status"
    ][0]
    assert changed_notice["level"] == "warn"
    assert "licence changed" in changed_notice["body"]


def test_run_watch_invalid_providers_file_is_reported_not_fatal(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "providers.json").write_text("{broken", encoding="utf-8")
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)
    assert result["checks"]["integrity"]["state"] == "ok"
    assert result["checks"]["source_status"]["state"] == "error"
    assert result["checks"]["suggestions"]["state"] == "error"
    assert "providers.json could not be used" in result["checks"]["source_status"]["summary"]
    assert result["network_checks"] == "off"
    levels = {item["key"]: item["level"] for item in result["notifications"]}
    assert levels["check:source_status"] == "error"
    assert levels["check:suggestions"] == "error"
    assert watch.load_result(str(data_dir)) == result


def test_build_notifications_levels_and_caps():
    checks = {
        "integrity": watch._check("integrity", "ok", "ok summary", [], "is", "is not"),
        "load_safety": watch._check("load_safety", "warn", "warn summary", [], "is", "is not"),
        "advisories": watch._check("advisories", "bad", "bad summary", [], "is", "is not"),
        "source_status": watch._check("source_status", "error", "error summary", [], "is", "is not"),
        "suggestions": watch._check("suggestions", "not_configured", "nc summary", [], "is", "is not"),
        "os_updates": watch._check("os_updates", "unavailable", "unavailable summary", [], "is", "is not"),
    }
    previous = [
        {"key": f"legacy:{index}", "at": "2026-11-30T10:00:00-05:00",
         "first_seen_at": "2026-11-30T10:00:00-05:00", "level": "info",
         "category": "legacy", "title": f"Legacy {index}", "body": "old"}
        for index in range(120)
    ]
    previous.append({
        "key": "check:integrity", "at": "2026-12-18T10:00:00-05:00",
        "first_seen_at": "2026-12-01T09:00:00-05:00", "level": "ok",
        "category": "integrity", "title": "old", "body": "old",
    })
    notes = watch._build_notifications(
        checks, previous, NOW, "19 Dec 2026, 12:00:00 (local)", True, "network on"
    )
    assert len(notes) == watch.MAX_NOTIFICATIONS
    fresh = notes[:7]
    assert [item["key"] for item in fresh] == [
        "check:integrity", "check:load_safety", "check:advisories",
        "check:source_status", "check:suggestions", "check:os_updates",
        "check:network",
    ]
    assert [item["level"] for item in fresh] == [
        "ok", "warn", "bad", "error", "info", "info", "info",
    ]
    assert fresh[0]["first_seen_at"] == "2026-12-01T09:00:00-05:00"
    assert fresh[1]["first_seen_at"] == NOW
    assert fresh[5]["title"] == "OS security updates — UNAVAILABLE"
    assert fresh[6]["title"] == "Network checks are on"
    assert fresh[6]["body"] == "network on"
    # No duplicate check keys survived from the previous list.
    assert sum(1 for item in notes if item["key"] == "check:integrity") == 1
    assert notes[7]["key"] == "legacy:0"


# --------------------------------------------------------------------------- #
# Payloads: watch_payload (local) and sample_watch_payload (fixture)
# --------------------------------------------------------------------------- #

class _FakeScheduler:
    def __init__(self, status):
        self._status = status

    def status(self):
        return dict(self._status)


def test_watch_payload_without_result_defaults_to_off(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    payload = watch.watch_payload(str(data_dir))
    assert payload["ok"] is True
    assert payload["data_source"] == "local"
    assert payload["config_file"] == "watch.json"
    assert payload["config_present"] is False
    assert payload["config_error"] is None
    assert payload["config_warnings"]
    assert payload["config"] == {
        "enabled": True, "interval_minutes": 60,
        "min_interval_minutes": 1, "max_interval_minutes": 1440,
    }
    assert payload["advisories_file"] == "advisories.json"
    assert payload["advisories_present"] is False
    assert payload["advisories_error"] is None
    assert payload["advisories_count"] == 0
    assert payload["result"] is None
    assert payload["checked_at"] is None
    assert payload["next_check_at"] is None
    assert payload["network_checks"] == "off"
    assert payload["network_message"] == watch.NETWORK_MESSAGE_OFF
    assert payload["notifications"] == []
    assert payload["scheduler"] == {
        "active": False, "interval_minutes": None,
        "last_error": None, "configured": False,
    }
    assert "watch-result.json" in payload["notice"]
    assert "Nothing is sent anywhere" in payload["notice"]


def test_watch_payload_accepts_scheduler_status_and_ignores_objects_without_status(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    fake = _FakeScheduler({
        "active": True, "interval_minutes": 45,
        "last_error": None, "configured": True,
    })
    payload = watch.watch_payload(str(data_dir), scheduler=fake)
    assert payload["scheduler"] == {
        "active": True, "interval_minutes": 45,
        "last_error": None, "configured": True,
    }
    payload2 = watch.watch_payload(str(data_dir), scheduler=object())
    assert payload2["scheduler"] == {
        "active": False, "interval_minutes": None,
        "last_error": None, "configured": False,
    }


def test_watch_payload_network_state_reflects_providers_without_result(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    write_providers(data_dir, [remote_entry()])
    payload = watch.watch_payload(str(data_dir))
    assert payload["network_checks"] == "on"
    assert payload["network_message"] == watch.NETWORK_MESSAGE_ON

    write_providers(data_dir, [remote_entry(enabled=False)])
    payload2 = watch.watch_payload(str(data_dir))
    assert payload2["network_checks"] == "off"
    assert payload2["network_message"] == watch.NETWORK_MESSAGE_OFF


def test_watch_payload_prefers_stored_result_network_state(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    write_providers(data_dir, [remote_entry()])
    write_json(data_dir / "watch-result.json", {
        "version": 1, "checked_at": NOW,
        "checked_at_label": "19 Dec 2026, 12:00:00 (local)",
        "network_checks": "off", "network_message": "stored message",
        "notifications": [{"key": "check:network"}],
    })
    payload = watch.watch_payload(str(data_dir))
    assert payload["network_checks"] == "off"
    assert payload["network_message"] == "stored message"
    assert payload["checked_at"] == NOW
    assert payload["notifications"] == [{"key": "check:network"}]


def test_watch_payload_reports_advisories_file_info(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    write_advisories(data_dir, [
        {"id": "ADV-EXAMPLE-0001", "runtime": "Render Runtime"},
    ])
    payload = watch.watch_payload(str(data_dir))
    assert payload["advisories_present"] is True
    assert payload["advisories_count"] == 1
    assert payload["advisories_error"] is None

    (data_dir / "advisories.json").write_text("{broken", encoding="utf-8")
    payload2 = watch.watch_payload(str(data_dir))
    assert payload2["advisories_present"] is True
    assert payload2["advisories_count"] == 0
    assert "invalid JSON" in payload2["advisories_error"]


def test_watch_payload_after_run_exposes_result_fields(tmp_path):
    data_dir = make_data_dir(tmp_path)
    result = watch.run_watch(str(data_dir), machine(), trigger="manual", now=NOW)
    payload = watch.watch_payload(str(data_dir))
    assert payload["result"]["checked_at"] == NOW
    assert payload["checked_at"] == NOW
    assert payload["checked_at_label"] == result["checked_at_label"]
    assert payload["next_check_at"] == result["next_check_at"]
    assert payload["next_check_at_label"] == result["next_check_at_label"]
    assert payload["notifications"] == result["notifications"]
    assert payload["network_checks"] == "off"


def test_sample_watch_payload_is_honest_fixture_data():
    payload = watch.sample_watch_payload()
    assert payload["ok"] is True
    assert payload["sample"] is True
    assert payload["mode"] == "fixture"
    assert payload["data_source"] == "fixture"
    assert payload["data_source_label"] == product.SOURCE_LABELS["fixture"]
    assert payload["fixture_notice"] == sample_data.SAMPLE_NOTICE
    assert payload["network_checks"] == "off"
    result = payload["result"]
    assert result["sample"] is True
    assert result["trigger"] == "sample"
    assert result["checked_at"] is None
    assert result["checked_at_label"] == "not run (sample)"
    assert result["next_check_at"] is None
    assert list(result["checks"].keys()) == list(watch.CHECK_ORDER)
    for key in ("source_status", "suggestions"):
        assert result["checks"][key]["state"] == "off"
    for key in ("integrity", "load_safety", "advisories", "os_updates"):
        assert result["checks"][key]["state"] == "not_configured"
    for check in result["checks"].values():
        assert check["sample"] is True
        assert check["is"] and check["is_not"]
        assert "SAMPLE" in check["summary"]
    assert payload["notifications"] == sample_data.WATCH_NOTIFICATIONS
    assert payload["notifications"][0] is not sample_data.WATCH_NOTIFICATIONS[0]
    assert payload["scheduler"]["sample"] is True
    assert payload["scheduler"]["active"] is False


# --------------------------------------------------------------------------- #
# Scheduler
# --------------------------------------------------------------------------- #

def test_scheduler_runs_startup_check_and_stops_cleanly(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": 1,
    })
    calls = []

    def probe_fn():
        calls.append(1)
        return machine()

    scheduler = watch.WatchScheduler(str(data_dir), probe_fn=probe_fn)
    before = scheduler.status()
    assert before["active"] is False
    assert before["configured"] is False
    assert before["started"] is False
    assert before["last_error"] is None
    scheduler.start()
    try:
        assert wait_for(lambda: (data_dir / "watch-result.json").is_file(), 5)
        status = scheduler.status()
        assert status["active"] is True
        assert status["configured"] is True
        assert status["last_error"] is None
        assert status["interval_minutes"] == 1
        assert status["last_run_at_label"]
        result = watch.load_result(str(data_dir))
        assert result["trigger"] == "startup"
        assert result["config"] == {"enabled": True, "interval_minutes": 1}
        # Starting again while alive is a no-op (no second thread).
        scheduler.start()
        assert scheduler.status()["active"] is True
    finally:
        scheduler.stop()
    assert scheduler.status()["active"] is False
    assert len(calls) >= 1


def test_scheduler_captures_probe_error_redacted_and_keeps_running(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": 60,
    })

    def probe_fn():
        raise RuntimeError(f"probe failed with Bearer {TOKEN}")

    scheduler = watch.WatchScheduler(str(data_dir), probe_fn=probe_fn)
    scheduler.start()
    try:
        assert wait_for(lambda: scheduler.status()["last_error"] is not None, 5)
        status = scheduler.status()
        assert TOKEN not in status["last_error"]
        assert "[redacted]" in status["last_error"]
        assert status["active"] is True
    finally:
        scheduler.stop()
    assert scheduler.status()["active"] is False
    assert not (data_dir / "watch-result.json").exists()


def test_scheduler_does_nothing_when_disabled(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": False, "interval_minutes": 1,
    })
    calls = []

    def probe_fn():
        calls.append(1)
        return machine()

    scheduler = watch.WatchScheduler(str(data_dir), probe_fn=probe_fn)
    scheduler.start()
    try:
        assert wait_for(lambda: scheduler.status()["last_error"] is not None, 4)
        assert "disabled" in scheduler.status()["last_error"]
        assert calls == []
        assert not (data_dir / "watch-result.json").exists()
    finally:
        scheduler.stop()
    assert scheduler.status()["active"] is False


def test_scheduler_rereads_interval_while_waiting(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": 1,
    })
    scheduler = watch.WatchScheduler(str(data_dir), probe_fn=lambda: machine())
    scheduler.start()
    try:
        assert wait_for(lambda: (data_dir / "watch-result.json").is_file(), 5)
        write_json(data_dir / "watch.json", {
            "version": 1, "enabled": True, "interval_minutes": 45,
        })
        assert wait_for(lambda: scheduler.status()["interval_minutes"] == 45, 4)
    finally:
        scheduler.stop()
    assert scheduler.status()["active"] is False


# --------------------------------------------------------------------------- #
# Local server routes: /api/watch, /api/watch/check, /api/home
# --------------------------------------------------------------------------- #

def test_local_server_watch_routes_run_now_and_expose_result(tmp_path):
    data_dir = make_data_dir(
        tmp_path, catalogue_extra={"released_at": "2026-11-01T00:00:00Z"}
    )
    with local_server(data_dir, machine()) as (base, httpd):
        assert httpd.watch_scheduler is None

        status, before = request_json(base + "/api/watch")
        assert status == 200
        assert before["data_source"] == "local"
        assert before["mode"] == "local"
        assert before["sample"] is False
        assert before["data_source_label"] == product.SOURCE_LABELS["local"]
        assert before["result"] is None
        assert before["network_checks"] == "off"
        assert before["scheduler"]["active"] is False

        status, home_before = request_json(
            base + "/api/home?model=demo-7b&need=documents&context=8000"
        )
        assert status == 200
        assert home_before["watch"]["result"] is None
        assert home_before["items"] == []
        assert home_before["empty_state"]["title"] == "No watch result yet"
        stats = {stat["label"]: stat for stat in home_before["stats"]}
        assert stats["Network checks"]["value"].startswith("Off")
        assert stats["Package"]["value"] == "Enterprise · 1.x updates included"

        status, ran = request_json(base + "/api/watch/check", method="POST", payload={})
        assert status == 200
        assert ran["ok"] is True
        assert ran["ran"] is True
        assert ran["mode"] == "local"
        assert ran["sample"] is False
        assert ran["result"] is not None
        assert ran["result"]["trigger"] == "manual"
        assert ran["result"]["checks"]["integrity"]["state"] == "ok"
        assert ran["checked_at"]
        assert (data_dir / "watch-result.json").is_file()

        status, after = request_json(base + "/api/watch")
        assert status == 200
        assert after["result"]["trigger"] == "manual"
        assert after["checked_at"] == ran["checked_at"]
        assert len(after["notifications"]) == 7

        status, home_after = request_json(
            base + "/api/home?model=demo-7b&need=documents&context=8000"
        )
        assert status == 200
        assert home_after["watch"]["result"]["trigger"] == "manual"
        assert len(home_after["items"]) == 7
        assert home_after["items"][0]["id"] == "check:integrity"
        assert home_after["items"][0]["at_label"] == ran["result"]["checked_at_label"]


def test_local_server_watch_check_storage_error_returns_500(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(watch, "run_watch", boom)
    with local_server(data_dir, machine()) as (base, _httpd):
        status, payload = request_json(base + "/api/watch/check", method="POST", payload={})
        assert status == 500
        assert payload["ok"] is False
        assert payload["error_code"] == "storage_error"
        assert "Could not write the watch result: disk full" in payload["error"]


def test_server_with_watch_scheduler_runs_startup_check_and_stops(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_json(data_dir / "watch.json", {
        "version": 1, "enabled": True, "interval_minutes": 1,
    })
    httpd = create_server(
        port=0, probe_fn=lambda: machine(), data_dir=str(data_dir),
        watch_scheduler=True, licence_verifier=licensed_verifier(),
    )
    scheduler = httpd.watch_scheduler
    assert scheduler is not None
    host, port = httpd.server_address
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        assert wait_for(lambda: (data_dir / "watch-result.json").is_file(), 5)
        status, payload = request_json(f"http://{host}:{port}/api/watch")
        assert status == 200
        assert payload["result"]["trigger"] == "startup"
        assert payload["scheduler"]["active"] is True
        assert payload["scheduler"]["interval_minutes"] == 1
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
    assert scheduler.status()["active"] is False
