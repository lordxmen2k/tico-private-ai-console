# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.licensing — offline, machine-bound licence verification.

The console ships as one self-contained Enterprise package. A licence file is
signed offline by Tico Internet LLC with an Ed25519 key and verified locally
with no network call: the console never contacts a Tico server.

Machine binding
---------------
A machine fingerprint is built at runtime from stable identifiers:

* **TPM binding** — when a TPM 2.0 endorsement key is present and reachable,
  the fingerprint is the salted SHA-256 hash of the endorsement-key hash; the
  raw value is never stored or transmitted.
* **Hardware binding** — otherwise the weighted set ``firmware_uuid`` (primary
  when readable), ``cpu``, ``system_disk`` and ``graphics``; each identifier is
  stored and transmitted only as a salted SHA-256 hash.
* **Volume binding (weaker)** — inside a container there is no stable hardware
  identity; the fingerprint is derived from a random identity token stored in
  the data volume (``volume-id``). Hosts where no hardware identifier is
  readable fall back to the same weaker binding.

Tolerance rule (one deterministic rule)
---------------------------------------
The binding kind must match. For ``tpm`` and ``volume`` the anchor component
must match exactly. For ``hardware`` the primary component must match exactly
and at most **one** secondary component may differ (missing counts as
different).

Licence document
----------------
``console/data/licence.json``::

    {"format": "tico-console-licence/1",
     "licence": {"licence_id", "customer", "product", "machine": {...},
                 "machine_fingerprint", "version_line", "perpetual",
                 "expiry_date", "issue_date", "issuer_key_id"},
     "signature": "<base64 Ed25519 over canonical JSON of licence>"}

The signature covers the canonical JSON (sorted keys, compact separators) of
the ``licence`` object. The issuer key id and public key embedded below are
public values; the issuer private key is never shipped and never stored in the
console data directory (the server refuses to start if it finds one there).

Storage paths
-------------
* licence file: ``<data directory>/licence.json``
* container volume identity token: ``<data directory>/volume-id`` (generated
  on first use; the raw token never leaves the machine)
* machine fingerprint: computed in memory on demand, never written to disk;
  only salted hashes exist in the licence file and in the API payload
* issuer public key: embedded in this file; issuer private key: outside the
  repository (operator store only)
"""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import zlib

from . import __version__
from . import probe

LICENCE_FILE = "licence.json"
VOLUME_ID_FILE = "volume-id"
LICENCE_FORMAT = "tico-console-licence/1"
ISSUER_KEY_FORMAT = "tico-issuer-key/1"
PRODUCT = "tico-console"
MACHINE_CODE_PREFIX = "TICO1-"
MAX_LICENCE_BYTES = 64 * 1024
MAX_SCAN_FILE_BYTES = 1024 * 1024
MACHINE_CODE_MAX_BYTES = 4096
TPM_TIMEOUT_S = 6

SALT = "tico-console-fingerprint-v1"

BINDING_TPM = "tpm"
BINDING_HARDWARE = "hardware"
BINDING_VOLUME = "volume"
BINDINGS = (BINDING_TPM, BINDING_HARDWARE, BINDING_VOLUME)
HARDWARE_COMPONENTS = ("firmware_uuid", "cpu", "system_disk", "graphics")
WEIGHTED_ORDER = ("firmware_uuid", "system_disk", "cpu", "graphics")

BINDING_LABELS = {
    BINDING_TPM: "TPM 2.0 endorsement key",
    BINDING_HARDWARE: (
        "Hardware identifiers (firmware UUID, CPU, system disk, graphics)"
    ),
    BINDING_VOLUME: (
        "Data volume identity — weaker binding (no stable hardware identity "
        "here; containers have none)"
    ),
}

# Issuer key id and public key embedded at build time. Both are public values;
# the matching private key is kept outside the repository and never shipped.
ISSUER_KEY_ID = "tico-be327d0025d6"
ISSUER_PUBLIC_KEY = "534ddc3ea48ef17ffea78c509d865d747566112f69411c40e1a14daf6c5bcefa"


# --------------------------------------------------------------------------- #
# Ed25519 (RFC 8032) — pure standard library, no third-party cryptography
# --------------------------------------------------------------------------- #

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_D2 = (2 * _D) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)
_IDENTITY = (0, 1, 1, 0)


def _x_recover(y: int) -> int | None:
    xx = ((y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _SQRT_M1) % _P
    if (x * x - xx) % _P != 0:
        return None
    if x & 1:
        x = _P - x
    return x


_BY = (4 * pow(5, _P - 2, _P)) % _P
_BX = _x_recover(_BY)
_BASE = (_BX, _BY, 1, (_BX * _BY) % _P)


def _point_add(p1: tuple, p2: tuple) -> tuple:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = t1 * _D2 * t2 % _P
    d = 2 * z1 * z2 % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _point_double(p1: tuple) -> tuple:
    x1, y1, z1, _ = p1
    a = x1 * x1 % _P
    b = y1 * y1 % _P
    c = 2 * z1 * z1 % _P
    h = (a + b) % _P
    e = (h - pow(x1 + y1, 2, _P)) % _P
    g = (a - b) % _P
    f = (c + g) % _P
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _point_mul(scalar: int, point: tuple) -> tuple:
    result = _IDENTITY
    addend = point
    s = scalar
    while s > 0:
        if s & 1:
            result = _point_add(result, addend)
        addend = _point_double(addend)
        s >>= 1
    return result


def _point_encode(point: tuple) -> bytes:
    x, y, z, _ = point
    zi = pow(z, _P - 2, _P)
    px = x * zi % _P
    py = y * zi % _P
    return (py | ((px & 1) << 255)).to_bytes(32, "little")


def _point_decode(data: bytes) -> tuple | None:
    if len(data) != 32:
        return None
    value = int.from_bytes(data, "little")
    sign = (value >> 255) & 1
    y = value & ((1 << 255) - 1)
    if y >= _P:
        return None
    y2 = y * y % _P
    u = (y2 - 1) % _P
    v = (_D * y2 + 1) % _P
    x2 = u * pow(v, _P - 2, _P) % _P
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        return None
    if x == 0 and sign == 1:
        return None
    if (x & 1) != sign:
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def _point_equal(p1: tuple, p2: tuple) -> bool:
    x1, y1, z1, _ = p1
    x2, y2, z2, _ = p2
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _secret_scalar(digest: bytes) -> int:
    scalar = bytearray(digest[:32])
    scalar[0] &= 248
    scalar[31] &= 127
    scalar[31] |= 64
    return int.from_bytes(scalar, "little")


def ed25519_public_key(seed: bytes) -> bytes:
    """Derive the 32-byte public key from a 32-byte Ed25519 seed."""
    if not isinstance(seed, (bytes, bytearray)) or len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    scalar = _secret_scalar(_sha512(bytes(seed)))
    return _point_encode(_point_mul(scalar, _BASE))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    """Sign ``message`` with a 32-byte Ed25519 seed; return 64 signature bytes."""
    if not isinstance(seed, (bytes, bytearray)) or len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    seed = bytes(seed)
    digest = _sha512(seed)
    scalar = _secret_scalar(digest)
    prefix = digest[32:]
    public_key = _point_encode(_point_mul(scalar, _BASE))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    r_point = _point_encode(_point_mul(r, _BASE))
    k = int.from_bytes(_sha512(r_point + public_key + message), "little") % _L
    s = (r + k * scalar) % _L
    return r_point + s.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify an RFC 8032 Ed25519 signature with no external dependency."""
    if not isinstance(public_key, (bytes, bytearray)) or len(public_key) != 32:
        return False
    if not isinstance(signature, (bytes, bytearray)) or len(signature) != 64:
        return False
    public_key = bytes(public_key)
    signature = bytes(signature)
    r_point = _point_decode(signature[:32])
    a_point = _point_decode(public_key)
    if r_point is None or a_point is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(_sha512(signature[:32] + public_key + message), "little") % _L
    lhs = _point_mul(s, _BASE)
    rhs = _point_add(r_point, _point_mul(k, a_point))
    return _point_equal(lhs, rhs)


def issuer_key_id_for(public_key_hex: str) -> str:
    """Public issuer key id derived from the Ed25519 public key."""
    try:
        raw = bytes.fromhex(public_key_hex)
    except ValueError:
        raise ValueError("public key must be hex") from None
    if len(raw) != 32:
        raise ValueError("public key must be 32 bytes")
    return "tico-" + hashlib.sha256(raw).hexdigest()[:12]


def canonical_bytes(obj) -> bytes:
    """Canonical JSON bytes used for signing and fingerprint hashing."""
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


# --------------------------------------------------------------------------- #
# Salted hashes and machine fingerprint
# --------------------------------------------------------------------------- #

def salted_hash(component: str, value: str) -> str:
    """Salted SHA-256 hex digest of one identifier; the raw value is not kept."""
    digest = hashlib.sha256()
    digest.update(SALT.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(component.encode("ascii"))
    digest.update(b"\x00")
    digest.update(value.encode("utf-8"))
    return digest.hexdigest()


def canonical_fingerprint(fingerprint) -> dict:
    """Validate and canonicalise a fingerprint object (salted hashes only)."""
    if not isinstance(fingerprint, dict):
        raise ValueError("fingerprint must be an object")
    binding = fingerprint.get("binding")
    if binding not in BINDINGS:
        raise ValueError("unsupported fingerprint binding")
    components = fingerprint.get("components")
    if not isinstance(components, dict) or not components or len(components) > 8:
        raise ValueError("fingerprint components are missing")
    normalised = {}
    for key, value in components.items():
        name = str(key)
        text = str(value)
        if not re.fullmatch(r"[a-z0-9_]{1,32}", name):
            raise ValueError("invalid fingerprint component name")
        if not re.fullmatch(r"[0-9a-f]{64}", text):
            raise ValueError("fingerprint component must be a salted sha256 hex digest")
        normalised[name] = text
    primary = fingerprint.get("primary")
    if not isinstance(primary, str) or primary not in normalised:
        raise ValueError("fingerprint primary component is missing")
    if binding == BINDING_TPM and set(normalised) != {"tpm_ek"}:
        raise ValueError("TPM fingerprint must contain only the tpm_ek component")
    if binding == BINDING_VOLUME and set(normalised) != {"volume"}:
        raise ValueError("volume fingerprint must contain only the volume component")
    if binding == BINDING_HARDWARE:
        if primary == "tpm_ek" or any(name not in HARDWARE_COMPONENTS for name in normalised):
            raise ValueError("hardware fingerprint has an unsupported component")
    return {
        "v": 1,
        "binding": binding,
        "primary": primary,
        "components": dict(sorted(normalised.items())),
    }


def fingerprint_hash(fingerprint: dict) -> str:
    """SHA-256 hex of the canonical fingerprint object."""
    return hashlib.sha256(canonical_bytes(canonical_fingerprint(fingerprint))).hexdigest()


def encode_machine_code(fingerprint: dict) -> str:
    """Encode a fingerprint as a copy-paste machine code (salted hashes only)."""
    fp = canonical_fingerprint(fingerprint)
    packed = zlib.compress(canonical_bytes(fp), 9)
    return MACHINE_CODE_PREFIX + base64.b32encode(packed).decode("ascii").rstrip("=")


def decode_machine_code(code: str) -> dict:
    """Decode and validate a machine code; raises ValueError when invalid."""
    text = re.sub(r"\s+", "", str(code or "")).upper()
    if not text.startswith(MACHINE_CODE_PREFIX):
        raise ValueError("machine code must start with " + MACHINE_CODE_PREFIX)
    body = text[len(MACHINE_CODE_PREFIX):]
    if not body or len(body) > 4096:
        raise ValueError("machine code length is out of range")
    padded = body + "=" * (-len(body) % 8)
    try:
        packed = base64.b32decode(padded, casefold=True)
    except (binascii.Error, ValueError):
        raise ValueError("machine code is not valid base32") from None
    try:
        decompressor = zlib.decompressobj()
        raw = decompressor.decompress(packed, MACHINE_CODE_MAX_BYTES)
        if not decompressor.eof or decompressor.unconsumed_tail:
            raise ValueError("machine code payload is too large")
    except zlib.error:
        raise ValueError("machine code is not valid compressed data") from None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("machine code payload is not valid JSON") from None
    fp = canonical_fingerprint(payload)
    if encode_machine_code(fp) != text:
        raise ValueError("machine code is not canonical")
    return fp


# --------------------------------------------------------------------------- #
# Read-only identifier probes (raw values are hashed and discarded)
# --------------------------------------------------------------------------- #

_TPM_SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "$t=Get-Tpm;"
    "if($null -eq $t -or $t.TpmPresent -ne $true){exit 3};"
    "$e=Get-TpmEndorsementKeyInfo -HashAlgorithm Sha256;"
    "if($null -eq $e){exit 4};"
    "$b=$null;"
    "if($e.PublicKeyHash -and $e.PublicKeyHash.Length -ge 16){$b=$e.PublicKeyHash}"
    "elseif($e.PublicKey){$b=$e.PublicKey.RawData};"
    "if($null -eq $b -or $b.Length -lt 16){exit 5};"
    "[Convert]::ToBase64String([byte[]]$b)"
)


def _tpm_ek_identifier() -> str | None:
    """Return a TPM 2.0 endorsement-key digest when present and reachable."""
    if sys.platform != "win32":
        return None
    try:
        completed = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                _TPM_SCRIPT,
            ],
            capture_output=True,
            timeout=TPM_TIMEOUT_S,
            shell=False,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    text = completed.stdout.decode("ascii", "ignore").strip()
    if not text or len(text) > 4096:
        return None
    return text


def _win_read_reg(path: str, name: str) -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_smbios_system_uuid(table: bytes) -> str | None:
    """Parse the system UUID from a raw SMBIOS table (pure, testable)."""
    if not isinstance(table, (bytes, bytearray)):
        return None
    data = bytes(table)
    pos = 0
    size = len(data)
    while pos + 4 <= size:
        struct_type = data[pos]
        struct_len = data[pos + 1]
        if struct_len < 4 or pos + struct_len > size:
            return None
        if struct_type == 127:
            return None
        if struct_type == 1 and struct_len >= 0x19 and pos + 24 <= size:
            raw = data[pos + 8:pos + 24]
            if raw in (b"\x00" * 16, b"\xff" * 16):
                return None
            return (raw[3::-1] + raw[5:3:-1] + raw[7:5:-1] + raw[8:]).hex()
        end = data.find(b"\x00\x00", pos + struct_len)
        if end < 0:
            return None
        pos = end + 2
    return None


def _win_smbios_table() -> bytes:
    if sys.platform != "win32":
        return b""
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_table = kernel32.GetSystemFirmwareTable
        get_table.restype = wintypes.UINT
        get_table.argtypes = [
            wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ]
        signature = int.from_bytes(b"RSMB", "big")
        size = get_table(signature, 0, None, 0)
        if not size or size > 4 * 1024 * 1024:
            return b""
        buffer = ctypes.create_string_buffer(size)
        written = get_table(signature, 0, buffer, size)
        if not written or written <= 8:
            return b""
        return buffer.raw[8:written]
    except Exception:  # noqa: BLE001 - probe must never break the console
        return b""


def _win_cpu_identifier() -> str | None:
    path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    parts = [
        _win_read_reg(path, name)
        for name in ("VendorIdentifier", "Identifier", "ProcessorNameString")
    ]
    joined = "|".join(part for part in parts if part)
    if joined:
        return joined
    try:
        fallback = "|".join(
            part for part in (platform.processor(), platform.machine()) if part
        )
    except Exception:  # noqa: BLE001
        fallback = ""
    return fallback or None


def _win_system_disk_identifier() -> str | None:
    path = r"SYSTEM\CurrentControlSet\Services\Disk\Enum"
    for name in ("0", "1"):
        value = _win_read_reg(path, name)
        if value:
            return value
    return None


def _win_graphics_identifier() -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    values = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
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
                        for name in ("MatchingDeviceId", "DeviceDesc"):
                            try:
                                value, _kind = winreg.QueryValueEx(key, name)
                            except OSError:
                                continue
                            if value:
                                values.append(str(value).strip())
                except OSError:
                    continue
    except OSError:
        return None
    unique = sorted({value for value in values if value})
    return "|".join(unique) if unique else None


def _read_small_text(path: str, limit: int = 65536) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read(limit)
    except OSError:
        return ""


def _posix_hardware_identifiers() -> dict:
    firmware = _read_small_text("/sys/class/dmi/id/product_uuid", 1024).strip() or None
    cpu = None
    cpuinfo = _read_small_text("/proc/cpuinfo")
    if cpuinfo:
        parts = []
        for line in cpuinfo.splitlines():
            key, _, value = line.partition(":")
            if key.strip() in ("vendor_id", "model name", "Serial") and value.strip():
                parts.append(value.strip())
        cpu = "|".join(dict.fromkeys(parts)) or None
    disk = None
    disk_ids = []
    try:
        block_names = sorted(os.listdir("/sys/block"))
    except OSError:
        block_names = []
    for name in block_names:
        for rel in ("device/wwid", "device/serial", "serial"):
            value = _read_small_text(
                os.path.join("/sys/block", name, rel), 1024
            ).strip()
            if value:
                disk_ids.append(value)
    if disk_ids:
        disk = "|".join(sorted(set(disk_ids)))
    graphics = None
    gpu_values = []
    try:
        import glob

        for base in sorted(glob.glob("/sys/class/drm/card*/device")):
            vendor = _read_small_text(base + "/vendor", 64).strip()
            device = _read_small_text(base + "/device", 64).strip()
            if vendor or device:
                gpu_values.append(vendor + ":" + device)
    except Exception:  # noqa: BLE001
        gpu_values = []
    if gpu_values:
        graphics = "|".join(sorted(set(gpu_values)))
    return {
        "firmware_uuid": firmware,
        "cpu": cpu,
        "system_disk": disk,
        "graphics": graphics,
    }


def _hardware_raw_identifiers(platform_name: str | None = None) -> dict:
    plat = platform_name or sys.platform
    if plat.startswith("win"):
        firmware = None
        try:
            firmware = parse_smbios_system_uuid(_win_smbios_table())
        except Exception:  # noqa: BLE001
            firmware = None
        return {
            "firmware_uuid": firmware,
            "cpu": _win_cpu_identifier(),
            "system_disk": _win_system_disk_identifier(),
            "graphics": _win_graphics_identifier(),
        }
    return _posix_hardware_identifiers()


def collect_raw_identifiers(
    *, platform_name: str | None = None, tpm_probe=None
) -> dict:
    """Read raw identifiers for fingerprinting (callers must hash and discard)."""
    raw: dict = {}
    probe_fn = _tpm_ek_identifier if tpm_probe is None else tpm_probe
    try:
        tpm_value = probe_fn()
    except Exception:  # noqa: BLE001
        tpm_value = None
    if tpm_value:
        raw["tpm_ek"] = str(tpm_value)
        return raw
    try:
        for name, value in _hardware_raw_identifiers(platform_name).items():
            if value:
                raw[name] = str(value)
    except Exception:  # noqa: BLE001
        pass
    return raw


def _volume_identity(data_dir: str | None) -> str:
    if data_dir:
        path = os.path.join(data_dir, VOLUME_ID_FILE)
        try:
            with open(path, encoding="utf-8") as handle:
                token = handle.read(256).strip()
            if re.fullmatch(r"[0-9a-f]{32,64}", token):
                return token
        except OSError:
            pass
        token = secrets.token_hex(24)
        try:
            os.makedirs(data_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(token + "\n")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return token
        except OSError:
            pass
        return salted_hash("volume-path", os.path.realpath(data_dir))
    return salted_hash("volume-path", "no-data-directory")


def _volume_fingerprint(data_dir: str | None) -> dict:
    token = _volume_identity(data_dir)
    return canonical_fingerprint({
        "v": 1,
        "binding": BINDING_VOLUME,
        "primary": "volume",
        "components": {"volume": salted_hash("volume", token)},
    })


def fingerprint_from_raw(raw: dict, *, data_dir: str | None = None) -> dict:
    """Build a canonical fingerprint from raw identifiers (hashes only kept)."""
    raw = raw if isinstance(raw, dict) else {}
    tpm_value = raw.get("tpm_ek")
    if tpm_value:
        return canonical_fingerprint({
            "v": 1,
            "binding": BINDING_TPM,
            "primary": "tpm_ek",
            "components": {"tpm_ek": salted_hash("tpm_ek", str(tpm_value))},
        })
    components = {}
    for name in HARDWARE_COMPONENTS:
        value = raw.get(name)
        if value:
            components[name] = salted_hash(name, str(value))
    if components:
        primary = next(name for name in WEIGHTED_ORDER if name in components)
        return canonical_fingerprint({
            "v": 1,
            "binding": BINDING_HARDWARE,
            "primary": primary,
            "components": components,
        })
    return _volume_fingerprint(data_dir)


def machine_fingerprint(
    data_dir: str | None = None,
    *,
    env=None,
    platform_name: str | None = None,
    raw_probe=None,
    scope_detector=None,
) -> dict:
    """Compute this machine's fingerprint (in memory; only salted hashes kept)."""
    if scope_detector is not None:
        scope = scope_detector(env)
    else:
        scope = probe.detect_scope(env)
    if scope.get("kind") == probe.SCOPE_CONTAINER:
        return _volume_fingerprint(data_dir)
    if raw_probe is not None:
        raw = raw_probe()
    else:
        raw = collect_raw_identifiers(platform_name=platform_name)
    return fingerprint_from_raw(raw, data_dir=data_dir)


# --------------------------------------------------------------------------- #
# Tolerance rule and licence verification
# --------------------------------------------------------------------------- #

def match_fingerprint(current: dict, licensed: dict) -> dict:
    """Apply the single deterministic tolerance rule.

    Binding kind must match. TPM and volume anchors must match exactly. For a
    hardware binding the primary component must match exactly and at most one
    secondary component may differ.
    """
    cur = canonical_fingerprint(current)
    lic = canonical_fingerprint(licensed)
    if cur["binding"] != lic["binding"]:
        return {
            "match": False,
            "detail": f"binding differs ({cur['binding']} vs {lic['binding']})",
        }
    binding = cur["binding"]
    primary = lic["primary"]
    if cur["primary"] != primary:
        return {"match": False, "detail": "primary component changed"}
    if cur["components"].get(primary) != lic["components"].get(primary):
        return {"match": False, "detail": "primary component changed"}
    if binding in (BINDING_TPM, BINDING_VOLUME):
        return {"match": True, "detail": "anchor matches"}
    names = (set(cur["components"]) | set(lic["components"])) - {primary}
    changed = sorted(
        name for name in names
        if cur["components"].get(name) != lic["components"].get(name)
    )
    if len(changed) <= 1:
        detail = "exact match" if not changed else (
            "one secondary component changed (" + changed[0] + ")"
        )
        return {"match": True, "detail": detail}
    return {
        "match": False,
        "detail": f"{len(changed)} secondary components changed",
    }


def version_line_for(version: str) -> str:
    """Version line covered (for example ``1.0.0`` -> ``1.x``)."""
    major = str(version).split(".")[0]
    return f"{major}.x"


def _fail(code: str, reason: str) -> dict:
    return {
        "licensed": False,
        "reason_code": code,
        "reason": reason,
        "licence": None,
    }


def verify_licence_document(
    doc,
    fingerprint: dict,
    *,
    public_key: str,
    key_id: str,
    version: str,
    today: str,
) -> dict:
    """Verify a parsed licence document against a fingerprint (no I/O)."""
    if not isinstance(doc, dict):
        return _fail("malformed", "The licence file is not a JSON object.")
    if doc.get("format") != LICENCE_FORMAT:
        return _fail("malformed", "The licence file has an unsupported format.")
    licence = doc.get("licence")
    signature_b64 = doc.get("signature")
    if not isinstance(licence, dict) or not isinstance(signature_b64, str):
        return _fail(
            "malformed",
            "The licence file is missing the signed licence or its signature.",
        )
    try:
        signature = base64.b64decode(signature_b64, validate=True)
    except (binascii.Error, ValueError):
        return _fail("bad_signature", "The licence signature is not valid base64.")
    if len(signature) != 64:
        return _fail(
            "bad_signature", "The licence signature has the wrong length."
        )
    issuer_field = licence.get("issuer_key_id")
    if not isinstance(issuer_field, str) or issuer_field != key_id:
        return _fail(
            "unknown_issuer",
            "The licence is signed by an issuer key that this console does not trust.",
        )
    try:
        pub = bytes.fromhex(public_key)
    except ValueError:
        return _fail("bad_signature", "The embedded issuer public key is not valid.")
    if not ed25519_verify(pub, canonical_bytes(licence), signature):
        return _fail(
            "bad_signature",
            "The licence signature is not valid for the licence content "
            "(the file was modified or damaged).",
        )
    text_fields = (
        "licence_id", "customer", "product", "version_line", "issue_date",
        "issuer_key_id",
    )
    for field in text_fields:
        value = licence.get(field)
        if not isinstance(value, str) or not value.strip():
            return _fail(
                "malformed", "The licence file is missing a required field."
            )
    if not isinstance(licence.get("perpetual"), bool):
        return _fail("malformed", "The licence file is missing a required field.")
    expiry = licence.get("expiry_date")
    if expiry is not None and not isinstance(expiry, str):
        return _fail("malformed", "The licence expiry date is not valid.")
    if licence["product"] != PRODUCT:
        return _fail("wrong_product", "The licence is for a different product.")
    expected_line = version_line_for(version)
    if licence["version_line"] != expected_line:
        return _fail(
            "wrong_version",
            f"The licence covers version line {licence['version_line']}, "
            f"but this console is version {version} ({expected_line}).",
        )
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", licence["issue_date"]):
        return _fail("malformed", "The licence issue date is not valid.")
    try:
        datetime.date.fromisoformat(licence["issue_date"])
    except ValueError:
        return _fail("malformed", "The licence issue date is not valid.")
    machine = licence.get("machine")
    try:
        licensed_fp = canonical_fingerprint(machine)
    except ValueError:
        return _fail("malformed", "The licence machine binding is not valid.")
    stored_hash = licence.get("machine_fingerprint")
    if not isinstance(stored_hash, str) or stored_hash != fingerprint_hash(licensed_fp):
        return _fail(
            "malformed",
            "The licence machine binding does not match its fingerprint.",
        )
    if licence["perpetual"]:
        if expiry not in (None, ""):
            return _fail(
                "malformed",
                "A perpetual licence must not carry an expiry date.",
            )
    else:
        if not isinstance(expiry, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiry):
            return _fail(
                "malformed",
                "A yearly licence needs an expiry date in YYYY-MM-DD form.",
            )
        try:
            datetime.date.fromisoformat(expiry)
        except ValueError:
            return _fail("malformed", "The licence expiry date is not valid.")
        if expiry < today:
            return _fail("expired", f"This licence expired on {expiry}.")
    match = match_fingerprint(fingerprint, licensed_fp)
    if not match["match"]:
        return _fail(
            "machine_mismatch",
            "This licence was issued for a different machine, or the hardware "
            "changed outside the allowed tolerance. Send the machine code below "
            "to Tico Internet LLC to reissue the licence for this machine.",
        )
    summary = {
        "licence_id": licence["licence_id"],
        "customer": licence["customer"],
        "product": licence["product"],
        "version_line": licence["version_line"],
        "perpetual": licence["perpetual"],
        "expiry_date": expiry if not licence["perpetual"] else None,
        "issue_date": licence["issue_date"],
        "issuer_key_id": licence["issuer_key_id"],
    }
    if licence["perpetual"]:
        reason = (
            f"Licensed for version line {expected_line}, perpetual for this "
            "version line, bound to this machine."
        )
    else:
        reason = (
            f"Licensed for version line {expected_line} until {expiry}, "
            "bound to this machine."
        )
    return {
        "licensed": True,
        "reason_code": "licensed",
        "reason": reason,
        "licence": summary,
    }


def verify_licence_file(
    data_dir: str,
    fingerprint: dict,
    *,
    public_key: str | None = None,
    key_id: str | None = None,
    version: str | None = None,
    today: str | None = None,
) -> dict:
    """Read and verify ``<data_dir>/licence.json`` (offline, no network)."""
    pub = ISSUER_PUBLIC_KEY if public_key is None else public_key
    kid = ISSUER_KEY_ID if key_id is None else key_id
    ver = __version__ if version is None else version
    day = datetime.date.today().isoformat() if today is None else today
    path = os.path.join(data_dir, LICENCE_FILE)
    try:
        if os.path.getsize(path) > MAX_LICENCE_BYTES:
            return _fail("malformed", "The licence file is too large.")
        with open(path, "rb") as handle:
            raw = handle.read(MAX_LICENCE_BYTES)
    except FileNotFoundError:
        return _fail(
            "missing",
            "No licence file was found in the console data directory. Send "
            "the machine code below to Tico Internet LLC to receive a licence "
            "for this machine.",
        )
    except OSError:
        return _fail(
            "unreadable",
            "The licence file could not be read. Check that the data "
            "directory is readable, or request a reissue with the machine "
            "code below.",
        )
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _fail(
            "unreadable", "The licence file could not be read as JSON."
        )
    return verify_licence_document(
        doc, fingerprint, public_key=pub, key_id=kid, version=ver, today=day
    )


def build_status(fingerprint: dict, result: dict, *, version: str | None = None) -> dict:
    """Public licence status payload (salted hashes only; no secrets)."""
    fp = canonical_fingerprint(fingerprint)
    binding = fp["binding"]
    return {
        "licensed": bool(result.get("licensed")),
        "reason_code": result.get("reason_code") or (
            "licensed" if result.get("licensed") else "unlicensed"
        ),
        "reason": result.get("reason") or "",
        "console_version": __version__ if version is None else version,
        "product": PRODUCT,
        "machine_code": encode_machine_code(fp),
        "binding": binding,
        "binding_label": BINDING_LABELS[binding],
        "weaker_binding": binding == BINDING_VOLUME,
        "fingerprint": fp,
        "fingerprint_hash": fingerprint_hash(fp),
        "licence_file": LICENCE_FILE,
        "licence": result.get("licence"),
    }


class LicenceChecker:
    """Re-verifies the licence when the file or the day changes.

    The fingerprint is computed once per checker (hardware does not change
    while the process runs) and re-read only on an explicit refresh. Only
    salted hashes are retained in memory.
    """

    def __init__(
        self,
        data_dir: str,
        *,
        public_key: str | None = None,
        key_id: str | None = None,
        version: str | None = None,
        fingerprint_fn=None,
        today_fn=None,
    ) -> None:
        self.data_dir = data_dir
        self.public_key = ISSUER_PUBLIC_KEY if public_key is None else public_key
        self.key_id = ISSUER_KEY_ID if key_id is None else key_id
        self.version = __version__ if version is None else version
        self._fingerprint_fn = fingerprint_fn
        self._today_fn = today_fn or (lambda: datetime.date.today().isoformat())
        self._fingerprint = None
        self._cache_key = None
        self._cache_status = None

    def fingerprint(self, *, refresh: bool = False) -> dict:
        if self._fingerprint is None or refresh:
            try:
                if self._fingerprint_fn is not None:
                    fp = self._fingerprint_fn()
                else:
                    fp = machine_fingerprint(self.data_dir)
                self._fingerprint = canonical_fingerprint(fp)
            except Exception:  # noqa: BLE001 - fall back to weaker binding
                self._fingerprint = _volume_fingerprint(self.data_dir)
        return self._fingerprint

    def status(self, force: bool = False) -> dict:
        fp = self.fingerprint(refresh=force)
        path = os.path.join(self.data_dir, LICENCE_FILE)
        try:
            stat = os.stat(path)
            file_sig = [stat.st_mtime_ns, stat.st_size]
        except OSError:
            file_sig = None
        today = self._today_fn()
        cache_key = (
            json.dumps(fp, sort_keys=True),
            file_sig,
            today,
            self.version,
            self.key_id,
            self.public_key,
        )
        if not force and self._cache_key == cache_key and self._cache_status is not None:
            return self._cache_status
        result = verify_licence_file(
            self.data_dir,
            fp,
            public_key=self.public_key,
            key_id=self.key_id,
            version=self.version,
            today=today,
        )
        status = build_status(fp, result, version=self.version)
        self._cache_key = cache_key
        self._cache_status = status
        return status


# --------------------------------------------------------------------------- #
# Issuer private-key leak guard
# --------------------------------------------------------------------------- #

class IssuerKeyLeakError(RuntimeError):
    """Raised when issuer private-key material is found inside the data dir."""


def find_issuer_private_key(data_dir: str | None) -> list[str]:
    """Return relative paths in the data dir that look like issuer key files."""
    findings: list[str] = []
    if not data_dir or not os.path.isdir(data_dir):
        return findings
    for root, dirs, files in os.walk(data_dir):
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, data_dir)
            lower = name.lower()
            if lower.endswith(".json") and "issuer" in lower and (
                "key" in lower or "private" in lower
            ):
                findings.append(rel)
                continue
            try:
                if os.path.getsize(path) > MAX_SCAN_FILE_BYTES:
                    continue
                with open(path, "rb") as handle:
                    blob = handle.read(MAX_SCAN_FILE_BYTES)
            except OSError:
                continue
            marker = ISSUER_KEY_FORMAT.encode("ascii")
            if b'"private_key"' in blob and marker in blob:
                findings.append(rel)
    return findings


def assert_no_issuer_private_key(data_dir: str | None) -> None:
    """Refuse to start when issuer private-key material sits in the data dir."""
    hits = find_issuer_private_key(data_dir)
    if hits:
        raise IssuerKeyLeakError(
            "Refusing to start: issuer private-key material was found inside "
            "the console data directory (" + ", ".join(hits) + "). Move it "
            "out of the data directory; issuer keys must never be stored there."
        )
