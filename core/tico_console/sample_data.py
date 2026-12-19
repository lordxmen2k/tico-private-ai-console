# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.sample_data — the synthetic FIXTURE for the console screens.

EVERYTHING in this module is placeholder sample content for the no-local-data
fallback. Nothing here is a real model, check record, licence, advisory,
installation, measurement or client. All fixture content lives in this one file
and is labelled SAMPLE / synthetic fixture on every screen that reads it.

When ``console/data/catalogue.json`` exists, the console reads that local data
directory instead of this fixture (see ``localdata.py``).
"""

from __future__ import annotations

SAMPLE = True
SAMPLE_TAG = "SAMPLE"
SAMPLE_NOTICE = (
    "SAMPLE DATA — synthetic fixture for the console screens. No real model, "
    "check record, licence, advisory or measurement is represented."
)

# --------------------------------------------------------------------------- #
# Client + package (fictional, sample)
# --------------------------------------------------------------------------- #

CLIENT = {
    "name": "Northwind Trading Co. (sample)",
    "machine_id": "M-0000 (sample)",
    "sample": True,
}

PACKAGE = {
    "label": "Enterprise package — self-contained (sample)",
    "edition": "Enterprise",
    "updates": "1.x updates included",
    "expires": None,
    "expires_label": "Nothing expires",
    "server_dependency": "No Tico server — the console runs entirely on this machine",
    "licence_enforcement": (
        "Offline machine-bound licence — the signed licence file is verified "
        "on this machine with no Tico server"
    ),
    "sample": True,
}

# --------------------------------------------------------------------------- #
# Model catalogue (sample)
# --------------------------------------------------------------------------- #

MODELS = [
    {
        "id": "kestrel-3.5-4b",
        "name": "Kestrel 3.5 4B",
        "quant": "Q4_K_M",
        "size_gb": 2.6,
        "params_b": 4.0,
        "active_b": 4.0,
        "architecture": "dense",
        "fit_mode": "gpu_only",
        "kv_gb_per_1k": 0.025,
        "licence": "Apache-2.0",
        "licence_note": "Commercial use allowed (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0001",
        "file_stem": "Kestrel3.5-4B-Q4_K_M",
        "ref_decode_tps": 78.0,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
    {
        "id": "kestrel-3.5-9b",
        "name": "Kestrel 3.5 9B",
        "quant": "Q8_0",
        "size_gb": 9.6,
        "params_b": 9.0,
        "active_b": 9.0,
        "architecture": "dense",
        "fit_mode": "gpu_only",
        "kv_gb_per_1k": 0.05,
        "licence": "Apache-2.0",
        "licence_note": "Commercial use allowed (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0002",
        "file_stem": "Kestrel3.5-9B-Q8_0",
        "ref_decode_tps": 44.0,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
    {
        "id": "lark-4-12b",
        "name": "Lark 4 12B",
        "quant": "Q4_K_M",
        "size_gb": 8.2,
        "params_b": 12.0,
        "active_b": 12.0,
        "architecture": "dense",
        "fit_mode": "gpu_only",
        "kv_gb_per_1k": 0.075,
        "licence": "Lark Terms",
        "licence_note": "Custom licence — read the Lark Terms before commercial use (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0003",
        "file_stem": "Lark4-12B-Q4_K_M",
        "ref_decode_tps": 38.0,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
    {
        "id": "fabrikam-oss-20b",
        "name": "Fabrikam OSS 20B",
        "quant": "MXFP4",
        "size_gb": 12.8,
        "params_b": 20.0,
        "active_b": 3.6,
        "architecture": "moe",
        "fit_mode": "offload_ok",
        "kv_gb_per_1k": 0.10,
        "licence": "Apache-2.0",
        "licence_note": "Commercial use allowed (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0004",
        "file_stem": "Fabrikam-OSS-20B-MXFP4",
        "ref_decode_tps": 14.0,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
    {
        "id": "kestrel-4-35b-a3b",
        "name": "Kestrel 4 35B A3B",
        "quant": "IQ4_XS",
        "size_gb": 29.8,
        "params_b": 56.4,
        "active_b": 3.0,
        "architecture": "moe",
        "fit_mode": "stream_ok",
        "kv_gb_per_1k": 0.075,
        "licence": "Apache-2.0",
        "licence_note": "Commercial use allowed (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0005",
        "file_stem": "Kestrel4-35B-A3B-UD-IQ4_XS",
        "ref_decode_tps": 32.6,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
    {
        "id": "deepcurrent-r1-distill-32b",
        "name": "DeepCurrent R1 Distill 32B",
        "quant": "Q4_K_M",
        "size_gb": 19.6,
        "params_b": 32.0,
        "active_b": 32.0,
        "architecture": "dense",
        "fit_mode": "gpu_only",
        "kv_gb_per_1k": 0.3125,
        "licence": "MIT",
        "licence_note": "Commercial use allowed (sample)",
        "verified": "18 Dec (sample)",
        "check_record_id": "CR-SAMPLE-0006",
        "file_stem": "DeepCurrent-R1-Distill-32B-Q4_K_M",
        "ref_decode_tps": 18.0,
        "ref_vram_gb": 12.0,
        "needs": ["chat", "documents"],
        "sample": True,
    },
]

# Extra sample provenance per model. All hashes and commits are obviously fake:
# they start with "sample-" so nobody can mistake them for real digests.
_RECORD_META = {
    "kestrel-3.5-4b": {
        "source": "sample-org/Kestrel3.5-4B-GGUF",
        "commit": "sample-a1b2c3d",
        "sha256": "sample-9f10…4a7b",
        "refused": [],
    },
    "kestrel-3.5-9b": {
        "source": "sample-org/Kestrel3.5-9B-GGUF",
        "commit": "sample-5e6f7a8",
        "sha256": "sample-7c21…e8d3",
        "refused": [],
    },
    "lark-4-12b": {
        "source": "sample-org/Lark4-12B-GGUF",
        "commit": "sample-9a8b7c6",
        "sha256": "sample-2b44…f1a9",
        "refused": [
            {
                "title": "1 other upload of this model was refused (sample)",
                "detail": "It contained a .bin pickle file. It cannot be installed from the console.",
            }
        ],
    },
    "fabrikam-oss-20b": {
        "source": "sample-org/Fabrikam-OSS-20B-GGUF",
        "commit": "sample-3c4d5e6",
        "sha256": "sample-6e90…b7c2",
        "refused": [],
    },
    "kestrel-4-35b-a3b": {
        "source": "sample-org/Kestrel4-35B-A3B-GGUF",
        "commit": "sample-7f3a9c2",
        "sha256": "sample-3d61…c9e2",
        "refused": [
            {
                "title": "2 other uploads of this model were refused today (sample)",
                "detail": (
                    "One contained a .bin pickle file; one repository had no pinned commit. "
                    "Neither can be installed from the console."
                ),
            }
        ],
    },
    "deepcurrent-r1-distill-32b": {
        "source": "sample-org/DeepCurrent-R1-Distill-32B-GGUF",
        "commit": "sample-b2c3d4e",
        "sha256": "sample-8a75…1d20",
        "refused": [],
    },
}


OS_UPDATES_SAMPLE = {
    "supported": True,
    "state": "unavailable",
    "state_label": "UNAVAILABLE",
    "count": None,
    "summary": "SAMPLE — fixture mode did not query operating system updates.",
    "source": None,
    "reason": "fixture mode",
    "packages": [],
    "list_command": None,
    "install_command": None,
    "read_only": True,
    "checked_at": None,
    "sample": True,
}


def _build_check_record(model: dict) -> dict:
    meta = _RECORD_META[model["id"]]
    size = model["size_gb"]
    return {
        "id": model["check_record_id"],
        "model_id": model["id"],
        "title": model["file_stem"],
        "file_name": model["file_stem"] + ".gguf",
        "status": "verified",
        "status_label": "✓ VERIFIED — INSTALL ALLOWED (SAMPLE)",
        "tags": [
            "GGUF",
            f"{size} GB",
            f"{model['params_b']:g} B params",
            f"{model['active_b']:g} B active",
        ],
        "source": f"{meta['source']} @ {meta['commit']}",
        "commit": meta["commit"],
        "sha256": meta["sha256"],
        "format": "GGUF — weights only, no executable code",
        "licence": f"{model['licence']} — {model['licence_note']}",
        "licence_name": model["licence"],
        "checked_at": "18 Dec 2026 12:40 (sample)",
        "recheck": "re-checked on demand and by the local security & model watch (sample)",
        "attached_to": "deployment record DR-SAMPLE-0000 once the install passes (sample)",
        "note": (
            "A check record is evidence, not a guarantee. It says what was inspected, "
            "when, and exactly which bytes were hashed — and it is re-checked on "
            "demand and by the local watch on this machine. (Sample record — not a "
            "real verification.)"
        ),
        "checks": [
            {
                "label": "Source and uploader",
                "detail": "Sample publisher · repo public since Nov 2025 (sample)",
                "passed": True,
            },
            {
                "label": "Pinned commit and hash",
                "detail": f"{meta['commit']} · SHA-256 {meta['sha256']} recorded (sample)",
                "passed": True,
            },
            {
                "label": "Weight format",
                "detail": "GGUF only — no pickle, no .bin, no archive (sample)",
                "passed": True,
            },
            {
                "label": "Repository code",
                "detail": "no auto_map, no trust_remote_code, no scripts (sample)",
                "passed": True,
            },
            {
                "label": "ModelHub scanners clean",
                "detail": "Sample scan clean at check time · 0 findings",
                "passed": True,
            },
            {
                "label": "Licence",
                "detail": f"{model['licence']} — {model['licence_note']}",
                "passed": True,
            },
            {
                "label": "First load test",
                "detail": "Loaded as a non-admin user on a sample machine",
                "passed": True,
            },
        ],
        "refused": meta["refused"],
        "os_updates": dict(OS_UPDATES_SAMPLE),
        "sample": True,
    }


CHECK_RECORDS = {model["id"]: _build_check_record(model) for model in MODELS}

# --------------------------------------------------------------------------- #
# Install + acceptance questions (sample)
# --------------------------------------------------------------------------- #

TEST_QUESTIONS = {
    "documents": [
        {
            "question": "Which region grew fastest in Q2?",
            "answer": "Northwind East (sample)",
            "citation": "sales_2024_2026.csv · rows 12,884–12,910 (sample)",
            "seconds": 2.1,
            "sample": True,
        },
        {
            "question": "What did Northwind West bill in 2025?",
            "answer": "$4.21 M (sample)",
            "citation": "sales_2024_2026.csv · row 4,210 (sample)",
            "seconds": 1.8,
            "sample": True,
        },
        {
            "question": "Which product lines are below 22% margin?",
            "answer": "4 lines (sample)",
            "citation": "rows 9,102; 9,340; 10,115; 11,204 (sample)",
            "seconds": 2.6,
            "sample": True,
        },
    ],
    "chat": [
        {
            "question": "Summarise the attached status note in five bullets.",
            "answer": "Five-bullet summary (sample)",
            "citation": "sample prompt response — no documents read",
            "seconds": 1.4,
            "sample": True,
        },
        {
            "question": "Draft a follow-up email to a client.",
            "answer": "Draft email (sample)",
            "citation": "sample prompt response — no documents read",
            "seconds": 1.7,
            "sample": True,
        },
        {
            "question": "Rewrite this paragraph more concisely.",
            "answer": "Shortened paragraph (sample)",
            "citation": "sample prompt response — no documents read",
            "seconds": 1.2,
            "sample": True,
        },
    ],
}

INSTALL_DATA_SUMMARY = {
    "files": 142,
    "csv": "sales_2024_2026.csv",
    "label": "142 files + sales_2024_2026.csv",
    "sample": True,
}

# --------------------------------------------------------------------------- #
# Deployment record (sample)
# --------------------------------------------------------------------------- #

DEPLOYMENT = {
    "record_id": "DR-SAMPLE-0000",
    "date": "18 December 2026 (sample)",
    "acceptance_label": "✓ ACCEPTANCE PASSED (SAMPLE)",
    "runtime": "Local runtime (pinned, sample) · chat at localhost:3000",
    "startup": "warm 4 s · cold 61 s (sample)",
    "checks_label": "7 of 7 passed (sample)",
    "rollback": "snapshot S-0000 saved — one-click restore (sample)",
    "installed_by": "Tico Internet LLC — 18 Dec 2026 (sample)",
    "accepted_by": "Northwind Trading Co. (sample) — signed in the console (sample)",
    "sample": True,
}

# --------------------------------------------------------------------------- #
# Home / local watch notifications (sample)
# --------------------------------------------------------------------------- #

WATCH_NOTIFICATIONS = [
    {
        "key": "check-integrity",
        "at": None,
        "at_label": "18 Dec 2026, 12:40 (sample)",
        "first_seen_at": None,
        "level": "ok",
        "category": "integrity",
        "title": "Model file integrity — OK (sample)",
        "body": (
            "2 of 2 pinned model files match their SHA-256 pins (sample). "
            "No local file was hashed — this is fixture content."
        ),
        "sample": True,
    },
    {
        "key": "check-network",
        "at": None,
        "at_label": "18 Dec 2026, 12:40 (sample)",
        "first_seen_at": None,
        "level": "info",
        "category": "network",
        "title": "Network checks are off (sample)",
        "body": (
            "No remote catalog provider is enabled — the watch runs local checks only "
            "and nothing is sent anywhere."
        ),
        "sample": True,
    },
    {
        "key": "check-advisories",
        "at": None,
        "at_label": "18 Dec 2026, 12:40 (sample)",
        "first_seen_at": None,
        "level": "info",
        "category": "advisory",
        "title": "Runtime advisories — not configured (sample)",
        "body": (
            "No advisory list is configured — no comparison was made. "
            "The owner supplies console/data/advisories.json."
        ),
        "sample": True,
    },
]

HOME_SPARKLINE = {
    "sparkline_points": "8,34 58,30.4 108,27.2 158,23.6 208,25.2 258,19.2 308,26",
    "sparkline_caption": "Decode speed, last 7 days (sample)",
}

# --------------------------------------------------------------------------- #
# Model licence ledger (sample) — placeholder content, never real licences
# --------------------------------------------------------------------------- #

LICENCE_LEDGER_SAMPLE = {
    "owner_file": {
        "name": "model-licences.json",
        "present": True,
        "error": None,
        "errors": [],
        "recorded_count": 2,
        "format": "tico-console-model-licences/1",
        "note": "Owner-recorded licence terms and commercial-use flags are read from console/data/model-licences.json (sample).",
    },
    "catalogue_error": None,
    "models": [
        {
            "id": "kestrel-3.5-4b",
            "name": "Kestrel 3.5 4B",
            "quant": "Q4_K_M",
            "file": "models/kestrel-3.5-4b.gguf",
            "file_exists": True,
            "size_bytes": 2791728742,
            "size_label": "2.60 GB (sample)",
            "sha256": "sample-0004-sha256-not-a-real-digest",
            "sha256_pin": "sample-0004-sha256-not-a-real-digest",
            "sha256_matches_pin": True,
            "format": "GGUF",
            "format_detail": "GGUF — weights only, no executable code (sample)",
            "added_at": None,
            "added_at_label": "18 Dec 2026, 12:00:00 (sample)",
            "added_at_source": "file modification time on this disk (sample)",
            "source": None,
            "source_label": "Local file — no provider source recorded (sample)",
            "licence_name": "Apache-2.0",
            "terms": "Commercial use allowed (sample)",
            "restriction": "does_not_restrict",
            "restriction_label": "Recorded as not restricting commercial use (sample)",
            "restricts_commercial_use": False,
            "licence_source": "Owner record — console/data/model-licences.json (sample)",
            "owner_recorded": True,
            "sample": True,
        },
        {
            "id": "lark-4-12b",
            "name": "Lark 4 12B",
            "quant": "Q4_K_M",
            "file": "models/lark-4-12b.gguf",
            "file_exists": True,
            "size_bytes": 8804682956,
            "size_label": "8.20 GB (sample)",
            "sha256": "sample-0012-sha256-not-a-real-digest",
            "sha256_pin": "sample-0012-sha256-not-a-real-digest",
            "sha256_matches_pin": True,
            "format": "GGUF",
            "format_detail": "GGUF — weights only, no executable code (sample)",
            "added_at": None,
            "added_at_label": "18 Dec 2026, 12:05:00 (sample)",
            "added_at_source": "file modification time on this disk (sample)",
            "source": None,
            "source_label": "Local file — no provider source recorded (sample)",
            "licence_name": "Lark Terms (sample)",
            "terms": "Research-only terms — read the Lark Terms before any commercial use (sample)",
            "restriction": "restricts",
            "restriction_label": "RESTRICTS COMMERCIAL USE — as recorded by the owner (sample)",
            "restricts_commercial_use": True,
            "licence_source": "Owner record — console/data/model-licences.json (sample)",
            "owner_recorded": True,
            "sample": True,
        },
        {
            "id": "fabrikam-oss-20b",
            "name": "Fabrikam OSS 20B",
            "quant": "MXFP4",
            "file": "models/fabrikam-oss-20b.gguf",
            "file_exists": False,
            "size_bytes": None,
            "size_label": "missing (sample)",
            "sha256": None,
            "sha256_pin": None,
            "sha256_matches_pin": None,
            "format": "Missing",
            "format_detail": "file not found on disk (sample)",
            "added_at": None,
            "added_at_label": None,
            "added_at_source": "file modification time on this disk (sample)",
            "source": None,
            "source_label": "Local file — no provider source recorded (sample)",
            "licence_name": "Fabrikam Open Terms",
            "terms": "",
            "restriction": "not_recorded",
            "restriction_label": "Not recorded — the owner has not stated whether this licence restricts commercial use (sample)",
            "restricts_commercial_use": None,
            "licence_source": "Catalogue entry — console/data/catalogue.json (sample)",
            "owner_recorded": False,
            "sample": True,
        },
    ],
    "summary": {
        "total": 3,
        "restricts": 1,
        "does_not_restrict": 1,
        "not_recorded": 1,
        "missing_files": 1,
    },
    "provider_statements": {
        "providers": [
            {
                "provider": "Sample provider (sample)",
                "model_count": 1,
                "statement_label": "Provider's statement — not checked by this console",
                "fetched_at": None,
            }
        ],
        "models": [
            {
                "provider": "Sample provider (sample)",
                "model_id": "sample-remote-model",
                "name": "Sample Remote Model (sample)",
                "licence": "Sample provider terms (sample)",
                "statement_label": "Provider's statement — not checked by this console",
            }
        ],
        "enabled_count": 1,
        "config_error": None,
        "cache_error": None,
        "notice": "Synthetic fixture — provider-reported licences are placeholder content.",
    },
}

# --------------------------------------------------------------------------- #
# Boundary proof (sample) — placeholder egress log, no real destination
# --------------------------------------------------------------------------- #

BOUNDARY_SAMPLE = {
    "log_file": "egress-log.jsonl",
    "log_present": True,
    "log_error": None,
    "total_entries": 2,
    "malformed_lines": 0,
    "destinations": [
        {
            "scheme": "https",
            "host": "catalog.example.invalid",
            "count": 2,
            "first_at": "2026-12-18T09:00:00-05:00",
            "first_at_label": "18 Dec 2026, 09:00:00 (sample)",
            "last_at": "2026-12-18T10:30:00-05:00",
            "last_at_label": "18 Dec 2026, 10:30:00 (sample)",
            "purposes": ["provider_catalog"],
            "providers": ["Sample provider (sample)"],
            "last_method": "GET",
            "last_path": "/api/models",
            "last_outcome": "ok",
            "last_http_status": 200,
            "sample": True,
        }
    ],
    "recent": [
        {
            "time": "2026-12-18T10:30:00-05:00",
            "time_label": "18 Dec 2026, 10:30:00 (sample)",
            "host": "catalog.example.invalid",
            "scheme": "https",
            "path": "/api/models",
            "method": "GET",
            "purpose": "provider_catalog",
            "purpose_label": "Provider catalog refresh (Settings or Models) (sample)",
            "provider": "Sample provider (sample)",
            "outcome": "ok",
            "http_status": 200,
            "sample": True,
        },
        {
            "time": "2026-12-18T09:00:00-05:00",
            "time_label": "18 Dec 2026, 09:00:00 (sample)",
            "host": "catalog.example.invalid",
            "scheme": "https",
            "path": "/api/models",
            "method": "GET",
            "purpose": "provider_catalog",
            "purpose_label": "Provider catalog refresh (Settings or Models) (sample)",
            "provider": "Sample provider (sample)",
            "outcome": "ok",
            "http_status": 200,
            "sample": True,
        },
    ],
    "providers": {
        "configured": 1,
        "enabled": 0,
        "enabled_labels": [],
        "remote_enabled": 0,
        "config_error": None,
    },
    "outbound_possible": False,
}
