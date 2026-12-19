# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.watch — local security & model watch.

A scheduled (and on-demand) check that runs inside the console process and
writes its result to ``console/data/watch-result.json``. Every check states
what it is and what it is not; nothing is sent anywhere (no email, webhook or
push).

Checks
------
1. **Model file integrity** — re-uses ``recheck.run_recheck``: size and streamed
   SHA-256 of every pinned model file against ``console/data/pins.json``.
2. **Load safety** — reads the file header of each listed model file to report
   whether its format is weights-only (GGUF) or something that can execute code
   when loaded (pickle, an executable, an archive, an unknown format). It is a
   format property, not a malware scan.
3. **Runtime advisories** — compares the runtime name and version read from
   this machine (``probe.json`` entries + ``<executable> --version``) with the
   owner-supplied advisory list in ``console/data/advisories.json``. No list →
   says so and compares nothing. No advisory data comes from anywhere else.
4. **Model source status** — only when an owner-enabled ``remote_catalog``
   provider exists: fetches the catalogue model's source page (read-only HTTPS
   GET via ``providers.fetch_provider_json``) and reports whether it still
   exists and whether the licence or revision changed since the last look.
5. **Model suggestions** — only when an owner-enabled ``remote_catalog``
   provider exists: reads the cached provider catalog (refreshed read-only) and
   lists newer entries whose size fits this machine's GPU memory / RAM and free
   disk, each with a plain reason. Nothing is downloaded or installed; the
   console keeps using the model named in ``console/data/runtime.json``.

Configuration lives in ``console/data/watch.json`` (git-ignored):::

    {"version": 1, "enabled": true, "interval_minutes": 60}

Missing or invalid configuration falls back to the defaults with a warning.
``WatchScheduler`` runs a daemon thread: one startup check, then one check per
interval; configuration is re-read while waiting so edits apply without a
restart. Corrupted previous results are ignored and rebuilt on the next run.
"""

from __future__ import annotations

import copy
import datetime
import json
import os
import re
import subprocess
import threading
import time

from . import (
    catalog, localdata, osupdates, probe, product, providers, recheck, runtime,
    sample_data,
)

WATCH_FILE = "watch.json"
ADVISORIES_FILE = "advisories.json"
RESULT_FILE = "watch-result.json"
DEFAULT_INTERVAL_MINUTES = 60
MIN_INTERVAL_MINUTES = 1
MAX_INTERVAL_MINUTES = 1440
MAX_NOTIFICATIONS = 100
MAX_ADVISORIES_BYTES = 256 * 1024
MAX_SUGGESTIONS = 5
MAX_VERSION_OUTPUT = 4096
VERSION_TIMEOUT_S = 3.0
VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_RUN_LOCK = threading.Lock()

STATE_LABELS = {
    "ok": "OK",
    "warn": "WARNING",
    "bad": "PROBLEM",
    "off": "OFF",
    "not_configured": "NOT CONFIGURED",
    "error": "ERROR",
    "unavailable": "UNAVAILABLE",
}

CHECK_ORDER = (
    "integrity", "load_safety", "advisories", "source_status", "suggestions",
    "os_updates",
)

CHECK_TITLES = {
    "integrity": "Model file integrity",
    "load_safety": "Load safety",
    "advisories": "Runtime advisories",
    "source_status": "Model source status",
    "suggestions": "Model suggestions",
    "os_updates": "OS security updates",
}

CHECK_IS = {
    "integrity": (
        "Compares the size and streamed SHA-256 of each pinned model file on disk "
        "with the pin in console/data/pins.json."
    ),
    "load_safety": (
        "Reads the first bytes of each listed model file to tell whether its format "
        "is weights-only (GGUF) or a format that can execute code when loaded, such "
        "as pickle."
    ),
    "advisories": (
        "Compares the runtime name and version read from this machine with the "
        "owner-supplied advisory list in console/data/advisories.json."
    ),
    "source_status": (
        "Fetches the current model's source page from its enabled provider (one "
        "read-only GET) to see whether the page still exists and whether the "
        "licence or revision changed since the last look."
    ),
    "suggestions": (
        "Reads the enabled provider catalog (read-only, cached under console/data) "
        "and lists newer entries whose size fits this machine's GPU memory, system "
        "RAM and free disk."
    ),
    "os_updates": (
        "Runs a read-only query of this machine's own package manager or local "
        "update cache to count pending operating-system security updates."
    ),
}

CHECK_IS_NOT = {
    "integrity": (
        "Not a malware scan and not a signature check — it only tells you whether "
        "the bytes changed since the pin was recorded."
    ),
    "load_safety": (
        "Not a malware scan and not proof the file is safe — it is a format property "
        "read from the file header only."
    ),
    "advisories": (
        "Not a live vulnerability database: it knows only the advisories the owner "
        "put in that file, and no advisory data is fetched from anywhere. No list "
        "means no comparison."
    ),
    "source_status": (
        "Not a legal review and not a download: it only compares the page's licence "
        "and revision fields with the last look; nothing is downloaded or installed."
    ),
    "suggestions": (
        "Not a download, not an install and not a recommendation — the console keeps "
        "using the model named in console/data/runtime.json. Sizes come from the "
        "catalog, not from a file on disk."
    ),
    "os_updates": (
        "Not an install, not a full vulnerability scan and not a network fetch — the "
        "console never installs updates, needs no admin rights and never reboots. The "
        "exact admin commands to list and install updates are shown for you to run."
    ),
}

NETWORK_MESSAGE_ON = (
    "Network checks are on: each enabled remote catalog provider is read with "
    "read-only HTTPS GETs (cached catalog and model source page). Nothing is sent "
    "anywhere — no email, webhook or push."
)
NETWORK_MESSAGE_OFF = (
    "Network checks are off — no remote catalog provider is enabled in "
    "console/data/providers.json. Only local checks ran."
)


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #

def _now_moment(now=None) -> datetime.datetime:
    if now is None:
        return datetime.datetime.now().astimezone()
    if isinstance(now, str):
        moment = datetime.datetime.fromisoformat(now)
        return moment if moment.tzinfo is not None else moment.astimezone()
    return now if now.tzinfo is not None else now.astimezone()


def _iso_label(moment: datetime.datetime) -> tuple[str, str]:
    return (
        moment.isoformat(timespec="seconds"),
        moment.strftime("%d %b %Y, %H:%M:%S (local)"),
    )


def _parse_iso_date(text):
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = text.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def _check(key: str, state: str, summary: str, items, is_text: str,
           is_not: str, *, network: bool = False) -> dict:
    return {
        "key": key,
        "title": CHECK_TITLES[key],
        "state": state,
        "state_label": STATE_LABELS.get(state, str(state).upper()),
        "summary": summary,
        "items": list(items or []),
        "is": is_text,
        "is_not": is_not,
        "network": bool(network),
        "sample": False,
    }


# --------------------------------------------------------------------------- #
# Configuration: watch.json
# --------------------------------------------------------------------------- #

def load_watch_config(data_dir: str | None) -> tuple[dict, dict]:
    """Return ``(config, info)``. Missing or invalid values fall back to defaults."""
    config = {
        "version": 1,
        "enabled": True,
        "interval_minutes": DEFAULT_INTERVAL_MINUTES,
    }
    info = {"file": WATCH_FILE, "present": False, "error": None, "warnings": []}
    if not data_dir:
        info["error"] = "no data directory"
        return config, info
    path = os.path.join(data_dir, WATCH_FILE)
    if not os.path.isfile(path):
        info["warnings"].append(
            f"{WATCH_FILE} not present — using defaults (every "
            f"{DEFAULT_INTERVAL_MINUTES} min)"
        )
        return config, info
    info["present"] = True
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except OSError as error:
        info["error"] = f"could not read {WATCH_FILE}: {error}"
        return config, info
    except (ValueError, UnicodeDecodeError) as error:
        info["error"] = f"invalid JSON in {WATCH_FILE}: {error}"
        return config, info
    if not isinstance(doc, dict):
        info["error"] = f"{WATCH_FILE} must contain a JSON object"
        return config, info

    enabled = doc.get("enabled", True)
    if isinstance(enabled, bool):
        config["enabled"] = enabled
    else:
        info["warnings"].append(
            f"{WATCH_FILE} 'enabled' must be true or false — using true"
        )

    raw_interval = doc.get("interval_minutes", DEFAULT_INTERVAL_MINUTES)
    if (isinstance(raw_interval, bool)
            or not isinstance(raw_interval, (int, float))
            or float(raw_interval) != int(raw_interval)):
        info["warnings"].append(
            f"{WATCH_FILE} 'interval_minutes' must be a whole number — using "
            f"{DEFAULT_INTERVAL_MINUTES}"
        )
    else:
        value = int(raw_interval)
        if value < MIN_INTERVAL_MINUTES or value > MAX_INTERVAL_MINUTES:
            info["warnings"].append(
                f"{WATCH_FILE} 'interval_minutes' must be {MIN_INTERVAL_MINUTES}-"
                f"{MAX_INTERVAL_MINUTES} — using {DEFAULT_INTERVAL_MINUTES}"
            )
        else:
            config["interval_minutes"] = value
    return config, info


# --------------------------------------------------------------------------- #
# Advisory list: advisories.json (owner-supplied)
# --------------------------------------------------------------------------- #

def load_advisories(data_dir: str | None) -> tuple[list[dict] | None, dict]:
    """Return ``(entries, info)``. ``entries`` is None when absent/invalid/empty."""
    info = {
        "file": ADVISORIES_FILE,
        "present": False,
        "error": None,
        "skipped": 0,
        "count": 0,
    }
    if not data_dir:
        info["error"] = "no data directory"
        return None, info
    path = os.path.join(data_dir, ADVISORIES_FILE)
    if not os.path.isfile(path):
        return None, info
    info["present"] = True
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_ADVISORIES_BYTES + 1)
    except OSError as error:
        info["error"] = f"could not read {ADVISORIES_FILE}: {error}"
        return None, info
    if len(raw) > MAX_ADVISORIES_BYTES:
        info["error"] = (
            f"{ADVISORIES_FILE} is too large (limit {MAX_ADVISORIES_BYTES} bytes)"
        )
        return None, info
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        info["error"] = f"invalid JSON in {ADVISORIES_FILE}: {error}"
        return None, info
    raw_entries = doc.get("advisories") if isinstance(doc, dict) else doc
    if not isinstance(raw_entries, list):
        info["error"] = (
            f"{ADVISORIES_FILE} must contain an object with an 'advisories' list"
        )
        return None, info

    entries: list[dict] = []
    skipped = 0
    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            skipped += 1
            continue
        adv_id = raw_entry.get("id")
        runtime_label = raw_entry.get("runtime")
        if (not isinstance(adv_id, str) or not adv_id.strip()
                or not isinstance(runtime_label, str) or not runtime_label.strip()):
            skipped += 1
            continue
        affected = raw_entry.get("affected_versions", "*")
        if affected is None:
            affected = "*"
        if not isinstance(affected, str) or not affected.strip():
            skipped += 1
            continue
        severity = raw_entry.get("severity")
        severity = (
            severity.strip().lower()
            if isinstance(severity, str) and severity.strip() else "unspecified"
        )
        summary = raw_entry.get("summary")
        summary = summary.strip() if isinstance(summary, str) else ""
        fixed_in = raw_entry.get("fixed_in")
        fixed_in = (
            fixed_in.strip()
            if isinstance(fixed_in, str) and fixed_in.strip() else None
        )
        entries.append({
            "id": adv_id.strip(),
            "runtime": runtime_label.strip(),
            "affected_versions": affected.strip(),
            "severity": severity,
            "summary": summary,
            "fixed_in": fixed_in,
        })
    info["skipped"] = skipped
    info["count"] = len(entries)
    if not entries:
        return None, info
    return entries, info


def parse_version(text) -> tuple[int, ...] | None:
    """Read a dotted version (major.minor[.patch]) from text."""
    if not isinstance(text, str):
        return None
    match = VERSION_RE.search(text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def _padded_version(parts: tuple[int, ...]) -> tuple[int, int, int]:
    padded = list(parts[:3])
    while len(padded) < 3:
        padded.append(0)
    return (padded[0], padded[1], padded[2])


def version_matches(version: str, expression: str) -> bool:
    """True when ``version`` satisfies the comparator expression.

    Supports ``*`` and whitespace/comma-separated comparators ``< <= > >= == !=
    =`` against dotted versions, e.g. ``>=1.0.0 <1.2.0``. All comparators must
    hold (logical AND).
    """
    current = parse_version(version)
    if current is None:
        return False
    expr = (expression or "").strip()
    if not expr or expr == "*":
        return True
    tokens = [token for token in re.split(r"[\s,]+", expr) if token]
    if not tokens:
        return True
    current_padded = _padded_version(current)
    for token in tokens:
        if token == "*":
            continue
        match = re.match(r"^(<=|>=|==|!=|<|>|=)?\s*(.+)$", token)
        if not match:
            return False
        operator = match.group(1) or "=="
        if operator == "=":
            operator = "=="
        target = parse_version(match.group(2))
        if target is None:
            return False
        target_padded = _padded_version(target)
        if operator == ">=" and not current_padded >= target_padded:
            return False
        if operator == "<=" and not current_padded <= target_padded:
            return False
        if operator == ">" and not current_padded > target_padded:
            return False
        if operator == "<" and not current_padded < target_padded:
            return False
        if operator == "==" and not current_padded == target_padded:
            return False
        if operator == "!=" and not current_padded != target_padded:
            return False
    return True


def _run_version_command(path: str):
    """Run ``<executable> --version`` (no shell) and return (code, output text)."""
    completed = subprocess.run(
        [path, "--version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=VERSION_TIMEOUT_S,
        shell=False,
    )
    raw = completed.stdout or b""
    return completed.returncode, raw[:MAX_VERSION_OUTPUT].decode("utf-8", errors="replace")


def detect_runtime_versions(machine: dict | None, *, version_runner=None,
                            executable_resolver=None, path: str | None = None,
                            pathext: str | None = None,
                            is_windows: bool | None = None) -> dict:
    """Read a version for each runtime found from probe.json on this machine."""
    detection = probe.runtime_detection_from_machine(machine)
    result = {
        "configured": detection.get("configured") is True,
        "reason": detection.get("reason"),
        "message": detection.get("message"),
        "runtimes": [],
    }
    if not result["configured"]:
        return result
    resolver = executable_resolver or (
        lambda name: probe.find_executable(
            name, path=path, pathext=pathext, is_windows=is_windows
        )
    )
    runner = version_runner or _run_version_command
    for entry in detection.get("entries") or []:
        item = {
            "label": entry.get("label") or entry.get("executable") or "runtime",
            "executable": entry.get("executable") or "",
            "found": bool(entry.get("found")),
            "version": None,
            "version_text": None,
            "error": None,
        }
        if not item["found"]:
            item["error"] = "not found on PATH"
            result["runtimes"].append(item)
            continue
        try:
            resolved = resolver(item["executable"])
        except OSError as error:
            resolved = None
            item["error"] = f"could not resolve executable: {error}"
        if resolved is None:
            if not item["error"]:
                item["error"] = "executable not found on PATH"
            result["runtimes"].append(item)
            continue
        try:
            code, output = runner(resolved)
        except Exception as error:  # noqa: BLE001 - running an external program fails in many ways
            item["error"] = f"could not read version: {error}"
            result["runtimes"].append(item)
            continue
        output_text = str(output or "")[:MAX_VERSION_OUTPUT]
        match = VERSION_RE.search(output_text)
        if match:
            item["version"] = ".".join(
                part for part in match.groups() if part is not None
            )
        else:
            item["error"] = f"no version number in --version output (exit {code})"
        item["version_text"] = " ".join(output_text.split())[:200]
        result["runtimes"].append(item)
    return result


# --------------------------------------------------------------------------- #
# Check 1 — model file integrity
# --------------------------------------------------------------------------- #

def check_integrity(data_dir: str, pins: dict | None, pin_error: str | None, *,
                    recheck_fn=None) -> dict:
    is_text = CHECK_IS["integrity"]
    is_not = CHECK_IS_NOT["integrity"]
    if pin_error:
        return _check(
            "integrity", "error",
            f"console/data/pins.json could not be used: {pin_error}",
            [], is_text, is_not,
        )
    if pins is None:
        return _check(
            "integrity", "not_configured",
            "No hash pins recorded — console/data/pins.json is missing, so nothing "
            "was compared.",
            [], is_text, is_not,
        )
    if not pins:
        return _check(
            "integrity", "not_configured",
            "pins.json contains no pins — nothing was compared.",
            [], is_text, is_not,
        )
    runner = recheck_fn or recheck.run_recheck
    try:
        report = runner(data_dir)
    except OSError as error:
        return _check(
            "integrity", "error",
            f"Could not run the re-check: {error}",
            [], is_text, is_not,
        )
    if not report.get("written"):
        return _check(
            "integrity", "error",
            f"Re-check could not run: {report.get('error') or 'unknown error'}",
            [], is_text, is_not,
        )
    results = report.get("results") or []
    items = []
    failed = 0
    for entry in results:
        ok = bool(entry.get("ok"))
        if not ok:
            failed += 1
        status = str(entry.get("status") or "unknown")
        reason = entry.get("reason")
        if ok:
            text = (
                f"{entry.get('model_id')}: {status} — size and SHA-256 match the pin "
                f"({entry.get('file')})."
            )
        else:
            text = (
                f"{entry.get('model_id')}: {status} — "
                f"{reason or 'failed re-check'}"
            )
        items.append({
            "model_id": entry.get("model_id"),
            "model_name": entry.get("model_name"),
            "file": entry.get("file"),
            "status": status,
            "ok": ok,
            "reason": reason,
            "text": text,
        })
    total = len(results)
    if failed:
        return _check(
            "integrity", "bad",
            f"{failed} of {total} pinned model file(s) changed or missing since the "
            f"pin was recorded.",
            items, is_text, is_not,
        )
    return _check(
        "integrity", "ok",
        f"{total} of {total} pinned model file(s) match their SHA-256 pins "
        f"(checked {report.get('run_at_label') or 'just now'}).",
        items, is_text, is_not,
    )


# --------------------------------------------------------------------------- #
# Check 2 — load safety
# --------------------------------------------------------------------------- #

def check_load_safety(data_dir: str, models: list[dict] | None,
                      pins: dict | None) -> dict:
    is_text = CHECK_IS["load_safety"]
    is_not = CHECK_IS_NOT["load_safety"]
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for model in models or []:
        path = localdata.resolve_model_file(data_dir, model)
        targets.append((model["id"], path))
        seen.add(model["id"])
    for model_id in sorted((pins or {}).keys()):
        if model_id in seen:
            continue
        path = os.path.realpath(
            os.path.join(data_dir, "models", f"{model_id}.gguf")
        )
        targets.append((model_id, path))
    if not targets:
        return _check(
            "load_safety", "not_configured",
            "No model files are listed in console/data/catalogue.json or pins.json "
            "— nothing to inspect.",
            [], is_text, is_not,
        )

    items = []
    inspected = 0
    missing = 0
    bad = 0
    warn = 0
    for model_id, path in targets:
        shown = localdata.display_path(data_dir, path)
        if not os.path.isfile(path):
            missing += 1
            items.append({
                "model_id": model_id, "file": shown, "format": "missing",
                "state": "missing", "weights_only": False,
                "text": f"{model_id}: file not found ({shown}) — nothing to inspect.",
            })
            continue
        fmt = localdata.detect_format(path)
        inspected += 1
        kind = fmt.get("format") or "Unknown"
        detail = fmt.get("format_detail") or ""
        if fmt.get("weights_only"):
            items.append({
                "model_id": model_id, "file": shown, "format": kind,
                "state": "ok", "weights_only": True,
                "text": f"{model_id}: {kind} — {detail}.",
            })
        elif kind == "Pickle":
            bad += 1
            items.append({
                "model_id": model_id, "file": shown, "format": kind,
                "state": "bad", "weights_only": False,
                "text": (
                    f"{model_id}: PICKLE format detected — Python pickle files can "
                    f"execute arbitrary code when loaded. {detail}."
                ),
            })
        elif kind in ("PE executable", "ELF executable"):
            bad += 1
            items.append({
                "model_id": model_id, "file": shown, "format": kind,
                "state": "bad", "weights_only": False,
                "text": (
                    f"{model_id}: {kind} detected — an executable file can run code "
                    f"and is not model weights. {detail}."
                ),
            })
        elif kind == "ZIP archive":
            warn += 1
            items.append({
                "model_id": model_id, "file": shown, "format": kind,
                "state": "warn", "weights_only": False,
                "text": (
                    f"{model_id}: ZIP archive detected — archives are not accepted and "
                    f"may contain scripts or pickle files. {detail}."
                ),
            })
        else:
            warn += 1
            items.append({
                "model_id": model_id, "file": shown, "format": kind,
                "state": "warn", "weights_only": False,
                "text": (
                    f"{model_id}: format not recognised — the console cannot confirm "
                    f"it is weights-only. {detail}."
                ),
            })

    if inspected == 0:
        state = "warn"
        summary = (
            f"None of the {len(targets)} listed model file(s) exist on disk — no "
            "format could be inspected."
        )
    elif bad:
        state = "bad"
        summary = (
            f"{bad} of {inspected} inspected model file(s) are in a format that can "
            "execute code when loaded (pickle or executable)."
        )
    elif warn or missing:
        state = "warn"
        parts = []
        if warn:
            parts.append(
                f"{warn} file(s) are in an unrecognised or archive format"
            )
        if missing:
            parts.append(f"{missing} listed file(s) are missing")
        joined = "; ".join(parts)
        summary = joined[0].upper() + joined[1:] + "."
    else:
        state = "ok"
        summary = (
            f"All {inspected} inspected model file(s) are GGUF — weights only, no "
            "executable code."
        )
    return _check("load_safety", state, summary, items, is_text, is_not)


# --------------------------------------------------------------------------- #
# Check 3 — runtime advisories (owner-supplied list)
# --------------------------------------------------------------------------- #

def check_advisories(data_dir: str, machine: dict | None, *,
                     version_runner=None, executable_resolver=None,
                     path: str | None = None, pathext: str | None = None,
                     is_windows: bool | None = None) -> dict:
    is_text = CHECK_IS["advisories"]
    is_not = CHECK_IS_NOT["advisories"]
    entries, info = load_advisories(data_dir)
    if info["error"]:
        return _check(
            "advisories", "error",
            f"console/data/{ADVISORIES_FILE} could not be used: {info['error']}",
            [], is_text, is_not,
        )
    if entries is None:
        if info["present"]:
            return _check(
                "advisories", "not_configured",
                "Advisory list has no usable entries — nothing was compared.",
                [], is_text, is_not,
            )
        return _check(
            "advisories", "not_configured",
            "No advisory list configured — create console/data/advisories.json to "
            "compare runtimes against owner-supplied advisories. Nothing was checked.",
            [], is_text, is_not,
        )

    detected = detect_runtime_versions(
        machine, version_runner=version_runner,
        executable_resolver=executable_resolver, path=path, pathext=pathext,
        is_windows=is_windows,
    )
    if not detected["configured"]:
        return _check(
            "advisories", "not_configured",
            "Runtime detection is not configured — add console/data/probe.json with "
            "label + executable entries so the console can read a runtime version. "
            "Nothing was compared.",
            [], is_text, is_not,
        )
    runtimes = detected["runtimes"]
    found = [item for item in runtimes if item["found"]]
    items = []
    for item in runtimes:
        if not item["found"]:
            items.append({
                "runtime": item["label"], "executable": item["executable"],
                "version": None, "state": "not_found",
                "text": (
                    f"{item['label']}: not found on PATH — skipped."
                ),
            })
    if not found:
        return _check(
            "advisories", "not_configured",
            "No runtime listed in console/data/probe.json was found on PATH — "
            "nothing was compared.",
            items, is_text, is_not,
        )

    matches = []
    unreadable = []
    skipped_note = (
        f" ({info['skipped']} invalid advisory entry skipped.)"
        if info["skipped"] else ""
    )
    for runtime in found:
        label = runtime["label"]
        version = runtime["version"]
        if version is None:
            reason = runtime.get("error") or "version could not be read"
            unreadable.append(label)
            items.append({
                "runtime": label, "executable": runtime["executable"],
                "version": None, "state": "warn",
                "text": (
                    f"{label}: version could not be read ({reason}) — advisories "
                    "cannot be compared for this runtime."
                ),
            })
            continue
        runtime_matches = [
            advisory for advisory in entries
            if advisory["runtime"].strip().lower() == label.strip().lower()
        ]
        if not runtime_matches:
            items.append({
                "runtime": label, "executable": runtime["executable"],
                "version": version, "state": "ok",
                "text": (
                    f"{label} {version}: no advisory in the owner-supplied list for "
                    "this runtime."
                ),
            })
            continue
        item_state = "ok"
        matched_here = 0
        for advisory in runtime_matches:
            if not version_matches(version, advisory["affected_versions"]):
                continue
            matched_here += 1
            severity = advisory["severity"]
            entry_state = "bad" if severity in ("critical", "high") else "warn"
            if entry_state == "bad" or item_state == "ok":
                item_state = entry_state
            summary = advisory["summary"] or "no summary provided"
            fixed = (
                f" Fixed in {advisory['fixed_in']}." if advisory.get("fixed_in") else ""
            )
            matches.append({
                "advisory_id": advisory["id"],
                "runtime": label,
                "version": version,
                "severity": severity,
                "summary": advisory["summary"],
                "fixed_in": advisory.get("fixed_in"),
            })
            items.append({
                "runtime": label, "executable": runtime["executable"],
                "version": version, "state": entry_state,
                "advisory_id": advisory["id"], "severity": severity,
                "text": (
                    f"{advisory['id']} ({severity}) matches {label} {version}: "
                    f"{summary}.{fixed}"
                ),
            })
        if matched_here == 0:
            items.append({
                "runtime": label, "executable": runtime["executable"],
                "version": version, "state": "ok",
                "text": (
                    f"{label} {version}: no matching advisory "
                    f"({len(runtime_matches)} listed for this runtime)."
                ),
            })

    if matches:
        high = any(m["severity"] in ("critical", "high") for m in matches)
        state = "bad" if high else "warn"
        listed = ", ".join(
            f"{m['advisory_id']} ({m['severity']}) on {m['runtime']} {m['version']}"
            for m in matches
        )
        return _check(
            "advisories", state,
            f"{len(matches)} advisory match(es) for this machine: {listed}.{skipped_note}",
            items, is_text, is_not,
        )
    if unreadable:
        return _check(
            "advisories", "warn",
            "Runtime version could not be read for "
            f"{', '.join(unreadable)} — no advisory comparison was possible for "
            f"that runtime.{skipped_note}",
            items, is_text, is_not,
        )
    compared = ", ".join(
        f"{runtime['label']} {runtime['version']}" for runtime in found
    )
    return _check(
        "advisories", "ok",
        f"No matching advisory for {compared} in the owner-supplied list "
        f"({len(entries)} advisories).{skipped_note}",
        items, is_text, is_not,
    )


# --------------------------------------------------------------------------- #
# Check 4 — model source status (network, only when a provider is enabled)
# --------------------------------------------------------------------------- #

def _find_field(doc: dict, keys):
    sources = [doc]
    for nested_key in ("cardData", "card_data", "metadata"):
        nested = doc.get(nested_key)
        if isinstance(nested, dict):
            sources.append(nested)
    for source in sources:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _extract_doc_licence(doc: dict):
    sources = [doc]
    for nested_key in ("cardData", "card_data", "metadata"):
        nested = doc.get(nested_key)
        if isinstance(nested, dict):
            sources.append(nested)
    for source in sources:
        for key in ("license", "licence"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                for inner in ("name", "id", "label"):
                    text = value.get(inner)
                    if isinstance(text, str) and text.strip():
                        return text.strip()
            if isinstance(value, list):
                names = [
                    part.strip() for part in value
                    if isinstance(part, str) and part.strip()
                ]
                if names:
                    return ", ".join(names)
    return None


def _extract_source_snapshot(doc: dict, fallback_model_id: str) -> dict:
    return {
        "model_id": _find_field(doc, ("id", "modelId", "name")) or fallback_model_id,
        "licence": _extract_doc_licence(doc),
        "revision": _find_field(doc, ("sha", "revision", "commit", "commit_sha")),
        "last_modified": _find_field(
            doc, ("lastModified", "last_modified", "createdAt", "created_at")
        ),
        "seen_at": None,
    }


def _last_good_text(prev_good) -> str:
    if not isinstance(prev_good, dict):
        return " No previous good result is stored."
    return (
        f" Showing the last good result from {prev_good.get('seen_at') or 'an earlier look'} "
        f"(licence {prev_good.get('licence') or 'not stated'}, revision "
        f"{prev_good.get('revision') or 'not stated'})."
    )


def _source_targets(models: list[dict] | None, runtime_cfg: dict) -> list[dict]:
    candidates = [
        model for model in (models or [])
        if isinstance(model.get("source"), dict)
    ]
    if not candidates:
        return []
    runtime_model = runtime_cfg.get("model") if isinstance(runtime_cfg, dict) else None
    if runtime_model:
        for model in candidates:
            if model["id"] == runtime_model:
                return [model]
    return candidates[:5]


def check_source_status(data_dir: str, machine: dict | None,
                        models: list[dict] | None, runtime_cfg: dict,
                        previous_sources: dict | None,
                        enabled_providers: list[dict],
                        providers_error: str | None, *, opener=None,
                        now: str | None = None) -> tuple[dict, dict]:
    is_text = CHECK_IS["source_status"]
    is_not = CHECK_IS_NOT["source_status"]
    sources_state = (
        copy.deepcopy(previous_sources)
        if isinstance(previous_sources, dict) else {}
    )
    if providers_error:
        return _check(
            "source_status", "error",
            f"console/data/providers.json could not be used: {providers_error}",
            [], is_text, is_not, network=True,
        ), sources_state
    if not enabled_providers:
        return _check(
            "source_status", "off",
            "Network checks are off — no remote catalog provider is enabled in "
            "console/data/providers.json.",
            [], is_text, is_not, network=True,
        ), sources_state
    targets = _source_targets(models, runtime_cfg)
    if not targets:
        return _check(
            "source_status", "not_configured",
            "No model in console/data/catalogue.json names a source — add "
            "'source': {'provider', 'path'} to the model entry to enable the source "
            "check.",
            [], is_text, is_not, network=True,
        ), sources_state

    moment = _now_moment(now)
    iso, _label = _iso_label(moment)
    items = []
    states = []
    for model in targets:
        source = model["source"]
        base_key = f"{source['provider']}:{source['model_id']}"
        previous = sources_state.get(base_key)
        previous = previous if isinstance(previous, dict) else {}
        prev_good = (
            previous.get("last_good")
            if isinstance(previous.get("last_good"), dict) else None
        )
        provider = next(
            (item for item in enabled_providers
             if item["label"] == source["provider"]),
            None,
        )
        if provider is None:
            states.append("warn")
            items.append({
                "model_id": model["id"], "provider": source["provider"],
                "state": "skipped",
                "text": (
                    f"{model['id']}: provider {source['provider']} is not an enabled "
                    "remote catalog — source not checked."
                ),
            })
            continue
        result = providers.fetch_provider_json(
            provider, source["path"], opener=opener, now=iso,
            data_dir=data_dir, purpose="watch_source",
        )
        entry = dict(previous)
        entry.update({
            "provider": source["provider"],
            "model_id": source["model_id"],
            "path": source["path"],
            "last_attempt_at": iso,
        })
        if result["ok"]:
            snapshot = _extract_source_snapshot(result["doc"], source["model_id"])
            snapshot["seen_at"] = iso
            changes = []
            if prev_good:
                if (prev_good.get("licence") or None) != (snapshot.get("licence") or None):
                    changes.append({
                        "field": "licence",
                        "from": prev_good.get("licence"),
                        "to": snapshot.get("licence"),
                    })
                if (prev_good.get("revision") or None) != (snapshot.get("revision") or None):
                    changes.append({
                        "field": "revision",
                        "from": prev_good.get("revision"),
                        "to": snapshot.get("revision"),
                    })
            entry["status"] = "ok"
            entry["error"] = None
            entry["last_look_at"] = iso
            entry["last_good"] = snapshot
            sources_state[base_key] = entry
            base = {
                "model_id": model["id"],
                "provider": source["provider"],
                "licence": snapshot.get("licence"),
                "revision": snapshot.get("revision"),
                "last_modified": snapshot.get("last_modified"),
            }
            if changes:
                states.append("warn")
                described = "; ".join(
                    f"{change['field']} changed from "
                    f"{change['from'] or 'not stated'} to {change['to'] or 'not stated'}"
                    for change in changes
                )
                items.append({
                    **base, "state": "changed", "changes": changes,
                    "text": (
                        f"{model['id']} ({source['provider']}): source page exists — "
                        f"{described} since the last look "
                        f"({prev_good.get('seen_at') or 'earlier'})."
                    ),
                })
            elif prev_good:
                states.append("ok")
                items.append({
                    **base, "state": "ok", "changes": [],
                    "text": (
                        f"{model['id']} ({source['provider']}): source unchanged since "
                        f"the last look ({prev_good.get('seen_at') or 'earlier'}) — "
                        f"licence {snapshot.get('licence') or 'not stated'}, revision "
                        f"{snapshot.get('revision') or 'not stated'}."
                    ),
                })
            else:
                states.append("ok")
                items.append({
                    **base, "state": "ok", "changes": [],
                    "text": (
                        f"{model['id']} ({source['provider']}): source page exists "
                        f"(first look) — licence "
                        f"{snapshot.get('licence') or 'not stated'}, revision "
                        f"{snapshot.get('revision') or 'not stated'}."
                    ),
                })
        elif result["status"] == "not_found":
            entry["status"] = "missing"
            entry["error"] = result.get("error") or "source page not found"
            sources_state[base_key] = entry
            states.append("bad")
            items.append({
                "model_id": model["id"], "provider": source["provider"],
                "state": "missing", "http_status": 404,
                "text": (
                    f"{model['id']} ({source['provider']}): source page returned "
                    f"HTTP 404 — it no longer exists.{_last_good_text(prev_good)}"
                ),
            })
        else:
            entry["status"] = "error"
            entry["error"] = result.get("error")
            sources_state[base_key] = entry
            states.append("error")
            reason = result.get("error") or result.get("status") or "request failed"
            items.append({
                "model_id": model["id"], "provider": source["provider"],
                "state": "error", "error": reason,
                "text": (
                    f"{model['id']} ({source['provider']}): could not check source — "
                    f"{reason}{_last_good_text(prev_good)}"
                ),
            })

    if "bad" in states:
        state = "bad"
    elif "error" in states:
        state = "error"
    elif "warn" in states:
        state = "warn"
    elif "ok" in states:
        state = "ok"
    else:
        state = "not_configured"
    summary = " · ".join(item["text"] for item in items)
    return _check(
        "source_status", state, summary, items, is_text, is_not, network=True
    ), sources_state


# --------------------------------------------------------------------------- #
# Check 5 — model suggestions (network, only when a provider is enabled)
# --------------------------------------------------------------------------- #

def _model_date(model: dict):
    raw = model.get("last_modified") or model.get("created_at")
    return raw, _parse_iso_date(raw)


def check_suggestions(data_dir: str, machine: dict | None,
                      models: list[dict] | None, runtime_cfg: dict,
                      sources_state: dict | None,
                      enabled_providers: list[dict],
                      providers_error: str | None, *, opener=None,
                      now=None) -> dict:
    is_text = CHECK_IS["suggestions"]
    is_not = CHECK_IS_NOT["suggestions"]
    if providers_error:
        return _check(
            "suggestions", "error",
            f"console/data/providers.json could not be used: {providers_error}",
            [], is_text, is_not, network=True,
        )
    if not enabled_providers:
        return _check(
            "suggestions", "off",
            "Network checks are off — no remote catalog provider is enabled in "
            "console/data/providers.json.",
            [], is_text, is_not, network=True,
        )

    refreshed = providers.refresh_providers(
        data_dir, opener=opener, now=now, purpose="watch_suggestions"
    )
    provider_rows = [
        row for row in (refreshed.get("providers") or [])
        if row.get("enabled") and row.get("kind") == "remote_catalog"
    ]
    runtime_model_id = runtime_cfg.get("model") if isinstance(runtime_cfg, dict) else None
    current_model = None
    if runtime_model_id:
        current_model = next(
            (model for model in (models or []) if model["id"] == runtime_model_id),
            None,
        )
    if current_model is None and models:
        current_model = models[0]

    current_ids: set[str] = {model["id"] for model in (models or [])}
    for model in models or []:
        source = model.get("source")
        if isinstance(source, dict) and source.get("model_id"):
            current_ids.add(str(source["model_id"]))

    baseline_raw = None
    baseline_dt = None
    if current_model is not None and current_model.get("released_at"):
        baseline_raw = current_model["released_at"]
        baseline_dt = _parse_iso_date(baseline_raw)
    if baseline_dt is None and current_model is not None and isinstance(sources_state, dict):
        source = current_model.get("source")
        if isinstance(source, dict):
            key = f"{source.get('provider')}:{source.get('model_id')}"
            entry = sources_state.get(key)
            last_good = entry.get("last_good") if isinstance(entry, dict) else None
            if isinstance(last_good, dict):
                baseline_raw = last_good.get("last_modified")
                baseline_dt = _parse_iso_date(baseline_raw)
    if baseline_dt is None:
        wanted = {current_model["id"]} if current_model else set()
        for model in models or []:
            source = model.get("source")
            if isinstance(source, dict) and source.get("model_id"):
                wanted.add(str(source["model_id"]))
        for row in provider_rows:
            for model in row.get("models") or []:
                if model.get("id") in wanted:
                    raw_date, parsed = _model_date(model)
                    if parsed is not None:
                        baseline_raw, baseline_dt = raw_date, parsed
                        break
            if baseline_dt is not None:
                break

    items = []
    for row in provider_rows:
        status = row.get("status") or "unknown"
        error = row.get("error")
        age = row.get("age_text") or "time unknown"
        if status == "ok":
            text = (
                f"{row.get('label')}: catalog refreshed — {row.get('model_count', 0)} "
                f"entries (cached {age})."
            )
        else:
            text = (
                f"{row.get('label')}: refresh failed ({error or status}) — showing "
                f"the last good cached list ({row.get('model_count', 0)} entries, "
                f"cached {age})."
            )
        items.append({
            "provider": row.get("label"), "state": status, "error": error,
            "model_count": row.get("model_count", 0),
            "fetched_at": row.get("fetched_at"), "age_text": row.get("age_text"),
            "text": text,
        })

    if baseline_dt is None:
        return _check(
            "suggestions", "not_configured",
            "No release date is recorded for the current model — add 'released_at' "
            "(ISO date) to the model in console/data/catalogue.json to enable "
            "newer-model suggestions.",
            items, is_text, is_not, network=True,
        )

    failed_rows = [row for row in provider_rows if row.get("status") != "ok"]
    total_models = sum(
        len(row.get("models") or []) for row in provider_rows
    )
    if not provider_rows or (len(failed_rows) == len(provider_rows) and total_models == 0):
        first = provider_rows[0] if provider_rows else {}
        reason = first.get("error") or first.get("status") or "no enabled provider"
        return _check(
            "suggestions", "error",
            f"Could not refresh the provider catalog: {reason}. No cached list to "
            "compare.",
            items, is_text, is_not, network=True,
        )

    headroom = float(product.CONTEXT["headroom_gb"])
    vram = catalog._vram_gb(machine)
    ram = catalog._ram_gb(machine)
    disk = catalog._free_disk_gb(machine)
    excluded = {
        "private": 0, "gated": 0, "no_date": 0, "not_newer": 0,
        "no_size": 0, "disk_short": 0, "too_large": 0,
    }
    suggestions = []
    for row in provider_rows:
        for model in row.get("models") or []:
            model_id = model.get("id")
            if not model_id or model_id in current_ids:
                continue
            if model.get("private") is True:
                excluded["private"] += 1
                continue
            if model.get("gated") not in (None, False):
                excluded["gated"] += 1
                continue
            raw_date, date_val = _model_date(model)
            if date_val is None:
                excluded["no_date"] += 1
                continue
            if date_val <= baseline_dt:
                excluded["not_newer"] += 1
                continue
            size_gb = model.get("size_gb")
            if (not isinstance(size_gb, (int, float)) or isinstance(size_gb, bool)
                    or size_gb <= 0):
                size_gb = model.get("size_bytes")
                size_gb = (
                    round(size_gb / (1024 ** 3), 2)
                    if isinstance(size_gb, (int, float)) and not isinstance(size_gb, bool)
                    and size_gb > 0 else None
                )
            if size_gb is None or size_gb <= 0:
                excluded["no_size"] += 1
                continue
            need = round(float(size_gb) + headroom, 2)
            gpu_fit = vram >= need
            ram_fit = ram >= need
            disk_ok = disk >= float(size_gb)
            if not disk_ok:
                excluded["disk_short"] += 1
                continue
            if not (gpu_fit or ram_fit):
                excluded["too_large"] += 1
                continue
            if gpu_fit:
                fits = "gpu"
                reason = (
                    f"Fits GPU memory: {size_gb:g} GB model + {headroom:g} GB "
                    f"headroom = {need:g} GB, within {vram:g} GB GPU memory; "
                    f"{disk:g} GB free disk."
                )
            else:
                fits = "ram"
                reason = (
                    f"Fits system RAM only: {size_gb:g} GB model + {headroom:g} GB "
                    f"headroom = {need:g} GB, within {ram:g} GB RAM but above "
                    f"{vram:g} GB GPU memory; {disk:g} GB free disk — CPU offload only."
                )
            suggestions.append({
                "id": model_id,
                "name": model.get("name") or model_id,
                "provider": row.get("label"),
                "updated_at": raw_date,
                "size_gb": round(float(size_gb), 2),
                "licence": model.get("licence"),
                "fits": fits,
                "reason": reason,
                "text": (
                    f"{model_id} ({size_gb:g} GB, updated {raw_date}): {reason}"
                ),
            })
    suggestions.sort(key=lambda item: _parse_iso_date(item["updated_at"]) or baseline_dt, reverse=True)
    suggestions = suggestions[:MAX_SUGGESTIONS]
    items.extend(suggestions)

    kept_model = runtime_model_id or "the configured model"
    if suggestions:
        names = ", ".join(item["id"] for item in suggestions)
        summary = (
            f"{len(suggestions)} newer model(s) fit this machine: {names}. Nothing "
            f"was downloaded and the console keeps using {kept_model}."
        )
    else:
        summary = (
            f"No newer model fits this machine (checked {total_models} catalog "
            f"entries; too large {excluded['too_large']}, disk short "
            f"{excluded['disk_short']}, gated {excluded['gated']}, private "
            f"{excluded['private']}, no size {excluded['no_size']}, not newer "
            f"{excluded['not_newer']}, no date {excluded['no_date']}). Nothing was "
            f"downloaded and the console keeps using {kept_model}."
        )
    if failed_rows:
        failed = "; ".join(
            f"{row.get('label')} ({row.get('error') or row.get('status')})"
            for row in failed_rows
        )
        summary = f"Some provider checks failed: {failed}. {summary}"
        return _check(
            "suggestions", "warn", summary, items, is_text, is_not, network=True
        )
    return _check(
        "suggestions", "ok", summary, items, is_text, is_not, network=True
    )


def check_os_updates(data_dir: str | None, machine: dict | None = None, *,
                     runner=None, which=None, platform_kind: str | None = None,
                     refresh: bool = False) -> dict:
    """Read-only OS security update count; pending counts appear as WARNING.

    Uses the snapshot already carried by ``machine`` when present (the live
    probe collects it), otherwise asks ``osupdates.collect_os_updates``. A
    query that cannot be completed is UNAVAILABLE with a plain reason and
    ``count: None`` — it is never reported as zero pending updates.
    """
    snapshot = None
    if (runner is None and which is None and platform_kind is None
            and isinstance(machine, dict) and isinstance(machine.get("os_updates"), dict)):
        snapshot = osupdates.normalize_snapshot(machine["os_updates"])
    if snapshot is None:
        snapshot = osupdates.collect_os_updates(
            platform_kind=platform_kind, runner=runner, which=which,
            refresh=bool(refresh or runner is not None or which is not None),
        )
    snapshot = osupdates.normalize_snapshot(snapshot) or {
        "state": osupdates.STATE_UNAVAILABLE,
        "summary": "OS security updates could not be checked.",
        "packages": [],
        "list_command": None,
        "install_command": None,
    }
    state_map = {
        osupdates.STATE_PENDING: "warn",
        osupdates.STATE_NONE: "ok",
        osupdates.STATE_UNAVAILABLE: "unavailable",
        osupdates.STATE_UNSUPPORTED: "off",
    }
    items: list[dict] = []
    if snapshot.get("packages"):
        items.append({"text": "Pending: " + ", ".join(snapshot["packages"][:10])})
    if snapshot.get("list_command"):
        items.append({"text": "List: " + snapshot["list_command"]})
    if snapshot.get("install_command"):
        items.append({"text": "Install: " + snapshot["install_command"]})
    return _check(
        "os_updates",
        state_map.get(snapshot["state"], "unavailable"),
        snapshot["summary"],
        items,
        CHECK_IS["os_updates"],
        CHECK_IS_NOT["os_updates"],
    )


# --------------------------------------------------------------------------- #
# Result storage + run orchestration
# --------------------------------------------------------------------------- #

def load_result(data_dir: str | None) -> dict | None:
    if not data_dir:
        return None
    path = os.path.join(data_dir, RESULT_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    return doc


def save_result(data_dir: str, result: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, RESULT_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def _build_notifications(checks: dict, previous: list, iso: str, label: str,
                         network_on: bool, network_message: str) -> list[dict]:
    previous_by_key = {}
    for item in previous or []:
        if isinstance(item, dict) and isinstance(item.get("key"), str):
            previous_by_key[item["key"]] = item
    level_for = {
        "ok": "ok", "warn": "warn", "bad": "bad", "error": "error",
        "not_configured": "info", "off": "info", "unavailable": "info",
    }
    notifications = []
    for key in CHECK_ORDER:
        check = checks[key]
        notification_key = f"check:{key}"
        prior = previous_by_key.get(notification_key) or {}
        notifications.append({
            "key": notification_key,
            "at": iso,
            "at_label": label,
            "first_seen_at": prior.get("first_seen_at") or iso,
            "level": level_for.get(check["state"], "info"),
            "category": key,
            "title": f"{check['title']} — {check['state_label']}",
            "body": check["summary"],
        })
    network_key = "check:network"
    prior = previous_by_key.get(network_key) or {}
    notifications.append({
        "key": network_key,
        "at": iso,
        "at_label": label,
        "first_seen_at": prior.get("first_seen_at") or iso,
        "level": "info",
        "category": "network",
        "title": "Network checks are on" if network_on else "Network checks are off",
        "body": network_message,
    })
    new_keys = {item["key"] for item in notifications}
    older = [
        item for item in previous or []
        if isinstance(item, dict) and item.get("key") not in new_keys
    ]
    return (notifications + older)[:MAX_NOTIFICATIONS]


def run_watch(data_dir: str, machine: dict | None = None, *, trigger: str = "manual",
              now=None, version_runner=None, executable_resolver=None,
              opener=None, recheck_fn=None, path: str | None = None,
              pathext: str | None = None, is_windows: bool | None = None) -> dict:
    """Run every check, store the result with timestamps and return it."""
    with _RUN_LOCK:
        moment = _now_moment(now)
        iso, label = _iso_label(moment)
        config, config_info = load_watch_config(data_dir)
        if machine is None:
            machine = probe.collect_machine(data_dir)
        models, _catalogue_error = localdata.load_catalogue(data_dir)
        pins, pin_error = localdata.load_pins(data_dir)
        runtime_cfg = runtime.load_runtime_config(data_dir)

        previous = load_result(data_dir) or {}
        previous_sources = (
            previous.get("sources")
            if isinstance(previous.get("sources"), dict) else {}
        )
        previous_notifications = (
            previous.get("notifications")
            if isinstance(previous.get("notifications"), list) else []
        )

        provider_list, provider_info = providers.load_providers(data_dir)
        providers_error = provider_info.get("error")
        enabled_providers = (
            [
                provider for provider in provider_list
                if provider.get("enabled") and provider.get("kind") == "remote_catalog"
            ]
            if not providers_error else []
        )

        integrity = check_integrity(
            data_dir, pins, pin_error, recheck_fn=recheck_fn
        )
        load_safety = check_load_safety(data_dir, models, pins)
        advisories = check_advisories(
            data_dir, machine, version_runner=version_runner,
            executable_resolver=executable_resolver, path=path,
            pathext=pathext, is_windows=is_windows,
        )
        source_status, new_sources = check_source_status(
            data_dir, machine, models, runtime_cfg, previous_sources,
            enabled_providers, providers_error, opener=opener, now=iso,
        )
        suggestions = check_suggestions(
            data_dir, machine, models, runtime_cfg, new_sources,
            enabled_providers, providers_error, opener=opener, now=iso,
        )
        os_updates_check = check_os_updates(data_dir, machine)
        checks = {
            "integrity": integrity,
            "load_safety": load_safety,
            "advisories": advisories,
            "source_status": source_status,
            "suggestions": suggestions,
            "os_updates": os_updates_check,
        }
        network_on = bool(enabled_providers) and not providers_error
        network_message = NETWORK_MESSAGE_ON if network_on else NETWORK_MESSAGE_OFF
        notifications = _build_notifications(
            checks, previous_notifications, iso, label, network_on, network_message
        )
        next_iso = None
        next_label = None
        if config["enabled"]:
            next_moment = moment + datetime.timedelta(
                minutes=config["interval_minutes"]
            )
            next_iso, next_label = _iso_label(next_moment)
        warnings = list(config_info.get("warnings") or [])
        if config_info.get("error"):
            warnings.append(config_info["error"])
        result = {
            "version": 1,
            "checked_at": iso,
            "checked_at_label": label,
            "trigger": trigger,
            "network_checks": "on" if network_on else "off",
            "network_message": network_message,
            "checks": checks,
            "notifications": notifications,
            "sources": new_sources,
            "next_check_at": next_iso,
            "next_check_at_label": next_label,
            "config": {
                "enabled": bool(config["enabled"]),
                "interval_minutes": config["interval_minutes"],
            },
            "config_warnings": warnings,
            "sample": False,
        }
        save_result(data_dir, result)
        return result


# --------------------------------------------------------------------------- #
# Payloads (GET /api/watch, fixture)
# --------------------------------------------------------------------------- #

def watch_payload(data_dir: str, *, scheduler=None) -> dict:
    config, info = load_watch_config(data_dir)
    result = load_result(data_dir)
    advisories_entries, advisories_info = load_advisories(data_dir)
    if scheduler is not None and hasattr(scheduler, "status"):
        scheduler_status = scheduler.status()
    else:
        scheduler_status = {
            "active": False, "interval_minutes": None,
            "last_error": None, "configured": False,
        }
    network = (result or {}).get("network_checks")
    if network not in ("on", "off"):
        provider_list, provider_info = providers.load_providers(data_dir)
        enabled = (
            [p for p in provider_list if p.get("enabled") and p.get("kind") == "remote_catalog"]
            if not provider_info.get("error") else []
        )
        network = "on" if enabled else "off"
    network_message = (result or {}).get("network_message") or (
        NETWORK_MESSAGE_ON if network == "on" else NETWORK_MESSAGE_OFF
    )
    notifications = (result or {}).get("notifications") or []
    return {
        "ok": True,
        "data_source": "local",
        "config_file": WATCH_FILE,
        "config_present": bool(info["present"]),
        "config_error": info["error"],
        "config_warnings": list(info["warnings"]),
        "config": {
            "enabled": bool(config["enabled"]),
            "interval_minutes": config["interval_minutes"],
            "min_interval_minutes": MIN_INTERVAL_MINUTES,
            "max_interval_minutes": MAX_INTERVAL_MINUTES,
        },
        "advisories_file": ADVISORIES_FILE,
        "advisories_present": bool(advisories_info["present"]),
        "advisories_error": advisories_info["error"],
        "advisories_count": len(advisories_entries or []),
        "result": result,
        "checked_at": (result or {}).get("checked_at"),
        "checked_at_label": (result or {}).get("checked_at_label"),
        "next_check_at": (result or {}).get("next_check_at"),
        "next_check_at_label": (result or {}).get("next_check_at_label"),
        "network_checks": network,
        "network_message": network_message,
        "notifications": notifications,
        "scheduler": scheduler_status,
        "notice": (
            "Watch results are stored locally in console/data/watch-result.json. "
            "Nothing is sent anywhere — no email, webhook or push."
        ),
    }


def sample_watch_payload() -> dict:
    checks = {}
    for key in CHECK_ORDER:
        is_network = key in ("source_status", "suggestions")
        state = "off" if is_network else "not_configured"
        if is_network:
            summary = "SAMPLE — fixture mode; network checks are off and no provider is read."
        elif key == "os_updates":
            summary = "SAMPLE — fixture mode; no operating system update query was run."
        else:
            summary = "SAMPLE — fixture mode; no local file was read or checked."
        checks[key] = _check(
            key, state, summary, [], CHECK_IS[key], CHECK_IS_NOT[key],
            network=is_network,
        )
        checks[key]["sample"] = True
    notifications = copy.deepcopy(sample_data.WATCH_NOTIFICATIONS)
    sample_network_message = (
        "Network checks are off — no remote catalog provider is enabled (sample "
        "fixture). Only local checks would run."
    )
    result = {
        "version": 1,
        "checked_at": None,
        "checked_at_label": "not run (sample)",
        "trigger": "sample",
        "network_checks": "off",
        "network_message": sample_network_message,
        "checks": checks,
        "notifications": notifications,
        "sources": {},
        "next_check_at": None,
        "next_check_at_label": None,
        "config": {"enabled": False, "interval_minutes": DEFAULT_INTERVAL_MINUTES},
        "config_warnings": [],
        "sample": True,
    }
    return {
        "ok": True,
        "sample": True,
        "notice": "SAMPLE DATA — fixture mode; no local file was read and nothing was sent anywhere.",
        "data_source": "fixture",
        "data_source_label": product.SOURCE_LABELS["fixture"],
        "mode": "fixture",
        "config_file": WATCH_FILE,
        "config_present": False,
        "config_error": None,
        "config_warnings": [],
        "config": {
            "enabled": False,
            "interval_minutes": DEFAULT_INTERVAL_MINUTES,
            "min_interval_minutes": MIN_INTERVAL_MINUTES,
            "max_interval_minutes": MAX_INTERVAL_MINUTES,
            "sample": True,
        },
        "advisories_file": ADVISORIES_FILE,
        "advisories_present": False,
        "advisories_error": None,
        "advisories_count": 0,
        "result": result,
        "checked_at": None,
        "checked_at_label": "not run (sample)",
        "next_check_at": None,
        "next_check_at_label": None,
        "network_checks": "off",
        "network_message": sample_network_message,
        "notifications": notifications,
        "scheduler": {
            "active": False, "interval_minutes": None,
            "last_error": None, "configured": False, "sample": True,
        },
        "fixture_notice": sample_data.SAMPLE_NOTICE,
    }


# --------------------------------------------------------------------------- #
# Scheduler
# --------------------------------------------------------------------------- #

class WatchScheduler:
    """Daemon thread: one startup check, then one check per configured interval."""

    def __init__(self, data_dir: str, *, probe_fn=None, opener=None,
                 version_runner=None, executable_resolver=None):
        self.data_dir = data_dir
        self._probe_fn = probe_fn or (lambda: probe.collect_machine(data_dir))
        self._opener = opener
        self._version_runner = version_runner
        self._executable_resolver = executable_resolver
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._status_lock = threading.Lock()
        self._status = {
            "active": False,
            "interval_minutes": None,
            "last_error": None,
            "configured": False,
            "last_run_at_label": None,
            "started": False,
        }

    def status(self) -> dict:
        with self._status_lock:
            data = dict(self._status)
        if self._thread is not None:
            data["active"] = self._thread.is_alive() and not self._stop.is_set()
        return data

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="tico-watch", daemon=True
        )
        with self._status_lock:
            self._status["active"] = True
            self._status["configured"] = True
            self._status["started"] = True
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        with self._status_lock:
            self._status["active"] = False

    def _run_once(self, trigger: str):
        try:
            machine = self._probe_fn()
            result = run_watch(
                self.data_dir, machine, trigger=trigger, opener=self._opener,
                version_runner=self._version_runner,
                executable_resolver=self._executable_resolver,
            )
            with self._status_lock:
                self._status["last_error"] = None
                self._status["last_run_at_label"] = result.get("checked_at_label")
                self._status["interval_minutes"] = (
                    result.get("config") or {}
                ).get("interval_minutes")
            return result
        except Exception as error:  # noqa: BLE001 - the scheduler must keep running
            message = providers.redact(str(error))
            with self._status_lock:
                self._status["last_error"] = message
            return None

    def _loop(self) -> None:
        first = True
        last_attempt = None
        while not self._stop.is_set():
            config, info = load_watch_config(self.data_dir)
            with self._status_lock:
                self._status["interval_minutes"] = config["interval_minutes"]
                if info.get("error"):
                    self._status["last_error"] = info["error"]
            if config["enabled"]:
                trigger = "startup" if first else "schedule"
                last_attempt = time.monotonic()
                self._run_once(trigger)
                first = False
            else:
                first = False
                last_attempt = None
                with self._status_lock:
                    self._status["last_error"] = (
                        "Scheduled checks are disabled in console/data/watch.json."
                    )
            while not self._stop.is_set():
                config_now, _ = load_watch_config(self.data_dir)
                with self._status_lock:
                    self._status["interval_minutes"] = config_now["interval_minutes"]
                if not config_now["enabled"]:
                    if self._stop.wait(5.0):
                        return
                    recheck_config, _ = load_watch_config(self.data_dir)
                    if recheck_config["enabled"]:
                        last_attempt = None
                        break
                    continue
                if last_attempt is None:
                    break
                interval_seconds = max(1, int(config_now["interval_minutes"])) * 60
                remaining = last_attempt + interval_seconds - time.monotonic()
                if remaining <= 0:
                    break
                if self._stop.wait(min(1.0, remaining)):
                    return
