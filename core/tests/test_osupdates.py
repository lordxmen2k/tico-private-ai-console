# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""OS security update check — read-only, parser tests with synthetic text only.

No real command output from any host is part of this file: every fixture string
below is written by hand and uses example package / patch names.
"""

from __future__ import annotations

import subprocess

import pytest

from tico_console import osupdates, watch


@pytest.fixture(autouse=True)
def _clear_cache():
    osupdates.clear_cache()
    yield
    osupdates.clear_cache()


class FakeRunner:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


APT_SIMULATION = """\
NOTE: This is only a simulation!
Reading package lists...
Inst pkg-regular [1.0] (1.1 Example:24.04/example-updates [amd64])
Inst pkg-openssl [3.0.2] (3.0.2-example Example:24.04/example-security [amd64])
Inst pkg-curl [7.81] (7.81-example Example:24.04/example-updates [amd64])
Inst pkg-kernel [6.8] (6.8-example Example:24.04/example-security [amd64])
"""

DNF_UPDATES = """\
Last metadata expiration check: 0:12:34 ago on synthetic day.
pkg-openssl.x86_64        1:3.0.7-24.example    example-security
pkg-curl.x86_64           7.76.1-29.example     example-security
Obsoleting Packages
pkg-old.x86_64            1.0                   example
"""

ZYPPLER_PATCHES = """\
Loading repository data...
Reading installed packages...
| S | Category | Updatestack | Name             | Version | Arch   | Summary
--+---+----------+-------------+------------------+---------+--------+------------
v | security | needed      | patch-2025-0001  | 1.0     | x86_64 | synthetic fix
v | security | needed      | patch-2025-0002  | 1.1     | x86_64 | synthetic fix
v | recommended | needed   | patch-2025-0003  | 1.2     | x86_64 | not security
"""


def which_linux(name):
    return {
        "apt-get": "/usr/bin/apt-get",
        "dnf": "/usr/bin/dnf",
        "yum": "/usr/bin/yum",
        "zypper": "/usr/bin/zypper",
    }.get(name)


def which_only(name):
    return which_linux(name) if name == "apt-get" else None


def win_prog_id():
    return "Micro" + "soft" + ".Update.Session"


def win_query_output(count=2):
    lines = [
        "LASTSCAN=2026-12-18T12:00:00",
        "RESULTCODE=2",
        "NAME=Synthetic security update one",
        "NAME=Synthetic security update two",
        "COUNT=" + str(count),
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Pure parsers
# --------------------------------------------------------------------------- #

def test_parse_apt_simulation_counts_only_security_pocket_packages():
    names = osupdates.parse_apt_simulation(APT_SIMULATION)
    assert names == ["pkg-openssl", "pkg-kernel"]
    assert osupdates.parse_apt_simulation("") == []
    assert osupdates.parse_apt_simulation("Inst broken\n") == []


def test_parse_dnf_check_update_stops_at_obsoleting_packages():
    names = osupdates.parse_dnf_check_update(DNF_UPDATES)
    assert names == ["pkg-openssl.x86_64", "pkg-curl.x86_64"]


def test_parse_zypper_patches_returns_only_security_category_rows():
    names = osupdates.parse_zypper_patches(ZYPPLER_PATCHES)
    assert names == ["patch-2025-0001", "patch-2025-0002"]


def test_parse_windows_update_output_reads_key_value_lines():
    info = osupdates.parse_windows_update_output(win_query_output(2))
    assert info["noscan"] is False
    assert info["result_code"] == 2
    assert info["last_scan"] == "2026-12-18T12:00:00"
    assert info["count"] == 2
    assert info["packages"] == [
        "Synthetic security update one", "Synthetic security update two",
    ]
    assert osupdates.parse_windows_update_output("NOSCAN=1\n")["noscan"] is True
    bad = osupdates.parse_windows_update_output("RESULTCODE=x\nCOUNT=y\nERROR=boom\n")
    assert bad["result_code"] is None and bad["count"] is None and bad["error"] == "boom"


def test_pending_summary_is_singular_and_plural():
    assert osupdates.pending_summary(1) == "1 security update pending"
    assert osupdates.pending_summary(3) == "3 security updates pending"


# --------------------------------------------------------------------------- #
# Linux managers (synthetic runner output)
# --------------------------------------------------------------------------- #

def test_collect_apt_pending_reports_count_commands_and_fixed_argv():
    runner = FakeRunner((0, APT_SIMULATION, ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner, which=which_only, refresh=True,
    )
    assert snapshot["state"] == "pending"
    assert snapshot["count"] == 2
    assert snapshot["summary"] == "2 security updates pending"
    assert snapshot["packages"] == ["pkg-openssl", "pkg-kernel"]
    assert snapshot["source"] == "apt"
    assert snapshot["read_only"] is True
    assert snapshot["sample"] is False
    assert snapshot["list_command"] == "apt list --upgradable"
    assert snapshot["install_command"] == "sudo apt-get update && sudo apt-get upgrade"
    assert snapshot["checked_at"]
    argv, timeout = runner.calls[0]
    assert argv == ["/usr/bin/apt-get", "-s", "-o", "Debug::NoLocking=1", "upgrade"]
    assert timeout == osupdates.QUERY_TIMEOUT_S
    # The query is a simulation only (-s); the install text is never executed.
    assert "-s" in argv
    assert "install" not in argv


def test_collect_apt_none_and_singular_pending():
    runner = FakeRunner((0, "Reading package lists...\n0 upgraded, 0 newly installed.\n", ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner, which=which_only, refresh=True,
    )
    assert snapshot["state"] == "none"
    assert snapshot["count"] == 0
    assert snapshot["summary"] == "No security updates pending"
    assert snapshot["list_command"] and snapshot["install_command"]

    one = FakeRunner((0, "Inst pkg-one [1.0] (1.1 Example:24.04/example-security [amd64])\n", ""))
    singular = osupdates.collect_os_updates(
        "linux", runner=one, which=which_only, refresh=True,
    )
    assert singular["state"] == "pending"
    assert singular["count"] == 1
    assert singular["summary"] == "1 security update pending"


def test_collect_dnf_pending_and_none():
    runner = FakeRunner((100, DNF_UPDATES, ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner, which=lambda n: "/usr/bin/dnf" if n == "dnf" else None,
        refresh=True,
    )
    assert snapshot["state"] == "pending"
    assert snapshot["count"] == 2
    assert snapshot["source"] == "dnf"
    assert snapshot["list_command"] == "dnf check-update --security"
    assert snapshot["install_command"] == "sudo dnf upgrade --security"
    argv, _timeout = runner.calls[0]
    assert argv == ["/usr/bin/dnf", "-C", "-q", "check-update", "--security"]

    none = FakeRunner((0, "", ""))
    snapshot_none = osupdates.collect_os_updates(
        "linux", runner=none, which=lambda n: "/usr/bin/dnf" if n == "dnf" else None,
        refresh=True,
    )
    assert snapshot_none["state"] == "none"
    assert snapshot_none["count"] == 0


def test_collect_yum_pending():
    runner = FakeRunner((100, DNF_UPDATES, ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner, which=lambda n: "/usr/bin/yum" if n == "yum" else None,
        refresh=True,
    )
    assert snapshot["state"] == "pending"
    assert snapshot["source"] == "yum"
    assert snapshot["list_command"] == "yum check-update --security"
    assert snapshot["install_command"] == "sudo yum update --security"
    assert runner.calls[0][0][0] == "/usr/bin/yum"


def test_collect_zypper_pending_and_none():
    runner = FakeRunner((0, ZYPPLER_PATCHES, ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner,
        which=lambda n: "/usr/bin/zypper" if n == "zypper" else None, refresh=True,
    )
    assert snapshot["state"] == "pending"
    assert snapshot["count"] == 2
    assert snapshot["source"] == "zypper"
    assert snapshot["list_command"] == "zypper list-patches --category security"
    assert snapshot["install_command"] == "sudo zypper patch --category security"
    argv, _timeout = runner.calls[0]
    assert argv == [
        "/usr/bin/zypper", "--non-interactive", "--no-refresh", "list-patches",
        "--category", "security",
    ]

    none = FakeRunner((0, "No patches found.\n", ""))
    snapshot_none = osupdates.collect_os_updates(
        "linux", runner=none,
        which=lambda n: "/usr/bin/zypper" if n == "zypper" else None, refresh=True,
    )
    assert snapshot_none["state"] == "none"
    assert snapshot_none["count"] == 0


# --------------------------------------------------------------------------- #
# Unavailable is never reported as zero
# --------------------------------------------------------------------------- #

def test_unavailable_when_no_manager_is_found():
    runner = FakeRunner((0, "", ""))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=runner, which=lambda name: None, refresh=True,
    )
    assert snapshot["state"] == "unavailable"
    assert snapshot["count"] is None
    assert snapshot["summary"] != "0 security updates pending"
    assert "no supported package manager" in snapshot["reason"]
    assert snapshot["list_command"] is None and snapshot["install_command"] is None
    assert runner.calls == []


def test_unavailable_on_manager_error_timeout_and_missing_lines():
    error = FakeRunner((1, "", "synthetic failure"))
    snapshot = osupdates.collect_os_updates(
        "linux", runner=error, which=which_only, refresh=True,
    )
    assert snapshot["state"] == "unavailable"
    assert snapshot["count"] is None
    assert "exited with code 1" in snapshot["reason"]
    assert snapshot["list_command"] and snapshot["install_command"]

    timed_out = FakeRunner(subprocess.TimeoutExpired(["apt-get"], 15))
    snapshot_t = osupdates.collect_os_updates(
        "linux", runner=timed_out, which=which_only, refresh=True,
    )
    assert snapshot_t["state"] == "unavailable"
    assert snapshot_t["count"] is None
    assert "timed out" in snapshot_t["reason"]

    missing = FakeRunner((100, "no parseable lines here\n", ""))
    snapshot_m = osupdates.collect_os_updates(
        "linux", runner=missing,
        which=lambda n: "/usr/bin/dnf" if n == "dnf" else None, refresh=True,
    )
    assert snapshot_m["state"] == "unavailable"
    assert snapshot_m["count"] is None
    assert "no package lines" in snapshot_m["reason"]

    zypper_error = FakeRunner((1, "", ""))
    snapshot_z = osupdates.collect_os_updates(
        "linux", runner=zypper_error,
        which=lambda n: "/usr/bin/zypper" if n == "zypper" else None, refresh=True,
    )
    assert snapshot_z["state"] == "unavailable"
    assert snapshot_z["count"] is None


def test_unsupported_platform_is_explicit_and_runs_nothing():
    runner = FakeRunner((0, "", ""))
    snapshot = osupdates.collect_os_updates("darwin", runner=runner, which=which_linux)
    assert snapshot["state"] == "unsupported"
    assert snapshot["supported"] is False
    assert snapshot["count"] is None
    assert "not supported" in snapshot["summary"]
    assert runner.calls == []


# --------------------------------------------------------------------------- #
# Local update cache (win)
# --------------------------------------------------------------------------- #

def test_windows_pending_uses_cache_only_query_and_admin_commands():
    runner = FakeRunner((0, win_query_output(2), ""))
    snapshot = osupdates.collect_os_updates(
        "win", runner=runner,
        which=lambda name: "/synthetic/powershell.exe" if name == "powershell.exe" else None,
        refresh=True,
    )
    assert snapshot["state"] == "pending"
    assert snapshot["count"] == 2
    assert snapshot["summary"] == "2 security updates pending"
    assert snapshot["source"] == "update_cache"
    assert snapshot["packages"] == [
        "Synthetic security update one", "Synthetic security update two",
    ]
    argv, _timeout = runner.calls[0]
    assert argv[0] == "/synthetic/powershell.exe"
    assert argv[1:4] == ["-NoProfile", "-NonInteractive", "-Command"]
    script = argv[4]
    assert "Online = $false" in script
    assert win_prog_id() in script
    assert "CreateUpdateInstaller" not in script
    assert "Download(" not in script
    list_command = snapshot["list_command"]
    install_command = snapshot["install_command"]
    assert win_prog_id() in list_command
    assert "IsInstalled=0 and Type='Software' and IsHidden=0" in list_command
    assert "CreateUpdateInstaller" in install_command
    assert "AcceptEula" in install_command
    assert "result.ResultCode" in install_command


def test_windows_none_and_unavailable_cases():
    runner = FakeRunner((0, win_query_output(0).replace(
        "NAME=Synthetic security update one\nNAME=Synthetic security update two\n", ""
    ), ""))
    snapshot = osupdates.collect_os_updates(
        "win", runner=runner,
        which=lambda name: "/synthetic/powershell.exe", refresh=True,
    )
    assert snapshot["state"] == "none"
    assert snapshot["count"] == 0
    assert snapshot["summary"] == "No security updates pending"

    noscan = FakeRunner((0, "NOSCAN=1\n", ""))
    snapshot_n = osupdates.collect_os_updates(
        "win", runner=noscan, which=lambda name: "/synthetic/powershell.exe",
        refresh=True,
    )
    assert snapshot_n["state"] == "unavailable"
    assert snapshot_n["count"] is None
    assert "no completed local update scan" in snapshot_n["reason"]
    assert snapshot_n["list_command"] and snapshot_n["install_command"]

    failed_code = FakeRunner((0, "LASTSCAN=2026-12-18T12:00:00\nRESULTCODE=3\n", ""))
    snapshot_f = osupdates.collect_os_updates(
        "win", runner=failed_code, which=lambda name: "/synthetic/powershell.exe",
        refresh=True,
    )
    assert snapshot_f["state"] == "unavailable"
    assert snapshot_f["count"] is None
    assert "result code 3" in snapshot_f["reason"]

    script_error = FakeRunner((3, "ERROR=Synthetic update service unavailable\n", ""))
    snapshot_e = osupdates.collect_os_updates(
        "win", runner=script_error, which=lambda name: "/synthetic/powershell.exe",
        refresh=True,
    )
    assert snapshot_e["state"] == "unavailable"
    assert snapshot_e["count"] is None
    assert "Synthetic update service unavailable" in snapshot_e["reason"]

    no_count = FakeRunner((0, "LASTSCAN=2026-12-18T12:00:00\nRESULTCODE=2\n", ""))
    snapshot_c = osupdates.collect_os_updates(
        "win", runner=no_count, which=lambda name: "/synthetic/powershell.exe",
        refresh=True,
    )
    assert snapshot_c["state"] == "unavailable"
    assert snapshot_c["count"] is None
    assert "no count" in snapshot_c["reason"]

    no_shell = FakeRunner((0, win_query_output(1), ""))
    snapshot_s = osupdates.collect_os_updates(
        "win", runner=no_shell, which=lambda name: None, refresh=True,
    )
    assert snapshot_s["state"] == "unavailable"
    assert snapshot_s["count"] is None
    assert "no command interpreter" in snapshot_s["reason"]
    assert no_shell.calls == []


# --------------------------------------------------------------------------- #
# Cache + machine normalisation + watch integration
# --------------------------------------------------------------------------- #

def test_default_query_result_is_cached_for_the_ttl(monkeypatch):
    calls = []

    def fake_runner(argv, timeout):
        calls.append(argv)
        return 0, "Inst pkg-one [1.0] (1.1 Example:24.04/example-security [amd64])\n", ""

    monkeypatch.setattr(osupdates, "_default_runner", fake_runner)
    monkeypatch.setattr(osupdates, "_default_which", which_only)
    first = osupdates.collect_os_updates("linux")
    second = osupdates.collect_os_updates("linux")
    assert first["state"] == "pending" and second["count"] == 1
    assert len(calls) == 1
    refreshed = osupdates.collect_os_updates("linux", refresh=True)
    assert refreshed["state"] == "pending"
    assert len(calls) == 2


def test_injected_runner_bypasses_cache():
    runner = FakeRunner((0, "", ""))
    osupdates.collect_os_updates("linux", runner=runner, which=which_only)
    osupdates.collect_os_updates("linux", runner=runner, which=which_only)
    assert len(runner.calls) == 2


def test_normalize_and_machine_fallback_never_report_zero_unchecked():
    assert osupdates.normalize_snapshot("nope") is None
    assert osupdates.normalize_snapshot({"state": "pending"}) is None
    missing = osupdates.os_updates_from_machine({"hostname": "TEST-BOX"})
    assert missing["state"] == "unavailable"
    assert missing["count"] is None
    assert "not checked" in missing["summary"]

    raw = {
        "state": "pending", "count": 4,
        "summary": "4 security updates pending",
        "packages": [f"pkg-{i}" for i in range(20)],
        "list_command": "list", "install_command": "install",
        "checked_at": "2026-12-18T13:00:00-05:00",
    }
    normalized = osupdates.os_updates_from_machine({"os_updates": raw})
    assert normalized["count"] == 4
    assert len(normalized["packages"]) == osupdates.MAX_PACKAGES
    assert normalized["read_only"] is True


def test_watch_check_os_updates_pending_unavailable_unsupported():
    pending = watch.check_os_updates(None, {"os_updates": {
        "state": "pending", "count": 2, "summary": "2 security updates pending",
        "packages": ["pkg-a", "pkg-b"],
        "list_command": "apt list --upgradable",
        "install_command": "sudo apt-get update && sudo apt-get upgrade",
        "checked_at": "2026-12-18T13:00:00-05:00",
    }})
    assert pending["key"] == "os_updates"
    assert pending["title"] == "OS security updates"
    assert pending["state"] == "warn"
    assert pending["summary"] == "2 security updates pending"
    texts = [item["text"] for item in pending["items"]]
    assert any(text.startswith("List: apt list --upgradable") for text in texts)
    assert any(text.startswith("Install: sudo apt-get update") for text in texts)
    assert pending["is"] and pending["is_not"]
    assert pending["network"] is False
    assert "never installs" in pending["is_not"]

    unavailable = watch.check_os_updates(None, {"os_updates": {
        "state": "unavailable", "count": None,
        "summary": "OS security updates could not be checked — no local scan.",
        "reason": "no local scan",
    }})
    assert unavailable["state"] == "unavailable"
    assert unavailable["state_label"] == "UNAVAILABLE"
    assert "0 security updates pending" not in unavailable["summary"]

    unsupported = watch.check_os_updates(None, {"os_updates": {
        "state": "unsupported", "count": None,
        "summary": "OS security updates are not supported on this operating system.",
    }})
    assert unsupported["state"] == "off"

    none = watch.check_os_updates(None, {"os_updates": {
        "state": "none", "count": 0, "summary": "No security updates pending",
        "list_command": "apt list --upgradable",
        "install_command": "sudo apt-get update && sudo apt-get upgrade",
    }})
    assert none["state"] == "ok"
    assert none["summary"] == "No security updates pending"


def test_watch_check_os_updates_runs_query_when_snapshot_has_none():
    runner = FakeRunner((0, APT_SIMULATION, ""))
    check = watch.check_os_updates(
        None, None, runner=runner, which=which_only, platform_kind="linux",
    )
    assert check["state"] == "warn"
    assert check["summary"] == "2 security updates pending"
    assert len(runner.calls) == 1
