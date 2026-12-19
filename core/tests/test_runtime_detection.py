# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.6.2 tests: honest runtime detection (unconfigured by default, probe.json opt-in).

All names here are synthetic; real executable names live only in the
git-ignored ``console/data/probe.json`` on an owner's machine.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import urllib.request

import pytest

from tico_console import catalog, localdata, probe, recordauth
from tico_console.server import create_server
from licence_testkit import licensed_verifier
from test_localdata import machine, make_data_dir

SYNTHETIC_LABEL = "Synthetic Chatbox"
SYNTHETIC_ENGINE = "Synthetic Engine"
UNCONFIGURED_HEADLINE = "Runtime detection is not configured in this build"
RUNTIME_JSON_HINT = "console/data/runtime.json"


def configured_machine(entries=None, message=None):
    entries = entries if entries is not None else [{
        "label": SYNTHETIC_LABEL,
        "executable": "synthetic-chatbox",
        "found": True,
    }]
    if message is None:
        message = " · ".join(
            f"{entry['label']}: {'found' if entry['found'] else 'not found'}"
            for entry in entries
        )
    return {
        **machine(),
        "runtime_detection": {
            "configured": True,
            "status": "configured",
            "reason": "probe.json configured",
            "entries": entries,
            "message": message,
        },
    }


def write_probe(data_dir, content):
    path = data_dir / probe.PROBE_FILE
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def make_executable(directory, name):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text("synthetic placeholder\n", encoding="utf-8")
    path.chmod(0o755)
    return path


# --------------------------------------------------------------------------- #
# Default: no claim without probe.json
# --------------------------------------------------------------------------- #

def test_machine_snapshot_defaults_to_unconfigured(tmp_path):
    snapshot = probe.collect_machine(str(tmp_path))
    detection = snapshot["runtime_detection"]
    assert detection["configured"] is False
    assert detection["status"] == "not_configured"
    assert detection["entries"] == []
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert RUNTIME_JSON_HINT in detection["message"]
    assert detection["reason"] == "probe.json not present"
    assert "runtimes" not in snapshot


def test_collect_runtime_detection_without_data_dir_makes_no_claim():
    detection = probe.collect_runtime_detection(None)
    assert detection["configured"] is False
    assert detection["status"] == "not_configured"
    assert detection["entries"] == []
    assert detection["reason"] == "no data directory for probe.json"
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert RUNTIME_JSON_HINT in detection["message"]


def test_unconfigured_wording_carries_no_runtime_names():
    detection = probe.runtime_detection_not_configured("probe.json not present")
    assert detection["entries"] == []
    assert detection["message"] == (
        "Runtime detection is not configured in this build (probe.json not present) — "
        "the console uses the runtime named in console/data/runtime.json."
    )


# --------------------------------------------------------------------------- #
# PATH lookup (pure injection, synthetic names only)
# --------------------------------------------------------------------------- #

def test_find_executable_uses_windows_pathext_order(tmp_path):
    bin_dir = tmp_path / "bin"
    make_executable(bin_dir, "synthetic-tool.CMD")
    exe = make_executable(bin_dir, "synthetic-tool.EXE")
    found = probe.find_executable(
        "synthetic-tool", path=str(bin_dir),
        pathext=".EXE;.BAT;.CMD", is_windows=True,
    )
    assert found == str(exe)


def test_find_executable_accepts_name_that_already_has_an_extension(tmp_path):
    bin_dir = tmp_path / "bin"
    exe = make_executable(bin_dir, "synthetic-tool.EXE")
    assert probe.find_executable(
        "synthetic-tool.EXE", path=str(bin_dir),
        pathext=".EXE;.CMD", is_windows=True,
    ) == str(exe)


def test_find_executable_exact_name_without_extension(tmp_path):
    bin_dir = tmp_path / "bin"
    target = make_executable(bin_dir, "synthetic-cli")
    assert probe.find_executable(
        "synthetic-cli", path=str(bin_dir), is_windows=False
    ) == str(target)
    assert probe.find_executable(
        "synthetic-cli", path=str(tmp_path / "missing"), is_windows=False
    ) is None


@pytest.mark.skipif(os.name == "nt", reason="execute bit is POSIX-only")
def test_find_executable_skips_non_executable_file(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    target = bin_dir / "synthetic-cli"
    target.write_text("synthetic placeholder\n", encoding="utf-8")
    target.chmod(0o644)
    assert probe.find_executable(
        "synthetic-cli", path=str(bin_dir), is_windows=False
    ) is None


def test_find_executable_strips_quotes_from_path_entries(tmp_path):
    bin_dir = tmp_path / "bin"
    target = make_executable(bin_dir, "synthetic-cli")
    path_value = f'"{bin_dir}"{os.pathsep}{tmp_path / "missing"}'
    assert probe.find_executable(
        "synthetic-cli", path=path_value, is_windows=False
    ) == str(target)


@pytest.mark.parametrize("name", [
    "", "   ", ".", "..", "../synthetic-cli", "sub/synthetic-cli",
    "sub\\synthetic-cli", None, 42,
])
def test_find_executable_rejects_non_names(name, tmp_path):
    assert probe.find_executable(name, path=str(tmp_path), is_windows=True) is None


# --------------------------------------------------------------------------- #
# Owner-configured probe.json
# --------------------------------------------------------------------------- #

def test_configured_probe_reports_found_and_not_found_by_label(tmp_path):
    write_probe(tmp_path, json.dumps({"runtimes": [
        {"label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox"},
        {"label": SYNTHETIC_ENGINE, "executable": "synthetic-engine"},
    ]}))
    bin_dir = tmp_path / "bin"
    make_executable(bin_dir, "synthetic-chatbox.CMD")

    detection = probe.collect_runtime_detection(
        str(tmp_path), path=str(bin_dir), pathext=".EXE;.CMD", is_windows=True
    )
    assert detection["configured"] is True
    assert detection["status"] == "configured"
    assert detection["reason"] == "probe.json configured"
    assert detection["entries"] == [
        {"label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox", "found": True},
        {"label": SYNTHETIC_ENGINE, "executable": "synthetic-engine", "found": False},
    ]
    assert detection["message"] == f"{SYNTHETIC_LABEL}: found · {SYNTHETIC_ENGINE}: not found"


def test_configured_probe_accepts_top_level_list_and_exe_name(tmp_path):
    write_probe(tmp_path, json.dumps([
        {"label": "Synthetic Tool", "executable": "synthetic-tool"},
    ]))
    bin_dir = tmp_path / "bin"
    make_executable(bin_dir, "synthetic-tool.EXE")

    detection = probe.collect_runtime_detection(
        str(tmp_path), path=str(bin_dir),
        pathext=probe.WINDOWS_PATHEXT_DEFAULT, is_windows=True,
    )
    assert detection["configured"] is True
    assert detection["entries"] == [{
        "label": "Synthetic Tool", "executable": "synthetic-tool", "found": True,
    }]
    assert detection["message"] == "Synthetic Tool: found"


def test_configured_probe_reads_through_collect_machine(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    write_probe(tmp_path, json.dumps({"runtimes": [
        {"label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox"},
    ]}))
    snapshot = probe.collect_machine(str(tmp_path))
    detection = snapshot["runtime_detection"]
    assert detection["configured"] is True
    assert detection["entries"] == [{
        "label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox", "found": False,
    }]
    assert detection["message"] == f"{SYNTHETIC_LABEL}: not found"


@pytest.mark.parametrize(
    ("content", "reason_fragment"),
    [
        pytest.param(b"", "probe.json is empty", id="empty"),
        pytest.param(b"   \n", "probe.json is empty", id="whitespace"),
        pytest.param(b"{not json", "probe.json is not valid JSON", id="bad-json"),
        pytest.param(b'"just a string"', "probe.json needs a runtimes list", id="json-string"),
        pytest.param(b"{}", "probe.json needs a runtimes list", id="empty-object"),
        pytest.param(b'{"runtimes": "nope"}', "probe.json needs a runtimes list", id="runtimes-not-list"),
        pytest.param(b'{"runtimes": []}', "probe.json lists no runtimes", id="empty-runtimes"),
        pytest.param(b"[]", "probe.json lists no runtimes", id="empty-top-level-list"),
        pytest.param(b'{"runtimes": [123]}', "probe.json has an invalid entry", id="entry-not-object"),
        pytest.param(
            b'{"runtimes": [{"executable": "synthetic-x"}]}',
            "probe.json entries need a label", id="missing-label",
        ),
        pytest.param(
            b'{"runtimes": [{"label": "  ", "executable": "synthetic-x"}]}',
            "probe.json entries need a label", id="blank-label",
        ),
        pytest.param(
            b'{"runtimes": [{"label": "Synthetic X"}]}',
            "probe.json entries need an executable", id="missing-executable",
        ),
        pytest.param(
            b'{"runtimes": [{"label": "Synthetic X", "executable": "  "}]}',
            "probe.json entries need an executable", id="blank-executable",
        ),
        pytest.param(
            b'{"runtimes": [{"label": "Synthetic X", "executable": 42}]}',
            "probe.json entries need an executable", id="non-string-executable",
        ),
        pytest.param(b"\xff\xfe\x00", "probe.json is not valid UTF-8", id="bad-utf8"),
        pytest.param(
            b"x" * (probe.PROBE_MAX_BYTES + 1), "probe.json is too large", id="too-large",
        ),
    ],
)
def test_probe_fallback_cases_make_no_claim(tmp_path, content, reason_fragment):
    write_probe(tmp_path, content)
    detection = probe.collect_runtime_detection(str(tmp_path))
    assert detection["configured"] is False
    assert detection["status"] == "not_configured"
    assert detection["entries"] == []
    assert detection["reason"] == reason_fragment
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert f"({reason_fragment})" in detection["message"]
    assert RUNTIME_JSON_HINT in detection["message"]


def test_probe_directory_falls_back_to_unconfigured(tmp_path):
    (tmp_path / probe.PROBE_FILE).mkdir()
    detection = probe.collect_runtime_detection(str(tmp_path))
    assert detection["configured"] is False
    assert detection["entries"] == []
    assert detection["reason"] == "probe.json could not be read"
    assert UNCONFIGURED_HEADLINE in detection["message"]


# --------------------------------------------------------------------------- #
# Normalising a snapshot
# --------------------------------------------------------------------------- #

def test_runtime_detection_from_machine_falls_back_when_absent():
    detection = probe.runtime_detection_from_machine({"hostname": "TEST-BOX"})
    assert detection["configured"] is False
    assert detection["reason"] == "probe snapshot carried no runtime detection"
    assert detection["entries"] == []
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert probe.runtime_detection_from_machine(None)["reason"] == (
        "probe snapshot carried no runtime detection"
    )


def test_runtime_detection_from_machine_keeps_configured_entries():
    detection = probe.runtime_detection_from_machine(configured_machine())
    assert detection == {
        "configured": True,
        "status": "configured",
        "reason": "probe.json configured",
        "entries": [{
            "label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox", "found": True,
        }],
        "message": f"{SYNTHETIC_LABEL}: found",
    }


# --------------------------------------------------------------------------- #
# API: the server reads console/data/probe.json only when present
# --------------------------------------------------------------------------- #

@contextlib.contextmanager
def _default_server(data_dir):
    httpd = create_server(port=0, data_dir=str(data_dir), licence_verifier=licensed_verifier())
    host, port = httpd.server_address
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield f"http://{host}:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _json(url):
    with urllib.request.urlopen(url, timeout=20) as response:
        return response.status, json.loads(response.read())


def test_api_machine_uses_data_dir_probe_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    with _default_server(data_dir) as base:
        status, payload = _json(base + "/api/machine")
        assert status == 200
        detection = payload["machine"]["runtime_detection"]
        assert detection["configured"] is False
        assert detection["entries"] == []
        assert UNCONFIGURED_HEADLINE in detection["message"]
        assert RUNTIME_JSON_HINT in detection["message"]
        assert detection["reason"] == "probe.json not present"

        write_probe(data_dir, json.dumps({"runtimes": [
            {"label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox"},
        ]}))
        status, payload = _json(base + "/api/machine")
        assert status == 200
        detection = payload["machine"]["runtime_detection"]
        assert detection["configured"] is True
        assert detection["entries"] == [{
            "label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox", "found": False,
        }]
        assert detection["message"] == f"{SYNTHETIC_LABEL}: not found"


# --------------------------------------------------------------------------- #
# Records: carry no runtime claim that was not made
# --------------------------------------------------------------------------- #

def test_local_records_carry_unconfigured_runtime_detection(tmp_path, monkeypatch):
    monkeypatch.setenv(recordauth.KEY_ENV, "synthetic-runtime-test-key")
    data_dir = make_data_dir(tmp_path)
    snapshot = machine()

    check = localdata.check_record_payload(str(data_dir), "demo-7b", snapshot, 8000)
    detection = check["runtime_detection"]
    assert detection["configured"] is False
    assert detection["entries"] == []
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert "test fixture" in detection["message"]

    deployment = localdata.deployment_payload(
        str(data_dir), "demo-7b", "documents", snapshot, 8000
    )
    assert deployment["blocked"] is False
    assert deployment["runtime_detection"]["configured"] is False
    assert deployment["machine"]["runtime_detection"] == deployment["runtime_detection"]
    assert "test fixture" in deployment["runtime_detection"]["message"]

    assert check["authentication"]["status"] == "authenticated"
    assert recordauth.verify_record(
        json.loads(json.dumps(check)), str(data_dir)
    )["status"] == "match"
    assert deployment["authentication"]["status"] == "authenticated"
    assert recordauth.verify_record(
        json.loads(json.dumps(deployment)), str(data_dir)
    )["status"] == "match"

    edited = json.loads(json.dumps(check))
    edited["runtime_detection"]["message"] = f"{SYNTHETIC_LABEL}: found"
    assert recordauth.verify_record(edited, str(data_dir))["status"] == "mismatch"

    edited_deployment = json.loads(json.dumps(deployment))
    edited_deployment["runtime_detection"]["entries"].append({
        "label": SYNTHETIC_LABEL, "executable": "synthetic-chatbox", "found": True,
    })
    assert recordauth.verify_record(
        edited_deployment, str(data_dir)
    )["status"] == "mismatch"


def test_blocked_deployment_carries_runtime_detection(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="bad")
    blocked = localdata.deployment_payload(
        str(data_dir), "demo-7b", "documents", machine(), 8000
    )
    assert blocked["blocked"] is True
    assert blocked["runtime_detection"]["configured"] is False
    assert blocked["machine"]["runtime_detection"]["configured"] is False
    assert blocked["runtime_detection"]["entries"] == []


def test_configured_machine_label_reaches_local_and_fixture_records(tmp_path):
    configured = configured_machine()
    data_dir = make_data_dir(tmp_path)

    check = localdata.check_record_payload(
        str(data_dir), "demo-7b", configured, 8000
    )
    assert check["runtime_detection"]["configured"] is True
    assert check["runtime_detection"]["message"] == f"{SYNTHETIC_LABEL}: found"
    assert check["runtime_detection"]["entries"][0]["label"] == SYNTHETIC_LABEL

    deployment = localdata.deployment_payload(
        str(data_dir), "demo-7b", "documents", configured, 8000
    )
    assert deployment["runtime_detection"] == check["runtime_detection"]
    assert deployment["machine"]["runtime_detection"]["configured"] is True

    fixture_check = catalog.check_record(
        "kestrel-3.5-4b", machine=configured, context_tokens=8000
    )
    assert fixture_check["runtime_detection"]["message"] == f"{SYNTHETIC_LABEL}: found"

    fixture_deployment = catalog.deployment_record(
        "kestrel-3.5-4b", "documents", configured, 8000
    )
    assert fixture_deployment["runtime_detection"]["configured"] is True
    assert fixture_deployment["machine"]["runtime_detection"]["message"] == (
        f"{SYNTHETIC_LABEL}: found"
    )

    fixture_catalogue = catalog.catalogue("documents", configured, 8000)
    assert fixture_catalogue["machine"]["runtime_detection"]["message"] == (
        f"{SYNTHETIC_LABEL}: found"
    )


def test_machine_without_runtime_detection_is_unconfigured_everywhere():
    legacy = machine()
    legacy.pop("runtime_detection", None)

    summary = catalog.machine_summary(legacy)
    detection = summary["runtime_detection"]
    assert detection["configured"] is False
    assert detection["reason"] == "probe snapshot carried no runtime detection"
    assert detection["entries"] == []
    assert UNCONFIGURED_HEADLINE in detection["message"]
    assert RUNTIME_JSON_HINT in detection["message"]

    check = catalog.check_record(
        "kestrel-3.5-4b", machine=legacy, context_tokens=8000
    )
    assert check["runtime_detection"]["reason"] == (
        "probe snapshot carried no runtime detection"
    )
    assert check["runtime_detection"]["entries"] == []

    deployment = catalog.deployment_record(
        "kestrel-3.5-4b", "documents", legacy, 8000
    )
    assert deployment["runtime_detection"] == detection
    assert deployment["machine"]["runtime_detection"] == detection
