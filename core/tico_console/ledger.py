# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.ledger — model licence ledger (local owner record only).

The ledger is a local inventory of every model file the console knows about:
name, size, SHA-256, format, where it came from, when the file was added to
this disk, and the licence as recorded locally.

The console does not fetch, read or interpret licence terms and nothing here
is legal advice. The owner records a licence name, a note or terms text, and
whether the recorded licence restricts commercial use, in the git-ignored
``console/data/model-licences.json``::

    {"version": 1,
     "models": {"<model id>": {"licence_name": "...",
                               "terms": "owner note or terms text",
                               "restricts_commercial_use": true | false | null}}}

When the owner has not recorded a model, the licence name and note come from
the owner-supplied ``console/data/catalogue.json`` entry and the commercial-use
flag reads "not recorded". When a provider is enabled, the licence field the
provider reports in its cached catalog may be shown — clearly labelled as the
provider's statement, not checked by this console. No network request is made
to build the ledger.
"""

from __future__ import annotations

import datetime
import json
import os

from . import localdata, product, providers

LEDGER_FILE = "model-licences.json"
LEDGER_FORMAT = "tico-console-model-licences/1"

DISCLAIMER = (
    "This ledger is a local record kept by the owner on this machine. The "
    "console does not fetch, read or interpret licence terms, and nothing here "
    "is legal advice. A provider-reported licence is that provider's own "
    "statement and is not checked by this console."
)
NOTICE = (
    "Model licence ledger — computed from the files in console/data on this "
    "machine (catalogue.json, pins.json, model-licences.json and the model "
    "files on disk). Provider-reported licences come from that provider's "
    "cached catalog and are labelled as the provider's statement."
)
PROVIDER_STATEMENT_LABEL = "Provider's statement — not checked by this console"
NO_OWNER_FILE_NOTE = (
    "Owner ledger file console/data/model-licences.json is not present — "
    "showing the licence fields from console/data/catalogue.json. Create the "
    "file (see model-licences.example.json) to record terms and the "
    "commercial-use flag."
)

RESTRICTION_RESTRICTS = "restricts"
RESTRICTION_DOES_NOT_RESTRICT = "does_not_restrict"
RESTRICTION_NOT_RECORDED = "not_recorded"

RESTRICTION_LABELS = {
    RESTRICTION_RESTRICTS: (
        "RESTRICTS COMMERCIAL USE — as recorded by the owner"
    ),
    RESTRICTION_DOES_NOT_RESTRICT: (
        "Recorded as not restricting commercial use"
    ),
    RESTRICTION_NOT_RECORDED: (
        "Not recorded — the owner has not stated whether this licence "
        "restricts commercial use"
    ),
}


def _stamp():
    now = datetime.datetime.now().astimezone()
    return now, now.isoformat(timespec="seconds")


def _label(moment: datetime.datetime) -> str:
    return f"{moment.day} {moment.strftime('%b %Y, %H:%M:%S')} (local)"


def _clean_text(value, limit: int = 4000) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text[:limit]


def load_owner_ledger(data_dir: str | None) -> tuple[dict, dict]:
    """Read console/data/model-licences.json; never raises.

    Returns ``(entries, info)`` where entries maps model id to a normalised
    dict and info carries ``file``, ``present``, ``error``, ``errors`` and
    ``recorded_count``. Malformed entries are skipped and reported plainly.
    """
    info = {
        "file": LEDGER_FILE,
        "present": False,
        "error": None,
        "errors": [],
        "recorded_count": 0,
    }
    if not data_dir:
        return {}, info
    path = os.path.join(data_dir, LEDGER_FILE)
    if not os.path.isfile(path):
        return {}, info
    info["present"] = True
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError) as error:
        info["error"] = f"console/data/{LEDGER_FILE} could not be read: {error}"
        return {}, info
    if not isinstance(doc, dict) or not isinstance(doc.get("models"), dict):
        info["error"] = (
            f"console/data/{LEDGER_FILE} must contain an object with a 'models' mapping"
        )
        return {}, info
    entries: dict[str, dict] = {}
    for raw_id, raw in doc["models"].items():
        model_id = str(raw_id or "").strip()
        if not model_id or not isinstance(raw, dict):
            info["errors"].append(f"entry {raw_id!r}: skipped — not an object")
            continue
        licence_name = _clean_text(raw.get("licence_name"), 200)
        terms = _clean_text(raw.get("terms"))
        flag = raw.get("restricts_commercial_use")
        if flag is not None and not isinstance(flag, bool):
            info["errors"].append(
                f"entry {model_id}: restricts_commercial_use must be true, false or null — treated as not recorded"
            )
            flag = None
        if not licence_name and not terms and flag is None:
            continue
        entries[model_id] = {
            "licence_name": licence_name or None,
            "terms": terms or None,
            "restricts_commercial_use": flag,
        }
    info["recorded_count"] = len(entries)
    return entries, info


def _restriction(owner_entry: dict | None) -> tuple[str, bool | None]:
    flag = owner_entry.get("restricts_commercial_use") if owner_entry else None
    if flag is True:
        return RESTRICTION_RESTRICTS, True
    if flag is False:
        return RESTRICTION_DOES_NOT_RESTRICT, False
    return RESTRICTION_NOT_RECORDED, None


def _source_text(model: dict) -> tuple[dict | None, str]:
    source = model.get("source")
    if isinstance(source, dict) and source.get("provider"):
        detail = (
            f"Provider {source.get('provider')} — {source.get('path')} "
            f"(model {source.get('model_id') or model['id']})"
        )
        return dict(source), detail
    return None, (
        f"Local file — no provider source recorded (catalogue entry "
        f"{model.get('file') or '—'})"
    )


def _model_row(data_dir: str, model: dict, pins: dict | None,
               owner_entries: dict) -> dict:
    path = localdata.resolve_model_file(data_dir, model)
    exists = os.path.isfile(path)
    size_bytes = None
    added_iso = None
    added_label = None
    if exists:
        try:
            stat = os.stat(path)
            size_bytes = stat.st_size
            moment = datetime.datetime.fromtimestamp(stat.st_mtime).astimezone()
            added_iso = moment.isoformat(timespec="seconds")
            added_label = _label(moment)
        except OSError:
            exists = False
    sha256 = None
    format_name = "Missing"
    format_detail = "file not found on disk"
    if exists:
        try:
            sha256, _size = localdata.hash_and_size(path)
        except OSError:
            sha256 = None
        detected = localdata.detect_format(path)
        format_name = detected["format"]
        format_detail = detected["format_detail"]
    pin = pins.get(model["id"]) if isinstance(pins, dict) else None
    pin_sha256 = pin.get("sha256") if isinstance(pin, dict) else None
    matches_pin = (
        (sha256 == pin_sha256) if (sha256 and pin_sha256) else None
    )

    owner_entry = owner_entries.get(model["id"])
    owner_recorded = owner_entry is not None
    licence_name = (
        (owner_entry or {}).get("licence_name") or model["licence"]
    )
    terms = (
        (owner_entry or {}).get("terms")
        if (owner_entry or {}).get("terms") is not None
        else model["licence_note"]
    )
    restriction, restricts = _restriction(owner_entry)
    licence_source = (
        "Owner record — console/data/model-licences.json"
        if owner_recorded
        else "Catalogue entry — console/data/catalogue.json (no owner ledger entry)"
    )
    source, source_label = _source_text(model)
    return {
        "id": model["id"],
        "name": model["name"],
        "quant": model["quant"],
        "file": localdata.display_path(data_dir, path),
        "file_exists": exists,
        "size_bytes": size_bytes,
        "size_label": localdata.format_size(size_bytes) if exists else "missing",
        "sha256": sha256,
        "sha256_pin": pin_sha256,
        "sha256_matches_pin": matches_pin,
        "format": format_name,
        "format_detail": format_detail,
        "added_at": added_iso,
        "added_at_label": added_label,
        "added_at_source": "file modification time on this disk",
        "source": source,
        "source_label": source_label,
        "licence_name": licence_name,
        "terms": terms or "",
        "restriction": restriction,
        "restriction_label": RESTRICTION_LABELS[restriction],
        "restricts_commercial_use": restricts,
        "licence_source": licence_source,
        "owner_recorded": owner_recorded,
        "sample": False,
    }


def _provider_statements(data_dir: str | None) -> dict:
    provider_list, info = providers.load_providers(data_dir)
    cache, cache_error = providers.load_cache(data_dir)
    entries = cache.get("providers") or {}
    rows = []
    models = []
    for provider in provider_list:
        if not provider.get("enabled") or provider.get("kind") != "remote_catalog":
            continue
        cached = providers._cached_models(entries.get(provider["label"]) or {})
        row = {
            "provider": provider["label"],
            "model_count": len(cached),
            "statement_label": PROVIDER_STATEMENT_LABEL,
            "fetched_at": (
                entries.get(provider["label"], {}).get("fetched_at")
                if isinstance(entries.get(provider["label"]), dict) else None
            ),
        }
        rows.append(row)
        for model in cached:
            models.append({
                "provider": provider["label"],
                "model_id": model["id"],
                "name": model.get("name") or model["id"],
                "licence": model.get("licence"),
                "statement_label": PROVIDER_STATEMENT_LABEL,
            })
    return {
        "providers": rows,
        "models": models,
        "enabled_count": len(rows),
        "config_error": info.get("error"),
        "cache_error": cache_error,
        "notice": (
            "Only providers the owner has enabled appear here. The licence "
            "field is what the provider reported in its cached read-only "
            "catalog — " + PROVIDER_STATEMENT_LABEL.lower() + "."
        ),
    }


def ledger_payload(data_dir: str | None, *, now=None) -> dict:
    """Model licence ledger payload for local mode. Reads local files only."""
    models, catalogue_error = localdata.load_catalogue(data_dir or "")
    pins, _pins_error = localdata.load_pins(data_dir or "")
    owner_entries, owner_info = load_owner_ledger(data_dir)
    rows = []
    for model in models or []:
        try:
            rows.append(_model_row(data_dir or "", model, pins, owner_entries))
        except OSError as error:
            rows.append({
                "id": model["id"],
                "name": model["name"],
                "quant": model["quant"],
                "file": model.get("file") or "—",
                "file_exists": False,
                "size_bytes": None,
                "size_label": "unreadable",
                "sha256": None,
                "sha256_pin": (pins or {}).get(model["id"], {}).get("sha256")
                if isinstance((pins or {}).get(model["id"]), dict) else None,
                "sha256_matches_pin": None,
                "format": "Unknown",
                "format_detail": f"could not be read: {error}",
                "added_at": None,
                "added_at_label": None,
                "added_at_source": "file modification time on this disk",
                "source": None,
                "source_label": "Unknown",
                "licence_name": model["licence"],
                "terms": model["licence_note"],
                "restriction": RESTRICTION_NOT_RECORDED,
                "restriction_label": RESTRICTION_LABELS[RESTRICTION_NOT_RECORDED],
                "restricts_commercial_use": None,
                "licence_source": "Catalogue entry — console/data/catalogue.json",
                "owner_recorded": model["id"] in owner_entries,
                "sample": False,
            })
    summary = {
        "total": len(rows),
        "restricts": sum(1 for row in rows if row["restriction"] == RESTRICTION_RESTRICTS),
        "does_not_restrict": sum(
            1 for row in rows if row["restriction"] == RESTRICTION_DOES_NOT_RESTRICT
        ),
        "not_recorded": sum(
            1 for row in rows if row["restriction"] == RESTRICTION_NOT_RECORDED
        ),
        "missing_files": sum(1 for row in rows if not row["file_exists"]),
    }
    return {
        "ok": True,
        "data_source": "local",
        "mode": "local",
        "sample": False,
        "data_source_label": product.SOURCE_LABELS["local"],
        "notice": NOTICE,
        "disclaimer": DISCLAIMER,
        "owner_file": {
            "name": LEDGER_FILE,
            "present": owner_info["present"],
            "error": owner_info["error"],
            "errors": list(owner_info["errors"]),
            "recorded_count": owner_info["recorded_count"],
            "format": LEDGER_FORMAT,
            "note": NO_OWNER_FILE_NOTE if not owner_info["present"] else (
                "Owner-recorded licence terms and commercial-use flags are read "
                "from console/data/model-licences.json."
            ),
        },
        "catalogue_error": catalogue_error,
        "models": rows,
        "summary": summary,
        "provider_statements": _provider_statements(data_dir),
    }
