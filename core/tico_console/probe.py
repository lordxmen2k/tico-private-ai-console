# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.probe — read-only machine facts for the console.

Everything in this module only reads: it never writes to disk, installs
software, changes settings or sends anything over the network.

Facts are real: OS build, architecture, logical cores, physical memory, VRAM,
driver version, disks and runtime presence. Hardware and OS are **labelled
generically** with the project's synthetic names (Contoso OS / OpenOS /
Local GPU / Local CPU) — the probe never stores or displays vendor marketing
strings.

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
import sys

GIB = 1024 ** 3
MIB = 1024 ** 2

_OS_LABELS = {
    "win": "Contoso OS",
    "linux": "OpenOS",
    "darwin": "Orchard OS",
}

_GPU_LABEL = "Local GPU"

# --------------------------------------------------------------------------- #
# Container scope detection (read-only, standard library, no root)
# --------------------------------------------------------------------------- #

SCOPE_HOST = "host"
SCOPE_CONTAINER = "container"
SCOPE_ENV = "TICO_CONSOLE_SCOPE"
CONTAINER_MARKER_FILES = ("/.dockerenv", "/run/.containerenv")
CGROUP_FILES = ("/proc/1/cgroup", "/proc/self/cgroup")
_CGROUP_MARKERS = ("docker", "containerd", "kubepods", "libpod", "lxc", "podman")
CONTAINER_SCOPE_WARNING = (
    "These facts describe the container, not the host machine. Machine ID, GPU, "
    "storage, runtimes, CPU and memory are the container's view; the readiness "
    "verdict and advice apply to the container only."
)


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def scope_for(kind: str, reason: str) -> dict:
    """Build the scope object exposed by the probe, API and records."""
    in_container = kind == SCOPE_CONTAINER
    return {
        "kind": SCOPE_CONTAINER if in_container else SCOPE_HOST,
        "label": "Container" if in_container else "Host",
        "in_container": in_container,
        "reason": reason,
        "warning": CONTAINER_SCOPE_WARNING if in_container else "",
    }


def parse_cgroup_container_marker(text: str) -> str | None:
    """Return the container marker token found in cgroup text, or ``None``."""
    low = (text or "").lower()
    for token in _CGROUP_MARKERS:
        if token in low:
            return token
    return None


def _read_proc_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read(65536)
    except OSError:
        return ""


def detect_scope(env=None, *, path_exists=None, read_text=None) -> dict:
    """Detect whether the console is running inside a container.

    Markers checked, in order: the environment override
    ``TICO_CONSOLE_SCOPE=container|host``, a container marker file
    (``/.dockerenv``, ``/run/.containerenv``), then container tokens in
    ``/proc/1/cgroup`` or ``/proc/self/cgroup``. The reason names the marker
    found and never includes a container or host identity.
    """
    env_map = os.environ if env is None else env
    exists = os.path.exists if path_exists is None else path_exists
    reader = _read_proc_text if read_text is None else read_text

    override = str(env_map.get(SCOPE_ENV) or "").strip().lower()
    if override == SCOPE_CONTAINER:
        return scope_for(SCOPE_CONTAINER, f"environment override: {SCOPE_ENV}=container")
    if override == SCOPE_HOST:
        return scope_for(SCOPE_HOST, f"environment override: {SCOPE_ENV}=host")

    for marker in CONTAINER_MARKER_FILES:
        if exists(marker):
            return scope_for(SCOPE_CONTAINER, f"container marker: {marker}")
    for cgroup in CGROUP_FILES:
        if parse_cgroup_container_marker(reader(cgroup)):
            return scope_for(SCOPE_CONTAINER, f"container marker: {cgroup}")
    return scope_for(SCOPE_HOST, "no container marker found")


def scope_from_machine(machine: dict | None) -> dict:
    """Return the probe scope from a machine snapshot (host when absent)."""
    scope = (machine or {}).get("scope") if isinstance(machine, dict) else None
    if isinstance(scope, dict) and scope.get("kind") in (SCOPE_HOST, SCOPE_CONTAINER):
        kind = scope["kind"]
        reason = str(scope.get("reason") or (
            "container marker found" if kind == SCOPE_CONTAINER
            else "no container marker found"
        ))
        return scope_for(kind, reason)
    return scope_for(SCOPE_HOST, "no container marker found")


# --------------------------------------------------------------------------- #
# Normalisation helpers (pure)
# --------------------------------------------------------------------------- #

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


def os_label(kind: str) -> str:
    """Display label for the platform kind (synthetic OS names)."""
    return _OS_LABELS.get(kind, kind or "Unknown")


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
# Parsers (pure)
# --------------------------------------------------------------------------- #

def parse_meminfo_kb(text: str) -> int | None:
    """Return ``MemTotal`` from ``/proc/meminfo`` in kB, or ``None``."""
    match = re.search(r"^MemTotal:\s*(\d+)\s*kB", text, re.M)
    return int(match.group(1)) if match else None


def parse_sysfs_vram_bytes(text: str) -> int | None:
    """Parse the byte count in a sysfs DRM VRAM file (decimal, or 0x hex)."""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return int(raw, 16) if raw.lower().startswith("0x") else int(raw, 10)
    except ValueError:
        return None


def vram_bytes_to_mb(value: int | None) -> int | None:
    if not value or value <= 0:
        return None
    return int(value // MIB)


# --------------------------------------------------------------------------- #
# Collectors
# --------------------------------------------------------------------------- #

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


# ---- win32 hosts (os.name == 'nt') ----------------------------------------- #

def _windows_info() -> dict:
    release = platform.release()
    arch = normalize_arch(platform.machine())
    info = {
        "os_name": (os_label("win") + (" " + release if release else "")).strip(),
        "os_version": platform.version(),
        "arch": arch,
        "cpu_model": f"Local CPU ({arch})",
        "memory_bytes": None,
        "elevated": False,
    }
    try:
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
    except AttributeError:  # pragma: no cover - not on win32 hosts
        pass
    return info


def _windows_gpus() -> list[dict]:
    """Read display adapters from the generic adapter class registry key."""
    gpus: list[dict] = []
    try:
        import winreg
    except ImportError:  # pragma: no cover - not on win32 hosts
        return gpus
    class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path)
    except OSError:
        return gpus
    seen: set[tuple] = set()
    with root:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    def query(name):
                        try:
                            return winreg.QueryValueEx(key, name)[0]
                        except OSError:
                            return None

                    # Presence of a driver description means a real adapter entry.
                    if not query("DriverDesc"):
                        continue
                    memory = query("HardwareInformation.qwMemorySize")
                    driver = query("DriverVersion")
            except OSError:
                continue
            vram_mb = vram_bytes_to_mb(int(memory)) if isinstance(memory, int) else None
            key_id = (vram_mb, str(driver or ""))
            if key_id in seen:
                continue
            seen.add(key_id)
            gpus.append({
                "name": _GPU_LABEL,
                "vram_mb": vram_mb,
                "driver": str(driver) if driver else None,
            })
    return _with_vram_gb(gpus)


def _windows_disks() -> list[dict]:
    try:
        mounts = list(os.listdrives())
    except Exception:  # pragma: no cover - only on very old/broken hosts
        mounts = [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]
    return _disks_for(mounts)


# ---- POSIX hosts ----------------------------------------------------------- #

def _linux_info() -> dict:
    arch = normalize_arch(platform.machine())
    info = {
        "os_name": os_label("linux"),
        "os_version": platform.release(),
        "arch": arch,
        "cpu_model": f"Local CPU ({arch})",
        "memory_bytes": None,
        "elevated": hasattr(os, "geteuid") and os.geteuid() == 0,
    }
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            kb = parse_meminfo_kb(handle.read())
        if kb:
            info["memory_bytes"] = kb * 1024
    except OSError:
        pass
    return info


def _linux_gpus() -> list[dict]:
    """Read DRM card VRAM totals from sysfs when they are exposed."""
    gpus: list[dict] = []
    drm = "/sys/class/drm"
    try:
        entries = sorted(os.listdir(drm))
    except OSError:
        return gpus
    for entry in entries:
        if not re.fullmatch(r"card\d+", entry):
            continue
        path = os.path.join(drm, entry, "device", "mem_info_vram_total")
        try:
            with open(path, encoding="utf-8") as handle:
                vram_mb = vram_bytes_to_mb(parse_sysfs_vram_bytes(handle.read()))
        except OSError:
            continue
        if vram_mb:
            gpus.append({
                "name": _GPU_LABEL,
                "vram_mb": vram_mb,
                "driver": None,
            })
    return _with_vram_gb(gpus)


def _linux_disks() -> list[dict]:
    return _disks_for(["/"])


# ---- public API ----------------------------------------------------------- #

def collect_machine() -> dict:
    """Read this machine and return a JSON-serialisable snapshot. Never raises.

    Structure::

        {
          "captured_at": "<ISO-8601 with local offset>",
          "hostname": "...",
          "system": "Contoso OS" | "OpenOS" | ...,
          "supported": bool,                 # OS supported by this build
          "os": {"name", "version", "arch"},
          "cpu": {"model", "logical_cores"},
          "memory_gb": float,
          "gpus": [{"name", "vram_mb", "vram_gb", "driver"}],
          "disks": [{"mount", "free_gb", "total_gb"}],
          "runtimes": {"runestone": bool, "containerkit": bool},
          "elevated": bool,
          "scope": {"kind": "host" | "container", "label", "in_container",
                    "reason", "warning"}
        }
    """
    kind = platform_kind()
    supported = kind in ("win", "linux")

    if kind == "win":
        info = _windows_info()
        gpus = _windows_gpus()
        disks = _windows_disks()
    elif kind == "linux":
        info = _linux_info()
        gpus = _linux_gpus()
        disks = _linux_disks()
    else:
        arch = normalize_arch(platform.machine())
        info = {
            "os_name": os_label(kind),
            "os_version": platform.release(),
            "arch": arch,
            "cpu_model": f"Local CPU ({arch})",
            "memory_bytes": None,
            "elevated": False,
        }
        gpus = []
        disks = []

    memory_bytes = info.get("memory_bytes")
    return {
        "captured_at": _now_iso(),
        "hostname": platform.node() or "",
        "system": os_label(kind),
        "supported": supported,
        "os": {
            "name": info.get("os_name") or os_label(kind),
            "version": info.get("os_version") or "",
            "arch": info.get("arch") or "unknown",
        },
        "cpu": {
            "model": info.get("cpu_model") or f"Local CPU ({normalize_arch(platform.machine())})",
            "logical_cores": os.cpu_count() or 0,
        },
        "memory_gb": round(memory_bytes / GIB, 1) if memory_bytes else 0.0,
        "gpus": gpus,
        "disks": disks,
        "runtimes": {
            "runestone": shutil.which("runestone") is not None,
            "containerkit": shutil.which("containerkit") is not None,
        },
        "elevated": bool(info.get("elevated")),
        "scope": detect_scope(),
    }
