# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.6.1 tests: container scope detection, assessment copy, API and records."""

from __future__ import annotations

import contextlib
import json
import threading
import urllib.request

import pytest

from tico_console import localdata, probe, recordauth
from tico_console.assess import assess
from tico_console.server import create_server
from licence_testkit import licensed_verifier
from test_localdata import machine, make_data_dir


def container_scope():
    return probe.detect_scope(
        env={probe.SCOPE_ENV: "container"},
        path_exists=lambda path: False,
        read_text=lambda path: "",
    )


def container_machine(**overrides):
    snapshot = {**machine(), "scope": container_scope()}
    snapshot.update(overrides)
    return snapshot


@contextlib.contextmanager
def _server(probe_snapshot, data_dir):
    httpd = create_server(port=0, probe_fn=lambda: probe_snapshot, data_dir=str(data_dir), licence_verifier=licensed_verifier())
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


# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #

def test_detect_scope_returns_host_when_no_marker():
    scope = probe.detect_scope(
        env={}, path_exists=lambda path: False, read_text=lambda path: ""
    )
    assert scope == {
        "kind": "host",
        "label": "Host",
        "in_container": False,
        "reason": "no container marker found",
        "warning": "",
    }


@pytest.mark.parametrize("marker", ["/.dockerenv", "/run/.containerenv"])
def test_detect_scope_container_marker_file(marker):
    scope = probe.detect_scope(
        env={},
        path_exists=lambda path: path == marker,
        read_text=lambda path: "",
    )
    assert scope["kind"] == "container"
    assert scope["in_container"] is True
    assert scope["reason"] == "container marker: " + marker
    assert scope["warning"] == probe.CONTAINER_SCOPE_WARNING


def test_detect_scope_cgroup_marker_names_file_without_identity():
    def read_text(path):
        if path == "/proc/1/cgroup":
            return "12:pids:/kubepods.slice/kubepods-burstable.slice/abcd1234\n0::/\n"
        return ""

    scope = probe.detect_scope(
        env={}, path_exists=lambda path: False, read_text=read_text
    )
    assert scope["kind"] == "container"
    assert scope["reason"] == "container marker: /proc/1/cgroup"
    assert "abcd1234" not in scope["reason"]
    assert "kubepods" not in scope["reason"]

    def read_self(path):
        return "0::/docker/xyz987\n" if path == "/proc/self/cgroup" else ""

    scope = probe.detect_scope(
        env={}, path_exists=lambda path: False, read_text=read_self
    )
    assert scope["kind"] == "container"
    assert scope["reason"] == "container marker: /proc/self/cgroup"
    assert "xyz987" not in scope["reason"]


def test_detect_scope_override_forces_container_and_host():
    forced = probe.detect_scope(
        env={probe.SCOPE_ENV: "container"},
        path_exists=lambda path: False,
        read_text=lambda path: "",
    )
    assert forced["kind"] == "container"
    assert "environment override" in forced["reason"]

    suppressed = probe.detect_scope(
        env={probe.SCOPE_ENV: "host"},
        path_exists=lambda path: True,
        read_text=lambda path: "0::/docker/xyz987\n",
    )
    assert suppressed["kind"] == "host"
    assert suppressed["warning"] == ""
    assert "environment override" in suppressed["reason"]


def test_collect_machine_exposes_scope(monkeypatch):
    monkeypatch.setenv(probe.SCOPE_ENV, "container")
    snapshot = probe.collect_machine()
    assert snapshot["scope"]["kind"] == "container"
    assert snapshot["scope"]["warning"] == probe.CONTAINER_SCOPE_WARNING
    monkeypatch.setenv(probe.SCOPE_ENV, "host")
    snapshot = probe.collect_machine()
    assert snapshot["scope"]["kind"] == "host"
    assert snapshot["scope"]["warning"] == ""


# --------------------------------------------------------------------------- #
# Readiness copy
# --------------------------------------------------------------------------- #

def test_assess_container_scope_marks_verdict_and_advice_container_only():
    result = assess(container_machine(gpus=[], memory_gb=32.0))
    assert result["scope"]["kind"] == "container"
    assert result["scope_warning"] == probe.CONTAINER_SCOPE_WARNING
    assert result["label"] == "PARTIAL · CONTAINER ONLY"
    assert "container only" in result["headline"].lower()
    assert "host" in result["headline"].lower()
    assert "This machine" not in result["headline"]
    assert all("container only" in line["value"].lower() for line in result["lines"])
    assert not any("upgrade" in line["key"].lower() for line in result["lines"])
    joined = " ".join(line["value"] for line in result["lines"])
    assert "8 GB+ VRAM makes this dramatically faster" not in joined
    assert all("container view" in tile["label"] for tile in result["tiles"])
    assert "container only" in result["basis"].lower()


def test_assess_host_scope_is_unchanged():
    result = assess(machine())
    assert result["scope"]["kind"] == "host"
    assert result["scope_warning"] == ""
    assert result["label"] == "READY"
    assert "container" not in result["headline"].lower()
    assert not any("container" in line["value"].lower() for line in result["lines"])
    assert all("container" not in tile["label"] for tile in result["tiles"])


# --------------------------------------------------------------------------- #
# API and records
# --------------------------------------------------------------------------- #

def test_api_machine_and_records_report_container_scope(tmp_path):
    container = container_machine()
    with _server(container, tmp_path) as base:
        status, payload = _json(base + "/api/machine")
        assert status == 200
        assert payload["scope"]["kind"] == "container"
        assert payload["machine"]["scope"]["kind"] == "container"
        assert payload["assessment"]["scope"]["kind"] == "container"
        assert "CONTAINER ONLY" in payload["assessment"]["label"]
        assert "container" in payload["notice"].lower()
        assert "host" in payload["notice"].lower()
        assert payload["scope"]["warning"] == probe.CONTAINER_SCOPE_WARNING

        status, record = _json(base + "/api/check-record?model=kestrel-3.5-4b&context=8000")
        assert status == 200
        assert record["probe_scope"]["kind"] == "container"
        assert record["scope_warning"] == probe.CONTAINER_SCOPE_WARNING

        status, record = _json(
            base + "/api/deployment?model=kestrel-3.5-4b&need=documents&context=8000"
        )
        assert status == 200
        assert record["probe_scope"]["kind"] == "container"
        assert record["scope_warning"] == probe.CONTAINER_SCOPE_WARNING
        assert record["machine"]["scope_kind"] == "container"


def test_local_records_and_authentication_cover_probe_scope(tmp_path, monkeypatch):
    monkeypatch.setenv(recordauth.KEY_ENV, "synthetic-container-test-key")
    data_dir = make_data_dir(tmp_path)
    container = container_machine()

    check = localdata.check_record_payload(str(data_dir), "demo-7b", container, 8000)
    assert check["probe_scope"]["kind"] == "container"
    assert check["scope_warning"] == probe.CONTAINER_SCOPE_WARNING
    assert check["authentication"]["status"] == "authenticated"
    assert recordauth.verify_record(json.loads(json.dumps(check)), str(data_dir))["status"] == "match"

    deployment = localdata.deployment_payload(
        str(data_dir), "demo-7b", "documents", container, 8000
    )
    assert deployment["probe_scope"]["kind"] == "container"
    assert deployment["scope_warning"] == probe.CONTAINER_SCOPE_WARNING
    assert deployment["machine"]["scope_kind"] == "container"
    assert deployment["authentication"]["status"] == "authenticated"
    assert recordauth.verify_record(
        json.loads(json.dumps(deployment)), str(data_dir)
    )["status"] == "match"

    edited_scope = json.loads(json.dumps(check))
    edited_scope["probe_scope"]["kind"] = "host"
    assert recordauth.verify_record(edited_scope, str(data_dir))["status"] == "mismatch"

    edited_warning = json.loads(json.dumps(check))
    edited_warning["scope_warning"] = ""
    assert recordauth.verify_record(edited_warning, str(data_dir))["status"] == "mismatch"

    host_check = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    assert host_check["probe_scope"]["kind"] == "host"
    assert host_check["scope_warning"] == ""
