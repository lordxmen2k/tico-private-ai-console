# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""CLI entry point: ``python -m tico_console``."""

from __future__ import annotations

import argparse
import threading
import webbrowser

from . import __version__, localdata, runtime
from .server import DEFAULT_PORT, HOST, create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tico_console",
        description=(
            "Tico Private AI Console — local web console. "
            "v0.4: live machine check, real local file verification against console/data, "
            "loopback-runtime chat, document search, speed measurement and the "
            "three-question acceptance test (all need console/data/runtime.json), "
            "and a labelled synthetic fixture when no local data directory exists."
        ),
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT,
        help=f"port on {HOST} (default {DEFAULT_PORT}; 0 picks a free port)",
    )
    parser.add_argument(
        "--data-dir", default=None,
        help="local data directory (default: console/data, or $TICO_CONSOLE_DATA_DIR)",
    )
    parser.add_argument("--no-open", action="store_true", help="do not open the default browser")
    parser.add_argument("--verbose", action="store_true", help="log every request to stderr")
    parser.add_argument("--version", action="version", version=f"tico_console {__version__}")
    args = parser.parse_args(argv)

    data_dir = localdata.resolve_data_dir(args.data_dir)
    httpd = create_server(port=args.port, verbose=args.verbose, data_dir=data_dir)
    host, port = httpd.server_address[0], httpd.server_address[1]
    url = f"http://{host}:{port}/"
    print(f"Tico Private AI Console {__version__}")
    print(f"Data directory: {data_dir} ({'local data' if localdata.is_local_mode(data_dir) else 'not configured — synthetic fixture'})")
    runtime_cfg = runtime.load_runtime_config(data_dir)
    if runtime_cfg["configured"]:
        print(f"Runtime: {runtime_cfg['base_url']} · model {runtime_cfg['model']} (loopback only)")
    else:
        print(f"Runtime: {runtime_cfg['notice']}")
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
