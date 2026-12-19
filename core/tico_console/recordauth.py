# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.recordauth — keyed authentication (HMAC-SHA256), not a public signature.

The standard library cannot produce a public-key signature, so a check record and a
deployment record can carry a keyed authentication tag instead:

* The key is held by the owner and read from ``TICO_CONSOLE_RECORD_KEY`` (environment)
  or from the git-ignored ``console/data/record-key.txt``. It is never read from the
  repository, never printed, and never written into a record, a log or a capture.
* The tag is HMAC-SHA256 over the canonical JSON of the record content (every field
  except the ``authentication`` block itself). Canonical JSON sorts keys and writes
  whole-number floats as integers so a record survives a JSON round-trip through the
  browser unchanged.
* **Anyone holding the key can produce a valid tag.** This is keyed authentication,
  not a public signature; it proves the record was created by someone with the key,
  not who they are.
* With no usable key, records stay marked ``UNAUTHENTICATED`` and say why.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os

KEY_ENV = "TICO_CONSOLE_RECORD_KEY"
KEY_FILE = "record-key.txt"
SCHEME = "HMAC-SHA256"
LABEL = "Keyed authentication (HMAC-SHA256), not a public signature"
COVERS = (
    "canonical JSON of this record (every field except this authentication block; "
    "sorted keys, whole-number floats written as integers)"
)
NOTE = (
    "Keyed authentication (HMAC-SHA256), not a public signature. Anyone holding the "
    "record key can produce a valid tag, so a matching tag does not identify who "
    "created the record."
)
MIN_KEY_CHARS = 8


def _read_key(data_dir: str) -> tuple[str | None, str | None, str | None]:
    """Return ``(key, source, reason)``. ``reason`` is set when no usable key exists."""
    env_value = (os.environ.get(KEY_ENV) or "").strip()
    if env_value:
        if len(env_value) < MIN_KEY_CHARS:
            return None, None, (
                f"The record key in {KEY_ENV} is too short (minimum {MIN_KEY_CHARS} "
                "characters). Records stay UNAUTHENTICATED."
            )
        return env_value, "environment", None

    path = os.path.join(data_dir or "", KEY_FILE)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8-sig") as handle:
                lines = handle.read().splitlines()
        except (OSError, UnicodeDecodeError) as error:
            return None, None, (
                f"Could not read console/data/{KEY_FILE}: {error}. "
                "Records stay UNAUTHENTICATED."
            )
        value = next((line.strip() for line in lines if line.strip()), "")
        if not value:
            return None, None, (
                f"console/data/{KEY_FILE} is empty. Records stay UNAUTHENTICATED."
            )
        if len(value) < MIN_KEY_CHARS:
            return None, None, (
                f"The record key in console/data/{KEY_FILE} is too short (minimum "
                f"{MIN_KEY_CHARS} characters). Records stay UNAUTHENTICATED."
            )
        return value, "file", None

    return None, None, (
        f"No record key configured — set {KEY_ENV} or create "
        f"console/data/{KEY_FILE} (git-ignored). Records stay UNAUTHENTICATED."
    )


def key_status(data_dir: str) -> dict:
    """Key availability without exposing the key itself."""
    key, source, reason = _read_key(data_dir)
    return {
        "configured": key is not None,
        "source": source,
        "key_file": KEY_FILE,
        "env_var": KEY_ENV,
        "reason": reason,
    }


def _normalise(value):
    """Make a value stable across JSON round-trips (whole-number floats -> int)."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return {str(key): _normalise(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    if isinstance(value, int):
        return value
    return value


def canonical_json(payload: dict) -> str:
    return json.dumps(
        _normalise(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )


def record_content(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "authentication"}


def compute_tag(record: dict, key: str) -> str:
    message = canonical_json(record_content(record)).encode("utf-8")
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def apply_authentication(payload: dict, data_dir: str, kind: str) -> dict:
    """Return a copy of ``payload`` carrying its ``authentication`` block."""
    key, source, reason = _read_key(data_dir)
    record = dict(payload)
    if key is None:
        record["authentication"] = {
            "scheme": SCHEME,
            "label": LABEL,
            "record_kind": kind,
            "status": "unauthenticated",
            "tag": None,
            "covers": COVERS,
            "reason": reason,
            "reason_code": "no_key",
            "note": NOTE,
        }
        return record
    tag = compute_tag(record, key)
    record["authentication"] = {
        "scheme": SCHEME,
        "label": LABEL,
        "record_kind": kind,
        "status": "authenticated",
        "tag": tag,
        "covers": COVERS,
        "reason": None,
        "reason_code": None,
        "key_source": source,
        "note": NOTE,
    }
    return record


def sample_authentication(kind: str) -> dict:
    """Authentication block for synthetic fixture records — never authenticated."""
    return {
        "scheme": SCHEME,
        "label": LABEL,
        "record_kind": kind,
        "status": "unauthenticated",
        "tag": None,
        "covers": COVERS,
        "reason": "Synthetic sample record — fixture records are never authenticated.",
        "reason_code": "sample",
        "note": NOTE,
    }


def verify_record(record, data_dir: str) -> dict:
    """Recompute the tag over a record and report match, mismatch or unauthenticated."""
    if not isinstance(record, dict):
        return {
            "ok": False,
            "error_code": "bad_request",
            "error": "The record must be a JSON object.",
            "label": LABEL,
        }
    block = record.get("authentication") if isinstance(record.get("authentication"), dict) else {}
    kind = block.get("record_kind")
    record_id = record.get("record_id") or record.get("id")
    base = {
        "ok": True,
        "scheme": SCHEME,
        "label": LABEL,
        "record_kind": kind,
        "record_id": record_id,
        "expected_tag": block.get("tag"),
        "computed_tag": None,
        "note": NOTE,
    }
    if block.get("status") != "authenticated" or not block.get("tag"):
        return {
            **base,
            "status": "unauthenticated",
            "match": False,
            "reason": block.get("reason")
            or "The record carries no authentication tag — it was never authenticated.",
        }
    key, source, reason = _read_key(data_dir)
    if key is None:
        return {
            **base,
            "status": "unauthenticated",
            "match": False,
            "reason": reason,
        }
    expected = str(block.get("tag"))
    computed = compute_tag(record, key)
    matched = hmac.compare_digest(expected, computed)
    return {
        **base,
        "status": "match" if matched else "mismatch",
        "match": matched,
        "computed_tag": computed,
        "key_source": source,
        "reason": None if matched else (
            "The record content does not match its tag — it was edited after it was "
            "authenticated, or it was authenticated with a different key."
        ),
    }
