# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import contextlib
import hashlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import localdata, probe
from tico_console.server import create_server
from licence_testkit import licensed_verifier

MODEL_BYTES = b"GGUF\x03\x00\x00\x00" + b"synthetic local test weights payload " * 64
TAMPERED_BYTES = b"GGUF\x03\x00\x00\x00" + b"X" * (len(MODEL_BYTES) - 8)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        "runtime_detection": probe.runtime_detection_not_configured("test fixture"),
        "os_updates": {
            "supported": True,
            "state": "pending",
            "state_label": "PENDING",
            "count": 2,
            "summary": "2 security updates pending",
            "source": "apt",
            "reason": None,
            "packages": ["pkg-example-a", "pkg-example-b"],
            "list_command": "apt list --upgradable",
            "install_command": "sudo apt-get update && sudo apt-get upgrade",
            "read_only": True,
            "checked_at": "2026-12-18T13:00:00-05:00",
            "sample": False,
        },
        "elevated": False,
    }


def make_data_dir(tmp_path, *, pin="good", pin_size=None,
                  model_bytes=MODEL_BYTES, write_pins=True, model_licence="Apache-2.0"):
    data_dir = tmp_path / "data"
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "demo-7b.gguf").write_bytes(model_bytes)
    (data_dir / "models" / "tampered.gguf").write_bytes(TAMPERED_BYTES)
    catalogue = {
        "version": 1,
        "models": [{
            "id": "demo-7b",
            "name": "Demo Local 7B",
            "quant": "Q4_K_M",
            "size_gb": 2.0,
            "params_b": 7.0,
            "active_b": 7.0,
            "architecture": "dense",
            "fit_mode": "gpu_only",
            "kv_gb_per_1k": 0.05,
            "licence": model_licence,
            "licence_note": "Synthetic test fixture licence note",
            "file": "models/demo-7b.gguf",
            "needs": ["chat", "documents"],
            "ref_decode_tps": 60.0,
            "ref_vram_gb": 12.0,
        }],
    }
    (data_dir / "catalogue.json").write_text(json.dumps(catalogue), encoding="utf-8")
    if write_pins:
        if pin == "good":
            entry = {"sha256": sha256(MODEL_BYTES)}
            if pin_size is not None:
                entry["size_bytes"] = pin_size
            else:
                entry["size_bytes"] = len(model_bytes)
        elif pin == "bad":
            entry = {"sha256": "0" * 64, "size_bytes": len(model_bytes)}
        elif pin == "none":
            entry = None
        else:
            raise ValueError(pin)
        pins = {"version": 1, "pins": {"demo-7b": entry} if entry else {}}
        (data_dir / "pins.json").write_text(json.dumps(pins), encoding="utf-8")
    return data_dir


# --------------------------------------------------------------------------- #
# Data-directory resolution + loading
# --------------------------------------------------------------------------- #

def test_default_data_dir_is_console_data():
    path = localdata.default_data_dir()
    assert path.endswith("data")
    assert path.replace("\\", "/").endswith("console/data")


def test_resolve_data_dir_prefers_explicit_then_env(monkeypatch, tmp_path):
    monkeypatch.delenv(localdata.DATA_DIR_ENV, raising=False)
    assert localdata.resolve_data_dir(None) == localdata.default_data_dir()
    assert localdata.resolve_data_dir(str(tmp_path)) == str(tmp_path)
    monkeypatch.setenv(localdata.DATA_DIR_ENV, str(tmp_path))
    assert localdata.resolve_data_dir(None) == str(tmp_path)


def test_is_local_mode(tmp_path):
    assert localdata.is_local_mode(str(tmp_path)) is False
    assert localdata.is_local_mode(None) is False
    make_data_dir(tmp_path)
    assert localdata.is_local_mode(str(tmp_path / "data")) is True


def test_load_catalogue_missing_and_valid(tmp_path):
    missing, error = localdata.load_catalogue(str(tmp_path))
    assert missing is None and error is None
    data_dir = make_data_dir(tmp_path)
    models, error = localdata.load_catalogue(str(data_dir))
    assert error is None and len(models) == 1
    model = models[0]
    assert model["id"] == "demo-7b"
    assert model["sample"] is False
    assert model["file"] == "models/demo-7b.gguf"


def test_load_catalogue_reports_invalid_json(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "catalogue.json").write_text("{not json", encoding="utf-8")
    models, error = localdata.load_catalogue(str(data_dir))
    assert models == [] and "invalid JSON" in error


def test_load_pins(tmp_path):
    pins, error = localdata.load_pins(str(tmp_path))
    assert pins is None and error is None
    assert not hasattr(localdata, "load_feed")
    assert not hasattr(localdata, "feed_payload")
    data_dir = make_data_dir(tmp_path)
    pins, error = localdata.load_pins(str(data_dir))
    assert error is None
    assert pins["demo-7b"]["sha256"] == sha256(MODEL_BYTES)
    assert pins["demo-7b"]["size_bytes"] == len(MODEL_BYTES)


# --------------------------------------------------------------------------- #
# File inspection
# --------------------------------------------------------------------------- #

def test_hash_and_size_matches_hashlib(tmp_path):
    path = tmp_path / "file.bin"
    path.write_bytes(MODEL_BYTES)
    digest, size = localdata.hash_and_size(str(path), chunk_size=7)
    assert digest == sha256(MODEL_BYTES)
    assert size == len(MODEL_BYTES)


def test_detect_format_accepts_gguf_only(tmp_path):
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(MODEL_BYTES)
    assert localdata.detect_format(str(gguf)) == {
        "format": "GGUF",
        "format_detail": "GGUF — weights only, no executable code",
        "weights_only": True,
    }
    zip_file = tmp_path / "model.gguf"
    zip_file.write_bytes(b"PK\x03\x04" + b"x" * 32)
    assert localdata.detect_format(str(zip_file))["format"] == "ZIP archive"
    assert localdata.detect_format(str(zip_file))["weights_only"] is False
    pickle_file = tmp_path / "model.bin"
    pickle_file.write_bytes(b"\x80\x04" + b"x" * 16)
    assert localdata.detect_format(str(pickle_file))["format"] == "Pickle"
    pe_file = tmp_path / "model.gguf"
    pe_file.write_bytes(b"MZ" + b"x" * 32)
    assert localdata.detect_format(str(pe_file))["format"] == "PE executable"
    elf_file = tmp_path / "model.gguf"
    elf_file.write_bytes(b"\x7fELF" + b"x" * 32)
    assert localdata.detect_format(str(elf_file))["format"] == "ELF executable"
    unknown = tmp_path / "model.gguf"
    unknown.write_bytes(b"plain text")
    assert localdata.detect_format(str(unknown))["weights_only"] is False


def test_verify_model_accepts_matching_pin(tmp_path):
    data_dir = make_data_dir(tmp_path)
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins)
    assert ver["verified"] is True
    assert ver["status"] == "verified"
    assert ver["status_label"] == "✓ VERIFIED — SHA-256 MATCHES THE PIN"
    assert ver["sha256"] == sha256(MODEL_BYTES)
    assert ver["expected_sha256"] == sha256(MODEL_BYTES)
    assert ver["size_bytes"] == len(MODEL_BYTES)
    assert ver["format"] == "GGUF" and ver["format_ok"] is True
    assert ver["licence"] == "Apache-2.0"
    assert ver["reason"] is None
    assert ver["checks_total"] == 6 and ver["checks_passed"] == 6
    assert all(check["passed"] for check in ver["checks"])
    assert ver["display_path"] == "models/demo-7b.gguf"


def test_verify_model_refuses_hash_mismatch(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="bad")
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins)
    assert ver["verified"] is False
    assert ver["status"] == "refused"
    assert ver["status_label"] == "✕ REFUSED — SHA-256 DOES NOT MATCH PIN"
    assert "does not match the pinned SHA-256" in ver["reason"]
    assert sha256(MODEL_BYTES) in ver["reason"]
    failed = [check["label"] for check in ver["checks"] if not check["passed"]]
    assert failed == ["SHA-256"]


def test_verify_model_refuses_missing_pin(tmp_path):
    data_dir = make_data_dir(tmp_path, write_pins=False)
    models, _ = localdata.load_catalogue(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], None)
    assert ver["verified"] is False
    assert ver["status_label"] == "✕ REFUSED — NO PIN RECORDED"
    assert "no expected-hash pin" in ver["reason"]


def test_verify_model_refuses_size_mismatch(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="good", pin_size=len(MODEL_BYTES) + 1)
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins)
    assert ver["verified"] is False
    assert ver["hash_ok"] is True
    assert ver["size_ok"] is False
    assert ver["status_label"] == "✕ REFUSED — SIZE DOES NOT MATCH PIN"


def test_verify_model_refuses_wrong_format(tmp_path):
    data_dir = make_data_dir(tmp_path)
    bad = data_dir / "models" / "archive.gguf"
    bad.write_bytes(b"PK\x03\x04" + b"x" * 64)
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins, file_arg="models/archive.gguf")
    assert ver["verified"] is False
    assert ver["status_label"] == "✕ REFUSED — FORMAT NOT ACCEPTED"


def test_verify_model_missing_file(tmp_path):
    data_dir = make_data_dir(tmp_path)
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins, file_arg="models/nope.gguf")
    assert ver["verified"] is False
    assert ver["status"] == "missing"
    assert ver["status_label"] == "✕ NOT VERIFIED — FILE NOT FOUND"
    assert ver["sha256"] is None


def test_verify_model_accepts_a_pointed_absolute_file(tmp_path):
    data_dir = make_data_dir(tmp_path)
    elsewhere = tmp_path / "external.gguf"
    elsewhere.write_bytes(MODEL_BYTES)
    models, _ = localdata.load_catalogue(str(data_dir))
    pins, _ = localdata.load_pins(str(data_dir))
    ver = localdata.verify_model(str(data_dir), models[0], pins, file_arg=str(elsewhere))
    assert ver["verified"] is True
    assert ver["display_path"] == str(elsewhere)


# --------------------------------------------------------------------------- #
# Local screen payloads
# --------------------------------------------------------------------------- #

def test_catalogue_payload_local(tmp_path):
    data_dir = make_data_dir(tmp_path)
    payload = localdata.catalogue_payload(str(data_dir), "documents", machine(), 8000)
    assert payload["sample"] is False
    assert payload["data_source"] == "local"
    assert payload["mode"] == "local"
    assert payload["config_error"] is None
    assert payload["counts"] == {"total": 1, "fits": 1, "partial": 0, "wont_fit": 0, "runnable": 1}
    row = payload["models"][0]
    assert row["sample"] is False
    assert row["fit"]["sample"] is False
    assert row["verified"] == "pin recorded"
    assert row["fit"]["verdict"] == "fits"


def test_check_record_payload_local_verified(tmp_path):
    data_dir = make_data_dir(tmp_path)
    record = localdata.check_record_payload(
        str(data_dir), "demo-7b", machine(), 8000
    )
    assert record["sample"] is False
    assert record["data_source"] == "local"
    assert record["status"] == "verified"
    assert record["verified"] is True
    assert record["install_allowed"] is True
    assert record["refusal_reason"] is None
    assert record["sha256"] == sha256(MODEL_BYTES)
    assert record["expected_sha256"] == sha256(MODEL_BYTES)
    assert record["licence"].startswith("Apache-2.0")
    assert record["run_mode"] == "Fully on the GPU"
    assert record["refused"] == []
    assert record["checked_at"]
    assert "checked_at_label" in record
    assert record["os_updates"]["state"] == "pending"
    assert record["os_updates"]["count"] == 2
    assert record["os_updates"]["summary"] == "2 security updates pending"


def test_check_record_payload_local_refused(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="bad")
    record = localdata.check_record_payload(
        str(data_dir), "demo-7b", machine(), 8000
    )
    assert record["status"] == "refused"
    assert record["verified"] is False
    assert record["install_allowed"] is False
    assert "does not match" in record["refusal_reason"]
    assert record["refused"] and "SHA-256" in record["refused"][0]["title"]


def test_check_record_payload_unknown_model(tmp_path):
    data_dir = make_data_dir(tmp_path)
    assert localdata.check_record_payload(str(data_dir), "nope", machine(), 8000) is None
    assert localdata.check_record_payload(str(data_dir), None, machine(), 8000) is None


def test_install_payload_awaits_file_then_verifies(tmp_path):
    data_dir = make_data_dir(tmp_path)
    waiting = localdata.install_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert waiting["awaiting_file"] is True
    assert waiting["install_allowed"] is False
    assert waiting["data_source"] == "local"
    assert "nothing is downloaded" in waiting["install_note"].lower()

    verified = localdata.install_payload(
        str(data_dir), "demo-7b", "documents", machine(), 8000, file_arg="models/demo-7b.gguf"
    )
    assert verified["awaiting_file"] is False
    assert verified["install_allowed"] is True
    assert verified["refusal_reason"] is None
    assert verified["verification"]["sha256"] == sha256(MODEL_BYTES)
    assert all(step["passed"] is True for step in verified["steps"])
    assert verified["test_questions"] == []


def test_install_payload_refuses_mismatch(tmp_path):
    data_dir = make_data_dir(tmp_path)
    refused = localdata.install_payload(
        str(data_dir), "demo-7b", "documents", machine(), 8000, file_arg="models/tampered.gguf"
    )
    assert refused["awaiting_file"] is False
    assert refused["install_allowed"] is False
    assert "does not match" in refused["refusal_reason"]
    assert refused["steps"][-1]["passed"] is False
    assert "REFUSED" in refused["steps"][-1]["label"]
    assert refused["verification"]["verified"] is False


def test_deployment_payload_blocked_until_verified(tmp_path):
    data_dir = make_data_dir(tmp_path, pin="bad")
    blocked = localdata.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert blocked["blocked"] is True
    assert blocked["verified"] is False
    assert blocked["record_id"] is None
    assert "does not match" in blocked["blocked_reason"]
    assert blocked["sample"] is False
    assert blocked["os_updates"]["summary"] == "2 security updates pending"


def test_deployment_payload_is_unsigned_and_uses_real_state(tmp_path):
    data_dir = make_data_dir(tmp_path)
    data = localdata.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert data["blocked"] is False
    assert data["verified"] is True
    assert data["unsigned"] is True
    assert data["signature"]["signed"] is False
    assert "unsigned" in data["signature"]["note"].lower()
    assert data["sample"] is False
    assert data["data_source"] == "local"
    assert data["model"]["sha256"] == sha256(MODEL_BYTES)
    assert data["model"]["expected_sha256"] == sha256(MODEL_BYTES)
    assert data["model"]["size_bytes"] == len(MODEL_BYTES)
    assert data["record_id"].startswith("DR-LOCAL-")
    assert data["checks_label"].startswith("6 of 6 checks passed")
    assert data["measured"]["measured"] is False
    assert data["measured"]["decode_tps"] is None
    assert data["acceptance"]["status"] == "not_run"
    assert data["acceptance"]["questions"] == []
    assert data["package"]["edition"] == "Enterprise"
    assert data["package"]["expires"] is None
    assert data["package"]["sample"] is False
    assert "plan" not in data and "renewal_items" not in data and "stop_note" not in data
    assert data["next_check"] is None
    assert "unsigned" in data["accepted_by"].lower()
    assert data["os_updates"]["state"] == "pending"
    assert data["os_updates"]["count"] == 2
    assert data["os_updates"]["packages"] == ["pkg-example-a", "pkg-example-b"]
    assert data["machine"]["gpu_name"] == "RenderGPU RX 4070 SUPER"
    assert "checked_at" not in data  # timestamps live on the verification/record text


def test_deployment_payload_with_tampered_file_is_blocked(tmp_path):
    data_dir = make_data_dir(tmp_path)
    data = localdata.deployment_payload(
        str(data_dir), "demo-7b", "documents", machine(), 8000, file_arg="models/tampered.gguf"
    )
    assert data["blocked"] is True
    assert "does not match" in data["blocked_reason"]


def test_home_payload_without_watch_shows_explicit_state(tmp_path):
    data_dir = make_data_dir(tmp_path)
    home = localdata.home_payload(str(data_dir), None, machine(), 8000, "documents")
    assert home["sample"] is False
    assert home["data_source"] == "local"
    assert home["items"] == []
    assert home["empty_state"]["title"] == "No watch result yet"
    assert "Check now" in home["empty_state"]["body"]
    assert home["installed"]["model_id"] == "demo-7b"
    assert home["installed"]["state"].startswith("verified on disk")
    assert home["stats"][2]["label"] == "Network checks"
    assert home["stats"][2]["value"].startswith("Off")
    assert "nothing leaves this machine" in home["stats"][2]["sub"]
    assert home["stats"][3]["label"] == "Package"
    assert "Enterprise" in home["stats"][3]["value"]
    assert "Nothing expires" in home["stats"][3]["sub"]
    assert "network checks off" in home["footer"]
    assert home["sparkline_points"] is None
    assert "feed_configured" not in home


def test_home_payload_with_watch_notifications(tmp_path):
    data_dir = make_data_dir(tmp_path)
    watch_payload = {
        "checked_at_label": "19 Dec 2026, 09:00:00 (local)",
        "notifications": [{
            "key": "check:integrity",
            "at": "2026-12-19T09:00:00-05:00",
            "at_label": "19 Dec 2026, 09:00:00 (local)",
            "level": "ok",
            "category": "integrity",
            "title": "Model file integrity — OK",
            "body": "1 of 1 pinned model file(s) match their SHA-256 pins.",
        }],
    }
    home = localdata.home_payload(
        str(data_dir), "demo-7b", machine(), 8000, "documents",
        watch=watch_payload,
    )
    assert home["empty_state"] is None
    assert len(home["items"]) == 1
    assert home["items"][0]["title"] == "Model file integrity — OK"
    assert home["items"][0]["pill"] == "ok"
    assert home["items"][0]["label"] == "OK"
    assert home["items"][0]["sample"] is False
    assert home["items"][0]["at_label"] == "19 Dec 2026, 09:00:00 (local)"
    assert "last watch check 19 Dec 2026" in home["footer"]
    assert home["installed"]["sha256"] == sha256(MODEL_BYTES)


def test_home_payload_unknown_model_returns_none(tmp_path):
    data_dir = make_data_dir(tmp_path)
    assert localdata.home_payload(str(data_dir), "nope", machine(), 8000) is None


# --------------------------------------------------------------------------- #
# Server in local mode
# --------------------------------------------------------------------------- #

@pytest.fixture()
def local_server(tmp_path):
    data_dir = make_data_dir(tmp_path)
    httpd = create_server(port=0, probe_fn=machine, data_dir=str(data_dir), licence_verifier=licensed_verifier())
    host, port = httpd.server_address
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield {"base": f"http://{host}:{port}", "data_dir": data_dir}
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def _get_json(url):
    request = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_local_server_reports_local_source_everywhere(local_server):
    import urllib.parse
    base = local_server["base"]
    status, payload = _get_json(base + "/api/needs")
    assert status == 200 and payload["data_source"] == "local"
    assert payload["package"]["edition"] == "Enterprise"
    assert payload["package"]["sample"] is False
    assert payload["sample"] is False

    status, payload = _get_json(base + "/api/catalog?need=documents&context=8000")
    assert status == 200 and payload["data_source"] == "local"
    assert payload["models"][0]["sample"] is False

    for path in (
        "/api/check-record?model=demo-7b",
        "/api/install?model=demo-7b&need=documents",
        "/api/deployment?model=demo-7b&need=documents",
        "/api/home?context=8000",
    ):
        status, payload = _get_json(base + path)
        assert status == 200, path
        assert payload["data_source"] == "local", path
        assert payload["sample"] is False, path
        assert "Local data" in payload["data_source_label"], path

    status, payload = _get_json(base + "/api/machine")
    assert payload["data_source"] == "probe"
    assert payload["mode"] == "local"

    file_arg = urllib.parse.quote("models/demo-7b.gguf")
    status, payload = _get_json(base + "/api/check-record?model=demo-7b&file=" + file_arg)
    assert payload["status"] == "verified"
    assert payload["sha256"] == sha256(MODEL_BYTES)


def test_local_server_check_record_and_install_refuse_mismatch(local_server):
    import urllib.parse
    base = local_server["base"]
    bad = urllib.parse.quote("models/tampered.gguf")
    status, payload = _get_json(base + "/api/check-record?model=demo-7b&file=" + bad)
    assert status == 200
    assert payload["status"] == "refused"
    assert payload["install_allowed"] is False
    assert payload["status_label"].startswith("✕ REFUSED")

    status, payload = _get_json(base + "/api/install?model=demo-7b&need=documents&file=" + bad)
    assert status == 200
    assert payload["install_allowed"] is False
    assert "does not match" in payload["refusal_reason"]
    assert payload["steps"][-1]["passed"] is False

    status, payload = _get_json(base + "/api/install?model=demo-7b&need=documents")
    assert payload["awaiting_file"] is True

    good = urllib.parse.quote("models/demo-7b.gguf")
    status, payload = _get_json(base + "/api/install?model=demo-7b&need=documents&file=" + good)
    assert payload["install_allowed"] is True
    assert all(step["passed"] is True for step in payload["steps"])


def test_local_server_deployment_and_feed(local_server):
    import urllib.parse
    base = local_server["base"]
    status, payload = _get_json(base + "/api/deployment?model=demo-7b&need=documents")
    assert status == 200
    assert payload["blocked"] is False
    assert payload["unsigned"] is True
    assert payload["model"]["sha256"] == sha256(MODEL_BYTES)

    bad = urllib.parse.quote("models/tampered.gguf")
    status, payload = _get_json(base + "/api/deployment?model=demo-7b&need=documents&file=" + bad)
    assert payload["blocked"] is True

    status, payload = _get_json(base + "/api/home?context=8000")
    assert payload["data_source"] == "local"
    assert payload["network_checks"] == "off"
    assert payload["empty_state"]["title"] == "No watch result yet"
    assert payload["watch"]["network_checks"] == "off"
    assert payload["watch"]["config"]["interval_minutes"] == 60
    assert payload["watch"]["scheduler"]["active"] is False

    status, payload = _get_json(base + "/api/feed?context=8000")
    assert status == 404
