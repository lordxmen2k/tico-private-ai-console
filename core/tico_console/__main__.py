# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""CLI entry point: ``python -m tico_console``."""

from __future__ import annotations

import argparse
import json
import os
import threading
import webbrowser

from . import __version__, licensing, localdata, recordauth, recheck, runtime
from .server import DEFAULT_PORT, HOST, create_server


def _run_recheck_command(data_dir: str) -> int:
    report = recheck.run_recheck(data_dir)
    if not report.get("written"):
        print(f"Re-check failed: {report.get('error') or 'no pins to re-check.'}")
        return 2
    for line in recheck.format_summary(report):
        print(line)
    return 0 if report.get("ok") else 1


def _run_verify_record_command(data_dir: str, record_path: str) -> int:
    path = os.path.abspath(os.path.expanduser(record_path))
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
    except OSError as error:
        print(f"Could not read {path}: {error}")
        return 2
    except (ValueError, UnicodeDecodeError) as error:
        print(f"Invalid JSON in {path}: {error}")
        return 2
    result = recordauth.verify_record(obj, data_dir)
    if result.get("error_code"):
        print(f"Verify failed: {result.get('error')}")
        return 2
    print(recordauth.LABEL)
    print(f"Record: {result.get('record_id') or '—'} ({result.get('record_kind') or 'unknown kind'})")
    if result["status"] == "match":
        print("Status: MATCH — the tag matches the record content")
        print(f"Tag: {result.get('computed_tag')}")
        print(f"Key source: {result.get('key_source')}")
        return 0
    if result["status"] == "mismatch":
        print(
            "Status: MISMATCH — the record content does not match its tag "
            "(edited after authentication, or authenticated with a different key)"
        )
        print(f"Expected tag: {result.get('expected_tag')}")
        print(f"Computed tag: {result.get('computed_tag')}")
        print(f"Key source: {result.get('key_source')}")
        return 2
    print("Status: UNAUTHENTICATED — no valid tag to verify")
    print(f"Reason: {result.get('reason')}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tico_console",
        description=(
            "Tico Private AI Console — self-contained local web console (Enterprise "
            "package, 1.x updates included, nothing expires within the purchased "
            "version line, no Tico server dependency). The licence is an offline "
            "signed file bound to this machine (Ed25519, verified without network; "
            "unlicensed: licence page only). Live machine check, optional "
            "owner-configured model providers (disabled by default; read-only HTTPS "
            "catalogs cached under console/data), real local file verification "
            "against console/data, keyed "
            "authentication of check and deployment records (HMAC-SHA256, not a public "
            "signature), on-demand re-check of every pinned model file, the scheduled "
            "local security & model watch (integrity, load safety, owner-supplied "
            "runtime advisories, and — only when a provider is enabled — model source "
            "status and newer-model suggestions; nothing is sent anywhere), "
            "loopback-runtime chat, BM25 + phrase-boost document search with citation "
            "enforcement, speed measurement and the three-question acceptance test "
            "(all runtime features need console/data/runtime.json), and a labelled "
            "synthetic fixture when no local data directory exists."
        ),
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT,
        help=f"port on {HOST} (default {DEFAULT_PORT}; 0 picks a free port)",
    )
    parser.add_argument(
        "--host", default=HOST, choices=(HOST, "0.0.0.0"),
        help=(
            f"bind address (default {HOST}). 0.0.0.0 is only for running inside "
            "a container whose published port is bound to the host loopback address"
        ),
    )
    parser.add_argument(
        "--data-dir", default=None,
        help="local data directory (default: console/data, or $TICO_CONSOLE_DATA_DIR)",
    )
    parser.add_argument(
        "--recheck", action="store_true",
        help=(
            "re-verify size and SHA-256 of every pinned model file, write "
            "recheck.json into the data directory, print a summary and exit "
            "(exit 0 all match, 1 changed or missing, 2 no pins)"
        ),
    )
    parser.add_argument(
        "--verify-record", metavar="FILE", default=None,
        help=(
            "verify a saved check or deployment record JSON file against the record "
            "key (HMAC-SHA256); exit 0 match, 1 unauthenticated, 2 mismatch or unreadable"
        ),
    )
    parser.add_argument("--no-open", action="store_true", help="do not open the default browser")
    parser.add_argument("--verbose", action="store_true", help="log every request to stderr")
    parser.add_argument("--version", action="version", version=f"tico_console {__version__}")
    args = parser.parse_args(argv)

    data_dir = localdata.resolve_data_dir(args.data_dir)
    if args.recheck:
        return _run_recheck_command(data_dir)
    if args.verify_record:
        return _run_verify_record_command(data_dir, args.verify_record)

    try:
        httpd = create_server(port=args.port, host=args.host, verbose=args.verbose, data_dir=data_dir, watch_scheduler=True)
    except licensing.IssuerKeyLeakError as error:
        print(str(error))
        return 2
    host, port = httpd.server_address[0], httpd.server_address[1]
    url = f"http://{host}:{port}/"
    print(f"Tico Private AI Console {__version__}")
    print(f"Data directory: {data_dir} ({'local data' if localdata.is_local_mode(data_dir) else 'not configured — synthetic fixture'})")
    runtime_cfg = runtime.load_runtime_config(data_dir)
    if runtime_cfg["configured"]:
        print(f"Runtime: {runtime_cfg['base_url']} · model {runtime_cfg['model']} (loopback only)")
    else:
        print(f"Runtime: {runtime_cfg['notice']}")
    key_state = recordauth.key_status(data_dir)
    if key_state["configured"]:
        print(f"Record authentication: key loaded from {key_state['source']} (HMAC-SHA256, not a public signature)")
    else:
        print("Record authentication: no record key — records stay UNAUTHENTICATED")
    print(f"Open {url}   (Ctrl+C to stop)")
    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
