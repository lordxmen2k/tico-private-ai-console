# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.probe — read-only machine facts for the console.

Everything in this module only reads: it never writes to disk, installs
software, changes settings or sends anything over the network.

Public API
----------
collect_machine() -> dict
    Snapshot of what this machine has: OS, CPU, memory, GPUs, disks, runtimes.

The parsers are pure functions so they can be unit-tested against fixture text.
"""

from __future__ import annotations

import ctypes
import datetime
import os
import platform
import re
import shutil
import subprocess

GIB = 1024 ** 3
SUPPORTED_SYSTEMS = ("Windows", "Linux")
NVIDIA_SMI_ARGS = (
    "--query-gpu=name,memory.total,driver_version",
    "--format=csv,noheader,nounits",
)


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# Parsers (pure)
# --------------------------------------------------------------------------- #

def parse_nvidia_smi(text: str) -> list[dict]:
    """Parse ``nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits``.

    One GPU per line, e.g. ``NVIDIA GeForce RTX 4070 SUPER, 12282, 610.60``.
    Lines that cannot be parsed are skipped; a missing driver or memory value
    is reported as ``None`` rather than failing the whole probe.
    """
    gpus: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or not parts[0]:
            continue
        vram_mb = None
        try:
            vram_mb = int(float(parts[1]))
        except ValueError:
            vram_mb = None
        driver = parts[2] if len(parts) > 2 and parts[2] not in ("", "N/A", "[N/A]") else None
        gpus.append({
            "name": parts[0],
            "vram_mb": vram_mb,
            "driver": driver,
            "vendor": "nvidia",
        })
    return gpus


def parse_os_release(text: str) -> dict:
    """Parse ``/etc/os-release`` (KEY=VALUE, optional single/double quotes)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def parse_meminfo_kb(text: str) -> int | None:
    """Return ``MemTotal`` from ``/proc/meminfo`` in kB, or ``None``."""
    match = re.search(r"^MemTotal:\s*(\d+)\s*kB", text, re.M)
    return int(match.group(1)) if match else None


def parse_cpuinfo_model(text: str) -> str | None:
    """Return the first ``model name`` from ``/proc/cpuinfo``, or ``None``."""
    match = re.search(r"^model name\s*:\s*(.+)$", text, re.M)
    return match.group(1).strip() if match else None


def windows_product_name(product_name: str | None, build: int | None) -> str:
    """Build the Windows product name the way Windows 11 reports it.

    Windows 11 still writes ``ProductName = Windows 10 ...`` in the registry in
    many installs; the build number is authoritative (22000 and above = 11).
    """
    name = (product_name or "Windows").strip()
    prefix = "Windows 10"
    if build is not None and build >= 22000 and name.startswith(prefix):
        name = "Windows 11" + name[len(prefix):]
    return name


def normalize_arch(machine: str | None) -> str:
    """Normalise ``platform.machine()`` values to x64 / ARM64 / x86."""
    raw = (machine or "").strip()
    low = raw.lower()
    if low in ("amd64", "x86_64", "x64"):
        return "x64"
    if low in ("arm64", "aarch64"):
        return "ARM64"
    if low in ("x86", "i386", "i686", "i86pc"):
        return "x86"
    return raw or "unknown"


def _with_vram_gb(gpus: list[dict]) -> list[dict]:
    for gpu in gpus:
        vram = gpu.get("vram_mb")
        gpu["vram_gb"] = round(vram / 1024, 1) if vram else None
    return gpus


# --------------------------------------------------------------------------- #
# Collectors
# --------------------------------------------------------------------------- #

def _query_nvidia_smi() -> list[dict]:
    """Ask nvidia-smi for GPU name, memory and driver. Never raises."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        result = subprocess.run(
            [exe, *NVIDIA_SMI_ARGS],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return _with_vram_gb(parse_nvidia_smi(result.stdout))


def _disks_for(mounts) -> list[dict]:
    disks: list[dict] = []
    for mount in mounts:
        try:
            usage = shutil.disk_usage(mount)
        except OSError:
            continue
        disks.append({
            "mount": mount,
            "free_gb": round(usage.free / GIB, 1),
            "total_gb": round(usage.total / GIB, 1),
        })
    return disks


# ---- Windows -------------------------------------------------------------- #

def _windows_info() -> dict:
    info = {
        "os_name": "Windows",
        "os_version": platform.version(),
        "arch": normalize_arch(platform.machine()),
        "cpu_model": None,
        "memory_bytes": None,
        "elevated": False,
    }
    try:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            ) as key:
                def query(name):
                    try:
                        return winreg.QueryValueEx(key, name)[0]
                    except OSError:
                        return None

                product = query("ProductName")
                build_raw = query("CurrentBuildNumber") or query("CurrentBuild")
                try:
                    build = int(str(build_raw))
                except (TypeError, ValueError):
                    build = None
                info["os_name"] = windows_product_name(product, build)
        except OSError:
            pass

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                info["cpu_model"] = " ".join(
                    str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).split()
                )
        except OSError:
            pass

        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            info["memory_bytes"] = int(status.ullTotalPhys)

        try:
            info["elevated"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # pragma: no cover - defensive, shell32 always exists
            info["elevated"] = False
    except ImportError:  # pragma: no cover - not on Windows
        pass
    return info


def _windows_disks() -> list[dict]:
    try:
        mounts = list(os.listdrives())
    except Exception:  # pragma: no cover - only on very old/broken Windows
        mounts = [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]
    return _disks_for(mounts)


# ---- Linux ---------------------------------------------------------------- #

def _linux_info() -> dict:
    info = {
        "os_name": "Linux",
        "os_version": platform.release(),
        "arch": normalize_arch(platform.machine()),
        "cpu_model": None,
        "memory_bytes": None,
        "elevated": hasattr(os, "geteuid") and os.geteuid() == 0,
    }
    try:
        with open("/etc/os-release", encoding="utf-8") as handle:
            data = parse_os_release(handle.read())
        info["os_name"] = data.get("PRETTY_NAME") or data.get("NAME") or "Linux"
    except OSError:
        pass

    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            kb = parse_meminfo_kb(handle.read())
        if kb:
            info["memory_bytes"] = kb * 1024
    except OSError:
        pass

    try:
        with open("/proc/cpuinfo", encoding="utf-8") as handle:
            info["cpu_model"] = parse_cpuinfo_model(handle.read())
    except OSError:
        pass
    return info


def _linux_disks() -> list[dict]:
    return _disks_for(["/"])


# ---- public API ----------------------------------------------------------- #

def collect_machine() -> dict:
    """Read this machine and return a JSON-serialisable snapshot. Never raises.

    Structure::

        {
          "captured_at": "<ISO-8601 with local offset>",
          "hostname": "...",
          "system": "Windows" | "Linux" | ...,
          "supported": bool,                 # OS supported by this build
          "os": {"name", "version", "arch"},
          "cpu": {"model", "logical_cores"},
          "memory_gb": float,
          "gpus": [{"name", "vram_mb", "vram_gb", "driver", "vendor"}],
          "disks": [{"mount", "free_gb", "total_gb"}],
          "runtimes": {"ollama": bool, "docker": bool},
          "elevated": bool
        }
    """
    system = platform.system()
    supported = system in SUPPORTED_SYSTEMS

    if system == "Windows":
        info = _windows_info()
        disks = _windows_disks()
    elif system == "Linux":
        info = _linux_info()
        disks = _linux_disks()
    else:
        info = {
            "os_name": system or "Unknown",
            "os_version": platform.release(),
            "arch": normalize_arch(platform.machine()),
            "cpu_model": platform.processor() or None,
            "memory_bytes": None,
            "elevated": False,
        }
        disks = []

    memory_bytes = info.get("memory_bytes")
    return {
        "captured_at": _now_iso(),
        "hostname": platform.node() or "",
        "system": system,
        "supported": supported,
        "os": {
            "name": info.get("os_name") or system,
            "version": info.get("os_version") or "",
            "arch": info.get("arch") or "unknown",
        },
        "cpu": {
            "model": info.get("cpu_model") or (platform.processor() or "unknown"),
            "logical_cores": os.cpu_count() or 0,
        },
        "memory_gb": round(memory_bytes / GIB, 1) if memory_bytes else 0.0,
        "gpus": _query_nvidia_smi(),
        "disks": disks,
        "runtimes": {
            "ollama": shutil.which("ollama") is not None,
            "docker": shutil.which("docker") is not None,
        },
        "elevated": bool(info.get("elevated")),
    }
