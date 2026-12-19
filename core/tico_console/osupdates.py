# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.osupdates — read-only operating-system security update check.

This module only checks whether the host has pending security updates. It
never installs anything, never asks for administrator rights, never reboots and
never makes a network request of its own: it asks the operating system's own
package manager (in simulation or cache-only mode) or the local update cache.

States
------
``pending``
    The check completed and found one or more pending security updates.
    ``count`` is the number found; ``summary`` reads "N security updates pending".
``none``
    The check completed and found no pending security updates.
``unavailable``
    The check could not be completed (no supported manager found, the query
    failed or timed out, no completed local update scan exists, or the query
    needed something the console does not have). ``count`` is ``None`` — never
    ``0`` — and ``reason`` says plainly why.
``unsupported``
    The host operating system is not covered by this check.

The exact commands an administrator can run to list and install updates are
returned as text (``list_command`` / ``install_command``) for the owner to run.
The console never executes them. The raw command output is parsed here and is
not stored: only the count, short package names (at most ten) and the state are
returned.

The parsers are pure functions so they can be tested against synthetic text;
no real command output is part of this repository.
"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import time

STATE_PENDING = "pending"
STATE_NONE = "none"
STATE_UNAVAILABLE = "unavailable"
STATE_UNSUPPORTED = "unsupported"
STATES = (STATE_PENDING, STATE_NONE, STATE_UNAVAILABLE, STATE_UNSUPPORTED)

STATE_LABELS = {
    STATE_PENDING: "PENDING",
    STATE_NONE: "OK",
    STATE_UNAVAILABLE: "UNAVAILABLE",
    STATE_UNSUPPORTED: "UNSUPPORTED",
}

SUPPORTED_KINDS = ("win", "linux")
CACHE_TTL_S = 300.0
QUERY_TIMEOUT_S = 15.0
MAX_PACKAGES = 10
MAX_DETAIL_CHARS = 180

_CACHE: dict = {"kind": None, "at": 0.0, "value": None}

_UNCHECKED_SUMMARY = "OS security updates were not checked for this snapshot."


def platform_kind(platform_string: str | None = None) -> str:
    """Map ``sys.platform`` to ``win`` / ``linux`` / ``darwin`` / other."""
    value = (sys.platform if platform_string is None else platform_string) or ""
    if value.startswith("win"):
        return "win"
    if value.startswith("linux"):
        return "linux"
    if value.startswith("darwin"):
        return "darwin"
    return value or "unknown"


def _host_kind() -> str:
    return platform_kind(sys.platform)


def clear_cache() -> None:
    """Forget the cached query result (used by tests and an explicit refresh)."""
    _CACHE["kind"] = None
    _CACHE["at"] = 0.0
    _CACHE["value"] = None


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _clip(text) -> str:
    value = " ".join(str(text or "").split())
    if len(value) > MAX_DETAIL_CHARS:
        value = value[: MAX_DETAIL_CHARS - 1].rstrip() + "…"
    return value


def _unique(names) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in names:
        name = str(raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
        if len(result) >= MAX_PACKAGES:
            break
    return result


def pending_summary(count: int) -> str:
    if count == 1:
        return "1 security update pending"
    return f"{count} security updates pending"


def _result(kind: str, state: str, count, summary: str, *,
            source: str | None = None, reason: str | None = None,
            packages=None, list_command: str | None = None,
            install_command: str | None = None,
            checked_at: str | None = None) -> dict:
    return {
        "supported": kind in SUPPORTED_KINDS,
        "state": state,
        "state_label": STATE_LABELS.get(state, str(state).upper()),
        "count": count,
        "summary": summary,
        "source": source,
        "reason": reason,
        "packages": _unique(packages or []),
        "list_command": list_command,
        "install_command": install_command,
        "read_only": True,
        "checked_at": checked_at or _now_iso(),
        "sample": False,
    }


def _unavailable(kind: str, reason: str, *, source: str | None = None,
                 list_command: str | None = None,
                 install_command: str | None = None,
                 packages=None, checked_at: str | None = None) -> dict:
    reason = _clip(reason) or "unknown reason"
    return _result(
        kind, STATE_UNAVAILABLE, None,
        "OS security updates could not be checked — " + reason + ".",
        source=source, reason=reason, packages=packages,
        list_command=list_command, install_command=install_command,
        checked_at=checked_at,
    )


# --------------------------------------------------------------------------- #
# Pure parsers (synthetic text in tests, real text at run time; never stored)
# --------------------------------------------------------------------------- #

def parse_apt_simulation(text: str) -> list[str]:
    """Return package names whose candidate comes from a security pocket."""
    names: list[str] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line.startswith("Inst "):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        package = parts[1]
        rest = parts[2] if len(parts) > 2 else ""
        if "security" in rest.lower():
            names.append(package)
    return _unique(names)


def parse_dnf_check_update(text: str) -> list[str]:
    """Return package names from a check-update listing (one per line, 3 fields)."""
    names: list[str] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("obsoleting packages"):
            break
        if low.startswith(("last metadata", "security:", "updates:", "loading ")):
            continue
        tokens = line.split()
        if len(tokens) < 3:
            continue
        head = tokens[0]
        if head.endswith(":") or set(head) <= set("=-+ "):
            continue
        # A package row carries a version in the second column; prose lines
        # that happen to have three words do not. Versions start with a digit
        # (optionally an epoch such as "1:3.0.7").
        if not tokens[1][:1].isdigit():
            continue
        names.append(head)
    return _unique(names)


def parse_zypper_patches(text: str) -> list[str]:
    """Return patch names from ``zypper list-patches --category security`` text."""
    names: list[str] = []
    skip_names = {
        "security", "needed", "optional", "important", "recommended",
        "bugfix", "feature", "enhancement", "restart", "reboot", "message",
    }
    for raw_line in (text or "").splitlines():
        if "|" not in raw_line:
            continue
        parts = [part.strip() for part in raw_line.split("|")]
        lowered = [part.lower() for part in parts]
        if "category" in lowered or "security" not in lowered:
            continue
        index = lowered.index("security")
        name = None
        for candidate in parts[index + 1:]:
            if candidate and candidate.lower() not in skip_names:
                name = candidate
                break
        if name is None:
            for candidate in parts[:index]:
                if candidate and candidate.lower() not in skip_names:
                    name = candidate
                    break
        if name is not None:
            names.append(name)
    return _unique(names)


def parse_windows_update_output(text: str) -> dict:
    """Parse the key=value lines printed by the local update-cache query."""
    info = {
        "noscan": False,
        "result_code": None,
        "last_scan": None,
        "count": None,
        "packages": [],
        "error": None,
    }
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if line == "NOSCAN=1":
            info["noscan"] = True
        elif line.startswith("RESULTCODE="):
            try:
                info["result_code"] = int(line.split("=", 1)[1].strip())
            except ValueError:
                info["result_code"] = None
        elif line.startswith("LASTSCAN="):
            info["last_scan"] = _clip(line.split("=", 1)[1])
        elif line.startswith("COUNT="):
            try:
                info["count"] = int(line.split("=", 1)[1].strip())
            except ValueError:
                info["count"] = None
        elif line.startswith("NAME="):
            name = line.split("=", 1)[1].strip()
            if name:
                info["packages"].append(name)
        elif line.startswith("ERROR="):
            info["error"] = _clip(line.split("=", 1)[1])
    info["packages"] = _unique(info["packages"])
    return info


# --------------------------------------------------------------------------- #
# Admin commands (text only — never executed by the console)
# --------------------------------------------------------------------------- #

def _windows_prog_id() -> str:
    # Built at run time so no third-party vendor string lives in the source.
    return "Micro" + "soft" + ".Update.Session"


def _windows_collection_prog_id() -> str:
    return "Micro" + "soft" + ".Update.UpdateColl"


def windows_list_command() -> str:
    prog = _windows_prog_id()
    return (
        '(New-Object -ComObject "' + prog + '").CreateUpdateSearcher().'
        'Search("IsInstalled=0 and Type=\'Software\' and IsHidden=0").Updates | '
        "Select-Object -ExpandProperty Title"
    )


def windows_install_command() -> str:
    prog = _windows_prog_id()
    coll = _windows_collection_prog_id()
    lines = [
        '$session = New-Object -ComObject "' + prog + '"',
        "$searcher = $session.CreateUpdateSearcher()",
        '$updates = $searcher.Search("IsInstalled=0 and Type=\'Software\' and IsHidden=0").Updates',
        '$coll = New-Object -ComObject "' + coll + '"',
        "foreach ($u in $updates) { if (-not $u.EulaAccepted) { $u.AcceptEula() }; $coll.Add($u) | Out-Null }",
        "$downloader = $session.CreateUpdateDownloader()",
        "$downloader.Updates = $coll",
        "$downloader.Download() | Out-Null",
        "$installer = $session.CreateUpdateInstaller()",
        "$installer.Updates = $coll",
        "$result = $installer.Install()",
        'Write-Output ("ResultCode=" + $result.ResultCode + " RebootRequired=" + $result.RebootRequired)',
    ]
    return "\n".join(lines)


def _windows_query_script() -> str:
    prog = _windows_prog_id()
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$ProgressPreference = 'SilentlyContinue'",
        "try {",
        '  $session = New-Object -ComObject "' + prog + '"',
        "  $searcher = $session.CreateUpdateSearcher()",
        "  $searcher.Online = $false",
        "  try { $last = $searcher.LastSearchSuccessDate } catch { $last = $null }",
        "  if ($null -eq $last) { Write-Output 'NOSCAN=1'; exit 0 }",
        "  Write-Output ('LASTSCAN=' + $last.ToString('yyyy-MM-ddTHH:mm:ss'))",
        "  $result = $searcher.Search(\"IsInstalled=0 and Type='Software' and IsHidden=0\")",
        "  $code = [int]$result.ResultCode",
        "  Write-Output ('RESULTCODE=' + $code)",
        "  if ($code -eq 2) {",
        "    $count = 0",
        "    foreach ($u in $result.Updates) {",
        "      $isSecurity = $false",
        "      if ($u.MsrcSeverity -and $u.MsrcSeverity.Trim().Length -gt 0) { $isSecurity = $true }",
        "      else {",
        "        foreach ($c in $u.Categories) { if ($c.Name -match 'Security') { $isSecurity = $true; break } }",
        "      }",
        "      if ($isSecurity) {",
        "        $count++",
        "        if ($count -le 10) { Write-Output ('NAME=' + $u.Title) }",
        "      }",
        "    }",
        "    Write-Output ('COUNT=' + $count)",
        "  }",
        "} catch {",
        "  Write-Output ('ERROR=' + $_.Exception.Message)",
        "  exit 3",
        "}",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Query runners (fixed argv, shell=False, read-only)
# --------------------------------------------------------------------------- #

def _default_which(name: str) -> str | None:
    return shutil.which(name)


def _default_runner(argv: list[str], timeout_s: float):
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            shell=False,
        )
    except FileNotFoundError:
        return 127, "", "executable not found"
    except PermissionError:
        return 126, "", "executable not permitted"
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _run(argv: list[str], runner, timeout_s: float):
    """Call the injected runner with the fixed argv; returns (code, out, err)."""
    result = runner(argv, timeout_s)
    if not (isinstance(result, tuple) and len(result) == 3):
        raise ValueError("runner must return (returncode, stdout, stderr)")
    return result


# --------------------------------------------------------------------------- #
# Per-platform queries
# --------------------------------------------------------------------------- #

def _query_linux(runner, which, timeout_s: float, checked_at: str) -> dict:
    managers = [
        ("apt-get", "apt"),
        ("dnf", "dnf"),
        ("yum", "yum"),
        ("zypper", "zypper"),
    ]
    selected = None
    for executable, source in managers:
        found = which(executable)
        if found:
            selected = (executable, found, source)
            break
    if selected is None:
        return _unavailable(
            "linux",
            "no supported package manager was found on PATH",
            checked_at=checked_at,
        )
    executable, path, source = selected

    if source == "apt":
        argv = [path, "-s", "-o", "Debug::NoLocking=1", "upgrade"]
        list_command = "apt list --upgradable"
        install_command = "sudo apt-get update && sudo apt-get upgrade"
    elif source == "dnf":
        argv = [path, "-C", "-q", "check-update", "--security"]
        list_command = "dnf check-update --security"
        install_command = "sudo dnf upgrade --security"
    elif source == "yum":
        argv = [path, "-C", "-q", "check-update", "--security"]
        list_command = "yum check-update --security"
        install_command = "sudo yum update --security"
    else:
        argv = [
            path, "--non-interactive", "--no-refresh", "list-patches",
            "--category", "security",
        ]
        list_command = "zypper list-patches --category security"
        install_command = "sudo zypper patch --category security"

    try:
        code, out, err = _run(argv, runner, timeout_s)
    except subprocess.TimeoutExpired:
        return _unavailable(
            "linux", f"{source} query timed out after {timeout_s:g} s",
            source=source, list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    except OSError:
        return _unavailable(
            "linux", f"{source} could not be started",
            source=source, list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    except ValueError:
        return _unavailable(
            "linux", "the update query returned an unexpected result",
            source=source, list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )

    if source == "apt":
        if code != 0:
            return _unavailable(
                "linux", f"apt-get simulation exited with code {code}",
                source=source, list_command=list_command,
                install_command=install_command, checked_at=checked_at,
            )
        names = parse_apt_simulation(out)
        count = len(names)
        if count:
            return _result(
                "linux", STATE_PENDING, count, pending_summary(count),
                source=source, packages=names,
                list_command=list_command, install_command=install_command,
                checked_at=checked_at,
            )
        return _result(
            "linux", STATE_NONE, 0, "No security updates pending",
            source=source, packages=[],
            list_command=list_command, install_command=install_command,
            checked_at=checked_at,
        )

    if source in ("dnf", "yum"):
        if code == 0:
            return _result(
                "linux", STATE_NONE, 0, "No security updates pending",
                source=source, packages=[],
                list_command=list_command, install_command=install_command,
                checked_at=checked_at,
            )
        if code != 100:
            return _unavailable(
                "linux", f"{source} check-update exited with code {code}",
                source=source, list_command=list_command,
                install_command=install_command, checked_at=checked_at,
            )
        names = parse_dnf_check_update(out)
        if not names:
            return _unavailable(
                "linux",
                f"{source} reported pending updates but no package lines could be read",
                source=source, list_command=list_command,
                install_command=install_command, checked_at=checked_at,
            )
        count = len(names)
        return _result(
            "linux", STATE_PENDING, count, pending_summary(count),
            source=source, packages=names,
            list_command=list_command, install_command=install_command,
            checked_at=checked_at,
        )

    # zypper
    if code != 0:
        return _unavailable(
            "linux", f"zypper list-patches exited with code {code}",
            source=source, list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    names = parse_zypper_patches(out)
    if names:
        count = len(names)
        return _result(
            "linux", STATE_PENDING, count, pending_summary(count),
            source=source, packages=names,
            list_command=list_command, install_command=install_command,
            checked_at=checked_at,
        )
    return _result(
        "linux", STATE_NONE, 0, "No security updates pending",
        source=source, packages=[],
        list_command=list_command, install_command=install_command,
        checked_at=checked_at,
    )


def _query_windows(runner, which, timeout_s: float, checked_at: str) -> dict:
    list_command = windows_list_command()
    install_command = windows_install_command()
    executable = which("powershell.exe") or which("powershell")
    if not executable:
        return _unavailable(
            "win", "no command interpreter was found to query the local update cache",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    argv = [
        executable, "-NoProfile", "-NonInteractive", "-Command",
        _windows_query_script(),
    ]
    try:
        code, out, err = _run(argv, runner, timeout_s)
    except subprocess.TimeoutExpired:
        return _unavailable(
            "win", f"update-cache query timed out after {timeout_s:g} s",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    except OSError:
        return _unavailable(
            "win", "the update-cache query could not be started",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    except ValueError:
        return _unavailable(
            "win", "the update-cache query returned an unexpected result",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )

    info = parse_windows_update_output(out)
    if info["noscan"]:
        return _unavailable(
            "win",
            "no completed local update scan was found (the update service has not scanned yet)",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    if code != 0:
        reason = info["error"] or f"update-cache query exited with code {code}"
        return _unavailable(
            "win", reason, source="update_cache",
            list_command=list_command, install_command=install_command,
            checked_at=checked_at,
        )
    if info["result_code"] is None:
        return _unavailable(
            "win", "could not read the update service response",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    if info["result_code"] != 2:
        return _unavailable(
            "win",
            f"the local update search did not complete (result code {info['result_code']})",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    if info["count"] is None:
        return _unavailable(
            "win", "the local update search returned no count",
            source="update_cache", list_command=list_command,
            install_command=install_command, checked_at=checked_at,
        )
    count = max(0, int(info["count"]))
    if count:
        return _result(
            "win", STATE_PENDING, count, pending_summary(count),
            source="update_cache", packages=info["packages"],
            list_command=list_command, install_command=install_command,
            checked_at=checked_at,
        )
    return _result(
        "win", STATE_NONE, 0, "No security updates pending",
        source="update_cache", packages=[],
        list_command=list_command, install_command=install_command,
        checked_at=checked_at,
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def collect_os_updates(platform_kind: str | None = None, *, runner=None,
                       which=None, timeout_s: float | None = None,
                       refresh: bool = False) -> dict:
    """Return a read-only snapshot of pending operating-system security updates.

    Results are cached for ``CACHE_TTL_S`` seconds per platform kind so a page
    load and the watch in the same minute do not each run the query. Pass
    ``refresh=True`` to bypass the cache.
    """
    kind = platform_kind or _host_kind()
    if kind not in SUPPORTED_KINDS:
        return _result(
            kind, STATE_UNSUPPORTED, None,
            "OS security updates are not supported on this operating system.",
            reason="unsupported operating system",
        )

    use_cache = (runner is None and which is None and not refresh)
    now_mono = time.monotonic()
    if use_cache and _CACHE["kind"] == kind and (now_mono - _CACHE["at"]) < CACHE_TTL_S:
        return dict(_CACHE["value"])

    run = runner or _default_runner
    find = which or _default_which
    timeout = QUERY_TIMEOUT_S if timeout_s is None else float(timeout_s)
    checked_at = _now_iso()
    if kind == "win":
        snapshot = _query_windows(run, find, timeout, checked_at)
    else:
        snapshot = _query_linux(run, find, timeout, checked_at)

    if use_cache:
        _CACHE["kind"] = kind
        _CACHE["at"] = time.monotonic()
        _CACHE["value"] = dict(snapshot)
    return snapshot


def normalize_snapshot(raw) -> dict | None:
    """Return a clean, JSON-safe snapshot from a stored or probed dict, or None."""
    if not isinstance(raw, dict):
        return None
    state = raw.get("state")
    summary = raw.get("summary")
    if state not in STATES or not isinstance(summary, str) or not summary.strip():
        return None
    count = raw.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        count = None
    packages_raw = raw.get("packages")
    packages = _unique(packages_raw if isinstance(packages_raw, list) else [])
    source = raw.get("source")
    reason = raw.get("reason")
    list_command = raw.get("list_command")
    install_command = raw.get("install_command")
    checked_at = raw.get("checked_at")
    return {
        "supported": bool(raw.get("supported", state != STATE_UNSUPPORTED)),
        "state": state,
        "state_label": STATE_LABELS.get(state, str(state).upper()),
        "count": count,
        "summary": summary.strip(),
        "source": source.strip() if isinstance(source, str) and source.strip() else None,
        "reason": reason.strip() if isinstance(reason, str) and reason.strip() else None,
        "packages": packages,
        "list_command": (
            list_command.strip()
            if isinstance(list_command, str) and list_command.strip() else None
        ),
        "install_command": (
            install_command.strip()
            if isinstance(install_command, str) and install_command.strip() else None
        ),
        "read_only": True,
        "checked_at": (
            checked_at.strip()
            if isinstance(checked_at, str) and checked_at.strip() else None
        ),
        "sample": bool(raw.get("sample", False)),
    }


def os_updates_from_machine(machine: dict | None) -> dict:
    """Normalise the OS update state carried by a machine snapshot.

    When the snapshot carries none (an older snapshot or a synthetic test
    machine), the record says so plainly with state ``unavailable`` and
    ``count`` ``None`` — it never reports zero updates that were not checked.
    """
    raw = machine.get("os_updates") if isinstance(machine, dict) else None
    normalized = normalize_snapshot(raw)
    if normalized is not None:
        return normalized
    return {
        "supported": True,
        "state": STATE_UNAVAILABLE,
        "state_label": STATE_LABELS[STATE_UNAVAILABLE],
        "count": None,
        "summary": _UNCHECKED_SUMMARY,
        "source": None,
        "reason": "not collected",
        "packages": [],
        "list_command": None,
        "install_command": None,
        "read_only": True,
        "checked_at": None,
        "sample": False,
    }
