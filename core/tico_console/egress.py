# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.egress — append-only local log of outbound requests.

Every request this console makes to a remote host (the owner-enabled provider
catalog fetch and the watch's source / suggestion fetch) is appended as one
JSON line to ``console/data/egress-log.jsonl``. Nothing else writes to it and
nothing is ever removed by the console.

What is recorded
----------------
time, host, scheme, path (query string removed), method (always GET), purpose,
provider label, outcome status and HTTP status code. Never recorded: bearer
tokens, headers, request or response bodies, prompt content, documents,
answers, model file hashes, licence data or machine identifiers.

What is never sent anywhere
---------------------------
This module never opens a connection and never imports a network client. The
Boundary proof screen reads the log, and the no-network acceptance check
compares the log length before and after the run.
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import urllib.parse

EGRESS_FILE = "egress-log.jsonl"
MAX_PATH_CHARS = 200
MAX_RECENT_ENTRIES = 50
MAX_READ_ENTRIES = 2000

PURPOSE_PROVIDER_CATALOG = "provider_catalog"
PURPOSE_WATCH_SOURCE = "watch_source"
PURPOSE_WATCH_SUGGESTIONS = "watch_suggestions"

PURPOSE_LABELS = {
    PURPOSE_PROVIDER_CATALOG: "Provider catalog refresh (Settings or Models)",
    PURPOSE_WATCH_SOURCE: "Watch — model source status",
    PURPOSE_WATCH_SUGGESTIONS: "Watch — newer-model suggestions",
}

_LOCK = threading.Lock()

STATEMENTS = {
    "leaves": [
        "Read-only HTTPS GET requests to a model provider host, only when the "
        "owner has enabled a remote catalog provider in console/data/providers.json.",
        "The provider's configured catalog path, and — for the security & model "
        "watch — the source page path recorded for the catalogued model.",
        "A bearer token for that provider when the owner configured one. It is "
        "sent only as an Authorization header to that provider host and is never "
        "written to this log or returned by any route.",
        "Nothing else. No other destination is contacted by the console itself.",
    ],
    "never_leaves": [
        "Your prompts, chat history, documents, indexed chunks and model answers. "
        "The local runtime is reached only on a loopback address and is not a "
        "remote destination.",
        "Model files and model file hashes.",
        "The console licence file, the record key and raw machine identifiers — "
        "the licence page keeps only salted hashes.",
        "Any telemetry, usage data or call-home: the console has no account and "
        "contacts no Tico Internet LLC server.",
    ],
    "note": (
        "Nothing is sent anywhere except the read-only GETs listed here. With no "
        "provider enabled, the console makes no outbound request at all — the "
        "no-network acceptance test proves it by checking that this log does "
        "not grow."
    ),
}


def purpose_label(purpose: str | None) -> str:
    return PURPOSE_LABELS.get(str(purpose or ""), str(purpose or "unknown"))


def _moment(now=None) -> datetime.datetime:
    if isinstance(now, datetime.datetime):
        moment = now
    elif isinstance(now, str) and now.strip():
        try:
            moment = datetime.datetime.fromisoformat(now.strip())
        except ValueError:
            moment = datetime.datetime.now().astimezone()
    else:
        moment = datetime.datetime.now().astimezone()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
    return moment


def _iso(now=None) -> str:
    return _moment(now).isoformat(timespec="seconds")


def _label_for_iso(value: str) -> str:
    try:
        moment = datetime.datetime.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return str(value or "—")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
    return f"{moment.day} {moment.strftime('%b %Y, %H:%M:%S')} (local)"


def _clean_path(path) -> str:
    value = str(path or "/").split("?", 1)[0].split("#", 1)[0]
    value = "".join(ch for ch in value if ch >= " " and ch != "\x7f").strip()
    if not value.startswith("/"):
        value = "/" + value
    if len(value) > MAX_PATH_CHARS:
        value = value[: MAX_PATH_CHARS - 1] + "…"
    return value


def _clean_host(host) -> str:
    return str(host or "").strip().lower()


def append(data_dir: str | None, *, host: str, path: str, purpose: str,
           provider: str | None = None, outcome: str, http_status=None,
           scheme: str = "https", now=None) -> bool:
    """Append one outbound-request entry. Never raises; returns False on failure."""
    if not data_dir:
        return False
    clean_host = _clean_host(host)
    if not clean_host:
        return False
    entry = {
        "time": _iso(now),
        "host": clean_host,
        "scheme": "https" if scheme == "https" else str(scheme or "https"),
        "path": _clean_path(path),
        "method": "GET",
        "purpose": str(purpose or PURPOSE_PROVIDER_CATALOG).strip() or PURPOSE_PROVIDER_CATALOG,
        "provider": (
            str(provider).strip()
            if isinstance(provider, str) and provider.strip() else None
        ),
        "outcome": str(outcome or "unknown").strip() or "unknown",
        "http_status": (
            http_status
            if isinstance(http_status, int) and not isinstance(http_status, bool)
            else None
        ),
    }
    line = json.dumps(entry, ensure_ascii=True) + "\n"
    try:
        os.makedirs(data_dir, exist_ok=True)
        with _LOCK:
            with open(
                os.path.join(data_dir, EGRESS_FILE),
                "a", encoding="utf-8", newline="\n",
            ) as handle:
                handle.write(line)
        return True
    except OSError:
        return False


def log_provider_result(data_dir: str | None, provider, url: str, result,
                        *, purpose: str, now=None) -> bool:
    """Record one provider request outcome. Called only after a request attempt."""
    if not data_dir or not isinstance(result, dict):
        return False
    try:
        parts = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return False
    host = _clean_host(parts.hostname)
    if not host:
        return False
    label = provider.get("label") if isinstance(provider, dict) else None
    return append(
        data_dir,
        host=host,
        scheme=parts.scheme or "https",
        path=parts.path or "/",
        purpose=purpose,
        provider=label if isinstance(label, str) else None,
        outcome=str(result.get("status") or "unknown"),
        http_status=result.get("http_status"),
        now=now,
    )


def _normalise_entry(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    time = raw.get("time")
    host = raw.get("host")
    purpose = raw.get("purpose")
    outcome = raw.get("outcome")
    if not all(isinstance(value, str) and value.strip() for value in (time, host, purpose, outcome)):
        return None
    provider = raw.get("provider")
    http_status = raw.get("http_status")
    return {
        "time": time.strip(),
        "time_label": _label_for_iso(time),
        "host": _clean_host(host),
        "scheme": "https" if raw.get("scheme") == "https" else str(raw.get("scheme") or "https"),
        "path": _clean_path(raw.get("path")),
        "method": "GET",
        "purpose": purpose.strip(),
        "purpose_label": purpose_label(purpose.strip()),
        "provider": (
            provider.strip()
            if isinstance(provider, str) and provider.strip() else None
        ),
        "outcome": outcome.strip(),
        "http_status": (
            http_status
            if isinstance(http_status, int) and not isinstance(http_status, bool)
            else None
        ),
    }


def read_entries(data_dir: str | None) -> dict:
    """Read the log. Malformed lines are counted, never repaired or hidden."""
    out = {
        "present": False,
        "entries": [],
        "total": 0,
        "malformed": 0,
        "error": None,
    }
    if not data_dir:
        return out
    path = os.path.join(data_dir, EGRESS_FILE)
    if not os.path.isfile(path):
        return out
    out["present"] = True
    entries: list[dict] = []
    total = 0
    malformed = 0
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                total += 1
                try:
                    parsed = json.loads(line)
                except ValueError:
                    malformed += 1
                    continue
                entry = _normalise_entry(parsed)
                if entry is None:
                    malformed += 1
                    continue
                entries.append(entry)
    except (OSError, UnicodeDecodeError) as error:
        out["error"] = f"console/data/{EGRESS_FILE} could not be read: {error}"
        return out
    out["total"] = total
    out["malformed"] = malformed
    out["entries"] = entries[-MAX_READ_ENTRIES:]
    return out


def record_count(data_dir: str | None) -> int:
    """Number of non-empty lines in the log — used before and after a run."""
    if not data_dir:
        return 0
    path = os.path.join(data_dir, EGRESS_FILE)
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, encoding="utf-8") as handle:
            return sum(1 for line in handle if line.strip())
    except (OSError, UnicodeDecodeError):
        return 0


def summarise(entries: list[dict]) -> list[dict]:
    """Group log entries by destination host (most recently contacted first)."""
    groups: dict[tuple[str, str], dict] = {}
    for entry in entries:
        key = (entry["scheme"], entry["host"])
        bucket = groups.get(key)
        if bucket is None:
            bucket = {
                "scheme": entry["scheme"],
                "host": entry["host"],
                "count": 0,
                "first_at": entry["time"],
                "last_at": entry["time"],
                "purposes": set(),
                "providers": set(),
                "last_method": entry["method"],
                "last_path": entry["path"],
                "last_outcome": entry["outcome"],
                "last_http_status": entry["http_status"],
            }
            groups[key] = bucket
        bucket["count"] += 1
        if entry["time"] < bucket["first_at"]:
            bucket["first_at"] = entry["time"]
        if entry["time"] >= bucket["last_at"]:
            bucket["last_at"] = entry["time"]
            bucket["last_method"] = entry["method"]
            bucket["last_path"] = entry["path"]
            bucket["last_outcome"] = entry["outcome"]
            bucket["last_http_status"] = entry["http_status"]
        bucket["purposes"].add(entry["purpose"])
        if entry["provider"]:
            bucket["providers"].add(entry["provider"])
    rows = []
    for bucket in groups.values():
        rows.append({
            "scheme": bucket["scheme"],
            "host": bucket["host"],
            "count": bucket["count"],
            "first_at": bucket["first_at"],
            "first_at_label": _label_for_iso(bucket["first_at"]),
            "last_at": bucket["last_at"],
            "last_at_label": _label_for_iso(bucket["last_at"]),
            "purposes": sorted(bucket["purposes"]),
            "providers": sorted(bucket["providers"]),
            "last_method": bucket["last_method"],
            "last_path": bucket["last_path"],
            "last_outcome": bucket["last_outcome"],
            "last_http_status": bucket["last_http_status"],
        })
    rows.sort(key=lambda row: (row["last_at"], row["host"]), reverse=True)
    return rows
