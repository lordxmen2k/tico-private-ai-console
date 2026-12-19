# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.boundary — Boundary proof payload built from the egress log.

The Boundary proof screen lists every outbound destination the console itself
has contacted (from the append-only ``console/data/egress-log.jsonl``), how
many requests went there, when the first and last went out, what was requested
and the outcome; it also states plainly what never leaves this machine.

This module never opens a connection: it reads the log and the local provider
configuration only.
"""

from __future__ import annotations

from . import egress, localdata, product, providers

STATEMENTS = egress.STATEMENTS


def boundary_payload(data_dir: str | None, *, now=None) -> dict:
    """Boundary proof payload for local mode. Reads local files only."""
    log = egress.read_entries(data_dir)
    entries = log["entries"]
    destinations = egress.summarise(entries)
    provider_list, info = providers.load_providers(data_dir)
    enabled = [provider for provider in provider_list if provider.get("enabled")]
    remote_enabled = [
        provider for provider in enabled if provider.get("kind") == "remote_catalog"
    ]
    recent = list(reversed(entries[-egress.MAX_RECENT_ENTRIES:]))
    return {
        "ok": True,
        "data_source": "local",
        "mode": "local",
        "sample": False,
        "data_source_label": product.SOURCE_LABELS["local"],
        "notice": localdata.LOCAL_NOTICE,
        "log_file": egress.EGRESS_FILE,
        "log_present": log["present"],
        "log_error": log["error"],
        "total_entries": log["total"],
        "malformed_lines": log["malformed"],
        "destinations": destinations,
        "recent": recent,
        "providers": {
            "configured": len(provider_list),
            "enabled": len(enabled),
            "enabled_labels": [
                provider["label"] for provider in enabled if provider.get("label")
            ],
            "remote_enabled": len(remote_enabled),
            "config_error": info.get("error"),
        },
        "outbound_possible": bool(remote_enabled),
        "statements": egress.STATEMENTS,
    }
