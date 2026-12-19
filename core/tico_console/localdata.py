# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.localdata — real local data from the git-ignored data directory.

The data directory (default ``console/data``, override with ``--data-dir`` or
``$TICO_CONSOLE_DATA_DIR``) is never committed. Layout::

    console/data/
      catalogue.json     model catalogue: id, name, licence, file, fit specs,
                         optional released_at and source (provider, path)
      pins.json          expected-hash pins: {"pins": {"<model id>": {"sha256": "<hex>", "size_bytes": <int>}}}
      record-key.txt     optional owner-held key for keyed authentication (HMAC-SHA256)
      recheck.json       latest ``--recheck`` report (run time, per-model result)
      docsearch.json     optional retrieval limits (top_k, bm25_k1, bm25_b, phrase_boost, min_score, ...)
      models/<file>      the model files the catalogue points at
      watch.json         optional security & model watch configuration
      advisories.json    optional owner-supplied runtime advisory list
      watch-result.json  latest watch result, notifications and last-look state
      runtime-control.json  optional owner start/stop config for the local runtime
      runtime-process.json  PID + identity token of a runtime the console started
      runtime-process.log   output of a runtime the console started

Everything here computes from the actual files on disk: size, streamed
SHA-256, format sniffing from the file header, and real timestamps. A check
record is ``verified`` only when the computed SHA-256 matches the pin in
``pins.json``; otherwise it is refused plainly. When ``catalogue.json`` is
absent the console uses the labelled synthetic fixture instead.

Check and deployment records carry keyed authentication (HMAC-SHA256), not a
public signature: with no key they stay UNAUTHENTICATED and say why.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
from pathlib import Path

from . import catalog, osupdates, product, recordauth, runtime, sample_data
from .assess import assess
from .probe import runtime_detection_from_machine, scope_from_machine

DATA_DIR_ENV = "TICO_CONSOLE_DATA_DIR"
CATALOGUE_FILE = "catalogue.json"
PINS_FILE = "pins.json"
WATCH_RESULT_FILE = "watch-result.json"
BENCHMARK_FILE = "benchmark.json"
ACCEPTANCE_FILE = "acceptance.json"
RECHECK_FILE = "recheck.json"
NO_RECHECK_LABEL = "No re-check recorded — run python -m tico_console --recheck"

LOCAL_NOTICE = (
    "LOCAL DATA — computed from the actual file on disk and the git-ignored "
    "console/data directory on this machine."
)

LOCAL_PACKAGE = {
    "label": "Enterprise package — self-contained",
    "edition": "Enterprise",
    "updates": "1.x updates included",
    "expires": None,
    "expires_label": "Nothing expires",
    "server_dependency": "No Tico server — the console runs entirely on this machine",
    "licence_enforcement": (
        "Offline machine-bound licence — the signed licence file is verified "
        "on this machine with no Tico server"
    ),
    "sample": False,
}

_PE_MAGIC = b"MZ"
_ELF_MAGIC = b"\x7fELF"
_ZIP_MAGIC = b"PK\x03\x04"
_GGUF_MAGIC = b"GGUF"


# --------------------------------------------------------------------------- #
# Data-directory resolution + loading
# --------------------------------------------------------------------------- #

def default_data_dir() -> str:
    """``console/data`` next to the ``core`` package folder."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "data")


def resolve_data_dir(explicit: str | None = None) -> str:
    if explicit:
        return os.path.abspath(os.path.expanduser(str(explicit)))
    env = (os.environ.get(DATA_DIR_ENV) or "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    return default_data_dir()


def is_local_mode(data_dir: str | None) -> bool:
    if not data_dir:
        return False
    return os.path.isfile(os.path.join(data_dir, CATALOGUE_FILE))


def _load_json(path: str, name: str) -> tuple[object | None, str | None]:
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle), None
    except OSError as error:
        return None, f"could not read {name}: {error}"
    except (ValueError, UnicodeDecodeError) as error:
        return None, f"invalid JSON in {name}: {error}"


def _num(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_catalogue(data_dir: str) -> tuple[list[dict] | None, str | None]:
    """Return ``(models, error)``. ``models`` is ``None`` when no catalogue exists."""
    path = os.path.join(data_dir, CATALOGUE_FILE)
    if not os.path.isfile(path):
        return None, None
    obj, error = _load_json(path, CATALOGUE_FILE)
    if error:
        return [], error
    if not isinstance(obj, dict) or not isinstance(obj.get("models"), list):
        return [], "catalogue.json must contain an object with a 'models' list"
    models: list[dict] = []
    seen: set[str] = set()
    for raw in obj["models"]:
        if not isinstance(raw, dict):
            continue
        model_id = str(raw.get("id") or "").strip()
        name = str(raw.get("name") or model_id).strip()
        if not model_id or not name or model_id in seen:
            continue
        seen.add(model_id)
        params = _num(raw.get("params_b"), 0.0)
        needs = raw.get("needs")
        if not isinstance(needs, list) or not needs:
            needs = ["chat", "documents"]
        released_at = raw.get("released_at")
        released_at = str(released_at).strip() if isinstance(released_at, str) and released_at.strip() else None
        raw_source = raw.get("source")
        source = None
        if isinstance(raw_source, dict):
            provider_label = raw_source.get("provider")
            source_path = raw_source.get("path")
            if (isinstance(provider_label, str) and provider_label.strip()
                    and isinstance(source_path, str) and source_path.strip()):
                raw_model_id = raw_source.get("model_id")
                source = {
                    "provider": provider_label.strip(),
                    "path": source_path.strip(),
                    "model_id": (
                        raw_model_id.strip()
                        if isinstance(raw_model_id, str) and raw_model_id.strip()
                        else model_id
                    ),
                }
        models.append({
            "id": model_id,
            "name": name,
            "quant": str(raw.get("quant") or "—"),
            "size_gb": _num(raw.get("size_gb"), 0.0),
            "params_b": params,
            "active_b": _num(raw.get("active_b"), params),
            "architecture": str(raw.get("architecture") or "dense"),
            "fit_mode": str(raw.get("fit_mode") or "gpu_only"),
            "kv_gb_per_1k": _num(raw.get("kv_gb_per_1k"), 0.05),
            "licence": str(raw.get("licence") or "Not stated"),
            "licence_note": str(raw.get("licence_note") or ""),
            "file": str(raw.get("file") or f"models/{model_id}.gguf"),
            "verified": str(raw.get("verified") or ""),
            "format": str(raw.get("format") or "GGUF"),
            "needs": [str(item) for item in needs],
            "ref_decode_tps": _num(raw.get("ref_decode_tps"), 10.0),
            "ref_vram_gb": _num(raw.get("ref_vram_gb"), 12.0),
            "check_record_id": str(raw.get("check_record_id") or f"CR-LOCAL-{model_id}"),
            "released_at": released_at,
            "source": source,
            "sample": False,
        })
    if not models:
        return [], "catalogue.json contains no usable models (each needs an id and a name)"
    return models, None


def load_pins(data_dir: str) -> tuple[dict | None, str | None]:
    """Return ``(pins, error)``: model id -> {"sha256", "size_bytes"}."""
    path = os.path.join(data_dir, PINS_FILE)
    if not os.path.isfile(path):
        return None, None
    obj, error = _load_json(path, PINS_FILE)
    if error:
        return None, error
    if not isinstance(obj, dict) or not isinstance(obj.get("pins"), dict):
        return None, "pins.json must contain an object with a 'pins' mapping"
    pins: dict[str, dict] = {}
    for model_id, raw in obj["pins"].items():
        if isinstance(raw, str) and raw.strip():
            pins[str(model_id)] = {"sha256": raw.strip().lower(), "size_bytes": None}
        elif isinstance(raw, dict) and raw.get("sha256"):
            size = raw.get("size_bytes")
            pins[str(model_id)] = {
                "sha256": str(raw["sha256"]).strip().lower(),
                "size_bytes": size if isinstance(size, int) and size >= 0 else None,
            }
    return pins, None


def _model_by_id(models: list[dict] | None, model_id: str | None) -> dict | None:
    for model in models or []:
        if model["id"] == model_id:
            return model
    return None


# --------------------------------------------------------------------------- #
# File inspection (real: size, streamed SHA-256, header sniff)
# --------------------------------------------------------------------------- #

def format_size(size_bytes: int | None) -> str:
    """Human-readable byte size for the check-record tags and install log."""
    if size_bytes is None:
        return "size unknown"
    if size_bytes < 1024 ** 2:
        return f"{size_bytes:,} bytes"
    if size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    return f"{size_bytes / (1024 ** 3):.2f} GB"


def hash_and_size(path: str, chunk_size: int = 1024 * 1024) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def detect_format(path: str) -> dict:
    """Sniff the file header. Only GGUF weight files are accepted."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return {
            "format": "Unknown",
            "format_detail": "could not read the file header",
            "weights_only": False,
        }
    suffix = os.path.splitext(path)[1].lower()
    if head.startswith(_GGUF_MAGIC):
        return {
            "format": "GGUF",
            "format_detail": "GGUF — weights only, no executable code",
            "weights_only": True,
        }
    if head.startswith(_ZIP_MAGIC):
        return {"format": "ZIP archive", "format_detail": "ZIP archive — archives are not accepted", "weights_only": False}
    if head.startswith(_PE_MAGIC):
        return {"format": "PE executable", "format_detail": "executable file — not model weights", "weights_only": False}
    if head.startswith(_ELF_MAGIC):
        return {"format": "ELF executable", "format_detail": "executable file — not model weights", "weights_only": False}
    if suffix in (".bin", ".pkl", ".pickle") or head[:1] == b"\x80":
        return {"format": "Pickle", "format_detail": "pickle serialisation — cannot be installed from the console", "weights_only": False}
    preview = head[:4].hex() or "empty"
    return {
        "format": "Unknown",
        "format_detail": f"unrecognised format (first bytes {preview}) — only GGUF weights are accepted",
        "weights_only": False,
    }


def resolve_model_file(data_dir: str, model: dict, file_arg: str | None = None) -> str:
    if file_arg is not None and str(file_arg).strip():
        raw = str(file_arg).strip().strip('"')
        candidate = Path(os.path.expanduser(raw))
        if not candidate.is_absolute():
            candidate = Path(data_dir) / candidate
        return os.path.realpath(str(candidate))
    relative = model.get("file") or f"models/{model['id']}.gguf"
    return os.path.realpath(os.path.join(data_dir, relative))


def display_path(data_dir: str, path: str) -> str:
    """Show paths inside the data dir relative to it; outside, absolute."""
    try:
        base = os.path.realpath(data_dir)
        rel = os.path.relpath(path, base)
        if rel and rel != ".." and not rel.startswith(".." + os.sep) and not os.path.isabs(rel):
            return rel.replace(os.sep, "/")
    except ValueError:
        pass
    return path


def _stamp() -> tuple[datetime.datetime, str, str]:
    now = datetime.datetime.now().astimezone()
    return now, now.isoformat(timespec="seconds"), now.strftime("%d %b %Y, %H:%M:%S (local)")


def verify_model(data_dir: str, model: dict, pins: dict | None,
                 file_arg: str | None = None) -> dict:
    """Inspect the model file on disk and compare it with its pin."""
    _now, checked_at, checked_label = _stamp()
    path = resolve_model_file(data_dir, model, file_arg)
    shown = display_path(data_dir, path)

    pin = None
    if isinstance(pins, dict):
        raw_pin = pins.get(model["id"])
        if isinstance(raw_pin, dict) and raw_pin.get("sha256"):
            pin = {
                "sha256": str(raw_pin["sha256"]).strip().lower(),
                "size_bytes": raw_pin.get("size_bytes"),
            }
    expected = pin["sha256"] if pin else None
    pin_size = pin.get("size_bytes") if pin else None

    exists = os.path.isfile(path)
    error = None
    sha = None
    size_bytes = None
    fmt = {"format": "—", "format_detail": "no readable file", "weights_only": False}

    if exists:
        try:
            sha, size_bytes = hash_and_size(path)
            fmt = detect_format(path)
        except OSError as exc:
            exists = False
            error = f"could not read {shown}: {exc}"
            sha = None
            size_bytes = None
            fmt = {"format": "—", "format_detail": "no readable file", "weights_only": False}

    readable = exists and error is None
    pin_present = bool(expected)
    format_ok = bool(readable and fmt["weights_only"])
    size_ok = bool(size_bytes is not None and (pin_size is None or size_bytes == pin_size))
    hash_ok = bool(sha is not None and expected is not None and sha == expected)
    verified = bool(readable and format_ok and pin_present and size_ok and hash_ok)

    if error:
        reason = error
    elif not readable:
        reason = (
            f"File not found: {shown}. Point at an existing model file or place it "
            "in the data directory."
        )
    elif not pin_present:
        reason = f"Refused: no expected-hash pin for '{model['id']}' in pins.json."
    elif not format_ok:
        reason = f"Refused: detected format is {fmt['format']} — only GGUF weights files are accepted."
    elif not size_ok:
        reason = f"Refused: file size is {size_bytes:,} bytes but the pin records {pin_size:,} bytes."
    elif not hash_ok:
        reason = f"Refused: SHA-256 {sha} does not match the pinned SHA-256 {expected}."
    else:
        reason = None

    if verified:
        status, status_label = "verified", "✓ VERIFIED — SHA-256 MATCHES THE PIN"
    elif not readable:
        status = "missing"
        status_label = "✕ NOT VERIFIED — FILE UNREADABLE" if error else "✕ NOT VERIFIED — FILE NOT FOUND"
    else:
        status = "refused"
        if not pin_present:
            status_label = "✕ REFUSED — NO PIN RECORDED"
        elif not format_ok:
            status_label = "✕ REFUSED — FORMAT NOT ACCEPTED"
        elif not size_ok:
            status_label = "✕ REFUSED — SIZE DOES NOT MATCH PIN"
        else:
            status_label = "✕ REFUSED — SHA-256 DOES NOT MATCH PIN"

    checks = [
        {
            "label": "File on disk",
            "detail": (
                f"{shown} · {size_bytes:,} bytes" if readable
                else (error or f"{shown} — file not found")
            ),
            "passed": bool(readable),
        },
        {
            "label": "Format",
            "detail": fmt["format_detail"],
            "passed": format_ok,
        },
        {
            "label": "Expected-hash pin",
            "detail": (
                f"pins.json · SHA-256 {expected}" if pin_present
                else "no pin recorded for this model in pins.json"
            ),
            "passed": pin_present,
        },
        {
            "label": "SHA-256",
            "detail": (
                f"computed {sha} · pinned {expected}" if (sha and expected)
                else (f"computed {sha} · no pin to compare" if sha else "not computed")
            ),
            "passed": hash_ok,
        },
        {
            "label": "Size",
            "detail": (
                f"computed {size_bytes:,} bytes · pinned {pin_size:,} bytes"
                if (size_bytes is not None and pin_size is not None)
                else (f"computed {size_bytes:,} bytes · no size pinned"
                      if size_bytes is not None else "not computed")
            ),
            "passed": size_ok,
        },
        {
            "label": "Licence",
            "detail": (
                f"{model['licence']} — {model['licence_note']}" if model.get("licence_note")
                else model["licence"]
            ),
            "passed": bool(model.get("licence")),
        },
    ]

    return {
        "model_id": model["id"],
        "file_name": os.path.basename(path),
        "path": path,
        "display_path": shown,
        "exists": bool(readable),
        "size_bytes": size_bytes,
        "size_gb": round(size_bytes / (1024 ** 3), 2) if size_bytes is not None else None,
        "sha256": sha,
        "expected_sha256": expected,
        "pin_size_bytes": pin_size,
        "format": fmt["format"],
        "format_detail": fmt["format_detail"],
        "format_ok": format_ok,
        "licence": model["licence"],
        "licence_name": model["licence"],
        "checked_at": checked_at,
        "checked_at_label": checked_label,
        "checks": checks,
        "checks_passed": sum(1 for check in checks if check["passed"]),
        "checks_total": len(checks),
        "verified": verified,
        "pin_present": pin_present,
        "size_ok": size_ok,
        "hash_ok": hash_ok,
        "refused": not verified,
        "status": status,
        "status_label": status_label,
        "reason": reason,
    }


# --------------------------------------------------------------------------- #
# Screen payloads (local mode)
# --------------------------------------------------------------------------- #

def _local_fields(extra_label: str | None = None) -> dict:
    label = product.SOURCE_LABELS["local"]
    if extra_label:
        label = f"{label} · {extra_label}"
    return {
        "sample": False,
        "notice": LOCAL_NOTICE,
        "data_source": "local",
        "data_source_label": label,
        "mode": "local",
    }


def needs_payload(data_dir: str) -> dict:
    return {
        **_local_fields("options are static product copy"),
        "needs": catalog.needs(),
        "context": catalog.context_spec(),
        "package": copy.deepcopy(LOCAL_PACKAGE),
        "client": {"name": "This machine", "machine_id": "", "sample": False},
    }


def catalogue_payload(data_dir: str, need: str | None, machine: dict | None,
                      context_tokens=None) -> dict:
    models, error = load_catalogue(data_dir)
    pins, pin_error = load_pins(data_dir)
    need_id = catalog.normalise_need(need)
    context = catalog.clamp_context(context_tokens)
    headroom = float(product.CONTEXT["headroom_gb"])

    rows = []
    fits = partial = won = 0
    for model in models or []:
        if need_id == "fine_tune" or need_id not in model["needs"]:
            continue
        fit = catalog.fit_model(model, machine, context, sample=False)
        if fit["verdict"] == "fits":
            fits += 1
        elif fit["verdict"] in ("partial", "streams"):
            partial += 1
        else:
            won += 1
        row = catalog._public_model(model)
        row["verified"] = "pin recorded" if (pins and model["id"] in pins) else "no pin"
        row["fit"] = fit
        rows.append(row)

    return {
        **_local_fields(),
        "need": need_id,
        "context_tokens": context,
        "headroom_gb": headroom,
        "fit_basis": catalog.FIT_BASIS,
        "models": rows,
        "counts": {
            "total": len(rows),
            "fits": fits,
            "partial": partial,
            "wont_fit": won,
            "runnable": fits + partial,
        },
        "machine": catalog.machine_summary(machine),
        "config_error": error or pin_error,
    }


def check_record_payload(data_dir: str, model_id: str | None,
                         machine: dict | None = None, context_tokens=None,
                         file_arg: str | None = None) -> dict | None:
    if model_id is None:
        return None
    models, _error = load_catalogue(data_dir)
    model = _model_by_id(models, model_id)
    if model is None:
        return None
    pins, _pin_error = load_pins(data_dir)
    ver = verify_model(data_dir, model, pins, file_arg)
    fit = catalog.fit_model(model, machine, context_tokens, sample=False)
    vram = catalog._vram_gb(machine)
    fit_ok = fit["verdict"] != "wont_fit"
    install_allowed = bool(ver["verified"] and fit_ok)

    if not ver["verified"]:
        refusal_reason = ver["reason"]
    elif not fit_ok:
        refusal_reason = f"Refused: {fit['detail']} on this machine."
    else:
        refusal_reason = None

    tags = [
        ver["format"] if ver["exists"] else "—",
        format_size(ver["size_bytes"]),
        f"{model['params_b']:g} B params",
        f"{model['active_b']:g} B active",
    ]
    licence_line = model["licence"] + (
        f" — {model['licence_note']}" if model["licence_note"] else ""
    )
    scope = scope_from_machine(machine)
    detection = runtime_detection_from_machine(machine)
    os_update_state = osupdates.os_updates_from_machine(machine)

    record = {
        **_local_fields("check record computed from the file on disk"),
        "id": model["check_record_id"],
        "model_id": model["id"],
        "model_name": model["name"],
        "quant": model["quant"],
        "title": f"{model['name']} · {model['quant']}",
        "file_name": ver["file_name"],
        "status": ver["status"],
        "status_label": ver["status_label"],
        "tags": tags,
        "source": f"Local data — {ver['display_path']}",
        "commit": None,
        "sha256": ver["sha256"],
        "expected_sha256": ver["expected_sha256"],
        "pin_ok": ver["verified"],
        "format": ver["format_detail"],
        "licence": licence_line,
        "licence_name": model["licence"],
        "checked_at": ver["checked_at"],
        "checked_at_label": ver["checked_at_label"],
        "recheck": "on demand — run the check again at any time",
        "attached_to": (
            "deployment record once the file is verified" if ver["verified"] else "—"
        ),
        "note": (
            "A check record is evidence, not a guarantee. It records what was "
            "inspected on this machine, when, and exactly which bytes on disk were "
            "hashed against the pin in console/data/pins.json."
        ),
        "checks": ver["checks"],
        "refused": (
            [] if ver["verified"]
            else [{"title": ver["status_label"], "detail": ver["reason"] or "Not verified."}]
        ),
        "run_mode": (
            catalog.run_mode_text(fit, vram) if machine is not None
            else "Set at fit time for this machine"
        ),
        "fit": fit,
        "verified": ver["verified"],
        "install_allowed": install_allowed,
        "refusal_reason": refusal_reason,
        "runtime_detection": detection,
        "os_updates": os_update_state,
        "probe_scope": scope,
        "scope_warning": scope["warning"],
    }
    return recordauth.apply_authentication(record, data_dir, "check")


def _verification_summary(ver: dict) -> dict:
    keys = (
        "model_id", "file_name", "display_path", "exists", "size_bytes", "size_gb",
        "sha256", "expected_sha256", "pin_size_bytes", "format", "format_detail",
        "format_ok", "checked_at", "checked_at_label", "verified", "status",
        "status_label", "reason", "checks_passed", "checks_total",
    )
    return {key: ver[key] for key in keys}


def install_payload(data_dir: str, model_id: str | None, need: str | None,
                    machine: dict | None = None, context_tokens=None,
                    file_arg: str | None = None) -> dict | None:
    if model_id is None:
        return None
    models, _error = load_catalogue(data_dir)
    model = _model_by_id(models, model_id)
    if model is None:
        return None
    pins, _pin_error = load_pins(data_dir)
    need_id = catalog.normalise_need(need)
    context = catalog.clamp_context(context_tokens)
    fit = catalog.fit_model(model, machine, context, sample=False)
    fit_ok = fit["verdict"] != "wont_fit"
    ver = verify_model(data_dir, model, pins, file_arg) if file_arg else None

    if ver is None:
        steps = [{
            "key": "locate",
            "label": f"No file selected — point at the model file for {model['name']}",
            "meta": f"expected {model['file']}",
            "passed": None,
            "sample": False,
        }]
        install_allowed = False
        refusal_reason = "No file selected."
    else:
        install_allowed = bool(ver["verified"] and fit_ok)
        if not ver["verified"]:
            refusal_reason = ver["reason"]
        elif not fit_ok:
            refusal_reason = f"Refused: {fit['detail']} on this machine."
        else:
            refusal_reason = None

        size_label = format_size(ver["size_bytes"])
        pin_label = (
            f"pinned {ver['expected_sha256']}" if ver["expected_sha256"]
            else "no expected-hash pin in pins.json"
        )
        steps = [
            {
                "key": "file",
                "label": (
                    f"File found — {ver['display_path']}" if ver["exists"]
                    else f"File not found — {ver['display_path']}"
                ),
                "meta": size_label if ver["exists"] else "missing",
                "passed": bool(ver["exists"]),
                "sample": False,
            },
            {
                "key": "format",
                "label": f"Format detected — {ver['format']}",
                "meta": ver["format_detail"],
                "passed": bool(ver["format_ok"]),
                "sample": False,
            },
            {
                "key": "pin",
                "label": "Expected-hash pin" if ver["pin_present"] else "No expected-hash pin",
                "meta": pin_label,
                "passed": bool(ver["pin_present"]),
                "sample": False,
            },
            {
                "key": "hash",
                "label": (
                    "SHA-256 matches the pin" if ver["hash_ok"]
                    else "SHA-256 does not match the pin"
                ),
                "meta": ver["sha256"] or "not computed",
                "passed": bool(ver["hash_ok"]),
                "sample": False,
            },
            {
                "key": "size",
                "label": (
                    "Size matches the pin" if ver["size_ok"]
                    else "Size does not match the pin"
                ),
                "meta": size_label,
                "passed": bool(ver["size_ok"]),
                "sample": False,
            },
            {
                "key": "result",
                "label": (
                    "Verified — install allowed" if install_allowed
                    else "REFUSED — file not installed"
                ),
                "meta": ver["checked_at_label"],
                "passed": install_allowed,
                "sample": False,
            },
        ]

    return {
        **_local_fields("verifies a file on disk; downloads nothing"),
        "model_id": model["id"],
        "model_name": model["name"],
        "quant": model["quant"],
        "need": need_id,
        "context_tokens": context,
        "fit": fit,
        "awaiting_file": ver is None,
        "expected_file": model["file"],
        "file_arg": file_arg,
        "verification": _verification_summary(ver) if ver else None,
        "install_allowed": install_allowed,
        "refusal_reason": refusal_reason,
        "install_note": (
            "Nothing is downloaded. The console verifies the file you point at "
            "against the expected-hash pin in console/data/pins.json and refuses it "
            "on any mismatch."
        ),
        "steps": steps,
        "test_questions": [],
        "acceptance_note": (
            "No acceptance test is run from this screen. Chat, document search, "
            "speed measurement and the three-question acceptance test live under "
            "Local runtime and write their results into the deployment record."
        ),
    }


def _recheck_section(data_dir: str) -> dict:
    """Latest re-check report from ``<data_dir>/recheck.json`` (never invented)."""
    path = os.path.join(data_dir, RECHECK_FILE)
    empty = {
        "run": False,
        "ok": None,
        "status_label": "NOT RUN",
        "label": NO_RECHECK_LABEL,
        "run_at": None,
        "run_at_label": None,
        "pinned": 0,
        "checked": 0,
        "matched": 0,
        "failed": 0,
        "failed_ids": [],
        "report_file": RECHECK_FILE,
        "results": [],
        "sample": False,
    }
    if not os.path.isfile(path):
        return empty
    try:
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return {**empty, "label": f"Could not read console/data/{RECHECK_FILE} — run python -m tico_console --recheck again"}
    if not isinstance(report, dict) or not isinstance(report.get("results"), list):
        return empty
    results = []
    for raw in report["results"]:
        if not isinstance(raw, dict):
            continue
        results.append({
            "model_id": raw.get("model_id"),
            "model_name": raw.get("model_name"),
            "file": raw.get("file"),
            "status": raw.get("status"),
            "ok": bool(raw.get("ok")),
            "reason": raw.get("reason"),
            "sha256": raw.get("sha256"),
            "expected_sha256": raw.get("expected_sha256"),
            "size_bytes": raw.get("size_bytes"),
            "pinned_size_bytes": raw.get("pinned_size_bytes"),
            "checked_at": raw.get("checked_at"),
            "checked_at_label": raw.get("checked_at_label"),
        })
    failed = [entry for entry in results if not entry["ok"]]
    ok = bool(report.get("ok")) and not failed and bool(results)
    status_label = "MATCHED" if ok else "CHANGED OR MISSING"
    total = len(results)
    matched = total - len(failed)
    run_label = report.get("run_at_label")
    if ok:
        label = f"MATCHED — {matched} of {total} pinned files match · latest re-check {run_label}"
    else:
        failed_ids = [str(entry["model_id"]) for entry in failed]
        label = (
            f"CHANGED OR MISSING — {len(failed)} of {total} pinned files failed "
            f"re-check ({', '.join(failed_ids)}) · latest {run_label}"
        )
    return {
        "run": True,
        "ok": ok,
        "status_label": status_label,
        "label": label,
        "run_at": report.get("run_at"),
        "run_at_label": run_label,
        "pinned": total,
        "checked": report.get("checked", total),
        "matched": matched,
        "failed": len(failed),
        "failed_ids": [entry["model_id"] for entry in failed],
        "report_file": RECHECK_FILE,
        "results": results,
        "sample": False,
    }


def _watch_next_check(data_dir: str) -> str | None:
    """Next scheduled watch check label from the latest watch result, if any."""
    path = os.path.join(data_dir, WATCH_RESULT_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    label = doc.get("next_check_at_label")
    if isinstance(label, str) and label.strip():
        return label.strip()
    return None


def _providers_network_state(data_dir: str) -> tuple[bool, str | None]:
    """Whether an owner-enabled remote catalog provider can make network checks."""
    path = os.path.join(data_dir, "providers.json")
    if not os.path.isfile(path):
        return False, None
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return False, "console/data/providers.json could not be read"
    raw = doc.get("providers") if isinstance(doc, dict) else doc
    if not isinstance(raw, list):
        return False, "console/data/providers.json is not a valid provider list"
    for entry in raw:
        if (isinstance(entry, dict) and entry.get("enabled") is True
                and entry.get("kind") == "remote_catalog"):
            return True, None
    return False, None


def deployment_payload(data_dir: str, model_id: str | None, need: str | None,
                       machine: dict | None, context_tokens=None,
                       file_arg: str | None = None,
                       runtime_state: dict | None = None,
                       benchmarks: dict | None = None,
                       acceptances: dict | None = None,
                       index: dict | None = None) -> dict | None:
    if model_id is None:
        return None
    models, _error = load_catalogue(data_dir)
    model = _model_by_id(models, model_id)
    if model is None:
        return None
    pins, _pin_error = load_pins(data_dir)
    need_id = catalog.normalise_need(need)
    context = catalog.clamp_context(context_tokens)
    fit = catalog.fit_model(model, machine, context, sample=False)
    summary = catalog.machine_summary(machine)
    scope = scope_from_machine(machine)
    detection = runtime_detection_from_machine(machine)
    os_update_state = osupdates.os_updates_from_machine(machine)
    ver = verify_model(data_dir, model, pins, file_arg)

    if not ver["verified"]:
        return {
            **_local_fields(),
            "blocked": True,
            "verified": False,
            "blocked_reason": ver["reason"] or "The model file is not verified.",
            "record_id": None,
            "runtime_detection": detection,
            "os_updates": os_update_state,
            "probe_scope": scope,
            "scope_warning": scope["warning"],
            "model": {
                "id": model["id"],
                "name": model["name"],
                "quant": model["quant"],
                "licence": model["licence"],
                "licence_note": model["licence_note"],
            },
            "file": _verification_summary(ver),
            "fit": fit,
            "need": need_id,
            "context_tokens": context,
            "machine": summary,
            "recheck": _recheck_section(data_dir),
        }

    next_check = _watch_next_check(data_dir)
    now, _iso, label = _stamp()
    record_id = f"DR-LOCAL-{now:%Y%m%d}-{ver['sha256'][:8]}"
    assessment = assess(machine or {})
    vram_total = summary["vram_gb"]
    size_gb = ver["size_gb"] if ver["size_gb"] is not None else model["size_gb"]

    if runtime_state and runtime_state.get("configured"):
        runtime_text = (
            f"Runtime configured on loopback at {runtime_state.get('host_label') or '127.0.0.1'} "
            f"· model {runtime_state.get('runtime_model') or '—'} (not queried to build this record)"
        )
    elif runtime_state:
        runtime_text = runtime_state.get("runtime_notice") or (
            "No runtime configured — the console verified the file; no runtime is configured."
        )
    else:
        runtime_text = (
            "No runtime configured — the console verified the file; no runtime is configured."
        )

    benchmark = (benchmarks or {}).get(model["id"]) if isinstance(benchmarks, dict) else None
    if isinstance(benchmark, dict) and benchmark.get("measured"):
        bench_summary = benchmark.get("summary") or {}
        measured = {
            "prompt_tps": None,
            "decode_tps": bench_summary.get("decode_tps_median"),
            "overall_tps": bench_summary.get("overall_tps_median"),
            "ttft_ms": bench_summary.get("ttft_ms_median"),
            "vram_used_gb": None,
            "vram_total_gb": vram_total,
            "warm_start_s": None,
            "cold_start_s": None,
            "runs": len(benchmark.get("runs") or []),
            "measured_at_label": benchmark.get("measured_at_label"),
            "label": benchmark.get("label") or "Measured on this machine",
            "measured": True,
            "sample": False,
        }
    else:
        measured = {
            "prompt_tps": None,
            "decode_tps": None,
            "overall_tps": None,
            "ttft_ms": None,
            "vram_used_gb": None,
            "vram_total_gb": vram_total,
            "warm_start_s": None,
            "cold_start_s": None,
            "runs": 0,
            "measured_at_label": None,
            "label": "Not measured — run Speed measurement under Local runtime to record real timings",
            "measured": False,
            "sample": False,
        }

    index_chunks = len(index.get("chunks") or []) if isinstance(index, dict) else 0
    if index_chunks:
        index_files = len(index.get("indexed") or [])
        data_section = {
            "label": (
                f"Indexed {index_files} files · {index_chunks} chunks from "
                f"{index.get('folder_label') or index.get('folder')} (local, read-only)"
            ),
            "indexed": True,
            "files": index_files,
            "chunks": index_chunks,
            "folder": index.get("folder_label") or index.get("folder"),
            "sample": False,
        }
    else:
        data_section = {
            "label": "Not indexed — no folder has been indexed in Document search",
            "indexed": False,
            "files": 0,
            "chunks": 0,
            "folder": None,
            "sample": False,
        }

    acceptance_result = (
        (acceptances or {}).get(model["id"]) if isinstance(acceptances, dict) else None
    )
    if (isinstance(acceptance_result, dict)
            and isinstance(acceptance_result.get("questions"), list)
            and acceptance_result["questions"]):
        acceptance_questions = []
        for raw_question in acceptance_result["questions"]:
            if not isinstance(raw_question, dict):
                continue
            total_ms = raw_question.get("total_ms")
            cited_markers = raw_question.get("cited_markers") or []
            grounded = bool(raw_question.get("grounded", bool(cited_markers)))
            marker_only = bool(raw_question.get("marker_only"))
            answer_status = raw_question.get("answer_status") or (
                "grounded" if grounded else ("marker_only" if marker_only else "ungrounded")
            )
            acceptance_questions.append({
                "n": raw_question.get("n"),
                "question": raw_question.get("question"),
                "answer": raw_question.get("answer") or "",
                "citations": raw_question.get("citations") or [],
                "citations_ok": bool(raw_question.get("citations_ok")),
                "cited_markers": cited_markers,
                "grounded": grounded,
                "marker_only": marker_only,
                "answer_status": answer_status,
                "prose_words": raw_question.get("prose_words"),
                "no_support": bool(raw_question.get("no_support")),
                "ttft_ms": raw_question.get("ttft_ms"),
                "total_ms": total_ms,
                "completion_tokens": raw_question.get("completion_tokens"),
                "decode_tps": raw_question.get("decode_tps"),
                "seconds": round(total_ms / 1000.0, 2) if isinstance(total_ms, (int, float)) else None,
                "reviewer_decision": raw_question.get("reviewer_decision") or "not_recorded",
                "error": raw_question.get("error"),
                "answered_at_label": raw_question.get("answered_at_label"),
            })
        status = acceptance_result.get("status") or "recorded"
        acceptance = {
            "status": status,
            "label": acceptance_result.get("status_label") or ("RECORDED" if status == "recorded" else "INCOMPLETE"),
            "run_at_label": acceptance_result.get("run_at_label"),
            "min_answer_words": acceptance_result.get("min_answer_words"),
            "questions": acceptance_questions,
            "note": acceptance_result.get("note") or "",
            "sample": False,
        }
    else:
        acceptance = {
            "status": "not_run",
            "label": "NOT RUN",
            "run_at_label": None,
            "questions": [],
            "note": (
                "No acceptance test was run: enter three questions in the Acceptance "
                "test screen (Local runtime) and run it; the result is written into "
                "this record."
            ),
            "sample": False,
        }

    record = {
        **_local_fields("deployment record built from verified state"),
        "blocked": False,
        "verified": True,
        "unsigned": True,
        "signature": {
            "signed": False,
            "note": (
                "This record is unsigned in the public-key sense: no signing key or "
                "certificate exists in this build, so nothing here proves who "
                "produced it to a third party. It is a local report built from the "
                "verified file hash, the verification time, this machine's probe and "
                "any runtime results recorded locally. It carries keyed authentication "
                "(HMAC-SHA256) instead — not a public signature; anyone holding the "
                "record key can produce a valid tag."
            ),
        },
        "record_id": record_id,
        "date": label,
        "client": {
            "name": "This machine",
            "machine_id": summary["hostname"] or "unknown",
            "sample": False,
        },
        "machine": summary,
        "runtime_detection": detection,
        "os_updates": os_update_state,
        "probe_scope": scope,
        "scope_warning": scope["warning"],
        "assessment": {
            "label": assessment["label"],
            "tier": assessment["tier"],
            "headline": assessment["headline"],
        },
        "model": {
            "id": model["id"],
            "name": model["name"],
            "quant": model["quant"],
            "file_name": ver["file_name"],
            "sha256": ver["sha256"],
            "expected_sha256": ver["expected_sha256"],
            "licence": model["licence"],
            "licence_note": model["licence_note"],
            "size_gb": size_gb,
            "size_bytes": ver["size_bytes"],
        },
        "need": need_id,
        "context_tokens": context,
        "fit": fit,
        "runtime": runtime_text,
        "measured": measured,
        "startup": "Not measured",
        "data": data_section,
        "checks_label": (
            f"{ver['checks_passed']} of {ver['checks_total']} checks passed · "
            f"verified {ver['checked_at_label']}"
        ),
        "recheck": _recheck_section(data_dir),
        "rollback": "Not created — nothing on this machine was changed",
        "acceptance": acceptance,
        "package": copy.deepcopy(LOCAL_PACKAGE),
        "installed_by": (
            f"Local console on {summary['hostname'] or 'this machine'} — {label}"
        ),
        "accepted_by": "Unsigned — no acceptance signature exists",
        "next_check": next_check,
    }
    return recordauth.apply_authentication(record, data_dir, "deployment")


def home_payload(data_dir: str, model_id: str | None, machine: dict | None,
                 context_tokens=None, need: str | None = None,
                 watch: dict | None = None) -> dict | None:
    """Home payload for local mode: local status from this machine plus watch results."""
    models, cat_error = load_catalogue(data_dir)
    pins, pin_error = load_pins(data_dir)
    need_id = catalog.normalise_need(need)
    context = catalog.clamp_context(context_tokens)
    summary = catalog.machine_summary(machine)
    cfg = runtime.load_runtime_config(data_dir)
    runtime_note = (
        f"runtime configured at {cfg['host_label']} · model {cfg['model']}"
        if cfg["configured"]
        else (cfg["notice"] or "No runtime configured.")
    )
    network_on, network_error = _providers_network_state(data_dir)

    model = None
    if model_id is not None:
        model = _model_by_id(models, model_id)
        if model is None:
            return None
    elif models:
        model = models[0]

    ver = verify_model(data_dir, model, pins) if model else None
    if model is not None:
        title = f"{model['name']} · {model['quant']}"
        state_sub = (
            "● verified on disk" if (ver and ver["verified"])
            else (ver["status_label"] if ver else "not checked")
        )
        installed = {
            "model_id": model["id"],
            "model_name": model["name"],
            "quant": model["quant"],
            "sha256": (ver["sha256"] if ver and ver["sha256"] else (ver["expected_sha256"] if ver else None)),
            "state": (
                "verified on disk — SHA-256 matches the pin" if (ver and ver["verified"])
                else (ver["status_label"] if ver else "no local model")
            ),
            "loaded": runtime_note,
            "sample": False,
        }
    else:
        title = "No local model in catalogue"
        state_sub = "catalogue empty"
        installed = {
            "model_id": None,
            "model_name": None,
            "quant": None,
            "sha256": None,
            "state": "no local model",
            "loaded": runtime_note,
            "sample": False,
        }

    vram = summary["vram_gb"]
    package = LOCAL_PACKAGE
    if network_on:
        network_value = "On — read-only catalog checks"
        network_sub = (
            "checks the enabled provider's read-only catalog and model source page; "
            "nothing is uploaded or sent anywhere"
        )
    else:
        network_value = "Off — local checks only"
        network_sub = (
            network_error
            or "no remote catalog provider is enabled — nothing leaves this machine"
        )
    stats = [
        {
            "label": "Model on this machine",
            "value": title,
            "sub": state_sub,
        },
        {
            "label": "GPU memory",
            "value": f"{vram:g} GB total (this machine)" if vram else "No GPU detected",
            "sub": "live usage not measured by the console",
        },
        {
            "label": "Network checks",
            "value": network_value,
            "sub": network_sub,
        },
        {
            "label": "Package",
            "value": f"{package['edition']} · {package['updates']}",
            "sub": f"{package['expires_label']} · self-contained",
        },
    ]

    watch = watch if isinstance(watch, dict) else None
    raw_notifications = watch.get("notifications") if watch else None
    items: list[dict] = []
    for index, raw in enumerate(raw_notifications or [], start=1):
        if not isinstance(raw, dict):
            continue
        level = str(raw.get("level") or "info")
        items.append({
            "id": str(raw.get("key") or f"notification-{index}"),
            "kind": str(raw.get("category") or "watch"),
            "pill": {
                "ok": "ok", "warn": "warn", "bad": "bad", "error": "bad",
            }.get(level, "acc"),
            "label": str(raw.get("label") or level.upper()),
            "title": str(raw.get("title") or ""),
            "body": str(raw.get("body") or ""),
            "at_label": raw.get("at_label"),
            "action": None,
            "action_route": None,
            "sample": False,
        })

    has_result = isinstance(watch, dict) and isinstance(watch.get("result"), dict)
    if items:
        empty_state = None
    elif not has_result:
        empty_state = {
            "title": "No watch result yet",
            "body": (
                "Press Check now to run the local security & model watch. Results are "
                "stored in console/data/watch-result.json with timestamps."
            ),
        }
    else:
        empty_state = {
            "title": "No notifications",
            "body": "The latest watch check produced no notifications.",
        }

    disk_label = (
        f"{summary['free_disk_gb']:,.0f} GB (this machine)"
        if summary["free_disk_gb"] else "not reported"
    )
    last_check = (
        f"verified {ver['checked_at_label']}" if (ver and ver["verified"])
        else (ver["status_label"] if ver else "no model to check")
    )
    benchmark = None
    if model is not None:
        try:
            with open(os.path.join(data_dir, BENCHMARK_FILE), encoding="utf-8") as handle:
                bench_doc = json.load(handle)
            raw_bench = (
                (bench_doc.get("results") or {}).get(model["id"])
                if isinstance(bench_doc, dict) else None
            )
            if isinstance(raw_bench, dict) and raw_bench.get("measured"):
                benchmark = raw_bench
        except (OSError, ValueError, UnicodeDecodeError):
            benchmark = None
    if benchmark:
        spark_caption = (
            (benchmark.get("label") or "Measured on this machine")
            + (" · " + str(benchmark.get("measured_at_label") or "") if benchmark.get("measured_at_label") else "")
        )
        spark_today = (
            f"{benchmark.get('summary', {}).get('decode_tps_median')} t/s"
            if isinstance(benchmark.get("summary"), dict)
            and benchmark["summary"].get("decode_tps_median") is not None
            else None
        )
    else:
        spark_caption = "No speed history — run Speed measurement under Local runtime"
        spark_today = None

    footer = (
        f"{package['label']} · {package['updates']} · nothing expires · "
        f"{len(models or [])} local models · network checks "
        f"{'on' if network_on else 'off'}"
    )
    if watch is not None and watch.get("checked_at_label"):
        footer += f" · last watch check {watch['checked_at_label']}"

    return {
        **_local_fields(),
        "empty_state": empty_state,
        "installed": installed,
        "stats": stats,
        "items": items,
        "machine": {
            **summary,
            "disk_label": disk_label,
            "gpu_memory_label": (
                f"{vram:g} GB total (this machine)" if vram else "No GPU detected"
            ),
            "last_check": last_check,
            "rollback": "not created (nothing on this machine was changed)",
            "model_loaded": runtime_note,
            "runtime_configured": cfg["configured"],
            "installed_label": (
                f"verified {ver['checked_at_label']}" if (ver and ver["verified"])
                else "not verified"
            ),
        },
        "runtime": {
            "configured": cfg["configured"],
            "notice": cfg["notice"],
            "host_label": cfg["host_label"],
            "runtime_model": cfg["model"],
        },
        "sparkline_points": None,
        "sparkline_caption": spark_caption,
        "sparkline_today": spark_today,
        "network_checks": "on" if network_on else "off",
        "verified_models": len(models or []),
        "catalogue_models": len(models or []),
        "package": copy.deepcopy(package),
        "footer": footer,
        "need": need_id,
        "context_tokens": context,
        "config_error": cat_error or pin_error,
    }
