# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v1.0.2: model licence ledger — local owner record only, never legal advice."""

from __future__ import annotations

import json

from tico_console import ledger
from test_localdata import MODEL_BYTES, make_data_dir, sha256


def write_owner(data_dir, doc):
    (data_dir / "model-licences.json").write_text(json.dumps(doc), encoding="utf-8")


def write_providers(data_dir, entries):
    (data_dir / "providers.json").write_text(
        json.dumps({"version": 1, "providers": entries}), encoding="utf-8"
    )


def write_cache(data_dir, providers_cache):
    (data_dir / "provider-cache.json").write_text(
        json.dumps({"version": 1, "providers": providers_cache}), encoding="utf-8"
    )


def test_ledger_payload_inventory_from_local_files_without_owner_record(tmp_path):
    data_dir = make_data_dir(tmp_path)
    payload = ledger.ledger_payload(str(data_dir))
    assert payload["ok"] is True
    assert payload["data_source"] == "local" and payload["sample"] is False
    assert "is legal advice" in payload["disclaimer"]
    assert "does not fetch" in payload["disclaimer"]
    assert "model-licences.json" in payload["notice"]
    owner = payload["owner_file"]
    assert owner["present"] is False and owner["error"] is None
    assert owner["recorded_count"] == 0
    assert "not present" in owner["note"]
    assert payload["summary"] == {
        "total": 1, "restricts": 0, "does_not_restrict": 0,
        "not_recorded": 1, "missing_files": 0,
    }
    row = payload["models"][0]
    assert row["id"] == "demo-7b" and row["name"] == "Demo Local 7B"
    assert row["quant"] == "Q4_K_M"
    assert row["file_exists"] is True
    assert row["size_bytes"] == len(MODEL_BYTES)
    assert row["size_label"]
    assert row["sha256"] == sha256(MODEL_BYTES)
    assert row["sha256_pin"] == sha256(MODEL_BYTES)
    assert row["sha256_matches_pin"] is True
    assert row["format"] == "GGUF"
    assert "weights only" in row["format_detail"]
    assert row["added_at"] and row["added_at_label"].endswith("(local)")
    assert row["added_at_source"] == "file modification time on this disk"
    assert row["source"] is None
    assert "Local file" in row["source_label"]
    assert row["licence_name"] == "Apache-2.0"
    assert row["terms"] == "Synthetic test fixture licence note"
    assert row["restriction"] == "not_recorded"
    assert row["restriction_label"].startswith("Not recorded")
    assert row["restricts_commercial_use"] is None
    assert "Catalogue entry" in row["licence_source"]
    assert row["owner_recorded"] is False
    statements = payload["provider_statements"]
    assert statements["providers"] == [] and statements["models"] == []
    assert statements["enabled_count"] == 0


def test_owner_record_marks_commercial_use_restriction_plainly(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_owner(data_dir, {
        "version": 1,
        "models": {
            "demo-7b": {
                "licence_name": "Synthetic Research Terms",
                "terms": "Research use only; commercial use needs written permission.",
                "restricts_commercial_use": True,
            },
            "unused-model": {
                "terms": "unused",
                "restricts_commercial_use": False,
            },
        },
    })
    payload = ledger.ledger_payload(str(data_dir))
    assert payload["owner_file"]["present"] is True
    assert payload["owner_file"]["recorded_count"] == 2
    assert payload["summary"]["restricts"] == 1
    row = payload["models"][0]
    assert row["restriction"] == "restricts"
    assert row["restricts_commercial_use"] is True
    assert "RESTRICTS COMMERCIAL USE" in row["restriction_label"]
    assert row["licence_name"] == "Synthetic Research Terms"
    assert row["terms"] == "Research use only; commercial use needs written permission."
    assert row["licence_source"] == "Owner record — console/data/model-licences.json"
    assert row["owner_recorded"] is True

    write_owner(data_dir, {
        "version": 1,
        "models": {"demo-7b": {
            "licence_name": "Synthetic Permissive Terms",
            "terms": "Commercial use recorded as allowed.",
            "restricts_commercial_use": False,
        }},
    })
    row = ledger.ledger_payload(str(data_dir))["models"][0]
    assert row["restriction"] == "does_not_restrict"
    assert row["restricts_commercial_use"] is False
    assert "not restricting commercial use" in row["restriction_label"]
    assert row["licence_name"] == "Synthetic Permissive Terms"

    write_owner(data_dir, {
        "version": 1,
        "models": {"demo-7b": {
            "licence_name": "Synthetic Unstated Terms",
            "terms": "Owner note without a flag.",
            "restricts_commercial_use": None,
        }},
    })
    payload = ledger.ledger_payload(str(data_dir))
    row = payload["models"][0]
    assert row["restriction"] == "not_recorded"
    assert row["licence_name"] == "Synthetic Unstated Terms"
    assert row["terms"] == "Owner note without a flag."
    assert row["owner_recorded"] is True
    assert payload["summary"]["not_recorded"] == 1


def test_missing_file_and_bad_owner_file_are_reported_plainly(tmp_path):
    data_dir = make_data_dir(tmp_path)
    (data_dir / "models" / "demo-7b.gguf").unlink()
    (data_dir / "model-licences.json").write_text("{not json", encoding="utf-8")
    payload = ledger.ledger_payload(str(data_dir))
    assert payload["ok"] is True
    owner = payload["owner_file"]
    assert owner["present"] is True
    assert "could not be read" in owner["error"]
    assert payload["summary"]["missing_files"] == 1
    row = payload["models"][0]
    assert row["file_exists"] is False
    assert row["sha256"] is None and row["sha256_matches_pin"] is None
    assert row["format"] == "Missing"
    assert row["size_label"] == "missing" and row["size_bytes"] is None
    assert row["added_at"] is None and row["added_at_label"] is None
    # The catalogue licence fields are still shown, with the flag not recorded.
    assert row["licence_name"] == "Apache-2.0"
    assert row["restriction"] == "not_recorded"

    write_owner(data_dir, {"version": 1, "models": {
        "demo-7b": {"licence_name": "Synthetic", "restricts_commercial_use": "yes"},
    }})
    payload = ledger.ledger_payload(str(data_dir))
    assert any("restricts_commercial_use" in item for item in payload["owner_file"]["errors"])
    assert payload["models"][0]["restriction"] == "not_recorded"


def test_bad_owner_structure_and_empty_entries(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_owner(data_dir, [])
    payload = ledger.ledger_payload(str(data_dir))
    assert "must contain an object" in payload["owner_file"]["error"]
    assert payload["models"][0]["restriction"] == "not_recorded"

    write_owner(data_dir, {"version": 1, "models": {
        "demo-7b": {
            "licence_name": "   ", "terms": "owner note only",
            "restricts_commercial_use": None,
        },
        "bad-entry": "not an object",
        "blank": {"licence_name": "", "terms": "", "restricts_commercial_use": None},
    }})
    payload = ledger.ledger_payload(str(data_dir))
    assert payload["owner_file"]["recorded_count"] == 1
    assert any("bad-entry" in item for item in payload["owner_file"]["errors"])
    row = payload["models"][0]
    assert row["licence_name"] == "Apache-2.0"  # blank owner name falls back to catalogue
    assert row["terms"] == "owner note only"
    assert row["owner_recorded"] is True

    entries, info = ledger.load_owner_ledger(None)
    assert entries == {} and info["present"] is False and info["error"] is None


def test_provider_statements_only_for_enabled_remote_providers_from_cache(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    write_providers(data_dir, [
        {
            "label": "Catalog One", "kind": "remote_catalog",
            "base_url": "https://catalog.example.invalid",
            "models_path": "/v1/models", "timeout_s": 4,
            "auth": {"type": "none"}, "enabled": True,
        },
        {
            "label": "Off One", "kind": "remote_catalog",
            "base_url": "https://off.example.invalid",
            "models_path": "/v1/models", "timeout_s": 4,
            "auth": {"type": "none"}, "enabled": False,
        },
    ])
    write_cache(data_dir, {
        "Catalog One": {
            "label": "Catalog One", "status": "ok",
            "fetched_at": "2026-12-18T12:00:00-05:00",
            "models": [
                {"id": "remote-model-a", "name": "Remote Model A",
                 "licence": "Synthetic Remote Terms"},
                {"id": "remote-model-b", "name": "Remote Model B"},
            ],
        },
        "Off One": {
            "label": "Off One", "status": "ok",
            "models": [{"id": "off-model", "licence": "SHOULD-NOT-APPEAR"}],
        },
    })
    statements = ledger.ledger_payload(str(data_dir))["provider_statements"]
    assert statements["enabled_count"] == 1
    assert [row["provider"] for row in statements["providers"]] == ["Catalog One"]
    assert statements["providers"][0]["model_count"] == 2
    assert statements["providers"][0]["statement_label"] == (
        "Provider's statement — not checked by this console"
    )
    assert [row["model_id"] for row in statements["models"]] == [
        "remote-model-a", "remote-model-b",
    ]
    assert statements["models"][0]["licence"] == "Synthetic Remote Terms"
    assert statements["models"][1]["licence"] is None
    assert "SHOULD-NOT-APPEAR" not in json.dumps(statements)

    (data_dir / "provider-cache.json").unlink()
    statements = ledger.ledger_payload(str(data_dir))["provider_statements"]
    assert statements["enabled_count"] == 1
    assert statements["providers"][0]["model_count"] == 0
    assert statements["models"] == []
