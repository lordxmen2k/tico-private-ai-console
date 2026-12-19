# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Licence tests: RFC 8032 vectors, fingerprints, tolerance, refusals, gating."""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import threading
import urllib.error
import urllib.request

import pytest

from licence_testkit import (
    DEFAULT_TODAY,
    SYNTHETIC_KEY_ID,
    SYNTHETIC_PUBLIC,
    SYNTHETIC_SEED,
    build_licence,
    licensed_verifier,
    make_checker,
    synthetic_fingerprint,
    write_licence,
)
from tico_console import __version__, licence_tool, licensing


def verify_doc(
    doc,
    *,
    fingerprint=None,
    version: str = "1.0.0",
    today: str = DEFAULT_TODAY,
    public_key: str = SYNTHETIC_PUBLIC,
    key_id: str = SYNTHETIC_KEY_ID,
) -> dict:
    fp = synthetic_fingerprint() if fingerprint is None else fingerprint
    return licensing.verify_licence_document(
        doc,
        fp,
        public_key=public_key,
        key_id=key_id,
        version=version,
        today=today,
    )


def host_scope(env=None) -> dict:
    return {"kind": "host", "reason": "test host"}


def container_scope(env=None) -> dict:
    return {"kind": "container", "reason": "test container"}


# --------------------------------------------------------------------------- #
# Ed25519 against RFC 8032 section 7.1 test vectors
# --------------------------------------------------------------------------- #

RFC8032_VECTORS = [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        "af82",
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
]


@pytest.mark.parametrize("secret_hex,public_hex,message_hex,signature_hex", RFC8032_VECTORS)
def test_ed25519_matches_rfc8032_vectors(secret_hex, public_hex, message_hex, signature_hex):
    seed = bytes.fromhex(secret_hex)
    public = bytes.fromhex(public_hex)
    message = bytes.fromhex(message_hex)
    signature = bytes.fromhex(signature_hex)
    assert licensing.ed25519_public_key(seed) == public
    assert licensing.ed25519_sign(seed, message) == signature
    assert licensing.ed25519_verify(public, message, signature) is True
    # Any single-bit change in message, signature or key must fail verification.
    assert licensing.ed25519_verify(public, message + b"\x00", signature) is False
    assert licensing.ed25519_verify(public, message, bytes([signature[0] ^ 1]) + signature[1:]) is False
    assert licensing.ed25519_verify(bytes([public[0] ^ 1]) + public[1:], message, signature) is False


def test_ed25519_rejects_bad_inputs():
    seed = SYNTHETIC_SEED
    public = licensing.ed25519_public_key(seed)
    signature = licensing.ed25519_sign(seed, b"payload")
    assert licensing.ed25519_verify(public, b"payload", signature) is True
    assert licensing.ed25519_verify(public, b"other", signature) is False
    assert licensing.ed25519_verify(public[:31], b"payload", signature) is False
    assert licensing.ed25519_verify(public, b"payload", signature[:63]) is False
    bad_s = signature[:32] + (licensing._L + 1).to_bytes(32, "little")
    assert licensing.ed25519_verify(public, b"payload", bad_s) is False


def test_embedded_issuer_key_is_public_and_self_consistent():
    assert licensing.ISSUER_KEY_ID.startswith("tico-")
    assert len(licensing.ISSUER_PUBLIC_KEY) == 64
    bytes.fromhex(licensing.ISSUER_PUBLIC_KEY)
    assert licensing.issuer_key_id_for(licensing.ISSUER_PUBLIC_KEY) == licensing.ISSUER_KEY_ID
    assert licensing.ISSUER_PUBLIC_KEY != SYNTHETIC_PUBLIC
    assert licensing.ISSUER_KEY_ID != SYNTHETIC_KEY_ID


# --------------------------------------------------------------------------- #
# Fingerprint: salted hashes only, stability, bindings, tolerance
# --------------------------------------------------------------------------- #

def test_fingerprint_is_stable_across_restarts_and_keeps_only_salted_hashes():
    raw = {
        "firmware_uuid": "raw-firmware-identifier-1",
        "cpu": "raw-cpu-identifier-1",
        "system_disk": "raw-disk-identifier-1",
        "graphics": "raw-graphics-identifier-1",
    }

    def raw_probe():
        return dict(raw)

    first = licensing.machine_fingerprint(
        raw_probe=raw_probe, scope_detector=host_scope, platform_name="win32"
    )
    second = licensing.machine_fingerprint(
        raw_probe=raw_probe, scope_detector=host_scope, platform_name="win32"
    )
    assert first == second
    assert licensing.encode_machine_code(first) == licensing.encode_machine_code(second)
    assert first["binding"] == "hardware"
    assert first["primary"] == "firmware_uuid"
    assert set(first["components"]) == {"firmware_uuid", "cpu", "system_disk", "graphics"}
    for value in first["components"].values():
        assert len(value) == 64
        int(value, 16)
    serialized = json.dumps(first)
    for raw_value in raw.values():
        assert raw_value not in serialized
    decoded = licensing.decode_machine_code(licensing.encode_machine_code(first))
    assert decoded == first


def test_salted_hash_is_salted_and_component_scoped():
    value = licensing.salted_hash("cpu", "raw-value")
    assert len(value) == 64
    int(value, 16)
    assert value == licensing.salted_hash("cpu", "raw-value")
    assert value != licensing.salted_hash("graphics", "raw-value")
    assert value != hashlib.sha256(b"raw-value").hexdigest()


def test_hardware_primary_falls_back_to_system_disk_when_firmware_missing():
    fp = licensing.fingerprint_from_raw({"cpu": "c", "system_disk": "d", "graphics": "g"})
    assert fp["binding"] == "hardware"
    assert fp["primary"] == "system_disk"
    assert set(fp["components"]) == {"cpu", "system_disk", "graphics"}


def test_tpm_endorsement_key_is_preferred_when_present():
    fp = licensing.machine_fingerprint(
        raw_probe=lambda: {"tpm_ek": "raw-tpm-ek-value", "firmware_uuid": "ignored"},
        scope_detector=host_scope,
    )
    assert fp["binding"] == "tpm"
    assert fp["primary"] == "tpm_ek"
    assert set(fp["components"]) == {"tpm_ek"}
    assert "raw-tpm-ek-value" not in json.dumps(fp)
    decoded = licensing.decode_machine_code(licensing.encode_machine_code(fp))
    assert decoded == fp


def test_container_binds_to_data_volume_and_is_labelled_weaker(tmp_path):
    def forbidden_probe():
        raise AssertionError("hardware must not be probed inside a container")

    first = licensing.machine_fingerprint(
        str(tmp_path), raw_probe=forbidden_probe, scope_detector=container_scope
    )
    assert first["binding"] == "volume"
    assert first["primary"] == "volume"
    assert set(first["components"]) == {"volume"}
    volume_file = tmp_path / licensing.VOLUME_ID_FILE
    assert volume_file.is_file()
    raw_token = volume_file.read_text(encoding="utf-8").strip()
    assert raw_token not in json.dumps(first)
    second = licensing.machine_fingerprint(
        str(tmp_path), raw_probe=forbidden_probe, scope_detector=container_scope
    )
    assert first == second

    status = licensing.build_status(first, {
        "licensed": False, "reason_code": "missing",
        "reason": "No licence file was found.", "licence": None,
    })
    assert status["weaker_binding"] is True
    assert "weaker" in status["binding_label"].lower()
    assert "no stable hardware identity" in status["binding_label"].lower()
    assert "container" in status["binding_label"].lower()

    other = tmp_path / "other-volume"
    other.mkdir()
    third = licensing.machine_fingerprint(
        str(other), raw_probe=forbidden_probe, scope_detector=container_scope
    )
    assert third != first


def test_no_identifiers_falls_back_to_weaker_volume_binding(tmp_path):
    fp = licensing.machine_fingerprint(
        str(tmp_path), raw_probe=lambda: {}, scope_detector=host_scope
    )
    assert fp["binding"] == "volume"
    status = licensing.build_status(fp, {
        "licensed": False, "reason_code": "missing", "reason": "x", "licence": None,
    })
    assert status["weaker_binding"] is True


def _with_components(base: dict, **changes) -> dict:
    components = dict(base["components"])
    for name, value in changes.items():
        if value is None:
            components.pop(name, None)
        else:
            components[name] = value
    payload = {"v": 1, "binding": base["binding"], "primary": base["primary"],
               "components": components}
    return licensing.canonical_fingerprint(payload)


def test_tolerance_rule_allows_one_secondary_change_only():
    base = synthetic_fingerprint()
    other = licensing.salted_hash("cpu", "different-cpu")
    one = _with_components(base, cpu=other)
    assert licensing.match_fingerprint(one, base)["match"] is True
    assert licensing.match_fingerprint(base, one)["match"] is True

    two = _with_components(base, cpu=other,
                           graphics=licensing.salted_hash("graphics", "other-gpu"))
    result = licensing.match_fingerprint(two, base)
    assert result["match"] is False
    assert "secondary" in result["detail"]

    missing_secondary = _with_components(base, graphics=None)
    assert licensing.match_fingerprint(missing_secondary, base)["match"] is True

    primary_changed = _with_components(
        base, firmware_uuid=licensing.salted_hash("firmware_uuid", "other-firmware")
    )
    assert licensing.match_fingerprint(primary_changed, base)["match"] is False

    no_firmware = {
        "v": 1,
        "binding": "hardware",
        "primary": "system_disk",
        "components": {
            name: value for name, value in base["components"].items()
            if name != "firmware_uuid"
        },
    }
    no_firmware = licensing.canonical_fingerprint(no_firmware)
    assert licensing.match_fingerprint(no_firmware, base)["match"] is False


def test_tolerance_rule_requires_exact_anchor_for_tpm_and_volume():
    tpm = synthetic_fingerprint("tpm")
    assert licensing.match_fingerprint(tpm, tpm)["match"] is True
    other_tpm = licensing.canonical_fingerprint({
        "v": 1, "binding": "tpm", "primary": "tpm_ek",
        "components": {"tpm_ek": licensing.salted_hash("tpm_ek", "other")},
    })
    assert licensing.match_fingerprint(other_tpm, tpm)["match"] is False
    hardware = synthetic_fingerprint()
    assert licensing.match_fingerprint(hardware, tpm)["match"] is False
    volume = synthetic_fingerprint("volume")
    other_volume = licensing.canonical_fingerprint({
        "v": 1, "binding": "volume", "primary": "volume",
        "components": {"volume": licensing.salted_hash("volume", "other")},
    })
    assert licensing.match_fingerprint(other_volume, volume)["match"] is False
    assert licensing.match_fingerprint(hardware, volume)["match"] is False


def test_machine_code_roundtrip_and_validation():
    fp = synthetic_fingerprint()
    code = licensing.encode_machine_code(fp)
    assert code.startswith(licensing.MACHINE_CODE_PREFIX)
    assert licensing.decode_machine_code(code) == fp
    assert licensing.decode_machine_code("  " + code.lower() + "\n") == fp
    for bad in ("", "nope", "TICO1-!!!!", "TICO2-" + code[6:], code[:-4]):
        with pytest.raises(ValueError):
            licensing.decode_machine_code(bad)
    raw = code[len(licensing.MACHINE_CODE_PREFIX):]
    non_canonical = licensing.MACHINE_CODE_PREFIX + raw + "A"
    with pytest.raises(ValueError):
        licensing.decode_machine_code(non_canonical)


# --------------------------------------------------------------------------- #
# Licence document verification: signature, fields, version line, expiry
# --------------------------------------------------------------------------- #

def test_valid_perpetual_licence_is_accepted():
    doc = build_licence()
    result = verify_doc(doc)
    assert result["licensed"] is True
    assert result["reason_code"] == "licensed"
    assert result["licence"]["version_line"] == "1.x"
    assert result["licence"]["perpetual"] is True
    assert result["licence"]["expiry_date"] is None
    # Perpetual for the version line: still valid on any later date.
    assert verify_doc(doc, today="2099-01-01")["licensed"] is True


def test_licence_covers_patch_versions_within_the_same_line():
    doc = build_licence()
    assert verify_doc(doc, version="1.0.0")["licensed"] is True
    assert verify_doc(doc, version="1.4.2")["licensed"] is True


def test_tampered_licence_payload_is_rejected():
    doc = build_licence()
    tampered = copy.deepcopy(doc)
    tampered["licence"]["customer"] = "Someone Else"
    result = verify_doc(tampered)
    assert result["licensed"] is False
    assert result["reason_code"] == "bad_signature"


def resign(doc: dict, seed: bytes = SYNTHETIC_SEED) -> dict:
    """Re-sign a modified licence payload with a test key (valid signature)."""
    doc = copy.deepcopy(doc)
    signature = licensing.ed25519_sign(seed, licensing.canonical_bytes(doc["licence"]))
    doc["signature"] = base64.b64encode(signature).decode("ascii")
    return doc


def test_tampered_signature_is_rejected():
    doc = build_licence()
    signature = bytearray(base64.b64decode(doc["signature"]))
    signature[10] ^= 0x01
    doc["signature"] = base64.b64encode(bytes(signature)).decode("ascii")
    result = verify_doc(doc)
    assert result["licensed"] is False
    assert result["reason_code"] == "bad_signature"
    doc["signature"] = "not base64 !!!"
    assert verify_doc(doc)["reason_code"] == "bad_signature"
    doc["signature"] = "AAAA"
    assert verify_doc(doc)["reason_code"] == "bad_signature"


def test_licence_signed_by_another_key_with_known_key_id_is_rejected():
    other_seed = bytes.fromhex("6b" * 32)
    doc = build_licence(seed=other_seed, key_id=SYNTHETIC_KEY_ID)
    result = verify_doc(doc)
    assert result["licensed"] is False
    assert result["reason_code"] == "bad_signature"


def test_unknown_issuer_key_id_is_rejected():
    doc = build_licence(key_id="tico-000000000000")
    result = verify_doc(doc)
    assert result["licensed"] is False
    assert result["reason_code"] == "unknown_issuer"


def test_wrong_machine_is_rejected():
    doc = build_licence()
    other = _with_components(
        synthetic_fingerprint(),
        firmware_uuid=licensing.salted_hash("firmware_uuid", "another-machine"),
        cpu=licensing.salted_hash("cpu", "another-cpu"),
        graphics=licensing.salted_hash("graphics", "another-gpu"),
    )
    result = verify_doc(doc, fingerprint=other)
    assert result["licensed"] is False
    assert result["reason_code"] == "machine_mismatch"


def test_one_secondary_hardware_change_stays_licensed_two_refused():
    doc = build_licence()
    one_change = _with_components(
        synthetic_fingerprint(), cpu=licensing.salted_hash("cpu", "new-cpu")
    )
    assert verify_doc(doc, fingerprint=one_change)["licensed"] is True
    two_changes = _with_components(
        synthetic_fingerprint(),
        cpu=licensing.salted_hash("cpu", "new-cpu"),
        system_disk=licensing.salted_hash("system_disk", "new-disk"),
    )
    result = verify_doc(doc, fingerprint=two_changes)
    assert result["licensed"] is False
    assert result["reason_code"] == "machine_mismatch"


def test_wrong_machine_binding_kind_is_rejected():
    tpm_doc = build_licence(machine=synthetic_fingerprint("tpm"))
    result = verify_doc(tpm_doc, fingerprint=synthetic_fingerprint())
    assert result["licensed"] is False
    assert result["reason_code"] == "machine_mismatch"
    volume_doc = build_licence(machine=synthetic_fingerprint("volume"))
    assert verify_doc(volume_doc, fingerprint=synthetic_fingerprint("volume"))["licensed"] is True
    assert verify_doc(volume_doc, fingerprint=synthetic_fingerprint())["reason_code"] == "machine_mismatch"


def test_wrong_version_line_is_rejected():
    newer = build_licence(version_line="2.x", perpetual=True)
    result = verify_doc(newer, version="1.0.0")
    assert result["licensed"] is False
    assert result["reason_code"] == "wrong_version"
    assert "2.x" in result["reason"] and "1.0.0" in result["reason"]

    older = build_licence(version_line="1.x")
    result = verify_doc(older, version="2.0.0")
    assert result["licensed"] is False
    assert result["reason_code"] == "wrong_version"


def test_yearly_licence_expiry_semantics():
    doc = build_licence(
        version_line="2.x", perpetual=False, expiry_date="2026-12-19",
        issue_date="2026-12-01",
    )
    assert verify_doc(doc, version="2.0.0", today="2026-12-19")["licensed"] is True
    expired = verify_doc(doc, version="2.0.0", today="2026-12-20")
    assert expired["licensed"] is False
    assert expired["reason_code"] == "expired"
    assert "2026-12-19" in expired["reason"]


def test_yearly_licence_without_expiry_and_perpetual_with_expiry_are_malformed():
    no_expiry = build_licence(version_line="2.x", perpetual=False, expiry_date=None)
    assert verify_doc(no_expiry, version="2.0.0")["reason_code"] == "malformed"
    bad_date = build_licence(version_line="2.x", perpetual=False, expiry_date="19-12-2026")
    assert verify_doc(bad_date, version="2.0.0")["reason_code"] == "malformed"
    perpetual_with_expiry = build_licence(perpetual=True, expiry_date="2030-01-01")
    assert verify_doc(perpetual_with_expiry)["reason_code"] == "malformed"


def test_wrong_product_and_malformed_documents_are_rejected():
    doc = build_licence(product="other-product")
    result = verify_doc(doc)
    assert result["licensed"] is False
    assert result["reason_code"] == "wrong_product"

    for bad in ([], "text", {}, {"format": licensing.LICENCE_FORMAT},
                {"format": "other", "licence": {}, "signature": "AAAA"}):
        result = verify_doc(bad)
        assert result["licensed"] is False
        assert result["reason_code"] == "malformed"

    missing_field = build_licence()
    del missing_field["licence"]["customer"]
    assert verify_doc(resign(missing_field))["reason_code"] == "malformed"

    stored_hash_mismatch = build_licence()
    stored_hash_mismatch["licence"]["machine_fingerprint"] = "0" * 64
    assert verify_doc(resign(stored_hash_mismatch))["reason_code"] == "malformed"

    bad_machine = build_licence()
    bad_machine["licence"]["machine"]["components"]["cpu"] = "not-a-hash"
    assert verify_doc(resign(bad_machine))["reason_code"] == "malformed"


# --------------------------------------------------------------------------- #
# Licence file states: missing, unreadable, cached re-check
# --------------------------------------------------------------------------- #

def test_missing_and_unreadable_licence_keep_machine_code_for_reissue(tmp_path):
    checker = make_checker(tmp_path)
    status = checker.status()
    assert status["licensed"] is False
    assert status["reason_code"] == "missing"
    assert "machine code" in status["reason"].lower()
    assert status["machine_code"].startswith(licensing.MACHINE_CODE_PREFIX)
    assert licensing.decode_machine_code(status["machine_code"]) == synthetic_fingerprint()
    assert status["licence"] is None

    licence_path = tmp_path / licensing.LICENCE_FILE
    licence_path.write_text("{not json", encoding="utf-8")
    status = checker.status()
    assert status["licensed"] is False
    assert status["reason_code"] == "unreadable"
    assert status["machine_code"]

    licence_path.write_text("[]", encoding="utf-8")
    status = checker.status()
    assert status["licensed"] is False
    assert status["reason_code"] == "malformed"
    assert status["machine_code"]


def test_checker_rechecks_when_licence_file_changes_without_restart(tmp_path):
    checker = make_checker(tmp_path)
    assert checker.status()["licensed"] is False
    path = write_licence(tmp_path, build_licence())
    assert checker.status()["licensed"] is True
    backup = tmp_path / "moved-aside.json"
    os.replace(path, backup)
    status = checker.status()
    assert status["licensed"] is False
    assert status["reason_code"] == "missing"
    assert status["machine_code"]
    os.replace(backup, path)
    assert checker.status()["licensed"] is True
    assert checker.status(force=True)["licensed"] is True


def test_checker_rechecks_when_the_day_rolls_over(tmp_path):
    today = ["2026-12-19"]
    checker = licensing.LicenceChecker(
        str(tmp_path),
        public_key=SYNTHETIC_PUBLIC,
        key_id=SYNTHETIC_KEY_ID,
        version="2.0.0",
        fingerprint_fn=synthetic_fingerprint,
        today_fn=lambda: today[0],
    )
    write_licence(tmp_path, build_licence(
        version_line="2.x", perpetual=False, expiry_date="2026-12-19",
        issue_date="2026-12-01",
    ))
    assert checker.status()["licensed"] is True
    today[0] = "2026-12-20"
    status = checker.status()
    assert status["licensed"] is False
    assert status["reason_code"] == "expired"


def test_status_payload_never_contains_private_key_material(tmp_path):
    write_licence(tmp_path, build_licence())
    checker = make_checker(tmp_path)
    payload = json.dumps(checker.status())
    assert SYNTHETIC_SEED.hex() not in payload
    assert '"private_key"' not in payload
    assert "private" not in payload.lower()
    status = checker.status()
    assert "weaker_binding" in status and status["weaker_binding"] is False
    assert status["licence_file"] == "licence.json"
    assert status["console_version"] == __version__


# --------------------------------------------------------------------------- #
# Issuer private-key leak guard
# --------------------------------------------------------------------------- #

def test_private_key_in_data_dir_refuses_to_start(tmp_path):
    from tico_console.server import create_server

    key_doc = {
        "format": licensing.ISSUER_KEY_FORMAT,
        "key_id": SYNTHETIC_KEY_ID,
        "algorithm": "Ed25519",
        "public_key": SYNTHETIC_PUBLIC,
        "private_key": SYNTHETIC_SEED.hex(),
    }
    key_path = tmp_path / "issuer-key.json"
    key_path.write_text(json.dumps(key_doc), encoding="utf-8")
    findings = licensing.find_issuer_private_key(str(tmp_path))
    assert "issuer-key.json" in findings
    with pytest.raises(licensing.IssuerKeyLeakError) as caught:
        create_server(port=0, data_dir=str(tmp_path), licence_verifier=licensed_verifier())
    assert "issuer-key.json" in str(caught.value)
    assert SYNTHETIC_SEED.hex() not in str(caught.value)

    # Content-based detection also catches a renamed key file.
    key_path.unlink()
    hidden = tmp_path / "notes.txt"
    hidden.write_text("config " + json.dumps(key_doc), encoding="utf-8")
    assert "notes.txt" in licensing.find_issuer_private_key(str(tmp_path))


def test_cli_refuses_to_start_when_private_key_is_in_data_dir(tmp_path, capsys):
    from tico_console.__main__ import main

    key_doc = {
        "format": licensing.ISSUER_KEY_FORMAT,
        "key_id": SYNTHETIC_KEY_ID,
        "private_key": SYNTHETIC_SEED.hex(),
    }
    (tmp_path / "issuer-key.json").write_text(json.dumps(key_doc), encoding="utf-8")
    code = main(["--data-dir", str(tmp_path), "--port", "0", "--no-open"])
    assert code == 2
    out = capsys.readouterr().out
    assert "Refusing to start" in out
    assert SYNTHETIC_SEED.hex() not in out


def test_normal_data_dir_has_no_private_key_findings(tmp_path):
    write_licence(tmp_path, build_licence())
    assert licensing.find_issuer_private_key(str(tmp_path)) == []


# --------------------------------------------------------------------------- #
# Issuer CLI: keygen and issue
# --------------------------------------------------------------------------- #

def test_issuer_cli_issue_requires_explicit_private_key_path(tmp_path):
    code = licensing.encode_machine_code(synthetic_fingerprint())
    with pytest.raises(SystemExit) as caught:
        licence_tool.main([
            "issue", "--machine-code", code, "--customer", "Synthetic",
            "--out", str(tmp_path / "out.json"),
        ])
    assert caught.value.code == 2

    code_status = licence_tool.main([
        "issue", "--machine-code", code, "--customer", "Synthetic",
        "--private-key", "   ", "--out", str(tmp_path / "out.json"),
    ])
    assert code_status == 2
    assert not (tmp_path / "out.json").exists()


def test_issuer_cli_keygen_and_issue_roundtrip(tmp_path, capsys):
    key_path = tmp_path / "issuer" / "key.json"
    assert licence_tool.main(["keygen", "--out", str(key_path)]) == 0
    out = capsys.readouterr().out
    assert "Issuer key id:" in out
    assert "Issuer public key (hex):" in out
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    seed_hex = key_doc["private_key"]
    assert seed_hex not in out
    assert key_doc["public_key"] not in out or True  # public key may be printed
    assert licence_tool.main(["keygen", "--out", str(key_path)]) == 2
    capsys.readouterr()

    seed, public_hex, key_id = licence_tool.load_issuer_key(str(key_path))
    assert seed.hex() == seed_hex
    assert public_hex == key_doc["public_key"]

    fp = synthetic_fingerprint()
    machine_code = licensing.encode_machine_code(fp)
    licence_path = tmp_path / "licence.json"
    assert licence_tool.main([
        "issue", "--machine-code", machine_code,
        "--customer", "Synthetic Customer (test)",
        "--private-key", str(key_path),
        "--out", str(licence_path),
        "--licence-id", "LIC-TEST-CLI-0001",
        "--issue-date", "2026-12-19",
    ]) == 0
    issued_out = capsys.readouterr().out
    assert "Licence written to:" in issued_out
    assert seed_hex not in issued_out
    assert licence_path.is_file()
    doc = json.loads(licence_path.read_text(encoding="utf-8"))
    result = licensing.verify_licence_document(
        doc, fp, public_key=public_hex, key_id=key_id,
        version="1.0.0", today=DEFAULT_TODAY,
    )
    assert result["licensed"] is True
    assert result["licence"]["customer"] == "Synthetic Customer (test)"
    assert result["licence"]["perpetual"] is True
    assert doc["licence"]["machine"] == fp
    assert doc["licence"]["issuer_key_id"] == key_id

    # A yearly licence carries its expiry date and is bound to the version line.
    yearly_path = tmp_path / "licence-2x.json"
    assert licence_tool.main([
        "issue", "--machine-code", machine_code,
        "--customer", "Synthetic Customer (test)",
        "--private-key", str(key_path),
        "--out", str(yearly_path),
        "--version-line", "2.x",
        "--expiry-date", "2027-12-19",
        "--issue-date", "2026-12-19",
    ]) == 0
    capsys.readouterr()
    yearly_doc = json.loads(yearly_path.read_text(encoding="utf-8"))
    assert yearly_doc["licence"]["perpetual"] is False
    assert yearly_doc["licence"]["expiry_date"] == "2027-12-19"
    result = licensing.verify_licence_document(
        yearly_doc, fp, public_key=public_hex, key_id=key_id,
        version="2.0.0", today="2027-12-19",
    )
    assert result["licensed"] is True
    assert licensing.verify_licence_document(
        yearly_doc, fp, public_key=public_hex, key_id=key_id,
        version="1.0.0", today="2027-01-01",
    )["reason_code"] == "wrong_version"


def test_issuer_cli_rejects_bad_machine_code_and_bad_dates(tmp_path, capsys):
    key_path = tmp_path / "key.json"
    assert licence_tool.main(["keygen", "--out", str(key_path)]) == 0
    capsys.readouterr()
    code = licensing.encode_machine_code(synthetic_fingerprint())
    out = tmp_path / "out.json"
    assert licence_tool.main([
        "issue", "--machine-code", "TICO1-GARBAGE", "--customer", "Synthetic",
        "--private-key", str(key_path), "--out", str(out),
    ]) == 2
    capsys.readouterr()
    assert licence_tool.main([
        "issue", "--machine-code", code, "--customer", "Synthetic",
        "--private-key", str(key_path), "--out", str(out),
        "--issue-date", "2026-12-19", "--expiry-date", "2026-12-01",
    ]) == 2
    capsys.readouterr()
    assert not out.exists()
    with pytest.raises(ValueError):
        licence_tool.build_licence(
            machine=synthetic_fingerprint(), customer="Synthetic",
            key_id=SYNTHETIC_KEY_ID, seed=SYNTHETIC_SEED, expiry_date="2026-01-01",
            issue_date="2026-12-19",
        )
    with pytest.raises(ValueError):
        licence_tool.load_issuer_key("")
    tampered = tmp_path / "tampered-key.json"
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    key_doc["public_key"] = SYNTHETIC_PUBLIC
    tampered.write_text(json.dumps(key_doc), encoding="utf-8")
    with pytest.raises(ValueError):
        licence_tool.load_issuer_key(str(tampered))


# --------------------------------------------------------------------------- #
# Server gating: unlicensed refuses every route except the licence page/API
# --------------------------------------------------------------------------- #

@contextlib.contextmanager
def run_server(verifier, data_dir, *, verbose=False):
    from tico_console.server import create_server

    httpd = create_server(
        port=0, data_dir=str(data_dir), licence_verifier=verifier,
        verbose=verbose,
    )
    host, port = httpd.server_address
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield f"http://{host}:{port}", httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def request(base, path, method="GET", body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


UNLICENSED_GET_ROUTES = [
    "/api/health", "/api/machine", "/api/needs", "/api/catalog",
    "/api/check-record?model=x", "/api/install?model=x", "/api/deployment?model=x",
    "/api/home", "/api/watch", "/api/runtime", "/api/chat", "/api/documents",
    "/api/benchmark", "/api/acceptance", "/api/providers", "/api/unknown",
    "/api/proof-pack?model=x", "/api/licence-ledger", "/api/boundary",
    "/index.html", "/app.js", "/anything",
]
UNLICENSED_POST_ROUTES = [
    "/api/chat", "/api/documents/index", "/api/documents/ask", "/api/benchmark",
    "/api/acceptance", "/api/verify-record", "/api/providers/refresh",
    "/api/watch/check", "/api/boundary/acceptance", "/api/unknown",
]


def test_unlicensed_server_refuses_every_route_except_licence_page_and_api(tmp_path):
    checker = make_checker(tmp_path)
    with run_server(checker.status, tmp_path) as (base, _httpd):
        for route in UNLICENSED_GET_ROUTES:
            status, body = request(base, route)
            assert status == 403, (route, status, body[:200])
            if route.startswith("/api/"):
                payload = json.loads(body)
                assert payload["ok"] is False
                assert payload["error_code"] == "unlicensed"
                assert "Licence required —" in payload["error"]
                assert payload["licence"]["licensed"] is False
            else:
                text = body.decode("utf-8")
                assert "Licence required —" in text
                assert "/licence" in text
        for route in UNLICENSED_POST_ROUTES:
            status, body = request(base, route, method="POST", body={})
            assert status == 403, (route, status, body[:200])
            payload = json.loads(body)
            assert payload["error_code"] == "unlicensed"
            assert "Licence required —" in payload["error"]

        # Licence page and its assets stay available.
        for page in ("/", "/licence", "/licence.html"):
            status, body = request(base, page)
            assert status == 200, page
            text = body.decode("utf-8")
            assert "Tico Private AI Console" in text
            assert "licence.js" in text
            assert 'id="machineCode"' in text
            assert "Copy machine code" in text
            assert "weakerNote" in text
            assert "app.js" not in text
        for asset in ("/licence.js", "/console.css"):
            status, body = request(base, asset)
            assert status == 200 and len(body) > 100, asset

        status, body = request(base, "/api/licence")
        assert status == 200
        payload = json.loads(body)
        assert payload["licensed"] is False
        assert payload["reason_code"] == "missing"
        assert payload["licence"] is None
        assert payload["machine_code"].startswith(licensing.MACHINE_CODE_PREFIX)
        assert licensing.decode_machine_code(payload["machine_code"]) == synthetic_fingerprint()
        assert payload["binding"] == "hardware"
        assert payload["weaker_binding"] is False
        assert payload["licence_file"] == "licence.json"
        assert payload["console_version"] == __version__
        assert "Licence required" not in json.dumps(payload)

        status, body = request(base, "/api/licence/check", method="POST", body={})
        assert status == 200
        check_payload = json.loads(body)
        assert check_payload["licensed"] is False
        assert check_payload["reason_code"] == "missing"
        assert check_payload["machine_code"] == payload["machine_code"]


def test_licensed_server_serves_console_and_licence_page(tmp_path):
    write_licence(tmp_path, build_licence())
    checker = make_checker(tmp_path)
    with run_server(checker.status, tmp_path) as (base, _httpd):
        status, body = request(base, "/")
        assert status == 200
        index_text = body.decode("utf-8")
        assert "Tico Private AI Console" in index_text
        assert 'href="/licence"' in index_text
        assert "app.js" in index_text

        status, body = request(base, "/api/health")
        assert status == 200
        health = json.loads(body)
        assert health["ok"] is True and health["version"] == __version__

        status, body = request(base, "/api/needs")
        assert status == 200
        assert json.loads(body)["package"]["licence_enforcement"].startswith(
            "Offline machine-bound licence"
        )

        status, body = request(base, "/api/licence")
        assert status == 200
        payload = json.loads(body)
        assert payload["licensed"] is True
        assert payload["reason_code"] == "licensed"
        assert "perpetual" in payload["reason"]
        assert payload["licence"]["licence_id"] == "LIC-TEST-0001"
        assert payload["licence"]["customer"] == "Synthetic Customer (test)"
        assert payload["licence"]["version_line"] == "1.x"
        assert payload["licence"]["perpetual"] is True
        assert payload["licence"]["issue_date"] == "2026-12-19"
        assert payload["licence"]["issuer_key_id"] == SYNTHETIC_KEY_ID
        raw = body.decode("utf-8")
        assert "synthetic-firmware" not in raw
        assert "synthetic-cpu" not in raw
        assert SYNTHETIC_SEED.hex() not in raw
        assert '"private_key"' not in raw

        status, body = request(base, "/licence")
        assert status == 200
        assert "licence.js" in body.decode("utf-8")

        status, body = request(base, "/api/licence/check", method="POST", body={})
        assert status == 200
        assert json.loads(body)["licensed"] is True


def test_moving_licence_aside_flips_running_server_to_unlicensed_and_back(tmp_path):
    path = write_licence(tmp_path, build_licence())
    checker = make_checker(tmp_path)
    with run_server(checker.status, tmp_path) as (base, _httpd):
        status, body = request(base, "/api/licence")
        assert status == 200 and json.loads(body)["licensed"] is True
        status, body = request(base, "/api/health")
        assert status == 200

        backup = tmp_path / "licence.aside.json"
        os.replace(path, backup)
        status, body = request(base, "/api/licence")
        assert status == 200
        payload = json.loads(body)
        assert payload["licensed"] is False
        assert payload["reason_code"] == "missing"
        assert payload["machine_code"]
        status, _body = request(base, "/api/health")
        assert status == 403
        status, body = request(base, "/")
        assert status == 200
        assert "licence.js" in body.decode("utf-8")
        assert "app.js" not in body.decode("utf-8")

        os.replace(backup, path)
        status, body = request(base, "/api/licence")
        assert status == 200
        assert json.loads(body)["licensed"] is True
        status, _body = request(base, "/api/health")
        assert status == 200


def test_private_key_value_never_appears_in_verbose_server_logs(tmp_path):
    write_licence(tmp_path, build_licence())
    checker = make_checker(tmp_path)
    captured = io.StringIO()
    with run_server(checker.status, tmp_path, verbose=True) as (base, _httpd):
        with contextlib.redirect_stderr(captured):
            request(base, "/")
            request(base, "/api/licence")
            request(base, "/api/licence/check", method="POST", body={})
            request(base, "/api/health")
    logs = captured.getvalue()
    assert SYNTHETIC_SEED.hex() not in logs
    assert '"private_key"' not in logs
    assert "synthetic-firmware" not in logs
