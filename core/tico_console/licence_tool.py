# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.licence_tool — operator-only issuer CLI for licence files.

Not used by the console at runtime. Two subcommands:

``python -m tico_console.licence_tool keygen --out PATH``
    Create an Ed25519 issuer key pair file (private key included). Refuses to
    overwrite an existing file. Prints only the key id and public key.

``python -m tico_console.licence_tool issue --machine-code CODE --customer NAME
--private-key PATH --out FILE [--version-line 1.x] [--expiry-date YYYY-MM-DD]``
    Sign a licence for the machine code shown on the console licence page.
    ``--private-key`` is required: there is no default path and no environment
    fallback. Without ``--expiry-date`` the licence is perpetual for the
    version line; with it, the licence is a yearly licence expiring that day.

The issuer private key is never printed, never logged and must never be placed
in the console data directory (the console refuses to start if it finds one).
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import re
import secrets

from . import licensing

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_LINE_RE = re.compile(r"\d+\.x")


def _valid_date(text: str) -> bool:
    if not isinstance(text, str) or not _DATE_RE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def load_issuer_key(path: str) -> tuple[bytes, str, str]:
    """Load an issuer key file; returns (seed, public_hex, key_id)."""
    if not path or not str(path).strip():
        raise ValueError("A private-key path is required (there is no default).")
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    if not isinstance(doc, dict) or doc.get("format") != licensing.ISSUER_KEY_FORMAT:
        raise ValueError("Not a tico issuer key file (format marker missing).")
    seed_hex = doc.get("private_key")
    if not isinstance(seed_hex, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", seed_hex):
        raise ValueError("Issuer key file private_key must be 32 bytes of hex.")
    seed = bytes.fromhex(seed_hex)
    derived_public = licensing.ed25519_public_key(seed).hex()
    listed_public = doc.get("public_key")
    if not isinstance(listed_public, str) or listed_public.lower() != derived_public:
        raise ValueError("Issuer key file public_key does not match its private_key.")
    key_id = doc.get("key_id")
    expected_id = licensing.issuer_key_id_for(derived_public)
    if key_id != expected_id:
        raise ValueError("Issuer key file key_id does not match its key.")
    return seed, derived_public, key_id


def _keygen(args) -> int:
    path = os.path.abspath(os.path.expanduser(args.out))
    if os.path.exists(path):
        print("Refusing to overwrite an existing issuer key file: " + path)
        return 2
    seed = secrets.token_bytes(32)
    public_hex = licensing.ed25519_public_key(seed).hex()
    key_id = licensing.issuer_key_id_for(public_hex)
    doc = {
        "format": licensing.ISSUER_KEY_FORMAT,
        "key_id": key_id,
        "algorithm": "Ed25519",
        "public_key": public_hex,
        "private_key": seed.hex(),
    }
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as error:
        print(f"Could not create the issuer key file: {error}")
        return 2
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(doc, indent=2) + "\n")
    print("Issuer key pair written to: " + path)
    print("Issuer key id: " + key_id)
    print("Issuer public key (hex): " + public_hex)
    return 0


def build_licence(
    *,
    machine: dict,
    customer: str,
    key_id: str,
    seed: bytes,
    version_line: str = "1.x",
    issue_date: str | None = None,
    expiry_date: str | None = None,
    licence_id: str | None = None,
) -> dict:
    """Build a signed licence document for a decoded machine fingerprint."""
    fp = licensing.canonical_fingerprint(machine)
    customer_label = str(customer or "").strip()
    if not customer_label:
        raise ValueError("Customer label must not be empty.")
    if not _LINE_RE.fullmatch(str(version_line)):
        raise ValueError("version line must look like 1.x or 2.x")
    issued = issue_date or datetime.date.today().isoformat()
    if not _valid_date(issued):
        raise ValueError("issue date must be YYYY-MM-DD")
    if expiry_date:
        if not _valid_date(expiry_date):
            raise ValueError("expiry date must be YYYY-MM-DD")
        if expiry_date < issued:
            raise ValueError("expiry date is before the issue date")
        perpetual = False
        expiry = expiry_date
    else:
        perpetual = True
        expiry = None
    identifier = (licence_id or "").strip() or (
        "LIC-" + issued.replace("-", "") + "-" + secrets.token_hex(3).upper()
    )
    licence = {
        "licence_id": identifier,
        "customer": customer_label,
        "product": licensing.PRODUCT,
        "machine": fp,
        "machine_fingerprint": licensing.fingerprint_hash(fp),
        "version_line": version_line,
        "perpetual": perpetual,
        "expiry_date": expiry,
        "issue_date": issued,
        "issuer_key_id": key_id,
    }
    signature = licensing.ed25519_sign(seed, licensing.canonical_bytes(licence))
    return {
        "format": licensing.LICENCE_FORMAT,
        "licence": licence,
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def _issue(args) -> int:
    if not args.private_key or not str(args.private_key).strip():
        print("Refusing to issue: an explicit --private-key path is required.")
        return 2
    key_path = os.path.abspath(os.path.expanduser(args.private_key))
    try:
        seed, _public_hex, key_id = load_issuer_key(key_path)
    except (OSError, ValueError) as error:
        print(f"Could not use the issuer key: {error}")
        return 2
    try:
        machine = licensing.decode_machine_code(args.machine_code)
    except ValueError as error:
        print(f"Invalid machine code: {error}")
        return 2
    try:
        doc = build_licence(
            machine=machine,
            customer=args.customer,
            key_id=key_id,
            seed=seed,
            version_line=args.version_line,
            issue_date=args.issue_date,
            expiry_date=args.expiry_date,
            licence_id=args.licence_id,
        )
    except ValueError as error:
        print(f"Could not build the licence: {error}")
        return 2
    out = os.path.abspath(os.path.expanduser(args.out))
    parent = os.path.dirname(out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        with open(out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(doc, indent=2) + "\n")
    except OSError as error:
        print(f"Could not write the licence file: {error}")
        return 2
    licence = doc["licence"]
    print("Licence written to: " + out)
    print("Licence id: " + licence["licence_id"])
    print("Customer: " + licence["customer"])
    print(
        "Machine binding: " + licence["machine"]["binding"]
        + " (" + licence["machine"]["primary"] + ")"
    )
    if licence["perpetual"]:
        print("Version line: " + licence["version_line"] + " — perpetual for this line")
    else:
        print(
            "Version line: " + licence["version_line"]
            + " — yearly, expires " + licence["expiry_date"]
        )
    print("Issuer key id: " + key_id)
    if key_id != licensing.ISSUER_KEY_ID:
        print(
            "Warning: this issuer key id is not the key embedded in this "
            "console build; the console will refuse this licence."
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tico_console.licence_tool",
        description=(
            "Operator-only issuer tool: create an issuer key pair and sign "
            "offline machine-bound licences. Not used by the console at "
            "runtime. Never prints the private key."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    keygen_parser = subparsers.add_parser(
        "keygen", help="create a new Ed25519 issuer key pair file"
    )
    keygen_parser.add_argument(
        "--out", required=True, help="path for the new issuer key file"
    )
    keygen_parser.set_defaults(func=_keygen)
    issue_parser = subparsers.add_parser(
        "issue", help="sign a licence for a machine code"
    )
    issue_parser.add_argument(
        "--machine-code", required=True,
        help="machine code shown on the console licence page",
    )
    issue_parser.add_argument(
        "--customer", required=True, help="customer label shown in the licence"
    )
    issue_parser.add_argument(
        "--private-key", required=True,
        help="path to the issuer key file (required; no default, no env fallback)",
    )
    issue_parser.add_argument(
        "--out", required=True, help="path to write the signed licence JSON"
    )
    issue_parser.add_argument(
        "--version-line", default="1.x", help="version line covered (default 1.x)"
    )
    issue_parser.add_argument(
        "--expiry-date", default=None,
        help="YYYY-MM-DD for a yearly licence; omit for a perpetual licence",
    )
    issue_parser.add_argument(
        "--issue-date", default=None, help="YYYY-MM-DD (default today)"
    )
    issue_parser.add_argument(
        "--licence-id", default=None, help="licence id (default generated)"
    )
    issue_parser.set_defaults(func=_issue)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
