# Tico Private AI Console — project folder

*A Tico Internet LLC product — ticointernet.com.*

**Repo:** <https://github.com/lordxmen2k/tico-private-ai-console> (private; this folder is the repo root).

The console is split into two folders by licence, so a public release contains only what we
choose to distribute.

| Folder | Licence | Contents | Distributed publicly? |
|---|---|---|---|
| [`core/`](core/README.md) | **Apache-2.0** (`core/LICENSE`) | The open-source core: live machine probe + readiness with honest runtime detection (unconfigured unless `console/data/probe.json` is supplied), owner-configured model providers (every provider disabled by default; read-only HTTPS catalog caching with runtime bearer tokens), and the twelve-screen console (real local file verification against `console/data`, keyed authentication of check/deployment records (HMAC-SHA256, not a public signature), on-demand re-check of pinned files (`--recheck`), loopback-only runtime configuration with chat, BM25 + phrase-boost document search with citation enforcement, speed measurement and the three-question acceptance test, container image with container-scope notice, labelled synthetic fixture fallback), tests | Yes |
| [`data/`](core/README.md#local-data-directory-never-committed) | **not distributed** | Your local data directory: catalogue, model files, expected-hash pins, optional feed, optional `runtime.json`, optional `probe.json`, optional `providers.json`, provider cache, optional `record-key.txt`, optional `docsearch.json`, re-check report, results and documents folder. **Git-ignored — never committed.** | No |
| [`pro/`](pro/README.md) | **Proprietary commercial EULA** (`pro/LICENSE-EULA.md`) | Paid modules — verification feed client, scheduler/Ultra features, reports, licence gate, team console. **None built yet.** | No |

## The rule

A file is Apache-2.0 only when it carries `SPDX-License-Identifier: Apache-2.0`. Everything under
`pro/` — or any file without that header — is proprietary, all rights reserved, Tico Internet LLC.
Nothing in `pro/` may be copied into `core/` or into anything distributed publicly, and `core/`
must stay runnable on its own.

## Run v0.7 (all twelve screens)

Needs Python 3.10+. No third-party packages, nothing to install.

```
cd core
python -m tico_console
```

Opens `http://127.0.0.1:8788/`. The console reads `console/data/` when it holds a catalogue file
(`catalogue.json`); otherwise it falls back to the synthetic fixture in
`core/tico_console/sample_data.py` and labels every screen as a synthetic fixture.

Two extra commands (same folder):

```
python -m tico_console --recheck                 # re-verify every pinned model file; writes data/recheck.json
python -m tico_console --verify-record FILE.json # recompute a record's HMAC-SHA256 tag
```

Tests: `cd core` then `python -m pytest -q` (360 tests; 359 pass and one POSIX-only test is skipped on the win32 host).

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
`console/data/record-key.txt` (never printed or committed) and `console/data/docsearch.json` with
the retrieval defaults; `console/data/probe.json` is deliberately absent so runtime detection stays
unconfigured, and `console/data/providers.json` is supplied only by the owner.

## Model providers (v0.7)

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
offline and shows the cached list with its age.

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
placeholder runtime names, and the sidebar footer shows the version from `/api/health`.

**Keyed authentication, not a public signature.** The standard library cannot make public
signatures, so check records and deployment records carry keyed authentication (HMAC-SHA256) over
their canonical JSON when an owner-held key is configured — environment `TICO_CONSOLE_RECORD_KEY`
or the git-ignored `console/data/record-key.txt`. The key is never printed or written into a record.
With no key, records stay marked **UNAUTHENTICATED** and say why; anyone holding the key can produce
a valid tag, so a matching tag does not prove who created the record.

**Re-check on demand.** `--recheck` re-verifies size and SHA-256 of every model file listed in
`pins.json`, reports each as `match`, `changed` or `missing` (never skips), writes a timestamped
report to `console/data/recheck.json`, prints a summary (exit 0 all match, 1 failures, 2 no pins)
and the deployment record shows the latest re-check. There is no scheduling daemon.

**Retrieval.** Document search ranks chunks with BM25 plus a phrase boost for adjacent query words;
limits (`top_k`, `bm25_k1`, `bm25_b`, `phrase_boost`, `min_score`, `chunk_chars`, `max_file_bytes`,
`max_files`) are read from `console/data/docsearch.json` when present. A question whose best chunk
scores below `min_score` gets **“No supporting passage was found”** and nothing is sent to the
runtime. An answer citing no retrieved chunk (`[n]`) is marked **UNGROUNDED** on screen, in the
acceptance record and in the deployment record.

The console makes no external network calls by default. When a local runtime is configured, the
optional `console/data/runtime.json` may point only at a loopback address (`127.0.0.1`, `::1`,
`localhost`); any other host is refused before a connection is opened. The only other outbound
connection is an owner-enabled remote catalog provider in `console/data/providers.json` — a
read-only HTTPS GET with proxies disabled, redirects refused and a short timeout. Without
`runtime.json` every runtime screen says “No runtime configured” and invents nothing. Screen 1 is
the live read-only machine probe; screens 4 (check record), 5 (install verification) and 6
(deployment record) are computed from the actual file on disk and the expected-hash pins in
`console/data/pins.json`; Home reads `console/data/feed.json` or shows an explicit “no feed
configured” state; Chat, Document search, Speed measurement and the Acceptance test talk only to
the configured loopback runtime and write results into the deployment record; Settings shows the
owner-configured providers and cached catalog state. Layout, schemas and how to supply real data
are in [`core/README.md`](core/README.md). Version history is in [`CHANGELOG.md`](CHANGELOG.md).
Product and licence design in `../services/PRODUCT-SUGGESTION.md` §5.
