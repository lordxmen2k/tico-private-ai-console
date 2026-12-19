# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Test helpers: synthetic Ed25519 key pair, fingerprints and licences.

None of these values is the real issuer key: tests must exercise the licensing
code with a synthetic key pair and synthetic licences only.
"""

from __future__ import annotations

import base64
import json
import os

from tico_console import licensing

# Deterministic test-only seed (never the production issuer key).
SYNTHETIC_SEED = bytes.fromhex("5a" * 32)
SYNTHETIC_PUBLIC = licensing.ed25519_public_key(SYNTHETIC_SEED).hex()
SYNTHETIC_KEY_ID = licensing.issuer_key_id_for(SYNTHETIC_PUBLIC)
DEFAULT_TODAY = "2026-12-20"


def synthetic_fingerprint(binding: str = "hardware", **overrides) -> dict:
    if binding == "hardware":
        components = overrides.get("components") or {
            "firmware_uuid": licensing.salted_hash("firmware_uuid", "synthetic-firmware"),
            "cpu": licensing.salted_hash("cpu", "synthetic-cpu"),
            "system_disk": licensing.salted_hash("system_disk", "synthetic-disk"),
            "graphics": licensing.salted_hash("graphics", "synthetic-graphics"),
        }
        primary = overrides.get("primary") or "firmware_uuid"
    elif binding == "tpm":
        components = {
            "tpm_ek": licensing.salted_hash("tpm_ek", "synthetic-tpm-endorsement"),
        }
        primary = "tpm_ek"
    elif binding == "volume":
        components = {
            "volume": licensing.salted_hash("volume", "synthetic-volume-token"),
        }
        primary = "volume"
    else:
        raise ValueError("unknown synthetic binding")
    return licensing.canonical_fingerprint({
        "v": 1,
        "binding": binding,
        "primary": primary,
        "components": components,
    })


def build_licence(
    machine: dict | None = None,
    *,
    seed: bytes = SYNTHETIC_SEED,
    key_id: str = SYNTHETIC_KEY_ID,
    licence_id: str = "LIC-TEST-0001",
    customer: str = "Synthetic Customer (test)",
    version_line: str = "1.x",
    perpetual: bool = True,
    expiry_date: str | None = None,
    issue_date: str = "2026-12-19",
    product: str | None = None,
) -> dict:
    fp = synthetic_fingerprint() if machine is None else licensing.canonical_fingerprint(machine)
    licence = {
        "licence_id": licence_id,
        "customer": customer,
        "product": product or licensing.PRODUCT,
        "machine": fp,
        "machine_fingerprint": licensing.fingerprint_hash(fp),
        "version_line": version_line,
        "perpetual": perpetual,
        "expiry_date": expiry_date,
        "issue_date": issue_date,
        "issuer_key_id": key_id,
    }
    signature = licensing.ed25519_sign(seed, licensing.canonical_bytes(licence))
    return {
        "format": licensing.LICENCE_FORMAT,
        "licence": licence,
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def write_licence(data_dir, doc: dict) -> str:
    path = os.path.join(str(data_dir), licensing.LICENCE_FILE)
    os.makedirs(str(data_dir), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(doc, indent=2) + "\n")
    return path


def make_checker(
    data_dir,
    *,
    machine: dict | None = None,
    public_key: str = SYNTHETIC_PUBLIC,
    key_id: str = SYNTHETIC_KEY_ID,
    version: str | None = None,
    today: str = DEFAULT_TODAY,
    fingerprint_fn=None,
):
    fp = synthetic_fingerprint() if machine is None else machine
    return licensing.LicenceChecker(
        str(data_dir),
        public_key=public_key,
        key_id=key_id,
        version=version,
        fingerprint_fn=fingerprint_fn or (lambda: fp),
        today_fn=lambda: today,
    )


def status_for_result(machine: dict | None = None, result: dict | None = None) -> dict:
    fp = synthetic_fingerprint() if machine is None else machine
    if result is None:
        result = {
            "licensed": True,
            "reason_code": "licensed",
            "reason": (
                "Licensed for version line 1.x, perpetual for this version "
                "line, bound to this machine."
            ),
            "licence": {
                "licence_id": "LIC-TEST-0001",
                "customer": "Synthetic Customer (test)",
                "product": licensing.PRODUCT,
                "version_line": "1.x",
                "perpetual": True,
                "expiry_date": None,
                "issue_date": "2026-12-19",
                "issuer_key_id": SYNTHETIC_KEY_ID,
            },
        }
    return licensing.build_status(fp, result)


def licensed_verifier():
    """Constant licensed status provider for server tests not about licensing."""
    status = status_for_result()

    def verifier(force: bool = False) -> dict:
        return status

    return verifier
