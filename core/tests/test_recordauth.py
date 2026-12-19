# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.5 tests: keyed authentication (HMAC-SHA256), not a public signature."""

from __future__ import annotations

import contextlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import catalog, localdata, recordauth, runtime_jobs
from tico_console.__main__ import main
from tico_console.server import create_server
from licence_testkit import licensed_verifier
from test_localdata import make_data_dir, machine, sha256, MODEL_BYTES

FILE_KEY = "owner-file-key-0123456789"
ENV_KEY = "owner-env-key-abcdefghij"
OTHER_KEY = "different-key-9876543210"


def write_key(data_dir, value=FILE_KEY):
    (data_dir / "record-key.txt").write_text(value + "\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def no_env_key(monkeypatch):
    monkeypatch.delenv(recordauth.KEY_ENV, raising=False)


@contextlib.contextmanager
def running_server(data_dir):
    httpd = create_server(port=0, probe_fn=machine, data_dir=str(data_dir), licence_verifier=licensed_verifier())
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


def http_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


# --------------------------------------------------------------------------- #
# Key resolution (never exposes the key)
# --------------------------------------------------------------------------- #

def test_key_source_prefers_env_then_file_and_hides_the_key(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)
    empty = recordauth.key_status(str(data_dir))
    assert empty["configured"] is False
    assert empty["source"] is None
    assert empty["key_file"] == "record-key.txt"
    assert empty["env_var"] == "TICO_CONSOLE_RECORD_KEY"
    assert "record-key.txt" in empty["reason"]
    assert "TICO_CONSOLE_RECORD_KEY" in empty["reason"]

    write_key(data_dir)
    state = recordauth.key_status(str(data_dir))
    assert state["configured"] is True
    assert state["source"] == "file"
    assert state["reason"] is None
    assert FILE_KEY not in json.dumps(state)

    monkeypatch.setenv(recordauth.KEY_ENV, ENV_KEY)
    state = recordauth.key_status(str(data_dir))
    assert state["configured"] is True
    assert state["source"] == "environment"
    assert ENV_KEY not in json.dumps(state)
    assert FILE_KEY not in json.dumps(state)


def test_short_or_empty_key_is_refused_with_reason(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)
    write_key(data_dir, "short")
    state = recordauth.key_status(str(data_dir))
    assert state["configured"] is False
    assert "too short" in state["reason"] and "short" not in state["reason"].replace("too short", "")

    write_key(data_dir, "   \n")
    state = recordauth.key_status(str(data_dir))
    assert state["configured"] is False
    assert "empty" in state["reason"]

    monkeypatch.setenv(recordauth.KEY_ENV, "abc")
    state = recordauth.key_status(str(data_dir))
    assert state["configured"] is False
    assert "too short" in state["reason"]
    assert "TICO_CONSOLE_RECORD_KEY" in state["reason"]


def test_canonical_json_normalises_whole_floats_and_drops_authentication():
    payload = {"b": [1.0, 2.5, 3], "a": 20.0, "c": True, "d": None}
    assert recordauth.canonical_json(payload) == '{"a":20,"b":[1,2.5,3],"c":true,"d":null}'
    record = {"id": "R-1", "value": 20.0, "authentication": {"tag": "ignored"}}
    assert recordauth.record_content(record) == {"id": "R-1", "value": 20.0}
    # A JSON round-trip through a browser turns 20.0 into 20 — the tag still matches.
    assert recordauth.canonical_json({"value": 20.0}) == recordauth.canonical_json({"value": 20})


# --------------------------------------------------------------------------- #
# Applying and verifying tags
# --------------------------------------------------------------------------- #

def test_apply_without_key_stays_unauthenticated_and_says_why(tmp_path):
    data_dir = make_data_dir(tmp_path)
    record = recordauth.apply_authentication({"id": "CR-1", "value": 20.0}, str(data_dir), "check")
    block = record["authentication"]
    assert block["scheme"] == "HMAC-SHA256"
    assert block["status"] == "unauthenticated"
    assert block["tag"] is None
    assert block["record_kind"] == "check"
    assert block["reason_code"] == "no_key"
    assert "UNAUTHENTICATED" in block["reason"]
    assert "HMAC-SHA256" in block["label"] and "not a public signature" in block["label"]
    assert "anyone holding the" in block["note"].lower()
    assert record["id"] == "CR-1"


def test_apply_with_key_and_verify_reports_match(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_key(data_dir)
    record = recordauth.apply_authentication(
        {"id": "CR-LOCAL-demo-7b", "score": 0.25, "nested": {"n": 3.0}}, str(data_dir), "check"
    )
    block = record["authentication"]
    assert block["status"] == "authenticated"
    assert block["key_source"] == "file"
    assert len(block["tag"]) == 64 and int(block["tag"], 16) >= 0
    assert FILE_KEY not in json.dumps(record)

    result = recordauth.verify_record(record, str(data_dir))
    assert result["ok"] is True
    assert result["status"] == "match"
    assert result["match"] is True
    assert result["scheme"] == "HMAC-SHA256"
    assert result["record_kind"] == "check"
    assert result["record_id"] == "CR-LOCAL-demo-7b"
    assert result["computed_tag"] == block["tag"]
    assert result["expected_tag"] == block["tag"]
    assert result["key_source"] == "file"
    assert result["reason"] is None

    # Browser JSON round-trip (20.0 -> 20) must not break the tag.
    roundtripped = json.loads(json.dumps(record))
    assert recordauth.verify_record(roundtripped, str(data_dir))["status"] == "match"


def test_verify_detects_hand_edit_tag_edit_and_wrong_key(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)
    write_key(data_dir)
    record = recordauth.apply_authentication({"id": "CR-1", "sha256": "a" * 64}, str(data_dir), "check")

    edited = json.loads(json.dumps(record))
    edited["sha256"] = "b" * 64
    result = recordauth.verify_record(edited, str(data_dir))
    assert result["status"] == "mismatch"
    assert result["match"] is False
    assert result["ok"] is True
    assert result["computed_tag"] != result["expected_tag"]
    assert "edited after it was authenticated" in result["reason"]

    retagged = json.loads(json.dumps(record))
    retagged["authentication"]["tag"] = "0" * 64
    assert recordauth.verify_record(retagged, str(data_dir))["status"] == "mismatch"

    monkeypatch.setenv(recordauth.KEY_ENV, OTHER_KEY)
    wrong_key = recordauth.verify_record(record, str(data_dir))
    assert wrong_key["status"] == "mismatch"
    assert wrong_key["key_source"] == "environment"
    assert OTHER_KEY not in json.dumps(wrong_key)

    # Re-authenticating the edited record with the other key verifies under that key only.
    reissued = recordauth.apply_authentication(edited, str(data_dir), "check")
    assert recordauth.verify_record(reissued, str(data_dir))["status"] == "match"
    monkeypatch.delenv(recordauth.KEY_ENV, raising=False)
    assert recordauth.verify_record(reissued, str(data_dir))["status"] == "mismatch"


def test_verify_unauthenticated_cases_and_bad_input(tmp_path):
    data_dir = make_data_dir(tmp_path)
    sample = {"id": "CR-SAMPLE", "authentication": recordauth.sample_authentication("check")}
    result = recordauth.verify_record(sample, str(data_dir))
    assert result["status"] == "unauthenticated"
    assert result["match"] is False
    assert "fixture" in result["reason"]

    # Authenticated elsewhere, but no key configured here -> cannot verify.
    write_key(data_dir)
    record = recordauth.apply_authentication({"id": "CR-1"}, str(data_dir), "check")
    (data_dir / "record-key.txt").unlink()
    result = recordauth.verify_record(record, str(data_dir))
    assert result["status"] == "unauthenticated"
    assert "No record key configured" in result["reason"]
    assert result["expected_tag"] == record["authentication"]["tag"]

    bad = recordauth.verify_record("not-a-record", str(data_dir))
    assert bad["ok"] is False
    assert bad["error_code"] == "bad_request"
    assert "JSON object" in bad["error"]


# --------------------------------------------------------------------------- #
# Records carry the authentication block
# --------------------------------------------------------------------------- #

def test_check_and_deployment_records_authenticate_when_key_is_configured(tmp_path):
    data_dir = make_data_dir(tmp_path)
    check = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    assert check["authentication"]["status"] == "unauthenticated"
    assert check["authentication"]["reason_code"] == "no_key"
    assert check["authentication"]["record_kind"] == "check"
    deployment = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert deployment["authentication"]["status"] == "unauthenticated"
    assert deployment["authentication"]["record_kind"] == "deployment"
    assert deployment["unsigned"] is True
    assert "HMAC-SHA256" in deployment["signature"]["note"]
    assert "not a public signature" in deployment["signature"]["note"]

    write_key(data_dir)
    check = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    assert check["authentication"]["status"] == "authenticated"
    assert check["authentication"]["tag"]
    assert FILE_KEY not in json.dumps(check)
    check_verify = recordauth.verify_record(json.loads(json.dumps(check)), str(data_dir))
    assert check_verify["status"] == "match"
    assert check_verify["record_kind"] == "check"
    assert check_verify["record_id"] == check["id"]

    deployment = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert deployment["authentication"]["status"] == "authenticated"
    assert deployment["authentication"]["key_source"] == "file"
    assert FILE_KEY not in json.dumps(deployment)
    deployment_verify = recordauth.verify_record(json.loads(json.dumps(deployment)), str(data_dir))
    assert deployment_verify["status"] == "match"
    assert deployment_verify["record_kind"] == "deployment"
    assert deployment_verify["record_id"] == deployment["record_id"]

    # Hand-editing the saved JSON is detected.
    tampered = json.loads(json.dumps(deployment))
    tampered["measured"]["decode_tps"] = 999.9
    assert recordauth.verify_record(tampered, str(data_dir))["status"] == "mismatch"


def test_env_key_authenticates_and_file_key_is_not_needed(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path)
    monkeypatch.setenv(recordauth.KEY_ENV, ENV_KEY)
    check = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    assert check["authentication"]["status"] == "authenticated"
    assert check["authentication"]["key_source"] == "environment"
    assert ENV_KEY not in json.dumps(check)
    assert recordauth.verify_record(check, str(data_dir))["status"] == "match"


def test_blocked_deployment_record_carries_no_tag(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="bad")
    write_key(data_dir)
    blocked = localdata.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert blocked["blocked"] is True
    assert "authentication" not in blocked


def test_fixture_records_are_always_unauthenticated_samples(monkeypatch):
    monkeypatch.setenv(recordauth.KEY_ENV, ENV_KEY)
    check = catalog.check_record("kestrel-4-35b-a3b", machine=machine())
    block = check["authentication"]
    assert block["status"] == "unauthenticated"
    assert block["tag"] is None
    assert block["reason_code"] == "sample"
    assert "fixture records are never authenticated" in block["reason"]
    deployment = catalog.deployment_record("kestrel-4-35b-a3b", "documents", machine())
    block = deployment["authentication"]
    assert block["status"] == "unauthenticated"
    assert block["tag"] is None
    assert block["record_kind"] == "deployment"
    assert recordauth.verify_record(check, localdata.default_data_dir())["status"] == "unauthenticated"


# --------------------------------------------------------------------------- #
# Server route + CLI
# --------------------------------------------------------------------------- #

def test_server_verify_record_route(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_key(data_dir)
    record = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    with running_server(data_dir) as base:
        status, payload = http_json(base + "/api/verify-record", "POST", {"record": record})
        assert status == 200
        assert payload["status"] == "match" and payload["match"] is True

        # The record may also be posted directly as the body.
        status, payload = http_json(base + "/api/verify-record", "POST", record)
        assert status == 200 and payload["status"] == "match"

        tampered = json.loads(json.dumps(record))
        tampered["sha256"] = "f" * 64
        status, payload = http_json(base + "/api/verify-record", "POST", {"record": tampered})
        assert status == 200
        assert payload["status"] == "mismatch" and payload["match"] is False
        assert "edited after it was authenticated" in payload["reason"]

        status, payload = http_json(base + "/api/verify-record", "POST", {"record": "not-an-object"})
        assert status == 400 and payload["error_code"] == "bad_request"

        sample = {"id": "CR-SAMPLE", "authentication": recordauth.sample_authentication("check")}
        status, payload = http_json(base + "/api/verify-record", "POST", {"record": sample})
        assert status == 200
        assert payload["status"] == "unauthenticated" and payload["match"] is False


def test_server_verify_record_in_fixture_mode_is_labelled(tmp_path):
    empty = tmp_path / "empty-data"
    empty.mkdir()
    with running_server(empty) as base:
        status, payload = http_json(base + "/api/verify-record", "POST", {"record": {"id": "x"}})
        assert status == 409
        assert payload["sample"] is True
        assert payload["data_source"] == "fixture"
        assert payload["error_code"] == "fixture_mode"


def test_cli_verify_record_exit_codes_and_never_prints_key(tmp_path, capsys):
    data_dir = make_data_dir(tmp_path)
    write_key(data_dir)
    record = localdata.check_record_payload(str(data_dir), "demo-7b", machine(), 8000)
    saved = tmp_path / "check-record.json"
    saved.write_text(json.dumps(record), encoding="utf-8")

    code = main(["--verify-record", str(saved), "--data-dir", str(data_dir)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Keyed authentication (HMAC-SHA256), not a public signature" in out
    assert "MATCH" in out
    assert "CR-LOCAL-demo-7b" in out
    assert FILE_KEY not in out

    tampered = json.loads(json.dumps(record))
    tampered["tags"] = ["EDITED"]
    saved.write_text(json.dumps(tampered), encoding="utf-8")
    code = main(["--verify-record", str(saved), "--data-dir", str(data_dir)])
    out = capsys.readouterr().out
    assert code == 2
    assert "MISMATCH" in out
    assert FILE_KEY not in out

    (data_dir / "record-key.txt").unlink()
    code = main(["--verify-record", str(saved), "--data-dir", str(data_dir)])
    out = capsys.readouterr().out
    assert code == 1
    assert "UNAUTHENTICATED" in out

    assert main(["--verify-record", str(tmp_path / "missing.json"), "--data-dir", str(data_dir)]) == 2
    assert "Could not read" in capsys.readouterr().out

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["--verify-record", str(bad), "--data-dir", str(data_dir)]) == 2
    assert "Invalid JSON" in capsys.readouterr().out

    not_object = tmp_path / "list.json"
    not_object.write_text("[1, 2, 3]", encoding="utf-8")
    assert main(["--verify-record", str(not_object), "--data-dir", str(data_dir)]) == 2
    assert "Verify failed" in capsys.readouterr().out
