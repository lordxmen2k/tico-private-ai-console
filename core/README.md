# Tico Private AI Console — core (v1.0.2: self-contained Enterprise package, proof pack, model licence ledger, boundary proof, runtime start/stop, read-only OS security update check, security & model watch, owner-configured model providers, honest runtime detection, container image with container-scope notice, keyed authentication, re-check, BM25 retrieval)

A Tico Internet LLC product · ticointernet.com

**Package:** this folder is the console application, shipped as one self-contained Enterprise
package — see [`../LICENSE-EULA.md`](../LICENSE-EULA.md). Source files carrying
`SPDX-License-Identifier: Apache-2.0` are governed by Apache License 2.0 (`LICENSE`). The former
`../pro/` paid-modules folder holds documentation notes and a mirrored copy of the package licence
only (no code) — see [`../pro/README.md`](../pro/README.md). There is no paid feed, plan tier or
subscription; the console verifies an offline, machine-bound signed licence file on this machine
(see **Offline machine-bound licence** under v1.0.0 below and [`../LICENSING.md`](../LICENSING.md)),
and nothing depends on a Tico server.

v0.5 builds on the git-ignored local data directory (`console/data`). The check record, install
verification and deployment record are computed from the **actual file on disk** — real size,
streamed SHA-256, header format detection, real timestamps and the licence field from the local
catalogue. A file is verified only when its computed hash matches the expected-hash pin. Nothing
is downloaded. v0.5 adds three things:

1. **Keyed authentication (HMAC-SHA256), not a public signature.** Check and deployment records
   carry an `authentication` block. With a record key (environment `TICO_CONSOLE_RECORD_KEY` or the
   git-ignored `console/data/record-key.txt`) the block holds an HMAC-SHA256 tag over the record's
   canonical JSON; a verify path (`POST /api/verify-record`, the **Verify tag** button, or
   `--verify-record FILE`) recomputes it and reports `match` / `mismatch`. A hand-edited record is
   detected. With no key, records stay **UNAUTHENTICATED** and say why. The key is never printed or
   written into a record, log or capture. **Anyone holding the key can produce a valid tag** — this
   proves possession of the key, not identity. The standard library cannot make public signatures.
2. **On-demand re-check.** `python -m tico_console --recheck` re-verifies size and SHA-256 of every
   model file listed in `pins.json`; changed and missing files are reported as such (never
   skipped); a timestamped report with per-model results is written to `console/data/recheck.json`
   and the latest re-check is shown in the deployment record. No scheduling daemon.
3. **Better retrieval.** Document search ranks chunks with **BM25 + phrase boost**, reads its
   limits from `console/data/docsearch.json` when present, and enforces citations: an answer citing
   no retrieved chunk is marked **UNGROUNDED**, and when the best chunk scores below `min_score` the
   screen says **No supporting passage was found** and nothing is sent to the runtime.

v0.4's four local-runtime screens remain: **Chat**, **Document search**, **Speed measurement** and
the **three-question Acceptance test**. They talk only to a runtime the user has already started
and configured in the optional `console/data/runtime.json`, and only when that runtime is on a
loopback address (`127.0.0.1`, `::1`, `localhost`). Without `runtime.json`, every runtime screen
says “No runtime configured” and invents nothing. Results (chat answers, the index, benchmark runs
and the acceptance test) are written into the deployment record. The record is **unsigned in the
public-key sense** (no record signing key or certificate exists; the Ed25519 key in `licensing.py`
verifies licence files only) and carries keyed authentication when a record key is set. When no local data directory is configured, every screen falls back to the
synthetic fixture in `sample_data.py` and is labelled a synthetic fixture.

v0.6 adds an optional container image. `console/Dockerfile` and `console/.dockerignore` build a
small image from the official `python:3.14-slim` base (the console itself is standard library
only; pytest is installed at build time so the suite can run inside the container). The image
runs the server as a non-root user (`uid 10001`), keeps `console/data` as a mounted volume
(`/app/console/data`) so nothing is written into the repository, and is started with `--host
0.0.0.0` inside the container while the published port is bound to the host loopback address
`127.0.0.1` only. The runtime rule is unchanged: `runtime.py` still accepts loopback addresses
only, so a runtime in another container is never reached.

v0.6.1 makes the console state plainly when it is running inside a container, so container facts
are never mistaken for host facts. Detection is stdlib-only and non-root: a container marker file
(`/.dockerenv`, `/run/.containerenv`), container tokens in `/proc/1/cgroup` or
`/proc/self/cgroup`, or the explicit environment override `TICO_CONSOLE_SCOPE=container` /
`TICO_CONSOLE_SCOPE=host` (unset or unknown → auto-detect). The probe snapshot exposes
`scope: {kind, label, in_container, reason, warning}` — the reason names only the marker found,
never a container or host identity. In container scope the Machine check screen shows an amber
banner ("these facts describe the container, not the host machine"), marks host-dependent facts
(machine ID, GPU, storage, runtimes, CPU, memory) as `container view`, and its verdict and advice
say they apply to the container only — the hardware note says no hardware decision can be made
from inside the container instead of recommending a hardware upgrade. Check and deployment records
carry `probe_scope` and `scope_warning` (covered by the keyed authentication tag). On a host run
there is no banner and the screen is unchanged (`scope.kind: "host"`).

v0.6.2 makes runtime detection honest. The machine snapshot makes **no runtime claim** unless the
owner supplies the git-ignored `console/data/probe.json` with a `runtimes` list of `label` +
`executable` entries; each entry is checked on `PATH` (win32 hosts resolve `PATHEXT`) and reported
as `label: found` or `label: not found`. With no file — or a file that is missing, unreadable,
empty, too large, malformed, lists no runtimes, or has an entry without a label or executable — the
snapshot, the Machine check Runtimes row, the check record and the deployment record all say
`Runtime detection is not configured in this build (<reason>) — the console uses the runtime named
in console/data/runtime.json.` and no found/not-found claim is made. The shipped package and UI
carry no placeholder runtime names. The sidebar footer shows the version reported by `/api/health`
(`v0.6.2 · local data (console/data)`) instead of a hardcoded old label.

v0.7.0 adds owner-configured model providers. Providers exist only in the git-ignored
`console/data/providers.json`; the shipped package defines no provider and
`console/providers.example.json` holds placeholders only, all disabled. Every provider is disabled
by default, so a fresh installation makes **no outbound request** until the owner enables one.
Each entry has an owner-chosen `label`, `kind` (`remote_catalog` or `local_runtime`), `base_url`,
optional `models_path` and `timeout_s`, `auth` (`none`, or `bearer` with `token_env` or
`token_file`) and `enabled`. An enabled `remote_catalog` provider is read with one read-only HTTPS
`GET` (short timeout, proxies disabled, redirects refused, response size capped), cached with its
fetch time in `console/data/provider-cache.json`, and shown on the Models page in a separate
**Remote catalogs** section below the unchanged local list; remote rows are informational, mark
that they are not fitted to this machine and that selecting one downloads nothing (chat and the
runtime screens keep using the model in `console/data/runtime.json`). A failed refresh keeps the
last good cached list and reports the provider state (unreachable, timeout, rate limited,
authentication failed, malformed response, HTTP error, redirect refused, token missing). Bearer
tokens are read at request time from the configured environment variable or file (environment
wins when both are set), sent only to that provider's host as `Authorization: Bearer`, and never
returned by the API, stored in the cache, logged or included in error messages (messages are
redacted). The console adds **Settings — providers** (`#/settings`) showing provider
state, auth source (never the token), cached list age and refresh controls. New routes:
`GET /api/providers`, `POST /api/providers/refresh`; `/api/catalog` gains a cache-backed
`remote_catalogs` section.

v1.0.0 makes the console one self-contained Enterprise package, adds the **security & model
watch**, and adds an **offline, machine-bound signed licence check**. The paid-feed/plan/
subscription assumptions are gone: Home shows local status and the latest watch result, a 1.x
licence never expires, the model keeps working, there is no licence pill or price, `/api/feed` is
removed and a leftover `feed.json` is ignored. Record authentication is unchanged (HMAC-SHA256 in
`recordauth.py`); licence files are verified offline with Ed25519 in `licensing.py`. The watch runs inside the console
process — one check at startup then one per interval from the optional git-ignored
`console/data/watch.json` (default every 60 min, 1–1440) — plus a **Check now** button. Each check
states what it is and is not: (1) model file integrity via `recheck.run_recheck`; (2) load safety
from the file header (GGUF weights-only vs pickle/PE/ELF executable, ZIP or unknown format — not a
malware scan); (3) runtime advisories against the owner-supplied `console/data/advisories.json`
(no list → says so; no advisory data is fetched; the repository ships no real advisory ids);
(4) model source status only when an owner-enabled provider exists (does the source page still
exist and did licence or revision change since the last look); (5) newer-model suggestions only
when a provider is enabled (fit GPU or RAM plus free disk, plain reason, nothing downloaded, the
model in `runtime.json` is kept). With no provider enabled the watch runs local checks only and
the panel says network checks are off. Results are stored in `console/data/watch-result.json` with
timestamps and shown as local notifications on Home; nothing is sent anywhere (no email, webhook
or push) and an unreachable source never breaks the page. New routes: `GET /api/home`
(replacing `/api/feed`), `GET /api/watch`, `POST /api/watch/check`. Catalog entries now also
expose `licence`, `created_at`, `last_modified`, `size_bytes` / `size_gb`, and
`providers.fetch_provider_json` reads one same-host HTTPS path for the source check.

**Offline machine-bound licence.** `licensing.py` verifies the signed file
`console/data/licence.json` (format `tico-console-licence/1`) with a pure-stdlib Ed25519
implementation checked against RFC 8032 test vectors, using the issuer public key embedded in the
source (key id `tico-be327d0025d6`); the issuer private key is never in the repository and
`assert_no_issuer_private_key` refuses to start if one is found in the data directory (CLI exit 2).
The licence names the customer, product, version line, perpetual flag or `expiry_date`, issue
date, licence id and the machine fingerprint it is bound to. The fingerprint is computed in memory
from salted SHA-256 component hashes — TPM 2.0 endorsement key when reachable; otherwise firmware
UUID (primary when present), CPU, system disk and graphics; inside a container or with no hardware
identifier, a data-volume identity kept in `console/data/volume-id` and labelled a **weaker
binding**. Tolerance: binding kinds must match; a TPM or volume anchor must match exactly; hardware
requires the primary identifier exact and at most one secondary different (a missing identifier
counts as different). Unlicensed, the server still starts but serves only the licence page
(`/licence`, `/licence.html`, `/licence.js`, `/console.css`) and the licence API (`GET
/api/licence`, `POST /api/licence/check`); every other GET/POST route answers `403` with
`error_code: "unlicensed"`. The check re-runs when the licence file's size or modification time
changes (no restart needed). `licence_verifier` on `create_server` is a documented test seam and is
never passed by `__main__.py`. The operator-only issuer CLI is `python -m tico_console.licence_tool`
(`keygen`, `issue --machine-code CODE --customer NAME --private-key PATH --out FILE
[--version-line 1.x] [--expiry-date YYYY-MM-DD]`). Customer guide: [`../LICENSING.md`](../LICENSING.md).

v1.0.1 adds **start/stop of the local model runtime from the console** and a **read-only operating
system security update check**. Runtime control is configured only in the git-ignored
`console/data/runtime-control.json` (`version`, optional `managed_by`, `start.command`,
`start.args`, `start.cwd`, `stop_timeout_s` 1–300 default 15). `GET /api/runtime/control` reports
running/stopped state from a loopback endpoint probe plus an identity-matched tracked process;
`POST /api/runtime/start` and `POST /api/runtime/stop` ignore their request body completely — no
command, argument or path is ever taken from the browser or returned in a payload. The console
starts the runtime with `shell=False`, records the PID and a process-identity token in
`console/data/runtime-process.json` and appends output to `console/data/runtime-process.log`.
Stop asks once (SIGTERM on POSIX, console break on win32), waits `stop_timeout_s`, then forces
termination; it stops only the process this console started and refuses when the recorded PID now
belongs to another process. With no start command configured (for example a system service managed
by customer IT) the card shows state and management note with no buttons. `osupdates.py` adds the
read-only OS security update query (apt-get simulation, dnf/yum `-C check-update --security`,
zypper `--no-refresh list-patches --category security`, or the local Windows update cache with
`Online = $false`): states `pending` (`N security updates pending`), `none`, `unavailable`
(`count: null`, never zero, with a reason) and `unsupported`; the exact administrator list and
install commands are returned as text and never executed — no admin rights, no install, no reboot.
The machine snapshot carries `os_updates`; check and deployment records store it; the watch gains
a sixth check **OS security updates** (pending → WARNING, unavailable → UNAVAILABLE, unsupported
→ OFF). New routes: `GET /api/runtime/control`, `POST /api/runtime/start`,
`POST /api/runtime/stop`.

v1.0.2 adds three local-only records features. **Proof pack** (`proofpack.py`,
`GET /api/proof-pack?model=&need=&context=[&file=]`, button **Download proof pack (HTML)** on the
Deployment record): one self-contained printable HTML report built from the check record and the
deployment record — machine facts, model file and SHA-256, speed measurement, acceptance result,
OS security update state, licence state, date and how to verify the keyed authentication tag
(`--verify-record` / `POST /api/verify-record`); inline CSS with `@media print`, no scripts, no
external links or fonts, works offline; carries the record's tags and states plainly that a
matching tag proves the record was made with the record key and has not changed, **not who made
it**; sent as an HTML attachment (`proof-pack-<model>[-<record id>].html`). Blocked deployments
produce a pack with a BLOCKED banner; fixture mode returns a labelled SAMPLE pack. **Model
licence ledger** (`ledger.py`, `GET /api/licence-ledger`, screen `#/ledger`): local inventory of
every model file the console knows — name, size, SHA-256 hashed live and compared with
`pins.json`, format, source, added-at (file modification time, labelled), licence name and terms
as recorded locally, and a plain commercial-use flag (`RESTRICTS COMMERCIAL USE`, recorded as
not restricting, or not recorded) from the optional git-ignored
`console/data/model-licences.json` (template `../model-licences.example.json`, format
`tico-console-model-licences/1`); enabled remote providers' cached licence field shown
separately as the provider's statement; the console does not fetch or interpret licence terms
and nothing is legal advice; no network request is made to build it. **Boundary proof**
(`egress.py`, `boundary.py`, `GET /api/boundary`, screen `#/boundary`, `POST
/api/boundary/acceptance`): append-only local egress log `console/data/egress-log.jsonl` records
one line per actual outbound request attempt the console itself makes (host, path with query and
fragment stripped, purpose, method, outcome, HTTP status — never tokens, headers, prompt content
or response bodies), grouped by destination with first/last times; plain statements of what
leaves the machine and what never does; the no-network acceptance run requires zero enabled
providers (else `409 providers_enabled`), compares egress log entries before and after and stores
`no_network: {providers_enabled, providers_configured, outbound_requests, verified, …}` in
`acceptance.json`.

## Status

- **Built and tested (v1.0.2):** 698 tests collected (697 pass on the win32 host and one POSIX-only
  test is skipped). All fourteen screens remain; v1.0.2 adds the **Model licence ledger**
  (`#/ledger`) and **Boundary proof** (`#/boundary`) screens and the **Download proof pack (HTML)**
  button on Deployment (three local-only records features: printable proof pack with tag-verify
  steps, local model licence inventory with owner-recorded commercial-use flag, append-only
  egress log with a no-network acceptance run); v1.0.1 adds the **Local runtime — start / stop**
  card on Home (owner-configured `runtime-control.json`, no command from the browser, stop only
  the process this console started), the read-only **OS security updates** check on Machine check,
  in the watch and in the check and deployment records (never installs, no admin rights, never
  reboots; unavailable is never shown as zero), and Home carries the **security & model watch**
  panel (status, **Check now**, per-check cards with "It is:" / "It is not:", and local
  notifications with timestamps). v1.0.0 adds the watch module, the offline machine-bound licence
  (`licensing.py`, `licence_tool.py`, the licence page `/licence`), the self-contained package copy
  (`package` block instead of plan/renewal), the `/api/home` + `/api/watch` + `/api/watch/check`
  routes, `/api/licence` + `/api/licence/check`, and the retired-split notes. Earlier lines remain: keyed authentication of check/deployment records +
  verify path + tamper detection (4, 6), the `--recheck` command with a deployment-record section
  (6), BM25 + phrase-boost retrieval with configurable limits, the minimum-score no-support gate
  and UNGROUNDED/marker-only marking (9, 11, 6), the container image and container-scope detection,
  honest runtime detection from owner-supplied `probe.json` entries, and owner-configured model
  providers (disabled by default) with read-only HTTPS catalog caching, runtime bearer tokens that
  are never returned, the Models page remote-catalog section, and the Settings — providers screen.
  Every screen states its data source.
- **Not built / not part of the software:** public-key signatures over records (records carry keyed
  HMAC-SHA256 only; the pure-stdlib Ed25519 in `licensing.py` verifies licence files), proving who
  made a record or that its facts are true (a matching tag only proves the record key was used),
  legal advice on model licences (the ledger records local notes only), starting a
  runtime without an owner-configured start command or stopping a runtime the console did not
  start, installing operating-system updates (the console only checks and shows the admin
  commands), model download (remote catalog entries are informational only; watch suggestions
  download nothing), fine-tuning (hand-off only),
  capacity scheduling and a team console, provider account changes (the console only makes
  read-only GETs to the provider's own API). There is no paid feed, no plan tiers, no subscription
  and no Tico server dependency; the only licence check is the offline machine-bound one in
  `licensing.py`; the watch runs inside the console process (no separate daemon or service). The
  fixture mode shows placeholder content and labels it SAMPLE.
- **No outbound request by default:** the server binds `127.0.0.1` unless `--host 0.0.0.0` is passed
  for a container, answers GET/HEAD plus POST on the eleven API POST routes, and sends
  `Content-Security-Policy: default-src 'self'; connect-src 'self'` so the browser UI can only call
  the local server. Two modules may open a connection: `runtime.py` only to loopback hosts, and
  `providers.py` only to an owner-enabled remote catalog provider from `console/data/providers.json`
  (HTTPS only, read-only GET, short timeout, proxies disabled, redirects refused, token read at
  request time and never returned). The watch reaches the network only through
  `providers.fetch_provider_json` and only when a provider is enabled; with no provider enabled no
  outbound request is made and every other module is guarded by a test to import no network client.

## Run

Needs Python 3.10+ (tested on 3.14). No third-party packages, no network access, nothing to install.

```
cd console/core
python -m tico_console
```

It prints the URL and opens your default browser on `http://127.0.0.1:8788/`.

Starting the server from the command line also starts the in-process security & model watch (one
check at startup, then one per interval from `console/data/watch.json`; default 60 minutes).

| Flag | Meaning |
|---|---|
| `--port N` | Port on 127.0.0.1 (default 8788; `0` picks a free port) |
| `--host ADDR` | Bind address: `127.0.0.1` (default) or `0.0.0.0` (container only — publish the port to the host loopback address `127.0.0.1`) |
| `--data-dir PATH` | Local data directory (default `console/data`; also `$TICO_CONSOLE_DATA_DIR`) |
| `--recheck` | Re-verify size and SHA-256 of every pinned model file, write `recheck.json` into the data directory, print a summary and exit (0 all match, 1 changed/missing, 2 no pins). No server is started. |
| `--verify-record FILE` | Recompute the HMAC-SHA256 tag of a saved check/deployment record JSON file and report match/mismatch/unauthenticated (exit 0 match, 1 unauthenticated, 2 mismatch or unreadable). No server is started. |
| `--no-open` | Do not open a browser |
| `--verbose` | Log every request |
| `--version` | Print the version |

The console does not load `.env` files; `console/.env.example` is a placeholder-only template for
the shell or launcher (variables read: `TICO_CONSOLE_DATA_DIR`, `TICO_CONSOLE_RECORD_KEY`,
`TICO_CONSOLE_SCOPE`, plus the inherited `PATH` / `PATHEXT` used only when
`console/data/probe.json` is present, and optionally a provider token variable named by
`auth.token_env` in `console/data/providers.json`; the template shows
`EXAMPLE_PROVIDER_TOKEN` as a placeholder).

Stop it with Ctrl+C. By default it binds `127.0.0.1` only — it is not reachable from other
machines. `--host 0.0.0.0` is an explicit container-only opt-in; the host side must still publish
the port on `127.0.0.1` only, and the runtime loopback rule is unchanged.

## Local data directory (never committed)

`console/data/` is git-ignored (`.gitignore`: `data/`) and is never committed or pushed. The
console reads it when `catalogue.json` exists there; otherwise it uses the labelled fixture.

```
console/data/
  catalogue.json     model catalogue (what models exist, licence, file, fit specs)
  pins.json          expected-hash pins (the SHA-256 each file must have)
  models/<file>      the model files the catalogue points at
  watch.json         optional security & model watch config (enabled, interval_minutes; default 60)
  advisories.json    optional owner-supplied advisory list (owner ids; repository ships none)
  watch-result.json  written by the watch: latest result, notifications and source snapshots with timestamps
  runtime.json       optional runtime endpoint + model id (loopback only; default: none)
  runtime-control.json optional owner start/stop config for the runtime (start.command, start.args, start.cwd, stop_timeout_s, managed_by)
  runtime-process.json written by the console when it starts the runtime: PID + process-identity token (never the command)
  runtime-process.log  appended output of a runtime the console started
  probe.json         optional owner-supplied runtime-detection entries (label + executable)
  providers.json     optional owner-configured model providers (every provider disabled by default)
  provider-cache.json cached remote catalog lists + fetch times (written by provider refresh)
  model-licences.json optional owner-recorded model licence terms + commercial-use flag (see model-licences.example.json)
  egress-log.jsonl   append-only log of outbound request attempts the console itself made (host, path, purpose, outcome; never tokens or content)
  licence.json       signed offline licence for this machine (Ed25519; verified on start and on check)
  volume-id          only when binding falls back to a data-volume identity (weaker binding)
  record-key.txt     optional owner-held key for keyed authentication (HMAC-SHA256)
  docsearch.json     optional retrieval limits (top_k, bm25_k1, bm25_b, phrase_boost, min_score, chunk_chars, max_file_bytes, max_files)
  recheck.json       written by `--recheck`: run time and per-model result
  docs/              optional folder of text files to index (Document search)
  index.json         written by Document search when you index a folder
  benchmark.json     written by Speed measurement when a benchmark runs
  acceptance.json    written by the Acceptance test when it runs
```

### Keyed authentication — `record-key.txt` / `$TICO_CONSOLE_RECORD_KEY`

The console implements Ed25519 in pure Python for **licence files** only (`licensing.py`); check
and deployment records carry **keyed authentication (HMAC-SHA256), not a public signature**:

- Put the owner-held key in the environment variable `TICO_CONSOLE_RECORD_KEY` (checked first) or
  on the first non-empty line of the git-ignored `console/data/record-key.txt`. Minimum 8
  characters. The key is never read from the repository and is **never printed or written into a
  record, log or capture** — records show only the key source (`environment` / `file`).
- With a key, the `authentication` block holds the HMAC-SHA256 tag over the canonical JSON of the
  record content (every field except `authentication`; sorted keys; whole-number floats written as
  integers so a browser JSON round-trip does not break the tag).
- Without a usable key, records stay **`UNAUTHENTICATED`** and the block says why.
- Verify with **Verify tag** on the Check record or Deployment record screen, `POST
  /api/verify-record`, or `python -m tico_console --verify-record FILE`. A hand-edited record
  reports `mismatch`.
- **Anyone holding the key can produce a valid tag.** A matching tag proves the record was made by
  someone with the key; it does not identify who. Fixture records are always sample-`UNAUTHENTICATED`.

### `--recheck` — re-verify every pinned model file

`python -m tico_console --recheck` re-reads every model id in `pins.json`, in sorted order, and
recomputes size and streamed SHA-256 of the file on disk. Each entry is `match`, `changed` (with a
reason naming the size and/or hash mismatch) or `missing` — nothing is skipped. The report is
written to `console/data/recheck.json` with a real local timestamp and per-model results; a short
summary is printed. Exit code 0 when every pinned file matches, 1 when any failed, 2 when there are
no pins. The deployment record includes a `recheck` section showing the latest report (`NOT RUN`
until the command has been run). The security & model watch runs the same re-check on its schedule
inside the console process; there is no separate daemon or service.

### `docsearch.json` (optional — retrieval limits)

Written in `console/data/docsearch.json`; every key is optional, unknown keys are ignored with a
warning and invalid values fall back to the default with a warning (surfaced on the Document
search screen):

| Key | Default | Range | Meaning |
|---|---|---|---|
| `top_k` | `4` | 1–20 | maximum chunks sent with a question |
| `bm25_k1` | `1.5` | 0–5 | BM25 term-frequency saturation |
| `bm25_b` | `0.75` | 0–1 | BM25 length normalisation |
| `phrase_boost` | `0.5` | 0–5 | multiplier bonus for adjacent query-word pairs |
| `min_score` | `0.15` | 0–10 | minimum chunk score; below it → “No supporting passage was found” |
| `chunk_chars` | `900` | 40–20,000 | maximum characters per chunk (applied at index time) |
| `max_file_bytes` | `2097152` | 1 KB–100 MB | files larger than this are skipped at index time |
| `max_files` | `500` | 1–100,000 | files inspected at index time; remainder skipped with a reason |

### `runtime.json` (optional — loopback only)

The console ships no runtime. Point it at a runtime listening on this machine, and optionally let
the console start and stop that runtime from an owner-configured start command (see
`runtime-control.json` below):

```json
{
  "base_url": "http://127.0.0.1:11434",
  "model": "local-runtime-model",
  "timeout_s": 120
}
```

- `base_url` is required and must be `http` or `https` with a host in `127.0.0.1`, `::1` or
  `localhost`. Any other host, a user-info, query or fragment is **refused outright** with
  `"No runtime configured — Refused: …"` before any connection is opened. No proxy, no redirects,
  no API key is sent.
- `model` is the model id the runtime expects (passed through as-is).
- `timeout_s` is optional, 1–600, default 120.
- When `runtime.json` is absent, invalid, disabled or refused, every runtime screen shows
  **“No runtime configured”** with the reason, and no runtime job can start.

### `runtime-control.json` (optional — start/stop the runtime from the console)

The console never accepts a start command, argument or path from the browser. To offer **Start
runtime** and **Stop runtime** on Home, the owner writes the git-ignored
`console/data/runtime-control.json` (copy `console/runtime-control.example.json` — placeholders
only):

```json
{
  "version": 1,
  "managed_by": "Customer IT system service (optional note)",
  "start": {
    "command": "your-runtime-executable",
    "args": ["--host", "127.0.0.1", "--port", "11434"],
    "cwd": "optional working directory"
  },
  "stop_timeout_s": 15
}
```

- `start.command` is required for the controls to appear; `start.args` is a list of at most 64
  strings; `start.cwd` is optional; `stop_timeout_s` is 1–300 seconds (default 15). A missing,
  invalid or oversized file means **no controls**: the card shows state and the plain reason, and
  `POST /api/runtime/start` answers `409 not_configured` (or `409 control_config_error`) without
  echoing the file's values. `managed_by` is an optional note shown when the runtime is managed
  outside the console.
- **No start command configured** (file absent, or only `managed_by` present — for example a
  system service installed by customer IT): Home shows whether the runtime is running or stopped,
  says how it is managed, and offers **no Start/Stop buttons**.
- **Start** runs `start.command` with `start.args` and `start.cwd` using `shell=False`, records
  the PID and a process-identity token (win32: process creation time; POSIX: `/proc/<pid>/stat`
  start time) in `console/data/runtime-process.json`, and appends the runtime's stdout/stderr to
  `console/data/runtime-process.log`. It refuses (`409 already_running`) when tracked or when the
  configured loopback endpoint is already answering — the console never starts a second runtime
  and never touches a runtime it did not start. The API payload never contains the command,
  arguments or working directory, and the request body is ignored.
- **Stop** acts only on the process recorded in `runtime-process.json` whose identity token still
  matches the live process (a reused PID or a process the console did not start is refused with
  `409 not_tracked` and nothing is stopped). It asks the process to stop once (SIGTERM on POSIX,
  console break on win32), waits up to `stop_timeout_s`, then forces termination; if the process
  is still alive it answers `500 stop_failed` and keeps the record. A runtime started by a system
  service or by hand has no matching record and can never be stopped from here.
- **State** comes from two read-only facts: the loopback endpoint probe (`runtime.json`) and the
  identity-matched tracked process. The runtime endpoint rules in `runtime.json` are unchanged
  (loopback only).

### OS security updates — check only (no config file)

The console checks whether the host has pending operating-system security updates and **never
installs them**: it never runs an install command, never asks for administrator rights and never
reboots.

- **Read-only queries** (fixed argv, `shell=False`, 15 s timeout, one query cached for 5 minutes):
  - Linux: `apt-get -s -o Debug::NoLocking=1 upgrade` (counts `Inst …` lines whose candidate comes
    from a `-security` pocket), `dnf -C -q check-update --security` (exit 100 rows) / `yum` the
    same, or `zypper --non-interactive --no-refresh list-patches --category security`. The first
    manager found on `PATH` in that order is used.
  - Windows: a read-only query of the local update cache via the update-session COM object with
    `Online = $false` (no network search). No completed local scan → `unavailable`, never zero.
- **States:** `pending` (`N security updates pending`, up to ten package names, plus the exact
  administrator list and install commands as text), `none` (`No security updates pending`),
  `unavailable` (`count: null` and a plain reason: no supported manager, query failed or timed out,
  no completed local update scan, or the query could not be read) and `unsupported` (other
  operating systems). `unavailable` is **never** reported as zero.
- **Where it appears:** the Machine check card (summary, state, source/reason, pending package
  names, the admin list and install commands and the read-only note), the check record and the
  deployment record (`os_updates` — evidence of the machine's condition at the time), and the
  watch as its sixth check **OS security updates** (pending → WARNING, none → OK, unavailable →
  UNAVAILABLE, unsupported → OFF). The administrator commands are shown to the owner to run
  themselves; the console does not execute them. They are also recorded in `os_updates`.
- **Honest limits:** this only reports what the host's own package manager or update cache says.
  It is not a vulnerability scan, it does not fetch advisories, and a host with no supported
  package manager or no completed update scan shows `UNAVAILABLE` with the reason. On a host
  running as a user without the rights to read the update cache the answer is `unavailable`.

**Single switch to remove the feature:** `RUNTIME_FEATURE = True` at the top of
`tico_console/runtime.py`. Set it to `False` (or delete `runtime.py`, `runtime_jobs.py`,
`docsearch.py` and the four runtime screens) and runtime configuration is ignored end-to-end: the
chip reads “No runtime configured”, the screens show the same note, and the runtime POST routes
answer `409 no_runtime`. The v0.3 screens (plus keyed authentication, `--recheck` and
`--verify-record`) keep working unchanged.

### `probe.json` (optional — owner-supplied runtime detection)

The console ships no runtime names and makes **no runtime claim** by default: with no
`console/data/probe.json`, the snapshot, the Machine check Runtimes row and every record say
`Runtime detection is not configured in this build — the console uses the runtime named in
console/data/runtime.json.` To have the console check for runtimes the owner cares about, list a
label and an executable name per entry in the git-ignored `console/data/probe.json`:

```json
{
  "runtimes": [
    { "label": "Your Runtime Label", "executable": "your-runtime-executable" },
    { "label": "Another Label", "executable": "another-executable" }
  ]
}
```

A top-level list of the same entry objects is also accepted. Each `executable` is looked up on
`PATH` (win32 hosts try the `PATHEXT` extensions); entries are reported as `label: found` /
`label: not found`, and in records as
`runtime_detection: {configured, status, reason, entries: [{label, executable, found}], message}`.
Missing, unreadable, empty, oversized (> 64 KB), non-UTF-8, malformed, empty-list or invalid
entries all fall back to the unconfigured wording with a short reason — never a found/not-found
claim. Names stay in the owner's data directory and are never part of the repository.

### `providers.json` (optional — owner-configured model providers)

The console ships no provider and makes **no outbound request** until an owner enables one.
Providers are configured only in the git-ignored `console/data/providers.json`; copy
`console/providers.example.json` (placeholders only, all disabled) as a starting point:

```json
{
  "version": 1,
  "providers": [
    {
      "label": "Example Remote Catalog",
      "kind": "remote_catalog",
      "base_url": "https://catalog.example.invalid",
      "models_path": "/v1/models",
      "timeout_s": 6,
      "auth": { "type": "bearer", "token_env": "EXAMPLE_PROVIDER_TOKEN" },
      "enabled": false
    },
    {
      "label": "Example Local Runtime",
      "kind": "local_runtime",
      "base_url": "http://127.0.0.1:8788",
      "auth": { "type": "none" },
      "enabled": false
    }
  ]
}
```

A top-level list of entries is also accepted. Per entry:

| Field | Meaning |
|---|---|
| `label` | Owner-chosen name shown in the UI; must be unique. A duplicate later entry is skipped with a config error. |
| `kind` | `remote_catalog` (fetched over HTTPS) or `local_runtime` (listed as a local provider; **no network request** is ever made for it — the local model list comes from `catalogue.json`). |
| `base_url` | Required for `remote_catalog` and must be `https://` with no user-info, query or fragment. For `local_runtime` it may be empty, loopback `http://` (`127.0.0.1`, `::1`, `localhost`) or `https://`. |
| `models_path` | Remote catalogs only, default `/v1/models`; must start with a single `/`, contain no scheme and stay on the provider host. |
| `timeout_s` | Remote catalogs only, 1–20 s, default 6. Applied to the catalog fetch. |
| `auth` | `{"type": "none"}` or bearer: `{"type": "bearer", "token_env": "NAME"}` or `{"type": "bearer", "token_file": "/absolute/path"}` (a relative `token_file` resolves inside the data directory; environment wins when both are set). Bearer requires at least one source. |
| `enabled` | `true` or `false`; **default `false`**. Disabled providers are never fetched. |

Invalid entries are skipped and listed in `config_errors`; one bad entry or a malformed file never
breaks the Models page or the local model list. When an enabled remote provider is refreshed, the
console sends **one read-only `GET`** to `<base_url><models_path>` (HTTPS only, proxies disabled,
redirects refused, response limited to 2 MB and 200 models) with `Accept: application/json` and,
when a token is configured, `Authorization: Bearer <token>`. The list is written to
`console/data/provider-cache.json` with `fetched_at`; a failed refresh keeps the previous last-good
list and fetch time and stores the error state (`unreachable`, `timeout`, `rate_limited`,
`auth_error`, `malformed`, `http_error`, `redirect`, `token_missing`, `config_error`). The console
works offline: `/api/catalog` serves the cache and the UI shows the list with its age. The token is
read at request time, never cached, never returned in any payload or error message (messages are
redacted), and is used only for read-only catalog requests to that provider's own API. Remote
catalog entries are informational only — selecting one downloads nothing and the console keeps
using the model named in `runtime.json`. No provider is created, changed or deleted on the provider
account side. Cached model entries carry `licence`, `created_at`, `last_modified`, `size_bytes` and
`size_gb` when the catalog provides them. When a provider is enabled the security & model watch
uses it for the source-status check (`fetch_provider_json`: one read-only same-host HTTPS GET to a
path that starts with a single `/` and has no query, fragment or backslash — `404` is reported as
not found, errors are redacted, redirects/proxies/size cap/timeout rules are the same as above)
and for the newer-model suggestion check; with no provider enabled both checks are off.

### `watch.json` and `advisories.json` (optional — security & model watch)

`console/data/watch.json`:

```json
{ "version": 1, "enabled": true, "interval_minutes": 60 }
```

`interval_minutes` is 1–1440 (default 60); `enabled` defaults to true. A missing or invalid file
falls back to the defaults with a warning shown on Home; edits are re-read while the scheduler
waits. The scheduler runs inside the console process (started by the CLI, not a separate service);
**Check now** on Home runs a check immediately and writes the result to
`console/data/watch-result.json`.

`console/data/advisories.json` (owner-supplied; the repository ships no advisory ids):

```json
{
  "advisories": [
    {
      "id": "ADVISORY-ID-PLACEHOLDER",
      "runtime": "Your Runtime Label",
      "affected_versions": ">=1.0.0 <1.2.0",
      "severity": "high",
      "summary": "What the advisory says",
      "fixed_in": "1.2.0"
    }
  ]
}
```

A top-level list is also accepted. Each entry needs `id` and `runtime`; `affected_versions`
defaults to `*` and accepts space/comma-separated comparators `< <= > >= == != =`; `severity`
`high`/`critical` shows PROBLEM, any other value shows WARNING; `summary` and `fixed_in` are
optional; invalid entries are skipped and counted. No file → the advisories check says **No
advisory list configured** and compares nothing. Runtime names come from `probe.json` and versions
from `<executable> --version` (`shell=False`, 3 s timeout); an unreadable version or a runtime not
found on PATH is reported honestly.

**What the six checks are — and are not.** (1) *Model file integrity* compares size and streamed
SHA-256 of pinned files with `pins.json` (not a malware scan). (2) *Load safety* reads the file
header only: GGUF is weights-only; pickle, PE/ELF executables are formats that can execute code;
ZIP and unknown formats are flagged (not a malware scan, not proof the file is safe). (3) *Runtime
advisories* compares this machine's runtimes with the owner-supplied list (not a live vulnerability
database; no advisory data is fetched). (4) *Model source status* — only with an enabled
`remote_catalog` provider — fetches the catalogue model's `source` page (one read-only same-host
HTTPS GET) and reports whether it exists and whether licence or revision changed since the last
look (not a legal review; downloads nothing). (5) *Model suggestions* — only with an enabled
provider — lists up to five newer non-private ungated entries whose size fits GPU memory or RAM
and free disk, each with a plain reason (not a download, not an install, not a recommendation; the
console keeps using the model in `runtime.json`). The suggestions baseline date is the current
catalogue model's `released_at`, else the source snapshot's `last_modified`, else the catalog entry
for the current model; with no baseline date the check says so. (6) *OS security updates* is a
read-only query of the host's package manager or local update cache (never installs, no admin
rights, never reboots); pending updates are WARNING, unavailable is UNAVAILABLE with a reason and
`count: null` (never zero), unsupported is OFF.

**Results.** Every run writes `console/data/watch-result.json` (per-check state, summary, items,
timestamp, next check, source snapshots and notifications). Home shows one notification per check
plus one for the network state; repeat runs update it in place and keep `first_seen_at`; older
notifications are retained up to 100. Results stay on this machine — nothing is sent anywhere (no
email, webhook or push).

### `model-licences.json` (optional — owner-recorded model licence ledger)

The console does not fetch, read or interpret licence terms and nothing in the ledger is legal
advice. The owner records what the licence is and whether it restricts commercial use in the
git-ignored `console/data/model-licences.json` (copy `console/model-licences.example.json` —
placeholders only; format `tico-console-model-licences/1`):

```json
{
  "version": 1,
  "models": {
    "local-demo-7b": {
      "licence_name": "Your licence name",
      "terms": "Your note or the terms text as you recorded it",
      "restricts_commercial_use": false
    }
  }
}
```

`restricts_commercial_use` is `true`, `false` or `null` (not recorded); any other value is treated
as not recorded and reported. Models without an entry show the `catalogue.json` licence fields
and the flag **Not recorded**. The ledger (`GET /api/licence-ledger`, screen `#/ledger`) hashes
each model file on disk live (SHA-256 and size, compared with `pins.json`), detects the format,
shows where the model came from, and shows the file's modification time as **Added** (labelled as
the file modification time on this disk — the console keeps no separate added-date). Enabled
remote providers' cached licence field is shown in a separate section labelled **Provider's
statement — not checked by this console**. No network request is made to build the ledger.

### `egress-log.jsonl` (written by the console — outbound request log)

Append-only local log of every outbound request attempt the console itself makes (provider
catalog refresh, watch source check, watch suggestions). One JSON object per line: `time`,
`scheme`, `host`, `path` (query string and fragment stripped), `purpose`, `provider`, `method`,
`outcome`, `http_status`. It never contains bearer tokens, request headers, prompt content or
response bodies. `GET /api/boundary` reads the log (malformed lines are counted), groups entries
by destination and lists the most recent 50. `POST /api/boundary/acceptance` runs the
three-question acceptance test only when every provider in `providers.json` is disabled, compares
the log entry count before and after, and records `no_network` in `acceptance.json` (`verified`
is true only when no entry was added). Deleting the file resets the log; it is never sent
anywhere.

### `catalogue.json`

```json
{
  "version": 1,
  "models": [
    {
      "id": "local-demo-7b",
      "name": "Local Demo 7B",
      "quant": "Q4_K_M",
      "size_gb": 2.0,
      "params_b": 7.0,
      "active_b": 7.0,
      "architecture": "dense",
      "fit_mode": "gpu_only",
      "kv_gb_per_1k": 0.05,
      "licence": "MIT",
      "licence_note": "Your own note about the licence",
      "file": "models/local-demo-7b.gguf",
      "needs": ["chat", "documents"],
      "ref_decode_tps": 60.0,
      "ref_vram_gb": 12.0,
      "released_at": "2026-01-15T00:00:00Z",
      "source": {
        "provider": "Example Remote Catalog",
        "path": "/api/models/local-demo-7b",
        "model_id": "local-demo-7b"
      }
    }
  ]
}
```

Required per model: `id`, `name`. Everything else has a safe default; `file` defaults to
`models/<id>.gguf` and may be relative to the data directory or absolute. `fit_mode` is one of
`gpu_only`, `offload_ok`, `stream_ok`. Optional `released_at` (ISO date) is the baseline for the
watch's newer-model suggestions. Optional `source` (`provider`, `path`, optional `model_id`
defaulting to the model `id`) names an enabled `remote_catalog` provider's page that the watch
source-status check reads; the `provider` label must match a provider entry in `providers.json`.

### `pins.json`

```json
{
  "version": 1,
  "pins": {
    "local-demo-7b": { "sha256": "<64 hex characters>", "size_bytes": 16777216 }
  }
}
```

Keyed by model `id`. `size_bytes` is optional; when present it must match too. A model with no pin
is refused.

### `feed.json` (no longer read)

v1.0.0 removes the feed and any dependency on a Tico server. Home shows local status, the security
& model watch panel and local notifications from `console/data/watch-result.json`; a leftover
`feed.json` in the data directory is ignored.

### How verification works

1. **Locate** the file: the catalogue `file` path, or the path the user types on the Install
   screen (relative paths resolve inside the data directory; absolute paths are allowed).
2. **Read** the actual file: size in bytes, streamed SHA-256, and a 16-byte header sniff. Only
   files starting with the `GGUF` magic are accepted; ZIP, pickle/`.bin`, PE and ELF headers are
   refused.
3. **Compare** with the pin: size (when pinned) and SHA-256 must match.
4. **Result:** `verified` only when the file exists, the format is GGUF, a pin exists, and both
   size and hash match. Otherwise the record says plainly why it was refused, and
   `install_allowed` / `deployment.blocked` follow.
5. **Install never downloads anything.** The Install screen verifies the file you point at and
   states the result on screen. The deployment record is built only from a verified file: real
   computed hash, real verification timestamp and this machine's probe. It is **unsigned in the
   public-key sense** (records carry no public signature; the Ed25519 key in `licensing.py` verifies
   licence files only) and carries keyed authentication (HMAC-SHA256) when a record key is
   configured — not a public signature; anyone holding the key can produce a valid tag. Without a
   key it stays `UNAUTHENTICATED`.

## The fourteen screens

| # | Screen | Route | Data source shown on screen |
|---|---|---|---|
| 1 | Machine check | `#/check` | **Live probe** of this machine (read-only, real facts) |
| 2 | What you need (chat · documents/CSV · fine-tune hand-off) | `#/need` | **Static console options** (product copy) |
| 3 | Choose a model — context slider, fit for this machine | `#/models` | **Local data** catalogue + **live** machine fit estimate (or **synthetic fixture**) |
| 4 | Check record — computed from the actual file; keyed authentication panel (Verify tag / Save JSON) | `#/check-record` | **Local data** real file verification (or **synthetic fixture**) |
| 5 | Install & wire — verify a pointed file; refuses mismatch | `#/install` | **Local data** file verification; nothing downloaded (or **fixture simulation**) |
| 6 | Deployment record — real hash/time/machine, latest re-check, measured + acceptance results, keyed authentication panel | `#/deployment` | **Local data** verified state + recorded results (or **synthetic fixture**) |
| 7 | Home — local status, security & model watch (Check now, per-check is/is-not cards) and local notifications from the latest watch result | `#/home` | **Local data** watch result / explicit “No watch result yet” state (or **synthetic fixture**) |
| 8 | Chat — streamed answers from the configured loopback runtime | `#/chat` | **Local data** runtime + verified model record (or **synthetic fixture**) |
| 9 | Document search — BM25 + phrase-boost retrieval with configured limits, no-support gate, citations and UNGROUNDED marking | `#/documents` | **Local data** index built from the folder you point at (or **synthetic fixture**) |
| 10 | Speed measurement — 3-run fixed benchmark, real timings | `#/benchmark` | **Local data** measured timings from real requests (or **synthetic fixture**) |
| 11 | Acceptance test — three questions, UNGROUNDED and no-support marking, recorded into the deployment record | `#/acceptance` | **Local data** recorded answers + timings (or **synthetic fixture**) |
| 12 | Settings — providers — owner-configured providers, auth source (never the token), cached catalog age and refresh | `#/settings` | **Local data** `console/data/providers.json` + `provider-cache.json` (or **synthetic fixture** notice) |
| 13 | Model licence ledger — every known model file: size, SHA-256, format, source, added-at, locally recorded licence and commercial-use flag; provider-reported licences labelled as the provider's statement | `#/ledger` | **Local data** catalogue/pins/model files + `model-licences.json` (or **synthetic fixture**) |
| 14 | Boundary proof — every outbound destination contacted, what never leaves the machine, the append-only egress log, and the no-network acceptance run | `#/boundary` | **Local data** `egress-log.jsonl` + `providers.json` (or **synthetic fixture**) |

The Models screen also shows a **Remote catalogs** section below the local model list. It lists
enabled remote providers with their state, cached list age and a **Refresh catalogs** button, and
remote entries marked *Remote catalog — not fitted to this machine* with no install action; the
**Local models** list above it is unchanged.

Every screen has a data-source banner (LIVE PROBE / STATIC OPTIONS / REAL LOCAL DATA / SYNTHETIC
FIXTURE) filled from the API payload; the topbar carries a persistent source chip and a runtime
chip (**Runtime · host · model** when configured, **No runtime configured** otherwise). Fixture
screens always read `SAMPLE DATA — synthetic fixture…`. The sidebar shows whether the console is
in local-data mode or synthetic-fixture mode. The user's choices (need, model, context length,
pointed file, “verified”) are kept in browser `localStorage` only; chat history lives in page
memory only and is never written anywhere.

## Local runtime contract (Chat · Document search · Speed measurement · Acceptance test)

- **Transport:** `POST {base_url}/v1/chat/completions` with `{"model": <runtime model>, "messages":
  [...], "max_tokens": N, "stream": true, "stream_options": {"include_usage": true}}`.
  `include_usage` is sent because some chat-completions servers omit token usage from a streamed
  answer unless asked. Server-Sent Events `data: {"choices":[{"delta": {"content": "…"}}]}` are
  forwarded to the browser as NDJSON lines; a plain JSON completion is accepted as a fallback. A
  `usage` object (`prompt_tokens`, `completion_tokens`, `total_tokens`) is read from the final
  chunk or from a usage-only final chunk with an empty `choices` list; when the runtime reports
  none, no tokens/sec figure is shown and the measurement label says "timings only".
- **No retries, no telemetry, no API key.** A failed request is reported once and recorded. A
  redirect is refused. Proxies are disabled.
- **Refusal order (all runtime jobs):** runtime configured → model verified → index present (docs
  jobs) → request validation. HTTP status: `409` for `no_runtime` / `not_verified` / `no_index` /
  `fixture_mode`, `400` for `bad_request`, `502` for `runtime_error`, `500` for `storage_error`.
- **Chat** (`#/chat`): question ≤ 2,000 characters, last 16 turns sent as history; the answer
  streams into the page with TTFT, total time, decode t/s and token counts from the runtime's
  usage report. The side card shows the verified model record (file, SHA-256, verified time) the
  conversation is tied to.
- **Document search** (`#/documents`): indexes a folder read-only — `.txt .md .markdown .rst
  .csv .tsv .json .log`, UTF-8 text only; per-file size, file count and chunk size come from
  `docsearch.json` (defaults 2 MB per file, 500 files, chunks of ≤ 900 characters on line
  boundaries). Binary formats, unknown extensions, empty files, NUL bytes, non-UTF-8 and symlinks
  are skipped and listed with the reason. Retrieval is **BM25 + phrase boost**: per unique query
  term, `(idf / idf_max) · tf / (tf + k1 · (1 − b + b · dl / avgdl))` averaged over the unique
  query terms, multiplied by `1 + phrase_boost · fraction of adjacent query-word pairs found next
  to each other in the chunk`. The normalized score is in `[0, 1 + phrase_boost]`; the default
  `min_score` is `0.15`. Chunks below the threshold are filtered out; when the best chunk is below
  it the answer is **“No supporting passage was found — the best chunk score (X) is below the
  minimum (Y). Nothing was sent to the runtime.”** and no runtime call is made. Otherwise the top
  `top_k` chunks are sent with the question, and the screen lists each with file, line range,
  score and whether the answer cited it. An answer containing no `[n]` marker for a sent chunk is
  marked **UNGROUNDED** (amber notice) and the hint says so. An answer that cites a chunk but has
  fewer than **3 words of prose** (`MIN_ANSWER_WORDS`) left after every `[n]` marker is stripped —
  for example a bare `[1]` — is not grounded: it is marked **marker only — no answer text** in
  amber and the citations are still listed. The console checks for prose plus a citation, not
  whether the cited passage really supports the answer.
- **Speed measurement** (`#/benchmark`): one fixed prompt, 3 runs, ≤ 64 tokens each. Decode t/s =
  completion tokens / (total time − time to first token); timings are measured with a monotonic
  clock around real requests. The request asks for usage in the stream; when the runtime still
  reports no token counts, the result is labelled “timings only — the runtime did not report token
  counts” and no tokens/sec figure is shown. A result is labelled “Measured on this machine” only
  after the run completed; results are saved to `console/data/benchmark.json` per model.
- **Acceptance test** (`#/acceptance`): exactly three questions (≤ 500 characters each). Each is
  asked once; answers, cited chunks, cited markers, `grounded`, `marker_only`, `answer_status`,
  `prose_words`, `no_support`, timings and any error per question are recorded and saved to
  `console/data/acceptance.json`. An answer that cites no retrieved chunk is recorded with
  `grounded: false`, `answer_status: "ungrounded"` and shown **UNGROUNDED**; an answer that cites a
  chunk but leaves fewer than 3 words of prose after `[n]` markers are removed is recorded with
  `grounded: false`, `marker_only: true`, `answer_status: "marker_only"` and shown **MARKER ONLY —
  no answer text** (amber, citations still listed). A question whose best chunk scores below
  `min_score` is recorded with `no_support: true` and an error explaining that nothing was sent to
  the runtime (no runtime call is made for it). The status is `recorded` only when every question
  is answered with prose that carries a citation; a marker-only, ungrounded, no-support or failed
  question keeps the test **INCOMPLETE**. The console checks for prose plus a citation, not whether
  the cited passage really supports the answer. The reviewer decision is recorded as `not_recorded`
  — the console does not judge correctness. The deployment record carries the
  grounded/marker-only/no-support fields; it is unsigned in the public-key sense and
  keyed-authenticated (HMAC-SHA256) when a record key is configured.

## What the live probe reads — and what it never does

Facts are real; OS and hardware are labelled generically with synthetic names so no third-party
brand string appears in the code, API, UI or fixtures.

| Reads | How |
|---|---|
| OS label and build | Contoso OS (`win` hosts, real release/build via stdlib `platform`) · OpenOS (`linux` hosts) |
| CPU | `Local CPU (x64)` + real logical core count (`os.cpu_count()`) |
| Physical memory | `GlobalMemoryStatusEx` · `/proc/meminfo` |
| GPU name, VRAM, driver | Generic adapter-class registry key (desc, `qwMemorySize`, driver version) · DRM sysfs VRAM total; shown as `Local GPU` with real MB and driver version |
| Disks (free / total) | `os.listdrives()` + `shutil.disk_usage` · `/` on POSIX |
| Runtimes on PATH | `runestone`, `containerkit` (presence only) |
| Elevated or not | `IsUserAnAdmin` · `geteuid() == 0` |

Never: writes files, installs anything, changes settings, opens outbound connections. (The only
network clients in the package are `runtime.py`, which only ever connects to the loopback runtime
you configured in `runtime.json`, and `providers.py`, which only reads an owner-enabled remote
catalog provider over HTTPS; the watch uses `providers.fetch_provider_json` only when such a
provider is enabled.) The server answers `GET`/`HEAD` plus `POST` on the eight API POST routes,
serves static files from `web/` behind a path-traversal guard, sends `Cache-Control: no-store` on
every response and a same-origin CSP on every response.

## Readiness rules (live, step 1)

The verdict uses the **best single GPU** (largest VRAM) and total system RAM:

| Condition | Verdict | Tier |
|---|---|---|
| ≥ 16 GB VRAM | READY | `large` — 14B–32B fully on the GPU |
| 10–16 GB VRAM | READY | `medium` — 7B–14B on the GPU; 27B–35B mixture-of-experts streamed from disk |
| 6–10 GB VRAM | READY | `small` — 4B–8B on the GPU |
| 4–6 GB VRAM | PARTIAL | `small_gpu` — 3B–8B at short context |
| < 4 GB VRAM, or no GPU, with ≥ 16 GB RAM | PARTIAL | `cpu` — small models on the CPU |
| < 4 GB VRAM, or no GPU, with < 16 GB RAM | NOT READY | `not_ready` |
| OS not Contoso OS or OpenOS | UNSUPPORTED | `unsupported` |

Every speed range on the screen is a **planning estimate for the hardware class** — the API
returns `"measured": false`.

## Model fit rules (step 3, estimate over catalogue specs)

`catalog.fit_model` is a pure function over the probed machine and a model's specs:

- budget = GPU VRAM − 1.5 GB headroom; need = model size + KV cache at the chosen context
  (2,000–32,000 tokens, default 8,000).
- **fits** — need ≤ budget. Speed is the catalogue reference t/s scaled by VRAM (0.5×–2×).
- **partial** — `offload_ok` model: only if system RAM ≥ 0.6 × model size; some layers on RAM.
- **streams** — `stream_ok` mixture-of-experts model: only if RAM ≥ 16 GB and free disk ≥ model
  size + 10 GB; expert weights read from disk.
- **won't fit** — dense models (`gpu_only`) need to fit the GPU budget; no GPU means nothing fits.

Fit rows carry `"estimated": true`; the `sample` flag follows the data source (fixture `true`,
local `false`). The install step in the real product would replace these estimates with
measurements on the machine.

## Where the data lives

- **Local data** (`localdata.py`): `console/data/catalogue.json`, `pins.json`, `models/`,
  optional `runtime.json`, `runtime-control.json`, `probe.json`, `providers.json`,
  `provider-cache.json`, `watch.json`, `advisories.json`, `watch-result.json`, `licence.json`,
  `model-licences.json`, `egress-log.jsonl`, `volume-id`, `record-key.txt`, `docsearch.json`
  and `docs/`; saved results in `index.json`,
  `benchmark.json`, `acceptance.json` and `recheck.json`; runtime control writes
  `runtime-process.json` and `runtime-process.log` when it starts the runtime. Everything in local
  mode is computed from these files. A leftover `feed.json` is ignored.
- **Licensing** (`licensing.py`, stdlib only; `licence_tool.py`, operator-only CLI): pure-Python
  Ed25519 (`ed25519_sign`, `ed25519_verify`, `issuer_key_id_for`), the embedded issuer public key
  (`ISSUER_PUBLIC_KEY`, `ISSUER_KEY_ID`), salted-hash machine fingerprint and tolerance
  (`machine_fingerprint`, `fingerprint_from_raw`, `match_fingerprint`), machine-code encode/decode
  (`TICO1-…`), licence verification (`verify_licence_file`, `build_status`) and `LicenceChecker`
  (cached; re-verifies on file mtime/size, day, version or key change). `find_issuer_private_key` /
  `assert_no_issuer_private_key` refuse to start if an issuer private key is in the data directory.
  Status payloads never include a private key or a raw hardware identifier. Web licence page:
  `web/licence.html` + `web/licence.js`.
- **Authentication and re-check modules:** `recordauth.py` (key lookup — env then data file —,
  canonical JSON, HMAC-SHA256 tag, apply/verify, never emits the key), `recheck.py` (per-pin
  size/SHA-256 re-check, report writer, summary formatter).
- **Security & model watch** (`watch.py`, stdlib only): scheduled/manual checks (including the
  sixth **OS security updates** check), advisory matching, source status, newer-model suggestions,
  `watch-result.json`, local notifications and the in-process `WatchScheduler`. It reaches the
  network only through `providers.fetch_provider_json` and only when a provider is enabled;
  `subprocess` runs `<executable> --version` with `shell=False`.
- **OS security updates** (`osupdates.py`, stdlib only): pure parsers for synthetic/real package
  manager text (apt-get simulation, dnf/yum check-update, zypper list-patches, Windows update-cache
  key=value output), the fixed-argv read-only queries (`shell=False`, 15 s timeout, 5 min cache),
  the admin list/install command text (never executed), `collect_os_updates`, `normalize_snapshot`
  and `os_updates_from_machine`. `unavailable` always carries `count: None`, never `0`.
- **Runtime start/stop** (`runtime_control.py`, stdlib only): `runtime-control.json` validation
  (never echoing values on error), process identity (win32 creation time / POSIX `/proc` start
  time), `runtime_control_payload`, `start_runtime` (`shell=False`, PID + identity recorded,
  stdout/stderr appended to `runtime-process.log`), `stop_runtime` (only the identity-matched
  process this console started; graceful ask, `stop_timeout_s`, forced termination; `409`/`500`
  refusals never touch another process).
- **Proof pack / licence ledger / boundary proof** (`proofpack.py`, `ledger.py`, `egress.py`,
  `boundary.py`; stdlib only, offline): `proofpack.py` renders the self-contained printable HTML
  report (inline `@media print` CSS, no scripts, links or external URLs, `html.escape`, the
  tag-verify steps and the plain "proves the record was made with the record key, not who made
  it" wording) and its attachment filename; `ledger.py` loads `model-licences.json`, hashes
  model files live, applies the restriction flag and labels provider statements; `egress.py`
  appends one JSON line per outbound request attempt (query/fragment stripped, never tokens,
  headers or bodies), reads and groups entries by destination and defines the boundary
  statements; `boundary.py` builds the boundary payload (log entries, enabled providers,
  `outbound_possible`, statements).
- **Local runtime modules:** `runtime.py` (config, loopback guard, transport, endpoint probe,
  removable switch), `docsearch.py` (chunking, index, BM25 + phrase-boost search, config
  validation, citations, RAG prompt), `runtime_jobs.py` (chat, documents, benchmark, acceptance,
  deployment enrichment).
- **Synthetic fixture** (`sample_data.py`), one place, clearly labelled:
  `MODELS`, `CHECK_RECORDS`, `TEST_QUESTIONS`, `INSTALL_DATA_SUMMARY`, `DEPLOYMENT`, `PACKAGE`,
  `WATCH_NOTIFICATIONS`, `HOME_SPARKLINE`, `OS_UPDATES_SAMPLE`, `LICENCE_LEDGER_SAMPLE`,
  `BOUNDARY_SAMPLE`, `CLIENT`; hashes and commits start with `sample-`. `SAMPLE_NOTICE` is sent in
  every fixture API payload.
- **Static product options** (`product.py`): the three needs and the context-length limits —
  product copy, not fixture data.

## HTTP API

| Route | Returns |
|---|---|
| `GET /api/health` | `{"ok": true, "service": "tico-console", "version": "1.0.2"}` |
| `GET /api/licence` | licence status for this machine: `licensed`, `reason_code`, `reason`, `machine_code`, `binding`, `binding_label`, `weaker_binding`, `fingerprint` (salted component hashes only), `fingerprint_hash`, `licence_file`, `licence` (customer, version line, perpetual/expiry, issue date, issuer key id — never the private key), `console_version`, `product`; always available, licensed or not |
| `POST /api/licence/check` | re-runs the licence check now (fresh fingerprint and file re-read) and returns the same status payload; always available |
| `GET /api/machine` | `{"machine": <probe snapshot>, "assessment": <verdict…>, "scope": <scope>, "data_source": "probe"}` — fresh probe each call; `machine.runtime_detection` is `{configured, status, reason, entries, message}` (unconfigured by default, owner entries from `console/data/probe.json` when supplied); `machine.os_updates` is the read-only OS security update snapshot (`state` pending/none/unavailable/unsupported, `count`, `summary`, `source`, `reason`, `packages`, `list_command`, `install_command`, `checked_at`; `count` is `null` when unavailable); `scope` is `{kind, label, in_container, reason, warning}` (`container` or `host`) |
| `GET /api/needs` | needs + context spec + package (`data_source: "local"` or `"fixture"`) |
| `GET /api/catalog?need=&context=` | catalogue with fit against this machine (`data_source`, `mode`, `counts`, `models`) plus `remote_catalogs` — a cache-backed view of enabled remote providers and their cached models (no network request; local `models` unchanged) |
| `GET /api/providers` | configured providers with `label`, `kind`, `base_url`, `models_path`, `enabled`, `auth` (`type`, `source`, `token_env`, `token_file`, `token_configured`, `message` — never the token), `status` (`disabled`/`local_runtime`/`never_fetched`/`ok`/error states), `error`, `fetched_at`, `last_attempt_at`, `age_text`, `model_count`, `models` (enabled remote only), `status_message`; plus `config_error`, `config_errors`, `cache_error`, `outbound_enabled`, `notice`; fixture mode returns an empty provider list with a local-mode notice |
| `POST /api/providers/refresh` | `{}` refreshes every enabled remote catalog provider; `{"provider": "<label>"}` refreshes one — returns the providers payload plus `remote_catalogs` and `refreshed` (`label`, `status`, `error`, `model_count`, `fetched_at`, `last_attempt_at`); unknown label → `404 unknown_provider`, disabled → `409 provider_disabled`, local runtime → `409 not_remote`, malformed provider field → `400 bad_request`, config error → `400 providers_config_error`, fixture mode → `409 fixture_mode` |
| `GET /api/check-record?model=&context=[&file=]` | local: record computed from the actual file + `authentication` block (authenticated tag or UNAUTHENTICATED with reason) + `os_updates` (read-only OS security update state at check time; missing → unavailable, `count: null`); fixture: sample record + sample UNAUTHENTICATED block (404 unknown model) |
| `GET /api/install?model=&need=&context=[&file=]` | local: file verification + steps; `awaiting_file` when no file given; fixture: sample install plan |
| `GET /api/deployment?model=&need=&context=[&file=]` | local: record from verified state + recorded runtime results + `recheck` section + `package` block + `authentication` block + `os_updates` (also in the blocked answer), or `blocked: true` with `blocked_reason` (and latest `recheck`); fixture: sample record + sample UNAUTHENTICATED block |
| `GET /api/home?model=&need=&context=` | local: local status (model on this machine, GPU memory, network checks on/off, package), the watch payload attached as `watch`, local notifications as `items` (with timestamps) and `empty_state` (`No watch result yet` / `No notifications`); fixture: synthetic Home + sample watch |
| `GET /api/watch` | local: watch config + warnings, advisories file state, latest result, notifications, `network_checks` (`on`/`off`) + message, scheduler status, notice; fixture: labelled sample watch (all checks say SAMPLE) |
| `POST /api/watch/check` | local: runs the watch now (writes `watch-result.json`) and returns the watch payload with `ran: true`, `mode: "local"`, `sample: false`; fixture: `409 fixture_mode`; write failure: `500 storage_error` |
| `GET /api/runtime` | runtime config state: `configured`, `host_label`, `runtime_model`, `runtime_notice`, `allowed_hosts` |
| `GET /api/runtime/control` | runtime control state: `state` (`running`/`stopped`), `running`, `configured`, `control_file_present`, `config_error`, `managed_by`, `manager`, `manager_note`, `runtime_configured`, `endpoint_label`, `endpoint_reachable`, `endpoint_status`, `endpoint_detail`, `process` (`pid`, `started_at`, `started_at_label`, `log_file` — only when identity-matched and alive), `can_start`, `can_stop`, `stop_timeout_s`, `process_file`, `log_file`, `loopback_only`; never the configured command, arguments or working directory; fixture mode returns a labelled fixture payload (`error_code: "fixture_mode"`) |
| `POST /api/runtime/start` | ignores the request body; starts the owner-configured command from `console/data/runtime-control.json` with `shell=False`, records PID + identity in `runtime-process.json`, returns the control payload + `started: true`, `pid`, `message`; `409 control_config_error` / `409 not_configured` / `409 runtime_not_configured` / `409 already_running` (tracked or loopback endpoint already answering), `500 start_failed` (spawn error, immediate exit; values never echoed), `500 storage_error`; fixture `409 fixture_mode` |
| `POST /api/runtime/stop` | ignores the request body; stops only the identity-matched process recorded in `runtime-process.json` — graceful ask, wait `stop_timeout_s`, then forced termination; returns the control payload + `stopped: true`, `forced`, `graceful_delivered`, `pid`, `message`; `409 not_tracked` (no record, record cleared on stale PID, or the PID now belongs to another process), `500 stop_failed` (still alive, record kept); fixture `409 fixture_mode` |
| `GET /api/chat?model=&context=[&file=]` | chat readiness: `allowed`, `refusal`, verified `record`, `host_label` |
| `GET /api/documents?model=&context=[&file=]` | index summary (`index`, `has_index`) + `search_config` + `min_answer_words` + `ask_allowed` / `ask_refusal` |
| `GET /api/benchmark?model=&context=[&file=]` | saved benchmark for the model (`measured`, `result`, `label`) + `allowed` / `refusal` |
| `GET /api/acceptance?model=&context=[&file=]` | readiness (`runtime`, `model_verified`, `index`, `ready`) + saved result |
| `POST /api/chat` | `{model, need, context, file, question, messages}` → **NDJSON stream**: `{type:"meta"}`, `{type:"delta", text}`, `{type:"done", ttft_ms, total_ms, …}` |
| `POST /api/documents/index` | `{folder}` → indexed + skipped lists with reasons, stats, saved index, `search_config` |
| `POST /api/documents/ask` | `{model, need, context, file, question}` → **NDJSON stream** with `citations`, `best_score`, `min_score` in `meta` and `grounded`, `marker_only`, `answer_status`, `cited_markers`, `prose_words`, `min_answer_words` in `done`; when the best chunk is below `min_score` → **JSON** `{ok: false, error_code: "no_support", no_support: true, error, best_score, min_score, citations: []}` and no runtime call |
| `POST /api/benchmark` | `{model, need, context, file}` → 3 real runs, medians, `measured: true`, saved to `benchmark.json` |
| `POST /api/acceptance` | `{model, need, context, file, questions:[q1,q2,q3]}` → recorded questions (incl. `grounded`, `marker_only`, `answer_status`, `prose_words`, `no_support`), `min_answer_words`, `status` `recorded` or `incomplete`, saved to `acceptance.json` |
| `POST /api/verify-record` | `{record: <check or deployment record>}` (or the record object as the body) → `{ok, status: "match" | "mismatch" | "unauthenticated", match, scheme, label, record_kind, record_id, expected_tag, computed_tag, key_source, reason}`; bad `record` field → `400 bad_request` |
| `GET /api/licence-ledger` | local: `owner_file` (`name`, `present`, `error`, `errors`, `recorded_count`, `format`, `note`), `disclaimer`, `models` (name, size, live `sha256` and pin match, format, source, added-at from the file's modification time, `licence_name`, `terms`, `restriction` / `restriction_label`, `licence_source`, `owner_recorded`), `summary`, `provider_statements` (enabled providers' cached licence fields, each labelled as the provider's statement); fixture: labelled SAMPLE ledger |
| `GET /api/boundary` | local: `log_file`, `log_present`, `total_entries`, `malformed_lines`, `destinations` (grouped by scheme + host with count, purposes, providers, first/last times, last request and outcome), `recent` (newest first, up to 50), `providers` (`configured`, `enabled`, `enabled_labels`, `remote_enabled`, `config_error`), `outbound_possible`, `statements` (`leaves`, `never_leaves`, `note`); fixture: labelled SAMPLE boundary |
| `GET /api/proof-pack?model=&need=&context=[&file=]` | `text/html; charset=utf-8` attachment (`Content-Disposition: attachment; filename="proof-pack-<model>[-<record id>].html"`): self-contained printable proof pack built from the check record and deployment record; fixture: labelled SAMPLE pack; 404 unknown model or no record |
| `POST /api/boundary/acceptance` | `{model, need, context, file, questions}` → the acceptance result with `no_network` (`requested: true`, `providers_enabled: 0`, `providers_configured`, `egress_entries_before`, `egress_entries_after`, `outbound_requests`, `verified`, `note`) saved to `acceptance.json`; any enabled provider → `409 providers_enabled`, unreadable providers file → `409 providers_config_error`; fixture `409 fixture_mode` |
| `GET /` | the app (`web/index.html`, `app.js`, `console.css`) |

All `/api/*` responses are JSON (except the proof pack HTML attachment, and `text/x-ndjson` for
the two streaming POST routes), `Cache-Control: no-store`, with the same-origin CSP header. Every
screen payload carries `data_source` (`probe` / `static` / `local` / `fixture`) and
`data_source_label`; every payload also carries `mode` (`local` or `fixture`). In fixture mode
the eleven POST routes answer with a labelled fixture payload (`error_code: "fixture_mode"`,
`configured: false`); unknown POST paths answer `404 {"error": "not_found"}`.

## Tests

```
cd console/core
python -m pytest -q
```

**698 tests** (on the win32 host 697 pass and one POSIX-only test is skipped):

- `test_egress.py` — append/read/summarise with query stripping and malformed-line counting;
  provider fetch logging without token, headers or body; token-missing and config-error paths not
  logged; `data_dir=None` no log; watch purposes; boundary payload grouping and statements;
  no-network acceptance refusing with any enabled provider or unreadable providers file,
  verifying zero outbound, saving `no_network` into `acceptance.json`, and reporting
  `verified: false` when the egress count grows.
- `test_ledger.py` — owner ledger parsing (missing/malformed/invalid entries/flag coercion), live
  hashing and pin compare, format/source/added-at fields, restriction flag labels, provider
  statements labelled as the provider's statement, legal-advice disclaimer and no-network build.
- `test_proofpack.py` — sections and escaping, inline `@media print` CSS, no scripts, links or
  external URLs, authentication explanation wording, attachment filename, blocked pack and
  labelled sample pack.
- `test_records_routes.py` — `/api/licence-ledger`, `/api/boundary`, `/api/proof-pack` and
  `POST /api/boundary/acceptance` in local and fixture mode: sample labels, attachment headers,
  hash and tags in the pack, refusal with an enabled provider, verified zero-outbound run against
  the loopback `FakeRuntime`, blocked pack, unlicensed 403.

- `test_osupdates.py` — synthetic parser text only (no real command output is committed): apt
  simulation security-pocket counting, dnf/yum check-update rows (stops at Obsoleting Packages,
  prose lines skipped), zypper security-category rows, Windows update-cache key=value output; every
  manager's pending and none state with the exact fixed argv and admin list/install commands;
  unavailable cases (no manager, non-zero exit, timeout, missing lines, zypper error, unsupported
  OS) always `count: None`, never zero; Windows cache-only query (asserts `Online = $false`,
  ProgID assembled at run time, no installer/download calls in the query), NOSCAN, non-zero result
  code, ERROR, missing count, no interpreter; 5-minute cache TTL and injected-runner bypass;
  `normalize_snapshot` / `os_updates_from_machine` fallback; `watch.check_os_updates` pending /
  none / unavailable / unsupported and the query path.

- `test_runtime_control.py` — `runtime-control.json` validation (absent, valid, managed_by-only,
  twelve invalid shapes, error text never echoes the configured command/args/cwd); payload state
  (absent, configured without leaking command, externally managed, reachable endpoint, no
  `runtime.json`, tracked process, stale PID reuse); start refusals (no config, no runtime, tracked
  alive, endpoint externally answering), success argv/record/identity, spawn failure without leak,
  immediate exit, storage error kills the child; stop refusals (no record, reused PID, stale
  record), graceful success, timeout → forced with a fake clock, force failure keeps the record,
  graceful not delivered forces immediately; server routes on local mode with a harmless loopback
  child (`sys.executable -c "import time; time.sleep(30)"`): request-body command/args/cwd ignored,
  start → control shows running/tracked → stop refuses foreign body fields and clears the record
  and the real child is gone; no control file refuses without leak; fixture payload and 409;
  unlicensed 403.

- `test_watch.py` — watch config defaults/validation/warnings, owner-supplied advisory list parsing
  (missing/invalid/oversized/empty/skipped entries), version parsing and comparator matching,
  integrity (no pins/error/recheck failure/match/changed/missing), load safety (GGUF vs pickle,
  PE/ELF, ZIP, unknown, missing, no targets), runtime version detection and every result/failure
  path (unconfigured, not found, resolver/runner errors, no version, no list, unreadable version,
  no matching runtime, out-of-range version, high/critical/low severities, skipped-entry note),
  source status (off, no targets, provider not enabled, first look, unchanged, licence/revision
  change, 404 with and without last good, errors keep last good, token redaction, runtime-model
  selection, five-target cap, worst state across targets), `provider_url`/`fetch_provider_json`
  (HTTPS same-host path rules, GET only, bearer header, 404/HTTP error/redirect/timeout/unreachable/
  read failure/oversized/malformed, token redaction, missing token makes no request), suggestion
  filters (GPU fit, RAM-only fit, exact boundary, disk short, too large, private, gated, old/no
  date/no size, current ids excluded, sorted/capped, baseline fallbacks), `run_watch` persistence,
  notification merge/first-seen/cap, corrupt result/config tolerance, write failure, integrated
  provider+source+suggestions and advisory runs, `watch_payload`/`sample_watch_payload`,
  `WatchScheduler` (startup check, redacted error, disabled, stop, config re-read) and local
  server routes (`/api/watch`, `/api/watch/check`, `/api/home`, storage error, scheduler start/stop),
  plus the sixth `os_updates` check (OK/WARNING/UNAVAILABLE/OFF) and its notification levels.

- `test_licensing.py` — RFC 8032 §7.1 test vectors (sign/verify/key derivation), bad inputs, the
  embedded issuer key self-consistency, fingerprint stability and salted-only output, primary
  fallback, TPM preference, container volume weaker binding, no-identifier volume fallback, the
  tolerance rule (binding mismatch, anchor exactness, one secondary tolerated and two refused),
  machine-code roundtrip and validation, valid perpetual/patch licences, tampered payload or
  signature, wrong signing key, unknown issuer or machine, wrong version line, yearly expiry
  semantics and day rollover, malformed documents, file-change re-check without restart,
  private-key leak refusal (server and CLI), CLI keygen/issue roundtrip and explicit
  `--private-key` requirement, unlicensed server refusing every GET/POST route while the licence
  page, its assets and the licence API stay available, licensed server routes, moving the licence
  aside flips a running server unlicensed and back, and verbose logs/captures containing no
  private key or raw identifier.

- `test_providers.py` — provider config parsing (missing/empty/malformed/oversized file, invalid
  entries skipped and reported, duplicate labels, HTTPS-only remote base URLs, loopback-only local
  base URLs, models path and timeout validation, bearer env/file requirement, relative token file
  resolution, disabled default); token resolution from environment and file (BOM, first non-empty
  line, environment precedence, missing/empty errors, status never includes the token); redaction
  of token values and bearer headers; fake-opener fetch tests (GET only, bearer header, short
  timeout, list/dict response shapes, 401/403/429/5xx/3xx mapping, redirect refused, unreachable,
  timeout, malformed JSON/shape, oversized response, read failure closes response, missing token
  makes no request); real opener has redirect refusal and no proxy hooks; cache success/replace,
  failure keeps last good list and fetch time, corrupted cache tolerated, token never in the cache;
  public payloads never include the token; disabled provider makes no request; cache-backed
  `remote_catalogs`; label validation for refresh; server `/api/providers`,
  `/api/providers/refresh` and `/api/catalog` in local and fixture mode with the local model list
  unchanged and no network on catalog reads.

- `test_probe.py` / `test_assess.py` — pure parsers, generic hardware labels, live probe against
  this host, every readiness tier boundary, synthetic copy.
- `test_runtime_detection.py` — unconfigured-by-default snapshot and wording (no runtime names),
  owner-supplied `probe.json` (object with `runtimes` list or top-level list) reporting synthetic
  labels as found/not found, PATH lookup with injected `PATHEXT` order and exact non-extension
  names, fallback cases (empty, whitespace, malformed JSON, wrong shape, empty list, invalid entry,
  missing/blank label or executable, non-UTF-8, too large, directory), the `/api/machine` opt-in
  through the data directory, and check/deployment records (local, blocked, fixture) carrying
  `runtime_detection` with no claim not made, covered by the keyed authentication tag.
- `test_container_scope.py` — container-scope detection with simulated marker files present and
  absent (`/.dockerenv`, `/run/.containerenv`), cgroup token matching, the `TICO_CONSOLE_SCOPE`
  override in both directions, the probe snapshot carrying `scope`, container-scoped assessment
  (label, headline, tiles, lines, hardware note, basis) versus unchanged host assessment, the
  `/api/machine` payload carrying scope and container notice, and check/deployment/local records
  carrying `probe_scope` and `scope_warning` with the authentication tag covering tamper edits to
  them.
- `test_sample_data.py` — fixture objects are flagged; hashes/commits/records are obviously fake;
  static product options are separate.
- `test_catalog.py` — fit boundaries at 8/12/24 GB, context slider boundary, no-GPU/disk/RAM
  cases, catalogue counts, check-record run modes, install plans, deployment record, package, home.
- `test_localdata.py` — data-directory resolution, catalogue/pins loading, GGUF vs
  archive/pickle/executable format detection, SHA-256 + size pin matching, plain refusals on hash
  mismatch / missing pin / size mismatch / wrong format / missing file, local screen payloads,
  unsigned deployment record built from verified state, self-contained package block, Home payload
  with and without a watch result, `/api/home` response and `/api/feed` 404, and the HTTP server in
  local mode.
- `test_recordauth.py` — key resolution (env before file, short/empty refused, key never in
  output), canonical JSON float normalisation, apply/verify with a key, tamper detection on field
  edit / tag edit / wrong key, unauthenticated sample and missing-key cases, check and deployment
  payloads carry an authentication block with and without a key, fixture records always sample
  UNAUTHENTICATED, `POST /api/verify-record` (match, mismatch, bad request, fixture mode), CLI
  `--verify-record` exit codes and key never printed.
- `test_recheck.py` — `run_recheck` match report with real timestamp, changed same-size and
  wrong-size failures with reasons, missing file and ghost pin, no pins → nothing written, latest
  re-check in the deployment record (NOT RUN / MATCHED / CHANGED OR MISSING, blocked record), CLI
  `--recheck` summary and exit codes.
- `test_retrieval.py` — BM25 + phrase-boost ordering, rare term beats common term, demo docs
  ranking, threshold filtering, config defaults/validation/warnings/unreadable files, configurable
  chunk size/top_k/file limit, `min_score` override and no-support result, `search_config` in
  documents status/index, no-support `ask_prepare` with zero runtime calls, server no-support JSON
  and grounded/cited-markers in `done`, acceptance grounded + ungrounded + no-support recorded
  without sending it, deployment preserves grounded/no-support; marker-only classification (bare
  marker, marker plus too few prose words, prose + marker, prose with no marker), server `done`
  carrying `marker_only` / `answer_status` / `prose_words`, and an acceptance run with one
  marker-only answer staying INCOMPLETE and recorded in the deployment record.
- `test_runtime.py` — `runtime.json` loading (accept loopback, refuse every non-loopback host,
  user-info, query/fragment, bad scheme, bad timeout), the `RUNTIME_FEATURE` switch off, the
  guard runs before any connection, SSE streaming deltas + usage, `stream_options.include_usage`
  requested, usage-only final chunk with empty `choices`, JSON fallback, missing usage,
  HTTP error body, redirect refused, in-stream error event, empty answer, connect timeout /
  connection refused (monkeypatched opener proves no socket is opened), usage normalisation.
- `test_runtime_jobs.py` — docsearch chunking/index/skip reasons/search/citations/RAG prompt;
  chat status/prepare; documents index/status/ask; benchmark measured/saved/no-runtime/failure/
  no-usage; acceptance recorded / exactly-3 validation / preconditions / incomplete-no-retry;
  deployment enrichment (unsigned + measured + acceptance); server integration: chat NDJSON
  stream, documents stream, benchmark, acceptance, deployment, fixture mode, no runtime,
  non-loopback config, feature switch off, validation errors. A loopback `FakeRuntime`
  (`fake_runtime.py`) stands in for a real runtime — no external service is contacted.
- `test_server.py` — every route in fixture mode, unknown-model 404s, CSP header, screens +
  source banners, traversal guard, HEAD, unknown POST rejected, fresh probe on each call,
  fixture-mode `/api/watch` sample and `POST /api/watch/check` refusal, static UI watch assertions.
- `test_core_rules.py` — Apache-2.0 headers, stdlib-only imports, **no imports from `pro/`**, only
  `runtime.py` may import a network client for loopback (and it must stay loopback-only:
  `LOOPBACK_HOSTS`, `ProxyHandler({})`, `_RefuseRedirect`, `require_loopback`), and only
  `providers.py` may import one for an owner-enabled remote catalog (HTTPS only, GET only,
  `ProxyHandler({})`, `_RefuseRedirect`, bounded timeout, redaction, no shipped default URL or
  token path); `providers.example.json` is placeholder-only, `.invalid` hosts and all disabled; no
  third-party vendor names in core code/UI, no external URLs or `XMLHttpRequest`/`WebSocket` in
  `web/`, every `fetch(` call passes the `path` variable, fixture data isolated to
  `sample_data.py`, `--host 0.0.0.0` is an explicit opt-in, the web UI carries the container-scope
  banner copy and `probe_scope`, no placeholder runtime names in the package or web UI, the honest
  runtime-detection copy and `runtimeDetectionText` in the UI, the sidebar version coming from
  `/api/health` (no hardcoded old version label), and every screen including Settings carries a
  data-source banner. v1.0 guards: no plan/subscription/feed copy in package+web; the
  self-contained copy (`Enterprise package`, `Nothing expires`, `1.x updates included`, `Offline
  machine-bound licence`, and no `no licence gate`); no real advisory identifiers in repo files;
  the watch module is stdlib-only with `shell=False` and the scheduler is CLI-only
  (`watch_scheduler=True` in `__main__`, `watch_scheduler: bool = False` in `create_server`,
  `/api/watch/check` + `/api/home` present and no `/api/feed`); the web UI carries the watch panel
  and local-notifications copy; the old plan/price CSS rules are absent. Licensing guards:
  `licensing.py` is offline (no network client import), verifies with `ed25519_verify` and the
  embedded `ISSUER_PUBLIC_KEY`, and `assert_no_issuer_private_key` is called by the server; the
  issuer CLI requires an explicit `--private-key` path; `licence_verifier` is absent from
  `__main__.py`; the web licence page exists with its sidebar link and every `fetch(` uses the
  `path` variable. v1.0.1 guards: `osupdates.py` is stdlib-only, imports no network client and
  runs a single `subprocess.run(..., shell=False)` with the query script asserted cache-only
  (`Online = $false`, no installer/downloader); the installer id is assembled at run time;
  `unavailable` carries `count: None`; `runtime_control.py` is stdlib-only with `shell=False` and
  no `os.system`, the payload section contains no `command`/`args`/`cwd` keys, the server routes
  call `start_runtime(data_root)` / `stop_runtime(data_root)` with no body argument; the UI has the
  runtime-control ids/buttons and the OS updates block. v1.0.2 guards: `egress.py`, `ledger.py`,
  `boundary.py` and `proofpack.py` are stdlib-only and offline (`proofpack.py` has no `<script`,
  `<link`, external URL or `@import`, escapes with `html.escape`, carries `@media print`, the
  "made with the record key" / "does not prove who made" wording and the verify steps; the egress
  append never touches tokens, auth or headers; the ledger disclaimer says it does not fetch
  terms and is not legal advice; `run_acceptance` has `no_network: bool = False`; the server
  routes exist with the HTML attachment header; the UI has the ledger/boundary screens, ids and
  functions); `model-licences.example.json` is placeholder only; every screen check includes the
  ledger and boundary banners.

`tests/container_smoke.py` is a runnable check (not collected by pytest): it creates a synthetic
data directory in a temporary folder, starts `FakeRuntime` on `127.0.0.1`, starts the real server
with `python -m tico_console` on `127.0.0.1` and drives the Chat, Document search, Speed
measurement, Acceptance test and Deployment routes against the stub. It is what the container run
uses to exercise the runtime screens without downloading a runtime or a model file.

`verification/` holds captures of the screens driven in a headless browser against the local data
directory: v0.3 — `v03-01-machine-check.png` … `v03-09-install-refused.png`; v0.4 — with **no
runtime configured** `v04-01-chat-no-runtime.png` … `v04-04-acceptance-no-runtime.png`; with a
**loopback runtime configured** (a local `FakeRuntime` on 127.0.0.1) `v04-05-chat-answer.png`,
`v04-06-documents-ask.png`, `v04-07-benchmark.png`, `v04-08-acceptance.png`,
`v04-09-deployment-record.png`; `v04-10-non-loopback-refused.png` showing a non-loopback
`runtime.json` refused; v0.5 — `v05-01-check-record-unauthenticated.png`,
`v05-02-check-record-authenticated-verified.png`,
`v05-03-deployment-recheck-authenticated.png`,
`v05-04-documents-no-support.png`, `v05-05-documents-ungrounded.png`,
`v05-06-acceptance-ungrounded-no-support.png`,
`v05-07-deployment-recheck-changed.png` (stub-runtime banners and disclosure are recorded in
`verification/README.md`). Mockup captures live in `../../mockups/screens/`.

## Layout

```
console/
  core/                ← this folder — console application (Apache-2.0 files under core/LICENSE; package terms in ../LICENSE-EULA.md)
    tico_console/
      __init__.py        version
      probe.py           read-only machine facts, generic labels (pure parsers + collectors)
      assess.py          readiness verdict and screen copy (pure function)
      product.py         static product options (needs, context limits)
      sample_data.py     ALL synthetic fixture data (clearly labelled; one place to replace)
      localdata.py       local data dir loading, file hashing/format detection, local payloads
      runtime.py         runtime.json loading, loopback guard, endpoint probe, streaming transport, removable switch
      recordauth.py      keyed authentication (HMAC-SHA256): key lookup, canonical JSON, apply/verify
      recheck.py         on-demand re-check of pinned files, recheck.json report, summary formatter
      watch.py           security & model watch: local checks, owner advisories, source status, suggestions, OS updates, scheduler
      osupdates.py       read-only OS security update check: pure parsers, fixed-argv queries, admin command text (never executed)
      runtime_control.py start/stop the local runtime from the owner-configured runtime-control.json; process identity, PID record, forced stop
      egress.py          append-only outbound request log (host, path, purpose, outcome; never tokens or content), grouping, boundary statements
      ledger.py          model licence ledger: owner model-licences.json, live file hashes, restriction flag, provider-reported licences
      boundary.py        boundary payload: egress entries, enabled providers, outbound_possible, statements
      proofpack.py       self-contained printable HTML proof pack (inline print CSS, no scripts/links, tag-verify steps)
      licensing.py       offline machine-bound licence: pure-stdlib Ed25519, embedded public key, salted fingerprint, tolerance, checker, leak guard
      licence_tool.py    operator-only issuer CLI: keygen, issue (explicit --private-key path)
      docsearch.py       text-file chunking, local index, configurable BM25 + phrase-boost search, citations, RAG prompt
      providers.py       owner-configured providers: config, runtime tokens, read-only HTTPS catalog/source fetch, cache, redaction
      runtime_jobs.py    chat, documents, benchmark, acceptance, deployment enrichment
      catalog.py         pure fit / fixture screen logic (steps 2–6 + Home)
      server.py          threaded localhost HTTP server: API + static + CSP, local/fixture routing
      __main__.py        `python -m tico_console` (+ `--recheck`, `--verify-record`)
    web/
      index.html         all fourteen screens (single-page, hash routes); Home carries the watch panel; Model licence ledger and Boundary proof screens; Licence sidebar link
      app.js             hash router, data-source banners, local verification UI, auth panel, runtime screens, watch panel, providers/settings, runtime control card, OS updates block, ledger/boundary screens, proof pack button
      licence.html       standalone licence page (status, machine code, Check now, honest limits)
      licence.js         licence page script (GET /api/licence, POST /api/licence/check, copy machine code)
      console.css        shared styles (same palette as ../../mockups)
    tests/               pytest suite (698 tests) + container_smoke.py (loopback stub smoke check)
    verification/        screen captures (v0.3 + v0.4 + v0.5) and run notes (incl. container scope, providers, v1.0.0 licensing, v1.0.2 live checks)
    pyproject.toml       metadata + pytest config (no runtime dependencies)
    LICENSE              Apache-2.0
  LICENSE-EULA.md        Enterprise package licence (single self-contained package; 1.x updates included; offline machine-bound licence)
  LICENSING.md           customer licensing guide (machine code, licence file, binding, reissue, honest limits)
  providers.example.json  placeholder-only provider config template (all disabled; never a real token)
  watch.example.json     placeholder-only watch config template (defaults; copy to console/data/watch.json)
  runtime-control.example.json  placeholder-only runtime start/stop template (copy to console/data/runtime-control.json; never a real command)
  model-licences.example.json  placeholder-only owner model licence ledger template (copy to console/data/model-licences.json)
  CHANGELOG.md           version history
  .env.example         placeholder-only environment template (not loaded by the console)
  Dockerfile           container image: non-root user, data volume, Python slim base + pytest
  .dockerignore        excludes git, data, pro and verification images from the build context
  data/                ← git-ignored local data directory (never committed)
  pro/                 ← retired split notes only — no code (pro/README.md); mirrored package licence in pro/LICENSE-EULA.md
```

## Next

1. Record warm/cold start-up times in the deployment record for a runtime started from the console
   (start/stop itself is built in v1.0.1 from the owner-configured `runtime-control.json`).
2. More document formats (parsed, not just text), a learned relevance model beyond BM25 + phrase
   boost, and selectable benchmark prompts.
3. Richer local advisory ergonomics (for example owner-side import/validation helpers) while
   keeping lists owner-supplied and everything local — no server and no fetched advisory data.
   (A public-key signature over records would need a signing library or an external tool — records
   keep keyed HMAC-SHA256 authentication; licence files already use the pure-stdlib Ed25519
   implementation in `licensing.py`.)

## Licence

Apache License 2.0 — Copyright 2026 Tico Internet LLC. See `LICENSE`; source files carry
`SPDX-License-Identifier: Apache-2.0`. The console ships as one self-contained Enterprise package
under [`../LICENSE-EULA.md`](../LICENSE-EULA.md) (no paid modules, no subscription for 1.x, no
Tico server dependency, and an offline machine-bound licence check described in
[`../LICENSING.md`](../LICENSING.md)); the retired `../pro/` notes hold no code.
