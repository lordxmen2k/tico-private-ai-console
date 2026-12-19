# Tico Private AI Console — Enterprise package (v1.0.2)

*A Tico Internet LLC product — ticointernet.com.*

**Repo:** <https://github.com/lordxmen2k/tico-private-ai-console> (private; this folder is the repo root).

The console is **one self-contained Enterprise package**. Version 1.x is a single release line: the
whole console ships together, runs entirely on this machine, and depends on **no Tico server** for
notifications, advisories, updates, licence checks or anything else. There is no paid feed, no plan
tiers and no subscription. A 1.x licence is perpetual and every 1.x update is included; a future
2.0 is separately licensed — see [`LICENSE-EULA.md`](LICENSE-EULA.md). The software verifies an
**offline, machine-bound signed licence** file on this machine (`console/data/licence.json`,
Ed25519, no Tico server contacted) — see [`LICENSING.md`](LICENSING.md). Without a valid licence
the console serves only its licence page (where you read and copy the machine code) and the licence
API; every other screen and API route answers `403 unlicensed`.

| Folder | Licence | Contents | Distributed |
|---|---|---|---|
| [`core/`](core/README.md) | **Apache-2.0** (`core/LICENSE`) for source files carrying `SPDX-License-Identifier: Apache-2.0`; package terms in [`LICENSE-EULA.md`](LICENSE-EULA.md) | The console application: live machine probe + readiness with honest runtime detection (unconfigured unless `console/data/probe.json` is supplied), owner-configured model providers (every provider disabled by default; read-only HTTPS catalog caching with runtime bearer tokens), the fourteen-screen console, the local **security & model watch** (scheduled check + **Check now**), **start/stop of the local model runtime** from Home (owner-configured `console/data/runtime-control.json`; the API never takes a command from the browser and stops only the process it started), a **read-only OS security update check** (`N security updates pending` plus the exact admin commands; never installs, no admin rights, never reboots), real local file verification against `console/data`, keyed authentication of check/deployment records (HMAC-SHA256, not a public signature), a **proof pack** (one button turns a check record and the deployment record into a single printable HTML report: machine facts, model file hash, speed measurement, acceptance result, OS-update state, licence state, date and how to verify the tag), a **model licence ledger** (local inventory of every known model file — size, SHA-256, format, source, date, locally recorded licence terms and a plain commercial-use flag; provider-reported licences labelled as the provider's statement), a **boundary proof** (every outbound destination contacted with times and what was requested, a plain statement of what never leaves the machine, a local append-only egress log, and a no-network acceptance run with all providers disabled), **offline machine-bound licence verification** (Ed25519, `console/data/licence.json`, licence page at `/licence`), on-demand re-check of pinned files (`--recheck`), loopback-only runtime configuration with chat, BM25 + phrase-boost document search with citation enforcement, speed measurement and the three-question acceptance test, container image with container-scope notice, labelled synthetic fixture fallback, tests | Yes — part of the single package |
| [`data/`](core/README.md#local-data-directory-never-committed) | **not distributed** | Your local data directory: catalogue, model files, expected-hash pins, optional `runtime.json`, optional `runtime-control.json` (owner start/stop config), `runtime-process.json` + `runtime-process.log` (written when the console starts the runtime), optional `probe.json`, optional `providers.json`, provider cache, optional `watch.json`, optional `advisories.json`, `watch-result.json`, optional `model-licences.json` (owner-recorded model licence terms and commercial-use flag), the append-only `egress-log.jsonl` (outbound requests the console itself made), optional `record-key.txt`, optional `docsearch.json`, `licence.json` (the signed licence for this machine), optional `volume-id` (fallback binding only), re-check report, results and documents folder. **Git-ignored — never committed.** | No |
| [`pro/`](pro/README.md) | **retired** | Documentation notes only, kept for history: disposition of the retired free-core/paid-modules split, plus a mirrored copy of the package licence. Holds no code and is not a separate distribution. | No |
| [`LICENSE-EULA.md`](LICENSE-EULA.md) | **Enterprise package licence** | Terms for the package: one US$15,000 one-time licence covering the software and every 1.x update; a future 2.0 is separately licensed yearly. Offline machine-bound licence verification, no subscription for 1.x, no Tico server dependency, no call-home. | Yes |
| [`LICENSING.md`](LICENSING.md) | Customer guide | How to read your machine code on the licence page, request and install `console/data/licence.json`, machine binding and tolerance, hardware changes and reissue, and the honest limits of an offline check. | Yes |

## The rule

A file is Apache-2.0 only when it carries `SPDX-License-Identifier: Apache-2.0`. Everything else is
governed by the Enterprise package licence — Copyright 2026 Tico Internet LLC. There is no
proprietary code folder: `pro/` holds notes only, and `core/` never imports from it.

## Run v1.0 (all fourteen screens)

Needs Python 3.10+. No third-party packages, nothing to install.

```
cd core
python -m tico_console
```

Opens `http://127.0.0.1:8788/`. The console reads `console/data/` when it holds a catalogue file
(`catalogue.json`); otherwise it falls back to the synthetic fixture in
`core/tico_console/sample_data.py` and labels every screen as a synthetic fixture.

Starting the console also starts the in-process **security & model watch**: one check at startup,
then one check per interval (default every 60 minutes; configure in `console/data/watch.json`).
The **Check now** button on Home runs the same checks immediately.

Two extra commands (same folder):

```
python -m tico_console --recheck                 # re-verify every pinned model file; writes data/recheck.json
python -m tico_console --verify-record FILE.json # recompute a record's HMAC-SHA256 tag
```

Tests: `cd core` then `python -m pytest -q` (698 tests; 697 pass and one POSIX-only test is skipped
on the win32 host).

## Environment template (`.env.example`)

The console does not load `.env` files; it reads its environment from the process that starts it.
`console/.env.example` lists every variable the core itself reads — `TICO_CONSOLE_DATA_DIR`,
`TICO_CONSOLE_RECORD_KEY`, `TICO_CONSOLE_SCOPE`, plus the inherited `PATH` and `PATHEXT` used only
by optional runtime detection — with defaults and one-line explanations, using placeholders only.
A provider entry in `console/data/providers.json` may also name its own token environment variable
(the template shows a placeholder `EXAMPLE_PROVIDER_TOKEN` for that). Copy it to `console/.env`
(git-ignored) and set the values in your shell or launcher. `.gitignore` keeps `.env`, `.env.*`
(except `.env.example`), `record-key.txt` and the whole `console/data/` directory out of the
repository. Local defaults written into the git-ignored data directory: a fresh owner-held key in
`console/data/record-key.txt` (never printed or committed), `console/data/docsearch.json` with
the retrieval defaults and the watch result file once a check has run; `console/data/probe.json` is
deliberately absent so runtime detection stays unconfigured, and `console/data/providers.json`,
`console/data/watch.json` and `console/data/advisories.json` are supplied only by the owner.
`console/data/licence.json` is supplied by Tico (the signed offline licence for this machine) — the
console never creates, edits or uploads it, and there is no environment variable that overrides or
disables the licence check.

## Security & model watch (v1.0.0)

A local check that runs inside the console process — scheduled and on demand — and writes its
result to the git-ignored `console/data/watch-result.json`. Every check says plainly **what it is
and what it is not**. Nothing is sent anywhere: no email, webhook or push, and no Tico server.

- **Schedule.** `console/data/watch.json` is optional:
  `{"version": 1, "enabled": true, "interval_minutes": 60}`. `interval_minutes` is 1–1440 (default
  60); `enabled` defaults to true. A missing or invalid file falls back to the defaults with a
  warning shown on Home; edits are re-read while waiting and apply without a restart. The scheduler
  starts with the CLI (`python -m tico_console`) only; the **Check now** button runs a check
  immediately in any mode (local data required). No separate daemon or service exists.
- **The six checks.**
  1. **Model file integrity** — re-runs `recheck.run_recheck`: size and streamed SHA-256 of every
     pinned model file against `console/data/pins.json`. It is not a malware scan; it only tells
     you whether the bytes changed since the pin was recorded.
  2. **Load safety** — reads the header of each listed model file and reports whether the format is
     weights-only (GGUF) or a format that can execute code when loaded (pickle, PE/ELF executable)
     or an archive/unknown format. It is a format property read from the header only, not a
     malware scan and not proof the file is safe.
  3. **Runtime advisories** — compares the runtime name and version read from this machine
     (`console/data/probe.json` entries plus `<executable> --version`, no shell) with the
     owner-supplied list in `console/data/advisories.json`. No list → the panel says so and
     compares nothing. It is not a live vulnerability database and fetches no advisory data; the
     repository contains no real advisory identifiers.
  4. **Model source status** — only when an owner-enabled `remote_catalog` provider exists: fetches
     the catalogue model's source page (one read-only HTTPS GET via `providers.fetch_provider_json`,
     same host, proxies disabled, redirects refused, token redacted) and reports whether the page
     still exists and whether the licence or revision changed since the last look. It is not a
     legal review and downloads nothing.
  5. **Model suggestions** — only when an owner-enabled provider exists: reads the cached provider
     catalog (refreshed read-only) and lists up to five newer entries whose size fits this
     machine's GPU memory or system RAM and free disk, each with a plain reason. It is not a
     download, not an install and not a recommendation: nothing is downloaded and the console keeps
     using the model named in `console/data/runtime.json`.
  6. **OS security updates** — a read-only query of the host's own package manager or local update
     cache: `N security updates pending` is **WARNING**, none is **OK**, a query that cannot be
     completed is **UNAVAILABLE** with a plain reason and `count: null` (never zero), an unsupported
     operating system is **OFF**. It never installs, needs no admin rights and never reboots.
- **Providers disabled → local checks only.** With no enabled remote catalog provider, checks 4 and
  5 report **OFF**, no network request is made, and the panel says network checks are off. An
  unreachable source or provider is reported as a check state and never breaks the page; the last
  good source snapshot is kept and shown.
- **Results and notifications.** Every run stores the result — per-check state, summary, items and
  timestamps — in `console/data/watch-result.json`. Home shows a notification per check plus one
  for the network state, with the time of the latest check; repeat runs update the notification in
  place and keep when it was first seen. Nothing here is sent anywhere.
- **Layout of `console/data/advisories.json` (owner-supplied, optional).** An object with an
  `advisories` list (a top-level list is also accepted); each entry needs `id` and `runtime`;
  `affected_versions` is a comparator string such as `>=1.0.0 <1.2.0` (default `*`), `severity` is
  `high` / `critical` (shown as PROBLEM) or any other value (shown as WARNING), and `summary` /
  `fixed_in` are optional. Invalid entries are skipped and counted. Use your own advisory ids;
  the shipped files contain placeholders only.

## Runtime start/stop and OS security updates (v1.0.1)

Both additions stay local: the console never accepts a command from the browser and never installs
anything.

- **Start and stop the local runtime.** Home shows a **Local runtime — start / stop** card. The
  owner configures the start command in the git-ignored `console/data/runtime-control.json`
  (placeholder template: `console/runtime-control.example.json`):
  `{"version": 1, "managed_by": "optional note", "start": {"command": "…", "args": ["…"], "cwd": "…"}, "stop_timeout_s": 15}`.
  `GET /api/runtime/control` reports running/stopped state, the management note and eligibility;
  `POST /api/runtime/start` and `POST /api/runtime/stop` act only on that owner file — their
  request bodies are ignored and the configured command is never returned. The console starts the
  runtime with `shell=False`, records the PID and a process-identity token in
  `console/data/runtime-process.json` and appends runtime output to
  `console/data/runtime-process.log`. Stop asks once, waits `stop_timeout_s` (1–300, default 15),
  then forces termination; it **only** stops the process this console started and refuses a
  process that was already running or whose PID now belongs to another process. With no start
  command configured (for example a runtime managed by customer IT as a system service) the card
  shows the state and how it is managed, with no Start/Stop buttons.
- **OS security updates — check only, never install.** The machine check, the watch and the check
  and deployment records show `N security updates pending` (up to ten package names) plus the
  exact administrator commands to list and install them. The check is a read-only query of the
  host's own package manager in simulation/cache-only mode (`apt-get -s`, `dnf`/`yum -C
  check-update --security`, `zypper --no-refresh list-patches --category security`, or the local
  update cache on Windows with `Online = $false`); the console never runs the install commands,
  never asks for administrator rights and never reboots. When the query cannot be completed (no
  supported manager, no completed local update scan, error, timeout or insufficient rights) it
  says `UNAVAILABLE` with the reason and `count: null` — never zero.

## Proof pack, model licence ledger and boundary proof (v1.0.2)

All three stay local and work with no network.

- **Proof pack.** On the Deployment record screen, **Download proof pack (HTML)**
  (`GET /api/proof-pack?model=&need=&context=[&file=]`) builds one self-contained, printable HTML
  report from the check record and the deployment record: machine facts, the model file and its
  SHA-256, the speed measurement, the acceptance result, the OS security update state, the
  licence state, the date, and how to verify the authentication tag
  (`python -m tico_console --verify-record FILE` or `POST /api/verify-record`). The file has
  inline CSS with `@media print`, no scripts, no external links or fonts and opens in any
  browser; printing to PDF needs no network. It carries the record's tags and says plainly that a
  matching tag proves the record was made with the record key and has not changed — **not who
  made it**, and not that the facts are true. A blocked deployment produces a pack with a BLOCKED
  banner; fixture mode returns a labelled SAMPLE pack.
- **Model licence ledger.** The **Model licence ledger** screen (`#/ledger`,
  `GET /api/licence-ledger`) lists every model file the console knows about: name, size,
  SHA-256 (computed live from the file, compared with `pins.json`), format, where it came from,
  when it was added (file modification time on this disk) and the licence as recorded locally.
  Record licence name, terms and whether the recorded licence restricts commercial use in the
  git-ignored `console/data/model-licences.json` (placeholder template:
  `console/model-licences.example.json`); without it the licence fields come from
  `catalogue.json` and the flag reads **Not recorded**. The console does not fetch, read or
  interpret licence terms, and nothing in the ledger is legal advice. A licence reported by an
  enabled remote provider's cached catalog is shown separately and labelled **Provider's
  statement — not checked by this console**. No network request is made to build the ledger.
- **Boundary proof.** The **Boundary proof** screen (`#/boundary`, `GET /api/boundary`) lists
  every outbound destination the console has contacted with times, purposes and what was last
  requested, plus a plain statement of what leaves the machine and what never does (prompts,
  documents, answers, model files and hashes, licence file, record key and raw machine
  identifiers never leave). The console keeps a local append-only log,
  `console/data/egress-log.jsonl`: one line per actual request attempt it makes, with host, path
  (query and fragment stripped), purpose, method, outcome and HTTP status — never bearer
  tokens, headers, prompt content or response bodies. The no-network acceptance test
  (`POST /api/boundary/acceptance`) runs only when every provider is disabled (otherwise
  `409 providers_enabled`), checks that the egress log does not grow, and records
  `no_network: {providers_enabled: 0, outbound_requests: 0, verified: true, …}` in
  `acceptance.json`.

## Licence check (v1.0.0)

The console checks an **offline, machine-bound signed licence** file on this machine. No Tico server
is contacted for it, nothing is reported, and no raw hardware identifier is stored or transmitted.

- **Where the licence lives.** `console/data/licence.json` — a JSON document signed with Ed25519
  (format `tico-console-licence/1`) naming the customer, product, version line (`1.x`),
  perpetual flag or `expiry_date`, issue date, licence id and the machine fingerprint it is bound
  to. The signature is verified with the issuer public key embedded in `core/tico_console/licensing.py`
  (key id `tico-be327d0025d6`). The issuer private key is never in this repository and is refused at
  startup if it is ever found in the data directory (`IssuerKeyLeakError`, CLI exit 2).
- **Machine binding.** A machine code (`TICO1-…`) encodes a canonical fingerprint built from salted
  SHA-256 component hashes: TPM 2.0 endorsement key when reachable; otherwise firmware UUID (primary
  when present), CPU, system disk and graphics; inside a container (or when no hardware identifier is
  available) a data-volume identity stored in `console/data/volume-id` — labelled as a **weaker
  binding**. Tolerance: the binding kind must match; a TPM or volume anchor must match exactly; a
  hardware fingerprint requires the primary identifier to match and allows at most one secondary to
  differ (a missing identifier counts as different).
- **Machine code.** The licence page (`/licence`, linked in the sidebar under **Licence**) shows the
  licence state and, when unlicensed, the machine code with a Copy button. Send the code to Tico
  (`contact@ticointernet.com`) to obtain the licence file; see [`LICENSING.md`](LICENSING.md).
- **What happens unlicensed.** The console still starts and serves the licence page, the page assets
  and the licence API (`GET /api/licence`, `POST /api/licence/check`); every other screen and API
  route answers `403` with `error_code: "unlicensed"` and a plain reason pointing at `/licence`.
  The check re-runs when the licence file's size or modification time changes — dropping a new
  `licence.json` in takes effect without a restart.
- **Honest limit.** This is a local check with no call-home. An administrator who controls the
  machine can bypass any purely local check; the licence is a commercial term and the check exists
  so an ordinary installation is licensed, not as remote enforcement. `licence_verifier` on
  `create_server` is a documented test seam only and is never passed by the command line.

## Model providers (v0.7, unchanged)

Providers are configured only in the git-ignored `console/data/providers.json`; the shipped code
defines no provider and `console/providers.example.json` contains placeholders only, all disabled.
Every provider ships **disabled**, so a fresh installation makes no outbound request until the owner
enables one. Each entry has an owner-chosen `label`, a `kind` (`remote_catalog` or `local_runtime`),
a `base_url`, optional `models_path` and `timeout_s` (1–20 s, default 6), an `auth` block (`none` or
`bearer` with `token_env` or `token_file`) and `enabled`. A `remote_catalog` base URL must be
`https://`; a `local_runtime` base URL must be loopback or HTTPS and is never fetched over the
network (the local model list comes from `console/data/catalogue.json`).

An enabled remote catalog is read with **one read-only `GET`** (HTTPS only, short timeout, proxies
disabled, redirects refused, response size capped), cached with its fetch time in
`console/data/provider-cache.json`, and shown on the Models page in a separate **Remote catalogs**
section below the unchanged **Local models** list. Remote entries are informational — marked
*Remote catalog — not fitted to this machine* with no install action — selecting one downloads
nothing and chat, documents, benchmark and acceptance keep using the model named in
`console/data/runtime.json`. Refresh happens on demand (opening the Models page and the Refresh
button) and on the **Settings — providers** screen (`#/settings`). Unreachable, timed-out,
rate-limited, badly authenticated, redirected or malformed responses show the provider state and
keep the last good cached list; the Models page and local list keep working. The console works
offline and shows the cached list with its age. An enabled remote catalog is also what the
security & model watch's source-status and newer-model suggestion checks use; when no provider is
enabled those two checks are off and the rest stay local.

Bearer tokens are read at request time from the configured environment variable or file
(environment wins when both are set) and are sent only to that provider's own host as an
`Authorization: Bearer` header. The API returns only whether a token is configured and its source
(`env:<name>` or `file`); token values never appear in a response, log, cache, record, capture or
error message (error messages are redacted). The Settings screen shows configuration state and
never asks for or displays a token. The token is used only for read-only catalog GET requests to
the provider's own API; the console creates, changes or deletes nothing on the provider account.

## Container image (v0.6)

`Dockerfile` and `.dockerignore` in this folder build a small container image from the official
`python:3.14-slim` base. The console itself is standard library only; pytest is installed at
build time so the full suite can run inside the container. Build context is this folder.

The image runs the server as the non-root `console` user (uid 10001), mounts a volume at
`/app/console/data` (`TICO_CONSOLE_DATA_DIR`) so `console/data` is never written from inside the
image, and listens on `0.0.0.0:8788` inside the container. Publish the port to the host loopback
address only — `127.0.0.1:8788:8788` — then open `http://127.0.0.1:8788/`. The runtime loopback
rule is unchanged: `runtime.json` must still point at a loopback address inside the container,
so a runtime in another container is never reached.

Inside the container (workdir `/app/console/core`) run the suite with `python -m pytest -q` and
the runtime-screen smoke check with `python tests/container_smoke.py` — the smoke check uses a
synthetic data directory and the loopback test stub in the same container; no real runtime or
model file is downloaded.

**Container scope (v0.6.1).** The console detects that it is running inside a container (marker
file `/.dockerenv` or `/run/.containerenv`, container tokens in `/proc/1/cgroup` or
`/proc/self/cgroup`, or the override `TICO_CONSOLE_SCOPE=container` / `TICO_CONSOLE_SCOPE=host`).
Inside a container the Machine check screen shows an amber banner saying the facts describe the
container, not the host machine, marks machine ID, GPU, storage, runtimes, CPU and memory as the
container's view, and its verdict and advice state that they apply to the container only — it does
not recommend a hardware upgrade for the host. Check and deployment records carry `probe_scope`
and `scope_warning`. On a host run the banner is hidden and the screen is unchanged.

**Honest runtime detection (v0.6.2).** The console makes no runtime claim by default: with no
`console/data/probe.json`, the Machine check Runtimes row, the probe snapshot and both records say
*Runtime detection is not configured in this build … the console uses the runtime named in
console/data/runtime.json.* An owner can list `label` + `executable` entries in the git-ignored
`console/data/probe.json`; each is looked up on `PATH` (win32 hosts use `PATHEXT`) and reported as
`label: found` / `label: not found`. Missing, unreadable, empty, malformed or invalid files fall
back to the unconfigured wording with a short reason. The shipped package and UI carry no
placeholder runtime names, and the sidebar footer shows the version from `/api/health`. The
security & model watch reads runtime versions from the same owner-supplied entries.

**Keyed authentication, not a public signature.** Check records and deployment records carry keyed
authentication (HMAC-SHA256) over their canonical JSON when an owner-held key is configured —
environment `TICO_CONSOLE_RECORD_KEY` or the git-ignored `console/data/record-key.txt`. This is
unchanged in v1.0.0. The key is never printed or written into a record. With no key, records stay
marked **UNAUTHENTICATED** and say why; anyone holding the key can produce a valid tag, so a
matching tag does not prove who created the record. (The pure-stdlib Ed25519 implementation in
`licensing.py` is used only to verify licence files, which are signed by Tico's issuer key.)

**Re-check on demand.** `--recheck` re-verifies size and SHA-256 of every model file listed in
`pins.json`, reports each as `match`, `changed` or `missing` (never skips), writes a timestamped
report to `console/data/recheck.json`, prints a summary (exit 0 all match, 1 failures, 2 no pins)
and the deployment record shows the latest re-check. The security & model watch runs the same
re-check on its schedule inside the console process; there is no separate daemon or service.

**Retrieval.** Document search ranks chunks with BM25 plus a phrase boost for adjacent query words;
limits (`top_k`, `bm25_k1`, `bm25_b`, `phrase_boost`, `min_score`, `chunk_chars`, `max_file_bytes`,
`max_files`) are read from `console/data/docsearch.json` when present. A question whose best chunk
scores below `min_score` gets **“No supporting passage was found”** and nothing is sent to the
runtime. An answer citing no retrieved chunk (`[n]`) is marked **UNGROUNDED** on screen, in the
acceptance record and in the deployment record.

The console makes no external network calls by default. When a local runtime is configured, the
optional `console/data/runtime.json` may point only at a loopback address (`127.0.0.1`, `::1`,
`localhost`); any other host is refused before a connection is opened. The only other outbound
connection is an owner-enabled remote catalog provider in `console/data/providers.json` —
read-only HTTPS GETs with proxies disabled, redirects refused and a short timeout (the catalog
and, for the watch, a model source page on the same provider host). Every request the console
itself makes is appended to the local `console/data/egress-log.jsonl` (host, path without query,
purpose, outcome — never tokens, headers or content) and listed on the Boundary proof screen; the
no-network acceptance run proves a run with every provider disabled adds nothing to it. With no
provider enabled the watch runs local checks only and the panel says network checks are off. Without `runtime.json`
every runtime screen says “No runtime configured” and invents nothing. Screen 1 is the live
read-only machine probe; screens 4 (check record), 5 (install verification) and 6 (deployment
record) are computed from the actual file on disk and the expected-hash pins in
`console/data/pins.json`; Home shows local status, the security & model watch panel and local
notifications from `console/data/watch-result.json` (or an explicit “No watch result yet” state);
Chat, Document search, Speed measurement and the Acceptance test talk only to the configured
loopback runtime and write results into the deployment record; Settings shows the owner-configured
providers and cached catalog state. Layout, schemas and how to supply real data are in
[`core/README.md`](core/README.md). Version history is in [`CHANGELOG.md`](CHANGELOG.md). Enterprise
licence terms are in [`LICENSE-EULA.md`](LICENSE-EULA.md).
