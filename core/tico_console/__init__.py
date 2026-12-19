# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Tico Private AI Console — self-contained local verification and deployment console.

One self-contained Enterprise package (v1.x). Nothing expires within the
purchased version line, and no Tico server is needed for any feature. The
licence is an offline signed file bound to this machine (Ed25519 signature,
salted machine fingerprint, version line and expiry; see ``licensing.py`` and
``licensing`` verification in ``server.py``); an unlicensed console serves only
the licence page and its API, with a plain reason. The console works against a
git-ignored local data directory (``console/data``): catalogue, expected-hash
pins, model files and optional watch configuration. Check records, install
verification and the deployment record are computed from the actual file on
disk. Records carry keyed authentication (HMAC-SHA256), not a public signature:
with a record key (environment ``TICO_CONSOLE_RECORD_KEY`` or
``console/data/record-key.txt``) the record carries a tag over its canonical
content, otherwise it stays UNAUTHENTICATED and says why. ``python -m tico_console
--recheck`` re-verifies every pinned model file and writes ``recheck.json``;
``--verify-record FILE`` recomputes a record's tag. The security & model watch
(``watch.py``) runs on a schedule inside the server (default hourly, configured
in ``console/data/watch.json``) and on demand: model file integrity, load-safety
format check, runtime advisories against an owner-supplied list
(``console/data/advisories.json``), and — only when an owner enables a
``remote_catalog`` provider in ``console/data/providers.json`` — model source
status and newer-model suggestions. Results are stored locally in
``console/data/watch-result.json``; nothing is sent anywhere. When an operator
also creates ``runtime.json`` pointing at a loopback runtime (127.0.0.1, ::1 or
localhost only), chat, BM25 + phrase-boost document search (limits in
``console/data/docsearch.json``), speed measurement and the three-question
acceptance test work locally and write their results into the deployment record;
otherwise every affected screen says "No runtime configured". When no local data
directory is configured, the screens fall back to the synthetic fixture in
``sample_data.py`` and say so on every screen. Runtime detection is
unconfigured by default: no runtime claim is made unless the owner supplies
``console/data/probe.json`` with ``label`` + ``executable`` entries. Model
The local runtime can be started and stopped from the console when the owner
adds a start command to the git-ignored ``console/data/runtime-control.json``:
the browser never supplies a command, path or argument, and the console stops
only the process it started (tracked by PID and process-identity token).
Without that file the console shows the runtime state and how it is managed,
with no start/stop buttons. The machine check, the watch and the records also
carry a read-only operating-system security update check (``osupdates.py``):
it only queries the host's package manager or local update cache, never
installs, needs no admin rights and never reboots; it reports the pending
count with the exact admin list/install commands, or says plainly that the
query was unavailable. Model
providers are configured only in the git-ignored ``console/data/providers.json``:
no provider is enabled by default, so no outbound request is made until an owner
enables one; enabled remote catalogs are read-only HTTPS GETs cached under
``console/data`` with bearer tokens read at runtime and never returned. Model
downloads are never made. Every outbound request the console itself makes is
appended to the local ``console/data/egress-log.jsonl`` (never tokens, headers,
prompts or response bodies) and shown on the Boundary proof screen, which also
runs the acceptance test with every provider disabled. ``ledger.py`` keeps the
model licence ledger (local owner record only — the console does not fetch,
read or interpret licence terms and nothing is legal advice). ``proofpack.py``
turns a check record and the deployment record into one self-contained,
printable HTML proof pack with inline styles only, together with each record's
keyed authentication tag and a plain explanation that a matching tag proves the
record was made with the record key and has not changed — not who made it.
See README.md in this folder.
"""

__version__ = "1.0.2"
