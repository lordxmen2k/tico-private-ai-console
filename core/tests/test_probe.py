# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import datetime
import json
import pytest

from tico_console import probe


# --------------------------------------------------------------------------- #
# Pure normalisation helpers
# --------------------------------------------------------------------------- #

def test_platform_kind_and_os_label():
    assert probe.platform_kind("win32") == "win"
    assert probe.platform_kind("linux") == "linux"
    assert probe.platform_kind("darwin") == "darwin"
    assert probe.platform_kind("freebsd13") == "freebsd13"
    assert probe.os_label("win") == "Contoso OS"
    assert probe.os_label("linux") == "OpenOS"
    assert probe.os_label("darwin") == "Orchard OS"
    assert probe.os_label("freebsd13") == "freebsd13"


def test_normalize_arch():
    assert probe.normalize_arch("AMD64") == "x64"
    assert probe.normalize_arch("x86_64") == "x64"
    assert probe.normalize_arch("aarch64") == "ARM64"
    assert probe.normalize_arch("arm64") == "ARM64"
    assert probe.normalize_arch("i686") == "x86"
    assert probe.normalize_arch(None) == "unknown"
    assert probe.normalize_arch("riscv64") == "riscv64"


# --------------------------------------------------------------------------- #
# Pure parsers
# --------------------------------------------------------------------------- #

def test_parse_meminfo_kb():
    text = "MemTotal:       66715648 kB\nMemFree:          123456 kB\n"
    assert probe.parse_meminfo_kb(text) == 66715648
    assert probe.parse_meminfo_kb("MemFree: 1 kB\n") is None


def test_parse_sysfs_vram_bytes_and_mb():
    assert probe.parse_sysfs_vram_bytes("12884901888\n") == 12884901888
    assert probe.parse_sysfs_vram_bytes("0x300000000\n") == 0x300000000
    assert probe.parse_sysfs_vram_bytes("not-a-number") is None
    assert probe.parse_sysfs_vram_bytes("") is None
    assert probe.vram_bytes_to_mb(12884901888) == 12288
    assert probe.vram_bytes_to_mb(0) is None
    assert probe.vram_bytes_to_mb(None) is None


# --------------------------------------------------------------------------- #
# Live probe on the host
# --------------------------------------------------------------------------- #

@pytest.mark.skipif(
    probe.platform_kind() not in ("win", "linux"),
    reason="the live probe test covers the host OS only",
)
def test_collect_machine_live_returns_a_real_snapshot():
    machine = probe.collect_machine()
    for key in (
        "captured_at", "hostname", "system", "supported", "os", "cpu",
        "memory_gb", "gpus", "disks", "runtime_detection", "os_updates",
        "elevated",
    ):
        assert key in machine, f"missing key {key}"

    updates = machine["os_updates"]
    assert set(updates) >= {
        "supported", "state", "state_label", "count", "summary", "source",
        "reason", "packages", "list_command", "install_command", "read_only",
        "checked_at", "sample",
    }
    assert updates["state"] in ("pending", "none", "unavailable", "unsupported")
    assert updates["read_only"] is True
    assert updates["sample"] is False
    if updates["state"] == "unavailable":
        assert updates["count"] is None
        assert updates["reason"]
    else:
        assert isinstance(updates["count"], int)

    assert machine["supported"] is True
    assert isinstance(machine["os"]["name"], str) and machine["os"]["name"]
    assert machine["os"]["name"].startswith(("Contoso OS", "OpenOS"))
    assert isinstance(machine["os"]["arch"], str) and machine["os"]["arch"]
    assert isinstance(machine["cpu"]["logical_cores"], int)
    assert machine["cpu"]["logical_cores"] > 0
    assert machine["cpu"]["model"].startswith("Local CPU")
    assert machine["memory_gb"] > 0

    parsed = datetime.datetime.fromisoformat(machine["captured_at"])
    assert parsed.tzinfo is not None

    for gpu in machine["gpus"]:
        assert {"name", "vram_mb", "vram_gb", "driver"} <= set(gpu)
        assert gpu["name"] == "Local GPU"
        if gpu["vram_mb"]:
            assert gpu["vram_gb"] == round(gpu["vram_mb"] / 1024, 1)

    for disk in machine["disks"]:
        assert disk["total_gb"] > 0
        assert 0 <= disk["free_gb"] <= disk["total_gb"]

    detection = machine["runtime_detection"]
    assert set(detection) >= {"configured", "status", "reason", "entries", "message"}
    assert detection["configured"] is False
    assert detection["entries"] == []
    assert "Runtime detection is not configured in this build" in detection["message"]
    assert "console/data/runtime.json" in detection["message"]
    assert "probe.json" in detection["reason"]
    assert "runtimes" not in machine
    assert isinstance(machine["elevated"], bool)
    assert isinstance(machine["hostname"], str) and machine["hostname"]

    # The live snapshot only carries generic labels, never vendor strings.
    payload = json.dumps(machine)
    assert "Local GPU" in payload or not machine["gpus"]


@pytest.mark.skipif(
    probe.platform_kind() not in ("win", "linux"),
    reason="the live probe test covers the host OS only",
)
def test_collect_machine_repeats_consistently():
    first = probe.collect_machine()
    second = probe.collect_machine()
    assert first["os"] == second["os"]
    assert first["hostname"] == second["hostname"]
    assert first["memory_gb"] == second["memory_gb"]
    assert first["system"] == second["system"]
    assert len(first["gpus"]) == len(second["gpus"])
    assert [g["name"] for g in first["gpus"]] == [g["name"] for g in second["gpus"]]
