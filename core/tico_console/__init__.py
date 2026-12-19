# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Tico Private AI Console — local verification and deployment console.

The console works against a git-ignored local data directory (``console/data``):
catalogue, expected-hash pins, model files and an optional feed file. Check
records, install verification and the deployment record are computed from the
actual file on disk. Records carry keyed authentication (HMAC-SHA256), not a
public signature: with a record key (environment ``TICO_CONSOLE_RECORD_KEY`` or
``console/data/record-key.txt``) the record carries a tag over its canonical
content, otherwise it stays UNAUTHENTICATED and says why. ``python -m tico_console
--recheck`` re-verifies every pinned model file and writes ``recheck.json``;
``--verify-record FILE`` recomputes a record's tag. When an operator also creates
``runtime.json`` pointing at a loopback runtime (127.0.0.1, ::1 or localhost
only), chat, BM25 + phrase-boost document search (limits in
``console/data/docsearch.json``), speed measurement and the three-question
acceptance test work locally and write their results into the deployment record;
otherwise every affected screen says "No runtime configured". When no local data
directory is configured, the screens fall back to the synthetic fixture in
``sample_data.py`` and say so on every screen. Runtime detection is
unconfigured by default: no runtime claim is made unless the owner supplies
``console/data/probe.json`` with ``label`` + ``executable`` entries. Model
providers are configured only in the git-ignored ``console/data/providers.json``:
no provider is enabled by default, so no outbound request is made until an owner
enables one; enabled remote catalogs are read-only HTTPS GETs cached under
``console/data`` with bearer tokens read at runtime and never returned. See
README.md in this folder.
"""

__version__ = "0.7.0"
