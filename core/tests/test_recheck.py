# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.5 tests: on-demand re-check of every pinned model file."""

from __future__ import annotations

import datetime
import json

import pytest

from tico_console import localdata, recheck, runtime_jobs
from tico_console.__main__ import main
from test_localdata import make_data_dir, machine, sha256, MODEL_BYTES


def run_cli(argv, capsys):
    code = main(argv)
    return code, capsys.readouterr().out


# --------------------------------------------------------------------------- #
# run_recheck() report
# --------------------------------------------------------------------------- #

def test_recheck_all_match_writes_timestamped_report(tmp_path):
    data_dir = make_data_dir(tmp_path)
    result = recheck.run_recheck(str(data_dir))
    assert result["ok"] is True
    assert result["written"] is True
    assert result["report_file"] == "recheck.json"
    assert result["pinned"] == 1 and result["checked"] == 1
    assert result["matched"] == 1 and result["failed"] == 0
    assert result["failed_ids"] == []
    assert result["status_label"] == "MATCHED"
    assert result["run_at"] and result["run_at_label"]
    datetime.datetime.fromisoformat(result["run_at"])  # real ISO timestamp
    assert "1 of 1 pinned files match" in result["label"]

    entry = result["results"][0]
    assert entry["model_id"] == "demo-7b"
    assert entry["model_name"] == "Demo Local 7B"
    assert entry["in_catalogue"] is True
    assert entry["file"] == "models/demo-7b.gguf"
    assert entry["status"] == "match"
    assert entry["ok"] is True and entry["exists"] is True
    assert entry["size_ok"] is True and entry["hash_ok"] is True
    assert entry["size_bytes"] == len(MODEL_BYTES)
    assert entry["sha256"] == sha256(MODEL_BYTES)
    assert entry["expected_sha256"] == sha256(MODEL_BYTES)
    assert entry["pinned_size_bytes"] == len(MODEL_BYTES)
    assert entry["checked_at"] == result["run_at"]
    assert entry["checked_at_label"] == result["run_at_label"]
    assert entry["reason"] is None

    saved_path = data_dir / "recheck.json"
    assert saved_path.is_file()
    saved = json.loads(saved_path.read_text(encoding="utf-8"))
    assert saved["ok"] is True
    assert saved["run_at"] == result["run_at"]
    assert saved["results"][0]["status"] == "match"
    loaded = recheck.load_report(str(data_dir))
    assert loaded["run_at"] == result["run_at"]


def test_recheck_reports_changed_file_same_size_and_wrong_size(tmp_path):
    data_dir = make_data_dir(tmp_path)
    model = data_dir / "models" / "demo-7b.gguf"
    model.write_bytes(b"GGUF\x03\x00\x00\x00" + b"Z" * (len(MODEL_BYTES) - 8))
    result = recheck.run_recheck(str(data_dir))
    assert result["ok"] is False
    assert result["written"] is True
    assert result["failed"] == 1 and result["matched"] == 0
    assert result["failed_ids"] == ["demo-7b"]
    assert result["status_label"] == "CHANGED OR MISSING"
    assert "failed re-check (demo-7b)" in result["label"]
    entry = result["results"][0]
    assert entry["status"] == "changed"
    assert entry["ok"] is False and entry["exists"] is True
    assert entry["size_ok"] is True and entry["hash_ok"] is False
    assert "SHA-256" in entry["reason"] and "does not match pinned" in entry["reason"]
    assert sha256(b"GGUF\x03\x00\x00\x00" + b"Z" * (len(MODEL_BYTES) - 8)) in entry["reason"]

    wrong_size = make_data_dir(tmp_path / "size", pin_size=len(MODEL_BYTES) + 5)
    result = recheck.run_recheck(str(wrong_size))
    assert result["ok"] is False
    entry = result["results"][0]
    assert entry["status"] == "changed"
    assert entry["size_ok"] is False and entry["hash_ok"] is True
    assert "size is" in entry["reason"] and "(SHA-256 still matches)" in entry["reason"]
    assert "does not match" not in entry["reason"]

    both = make_data_dir(tmp_path / "both", pin="good", pin_size=len(MODEL_BYTES) + 5)
    (both / "models" / "demo-7b.gguf").write_bytes(b"GGUF\x03\x00\x00\x00" + b"Q" * (len(MODEL_BYTES) - 8))
    result = recheck.run_recheck(str(both))
    entry = result["results"][0]
    assert entry["status"] == "changed"
    assert entry["size_ok"] is False and entry["hash_ok"] is False
    assert "size is" in entry["reason"] and "SHA-256" in entry["reason"]


def test_recheck_reports_missing_file_and_ghost_pin(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "models" / "demo-7b.gguf").unlink()
    pins = json.loads((data_dir / "pins.json").read_text(encoding="utf-8"))
    pins["pins"]["ghost-9b"] = {"sha256": "a" * 64, "size_bytes": 123}
    (data_dir / "pins.json").write_text(json.dumps(pins), encoding="utf-8")

    result = recheck.run_recheck(str(data_dir))
    assert result["ok"] is False
    assert result["pinned"] == 2 and result["matched"] == 0 and result["failed"] == 2
    assert result["failed_ids"] == ["demo-7b", "ghost-9b"]
    by_id = {entry["model_id"]: entry for entry in result["results"]}
    demo = by_id["demo-7b"]
    assert demo["status"] == "missing" and demo["ok"] is False and demo["exists"] is False
    assert "is not on disk" in demo["reason"]
    assert demo["sha256"] is None and demo["size_bytes"] is None
    ghost = by_id["ghost-9b"]
    assert ghost["in_catalogue"] is False
    assert ghost["status"] == "missing"
    assert ghost["file"] == "models/ghost-9b.gguf"
    assert ghost["expected_sha256"] == "a" * 64
    assert "is not on disk" in ghost["reason"]


def test_recheck_without_pins_writes_nothing(tmp_path):
    no_file = make_data_dir(tmp_path / "nofile", write_pins=False)
    result = recheck.run_recheck(str(no_file))
    assert result["ok"] is False
    assert result["error_code"] == "no_pins"
    assert result["written"] is False
    assert "pins.json" in result["error"]
    assert not (no_file / "recheck.json").exists()

    empty = make_data_dir(tmp_path / "empty", pin="none")
    result = recheck.run_recheck(str(empty))
    assert result["ok"] is False
    assert result["error_code"] == "no_pins"
    assert "contains no pins" in result["error"]
    assert not (empty / "recheck.json").exists()
    assert recheck.load_report(str(empty)) is None


def test_load_report_tolerates_missing_and_corrupt(tmp_path):
    data_dir = make_data_dir(tmp_path)
    assert recheck.load_report(str(data_dir)) is None
    (data_dir / "recheck.json").write_text("{broken", encoding="utf-8")
    assert recheck.load_report(str(data_dir)) is None
    (data_dir / "recheck.json").write_text('{"results": "nope"}', encoding="utf-8")
    assert recheck.load_report(str(data_dir)) is None


# --------------------------------------------------------------------------- #
# Deployment record shows the latest re-check
# --------------------------------------------------------------------------- #

def test_deployment_record_recheck_section_before_and_after(tmp_path):
    data_dir = make_data_dir(tmp_path)
    record = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    section = record["recheck"]
    assert section["run"] is False
    assert section["ok"] is None
    assert section["status_label"] == "NOT RUN"
    assert "No re-check recorded" in section["label"]
    assert section["pinned"] == 0 and section["results"] == []
    assert section["report_file"] == "recheck.json"

    recheck.run_recheck(str(data_dir))
    record = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    section = record["recheck"]
    assert section["run"] is True and section["ok"] is True
    assert section["status_label"] == "MATCHED"
    assert section["label"].startswith("MATCHED — 1 of 1 pinned files match")
    assert section["run_at"] and section["run_at_label"]
    assert section["pinned"] == 1 and section["matched"] == 1 and section["failed"] == 0
    assert section["results"][0]["model_id"] == "demo-7b"
    assert section["results"][0]["status"] == "match"

    (data_dir / "models" / "demo-7b.gguf").write_bytes(b"GGUF\x03\x00\x00\x00" + b"!" * (len(MODEL_BYTES) - 8))
    recheck.run_recheck(str(data_dir))
    record = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    section = record["recheck"]
    assert section["run"] is True and section["ok"] is False
    assert section["status_label"] == "CHANGED OR MISSING"
    assert section["failed"] == 1 and section["failed_ids"] == ["demo-7b"]
    assert "CHANGED OR MISSING" in section["label"] and "demo-7b" in section["label"]
    assert section["results"][0]["status"] == "changed"


# --------------------------------------------------------------------------- #
# CLI: python -m tico_console --recheck
# --------------------------------------------------------------------------- #

def test_cli_recheck_summary_and_exit_codes(tmp_path, capsys):
    data_dir = make_data_dir(tmp_path)
    code, out = run_cli(["--recheck", "--data-dir", str(data_dir)], capsys)
    assert code == 0
    assert "Re-check ·" in out
    assert "MATCH" in out and "demo-7b" in out
    assert "size and SHA-256 match the pin" in out
    assert "1 of 1 pinned files match" in out
    assert "recheck.json" in out
    assert (data_dir / "recheck.json").is_file()

    model = data_dir / "models" / "demo-7b.gguf"
    model.write_bytes(b"GGUF\x03\x00\x00\x00" + b"~" * (len(MODEL_BYTES) - 8))
    code, out = run_cli(["--recheck", "--data-dir", str(data_dir)], capsys)
    assert code == 1
    assert "CHANGED" in out and "demo-7b" in out
    assert "does not match pinned" in out
    assert "0 of 1 pinned files match" in out and "1 failed" in out

    model.unlink()
    code, out = run_cli(["--recheck", "--data-dir", str(data_dir)], capsys)
    assert code == 1
    assert "MISSING" in out and "is not on disk" in out

    no_pins = make_data_dir(tmp_path / "nopins", write_pins=False)
    code, out = run_cli(["--recheck", "--data-dir", str(no_pins)], capsys)
    assert code == 2
    assert "Re-check failed" in out
    assert not (no_pins / "recheck.json").exists()
