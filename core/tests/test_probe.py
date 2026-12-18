# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import datetime
import platform

import pytest

from tico_console import probe


# --------------------------------------------------------------------------- #
# Pure parsers
# --------------------------------------------------------------------------- #

def test_parse_nvidia_smi_single():
    gpus = probe.parse_nvidia_smi("NVIDIA GeForce RTX 4070 SUPER, 12282, 610.60\n")
    assert gpus == [{
        "name": "NVIDIA GeForce RTX 4070 SUPER",
        "vram_mb": 12282,
        "driver": "610.60",
        "vendor": "nvidia",
    }]


def test_parse_nvidia_smi_multiple_and_blank_lines():
    text = "\nNVIDIA GeForce RTX 4090, 24564, 610.60\n  \nNVIDIA RTX A6000, 49140, 550.54\n"
    gpus = probe.parse_nvidia_smi(text)
    assert [g["name"] for g in gpus] == ["NVIDIA GeForce RTX 4090", "NVIDIA RTX A6000"]
    assert [g["vram_mb"] for g in gpus] == [24564, 49140]
    assert gpus[1]["driver"] == "550.54"


def test_parse_nvidia_smi_tolerates_missing_values():
    gpus = probe.parse_nvidia_smi("NVIDIA L4, [N/A], N/A\n")
    assert gpus == [{"name": "NVIDIA L4", "vram_mb": None, "driver": None, "vendor": "nvidia"}]


def test_parse_nvidia_smi_skips_garbage():
    assert probe.parse_nvidia_smi("not a gpu line\n\n") == []
    assert probe.parse_nvidia_smi("") == []


def test_parse_os_release():
    text = (
        'PRETTY_NAME="Ubuntu 24.04.1 LTS"\n'
        'NAME="Ubuntu"\n'
        "ID=ubuntu\n"
        'VERSION_ID="24.04"\n'
        "# a comment\n"
    )
    data = probe.parse_os_release(text)
    assert data["PRETTY_NAME"] == "Ubuntu 24.04.1 LTS"
    assert data["ID"] == "ubuntu"
    assert "a comment" not in " ".join(data)


def test_parse_meminfo_kb():
    text = "MemTotal:       66715648 kB\nMemFree:          123456 kB\n"
    assert probe.parse_meminfo_kb(text) == 66715648
    assert probe.parse_meminfo_kb("MemFree: 1 kB\n") is None


def test_parse_cpuinfo_model():
    text = (
        "processor\t: 0\n"
        "model name\t: AMD Ryzen 9 7950X 16-Core Processor\n\n"
        "processor\t: 1\n"
        "model name\t: AMD Ryzen 9 7950X 16-Core Processor\n"
    )
    assert probe.parse_cpuinfo_model(text) == "AMD Ryzen 9 7950X 16-Core Processor"
    assert probe.parse_cpuinfo_model("processor : 0\n") is None


def test_windows_product_name_maps_windows_11_by_build():
    assert probe.windows_product_name("Windows 10 Home", 26300) == "Windows 11 Home"
    assert probe.windows_product_name("Windows 10 Pro", 19045) == "Windows 10 Pro"
    assert probe.windows_product_name("Windows 10 Enterprise", 22000) == "Windows 11 Enterprise"
    assert probe.windows_product_name(None, 26300) == "Windows"
    assert probe.windows_product_name("Windows 10 Enterprise", None) == "Windows 10 Enterprise"


def test_normalize_arch():
    assert probe.normalize_arch("AMD64") == "x64"
    assert probe.normalize_arch("x86_64") == "x64"
    assert probe.normalize_arch("aarch64") == "ARM64"
    assert probe.normalize_arch("arm64") == "ARM64"
    assert probe.normalize_arch("i686") == "x86"
    assert probe.normalize_arch(None) == "unknown"
    assert probe.normalize_arch("riscv64") == "riscv64"


# --------------------------------------------------------------------------- #
# nvidia-smi failure handling
# --------------------------------------------------------------------------- #

def test_query_nvidia_smi_missing_binary(monkeypatch):
    monkeypatch.setattr(probe.shutil, "which", lambda _name: None)
    assert probe._query_nvidia_smi() == []


def test_query_nvidia_smi_tolerates_runner_failure(monkeypatch):
    monkeypatch.setattr(probe.shutil, "which", lambda _name: "nvidia-smi")

    def boom(*_args, **_kwargs):
        raise OSError("nvidia-smi blew up")

    monkeypatch.setattr(probe.subprocess, "run", boom)
    assert probe._query_nvidia_smi() == []


# --------------------------------------------------------------------------- #
# Live probe on the host (Windows or Linux)
# --------------------------------------------------------------------------- #

@pytest.mark.skipif(
    platform.system() not in ("Windows", "Linux"),
    reason="the live probe test covers the host OS only",
)
def test_collect_machine_live_returns_a_real_snapshot():
    machine = probe.collect_machine()
    for key in (
        "captured_at", "hostname", "system", "supported", "os", "cpu",
        "memory_gb", "gpus", "disks", "runtimes", "elevated",
    ):
        assert key in machine, f"missing key {key}"

    assert machine["supported"] is True
    assert isinstance(machine["os"]["name"], str) and machine["os"]["name"]
    assert isinstance(machine["os"]["arch"], str) and machine["os"]["arch"]
    assert isinstance(machine["cpu"]["logical_cores"], int)
    assert machine["cpu"]["logical_cores"] > 0
    assert machine["memory_gb"] > 0

    parsed = datetime.datetime.fromisoformat(machine["captured_at"])
    assert parsed.tzinfo is not None

    for gpu in machine["gpus"]:
        assert {"name", "vram_mb", "vram_gb", "driver", "vendor"} <= set(gpu)
        if gpu["vram_mb"]:
            assert gpu["vram_gb"] == round(gpu["vram_mb"] / 1024, 1)

    for disk in machine["disks"]:
        assert disk["total_gb"] > 0
        assert 0 <= disk["free_gb"] <= disk["total_gb"]

    assert set(machine["runtimes"]) == {"ollama", "docker"}
    assert isinstance(machine["runtimes"]["ollama"], bool)
    assert isinstance(machine["elevated"], bool)
    assert isinstance(machine["hostname"], str) and machine["hostname"]


@pytest.mark.skipif(
    platform.system() not in ("Windows", "Linux"),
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
