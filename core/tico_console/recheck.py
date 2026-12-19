# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.recheck — on-demand re-check of every pinned model file.

Run ``python -m tico_console --recheck``. Every model id in ``pins.json`` is checked
against the file on disk (size and streamed SHA-256). Nothing is skipped: a changed
file is reported as ``changed`` and a missing file as ``missing``. The report is
written to ``<data_dir>/recheck.json`` with a real timestamp and a per-model result,
and the latest report is shown in the deployment record. There is no daemon: the
owner runs the command, or their own scheduler does.
"""

from __future__ import annotations

import json
import os

from . import localdata

RECHECK_FILE = localdata.RECHECK_FILE
NO_REPORT_LABEL = "No re-check recorded — run python -m tico_console --recheck"


def _entry_base(model_id: str, model: dict | None, shown: str, expected: str | None,
                pin_size, checked_at: str, checked_at_label: str) -> dict:
    return {
        "model_id": model_id,
        "model_name": (model or {}).get("name") or model_id,
        "in_catalogue": model is not None,
        "file": shown,
        "expected_sha256": expected,
        "pinned_size_bytes": pin_size,
        "size_ok": False,
        "hash_ok": False,
        "ok": False,
        "status": "missing",
        "reason": None,
        "checked_at": checked_at,
        "checked_at_label": checked_at_label,
    }


def run_recheck(data_dir: str) -> dict:
    """Re-verify every pinned file and write ``<data_dir>/recheck.json``."""
    pins, pin_error = localdata.load_pins(data_dir)
    if pins is None:
        return {
            "ok": False,
            "error_code": "no_pins",
            "error": pin_error
            or "No pins.json found in the data directory — nothing to re-check.",
            "written": False,
        }
    if not pins:
        return {
            "ok": False,
            "error_code": "no_pins",
            "error": "pins.json contains no pins — nothing to re-check.",
            "written": False,
        }

    models, _cat_error = localdata.load_catalogue(data_dir)
    by_id = {model["id"]: model for model in models or []}
    _now, iso, stamp_label = localdata._stamp()
    results: list[dict] = []

    for model_id in sorted(pins):
        pin = pins.get(model_id) or {}
        expected = pin.get("sha256")
        pin_size = pin.get("size_bytes")
        model = by_id.get(model_id)
        if model is not None:
            path = localdata.resolve_model_file(data_dir, model)
        else:
            path = os.path.realpath(
                os.path.join(data_dir, "models", f"{model_id}.gguf")
            )
        shown = localdata.display_path(data_dir, path)
        entry = _entry_base(model_id, model, shown, expected, pin_size, iso, stamp_label)

        if not os.path.isfile(path):
            entry.update({
                "status": "missing",
                "ok": False,
                "exists": False,
                "size_bytes": None,
                "sha256": None,
                "reason": f"Missing: {shown} is not on disk.",
            })
            results.append(entry)
            continue

        try:
            sha, size_bytes = localdata.hash_and_size(path)
        except OSError as error:
            entry.update({
                "status": "unreadable",
                "ok": False,
                "exists": True,
                "size_bytes": None,
                "sha256": None,
                "reason": f"Could not read {shown}: {error}",
            })
            results.append(entry)
            continue

        size_ok = pin_size is None or size_bytes == pin_size
        hash_ok = bool(expected and sha == expected)
        ok = bool(size_ok and hash_ok)
        entry.update({
            "exists": True,
            "size_bytes": size_bytes,
            "sha256": sha,
            "size_ok": size_ok,
            "hash_ok": hash_ok,
            "ok": ok,
        })
        if ok:
            entry["status"] = "match"
            entry["reason"] = None
        elif not size_ok and not hash_ok:
            entry["status"] = "changed"
            entry["reason"] = (
                f"Changed: size is {size_bytes:,} bytes but the pin records "
                f"{pin_size:,} bytes; SHA-256 {sha} does not match pinned {expected}."
                if pin_size is not None
                else f"Changed: SHA-256 {sha} does not match pinned {expected}."
            )
        elif not size_ok:
            entry["status"] = "changed"
            entry["reason"] = (
                f"Changed: size is {size_bytes:,} bytes but the pin records "
                f"{pin_size:,} bytes (SHA-256 still matches)."
            )
        else:
            entry["status"] = "changed"
            entry["reason"] = (
                f"Changed: SHA-256 {sha} does not match pinned {expected} "
                f"(size {size_bytes:,} bytes matches)."
            )
        results.append(entry)

    failed = [entry for entry in results if not entry["ok"]]
    report = {
        "version": 1,
        "run_at": iso,
        "run_at_label": stamp_label,
        "ok": not failed,
        "pinned": len(results),
        "checked": len(results),
        "matched": len(results) - len(failed),
        "failed": len(failed),
        "failed_ids": [entry["model_id"] for entry in failed],
        "status_label": "MATCHED" if not failed else "CHANGED OR MISSING",
        "label": (
            f"{len(results) - len(failed)} of {len(results)} pinned files match "
            f"· latest re-check {stamp_label}"
            if not failed
            else f"{len(failed)} of {len(results)} pinned files failed re-check "
            f"({', '.join(entry['model_id'] for entry in failed)}) · latest {stamp_label}"
        ),
        "results": results,
    }
    path = os.path.join(data_dir, RECHECK_FILE)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    return {**report, "written": True, "report_file": RECHECK_FILE}


def load_report(data_dir: str) -> dict | None:
    path = os.path.join(data_dir, RECHECK_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("results"), list):
        return None
    return obj


def format_summary(report: dict) -> list[str]:
    """Short human-readable lines printed by ``python -m tico_console --recheck``."""
    lines = [f"Re-check · {report.get('run_at_label') or '—'}"]
    for entry in report.get("results") or []:
        status = str(entry.get("status") or "missing").upper()
        if entry.get("ok"):
            detail = f"{entry.get('file')} — size and SHA-256 match the pin"
        else:
            detail = entry.get("reason") or "no result"
        lines.append(f"  {status:<8} {entry.get('model_id')}  {detail}")
    lines.append(
        f"{report.get('matched', 0)} of {report.get('pinned', 0)} pinned files match · "
        f"{report.get('failed', 0)} failed · report written to {RECHECK_FILE} in the data directory"
    )
    return lines
