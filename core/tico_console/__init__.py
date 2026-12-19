# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Tico Private AI Console — local verification and deployment console.

v0.4 works against a git-ignored local data directory (``console/data``):
catalogue, expected-hash pins, model files and an optional feed file. Check
records, install verification and the deployment record are computed from the
actual file on disk. When an operator also creates ``runtime.json`` pointing at
a loopback runtime (127.0.0.1, ::1 or localhost only), chat, document search,
speed measurement and the three-question acceptance test work locally and write
their results into the deployment record; otherwise every affected screen says
"No runtime configured". When no local data directory is configured, the
screens fall back to the synthetic fixture in ``sample_data.py`` and say so on
every screen. See README.md in this folder.
"""

__version__ = "0.4.0"
