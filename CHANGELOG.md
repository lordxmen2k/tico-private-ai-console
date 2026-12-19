# Changelog

All notable changes to Tico Private AI Console. Version numbers match
`tico_console.__version__`, `/api/health` and `core/pyproject.toml`.

## v1.0.1 — start/stop the runtime from the console; read-only OS security update check

- **Start and stop the local model runtime.** The owner configures the start command in the
  git-ignored `console/data/runtime-control.json` (`version`, optional `managed_by`, `start.command`,
  `start.args`, `start.cwd`, `stop_timeout_s` 1–300, default 15). Home gains a **Local runtime —
  start / stop** card (`GET /api/runtime/control`, `POST /api/runtime/start`,
  `POST /api/runtime/stop`). The API never accepts a command, argument or path from the browser —
  both POST bodies are ignored — and never returns the configured command. The console starts the
  runtime with `shell=False`, records the PID and a process-identity token in
  `console/data/runtime-process.json` and appends runtime output to
  `console/data/runtime-process.log`. State is running/stopped from a loopback endpoint probe and
  the identity-matched tracked process. Stop asks once (SIGTERM on POSIX, console break on win32),
  waits `stop_timeout_s`, then forces termination; it stops **only** the process this console
  started and refuses when the recorded PID now belongs to another process. When no start command
  is configured (for example the runtime is a system service managed by customer IT) the card
  shows the state and how it is managed and offers no buttons.
- **OS security updates — check only, never install.** New module `osupdates.py` asks the host's
  own package manager in simulation/cache-only mode (`apt-get -s`, `dnf`/`yum -C check-update
  --security`, `zypper --no-refresh list-patches --category security`, or the local update cache on
  Windows with `Online = $false`) and reports `pending` (`N security updates pending`, up to ten
  package names), `none`, `unavailable` (`count: null` and a plain reason — never zero) or
  `unsupported`. The exact administrator list and install commands are shown as text and recorded;
  the console never runs them, never asks for admin rights and never reboots. The machine check
  shows it, the watch gains a sixth check **OS security updates** (pending → WARNING, unavailable →
  UNAVAILABLE, unsupported → OFF), and check and deployment records store it as evidence of the
  machine's state at the time.
- **Tests:** `test_osupdates.py` (synthetic parsers, fixed argv, every manager, unavailable paths,
  Windows cache-only query, cache TTL, watch check) and `test_runtime_control.py` (config
  validation, payload without command leak, start/stop state machine, refusals, forced-stop path,
  server routes with a harmless loopback child process, fixture and unlicensed answers), plus new
  guards in `test_core_rules.py`. 668 tests collected: 667 pass and one POSIX-only test is skipped
  on win32.

## v1.0.0 — self-contained Enterprise package, security & model watch, offline licence

- **One self-contained Enterprise package.** Version 1.x is one release line; every 1.x update is
  included in the licence, a 1.x licence is perpetual, and a future 2.0 is separately licensed
  (see `LICENSE-EULA.md`). No paid feed, no plan tiers, no subscription, no Tico server dependency.
- **Security & model watch** (`watch.py`, stdlib only): in-process scheduler (startup check, then
  every `interval_minutes`, default 60, 1–1440) driven by optional `console/data/watch.json`, plus
  **Check now** (`POST /api/watch/check`). Five checks each state what they are and are not: model
  file integrity (re-run of `recheck`), load safety from the file header, runtime advisories against
  an owner-supplied `console/data/advisories.json`, model source status and newer-model suggestions
  (both only when an owner-enabled provider exists). Results are stored in
  `console/data/watch-result.json` and shown as local notifications on Home; nothing is sent
  anywhere. With no provider enabled the two network checks are off.
- **Home replaces the feed.** New routes `GET /api/home`, `GET /api/watch`, `POST /api/watch/check`;
  `/api/feed` is removed and a leftover `feed.json` is ignored. `watch.example.json` is a
  placeholder-only template.
- **Offline machine-bound licence** (`licensing.py`, `licence_tool.py`): pure-stdlib Ed25519
  implementation (verified against RFC 8032 test vectors) verifies a signed
  `console/data/licence.json` against the issuer public key embedded in the source; the issuer
  private key is never in the repository and the console refuses to start if it is found in the data
  directory. Machine binding uses salted-hash components (TPM 2.0 endorsement key when reachable,
  else firmware UUID / CPU / system disk / graphics; a data-volume identity, labelled weaker, in
  containers or when no hardware identity exists) with a fixed tolerance rule. Unlicensed, the
  console serves only the licence page (`/licence`), its assets and the licence API
  (`GET /api/licence`, `POST /api/licence/check`); every other route answers `403` with
  `error_code: "unlicensed"`. Operator CLI: `python -m tico_console.licence_tool keygen|issue`.
  Customer guide: `LICENSING.md`.
- **New UI:** the standalone licence page `web/licence.html` + `web/licence.js` and a **Licence**
  sidebar link in `web/index.html`.
- **Docs:** `LICENSE-EULA.md` rewritten for the single Enterprise package (US$15,000 one-time per
  order, every 1.x update included, 2.0+ yearly from US$5,000/year) and mirrored in
  `pro/LICENSE-EULA.md`; `LICENSING.md` customer guide; `pro/README.md` updated; README sections and
  `.env.example` notes.
- **Tests:** `test_watch.py` and `test_licensing.py` added (RFC 8032 vectors, fingerprint stability
  and fallbacks, binding tolerance, machine-code roundtrip, every refusal path, unlicensed route
  gating, licensed routes, file-change re-check, private-key leak guard, CLI keygen/issue).
  605 tests collected: 604 pass and one POSIX-only test is skipped on win32.

## v0.7.0 — model providers

- **Owner-configured providers only.** Providers live only in the git-ignored
  `console/data/providers.json` (`{"version": 1, "providers": [...]}`; a top-level list is also
  accepted). Each entry has a label, `kind` (`remote_catalog` or `local_runtime`), `base_url`,
  optional `models_path` / `timeout_s` (remote catalogs), `auth` (`none` or `bearer` with
  `token_env` or `token_file`) and `enabled`. Every provider ships **disabled**: the shipped code
  and `console/providers.example.json` contain placeholders only and no provider is configured, so
  a fresh installation makes no outbound request.
- **Read-only remote catalogs over HTTPS.** When an owner enables a `remote_catalog` provider, the
  console fetches its catalog with a single read-only `GET` (HTTPS only, 1–20 s timeout, proxies
  disabled, redirects refused, response size capped), caches the list with its fetch time in
  `console/data/provider-cache.json`, and shows its age. A failed refresh keeps the last good list
  and reports the error state (unreachable, timeout, rate limited, authentication failed,
  malformed response, HTTP error, redirect refused, token missing).
- **Tokens read at run time, never exposed.** Bearer tokens are read per request from the
  configured environment variable or file (environment wins when both are set). A token is sent
  only as an `Authorization: Bearer` header to that provider's own host, is never returned by an
  API, log, cache or error message (messages are redacted), and the Settings screen shows only
  whether a token is configured and its source.
- **Models page separates local and remote.** Local models from `console/data/catalogue.json`
  remain first and unchanged; remote catalog entries appear below in their own section flagged
  **Remote catalog — not fitted to this machine**, with no install action, an explicit note that
  selecting a remote model downloads nothing, and chat/document/benchmark/acceptance keep using
  the model named in `console/data/runtime.json`. Refresh runs on demand (Models page open and the
  Refresh button) and the cached list is shown offline.
- **Settings screen** (`#/settings`, route `settings`) lists configured providers, their state,
  auth source (never the token), cached list age and per-provider refresh; configuration errors and
  skipped invalid entries are shown without breaking the Models page.
- **New API routes:** `GET /api/providers` (configuration and cached state, no network, no token
  values), `POST /api/providers/refresh` (refresh one enabled provider by label or every enabled
  remote catalog), and `/api/catalog` now includes a `remote_catalogs` section served from cache.
- **Tests and guards:** `test_providers.py` covers config parsing, env and file tokens, token
  precedence, redaction, HTTPS/GET/no-proxy/no-redirect rules, unreachable, timeout, rate-limited,
  malformed, bad-token and redirect cases, cache success and last-good retention, single and bulk
  refresh, and server routes in local and fixture mode with the local list unchanged. The core
  guard allows a second network module (`providers.py`) only with its strict assertions and
  checks that the example config is placeholder-only and disabled.
- **Docs:** `console/providers.example.json` (placeholders, disabled), `CHANGELOG.md`, README
  sections, `.env.example` provider token note.

## v0.6.2 — honest runtime detection

- Runtime detection makes no claim by default: with no git-ignored `console/data/probe.json`, the
  snapshot, Machine check Runtimes row and both records say runtime detection is not configured.
  An owner can supply `label` + `executable` entries checked on `PATH` (`PATHEXT` on win32).
- Placeholder runtime names removed from the package and UI; the sidebar footer shows the version
  from `/api/health`.

## v0.6.1 — container scope

- Container scope detection (marker files, cgroup, `TICO_CONSOLE_SCOPE` override); inside a
  container the Machine check screen and records state that facts describe the container, not the
  host.

## v0.6.0 — container image

- Optional `console/Dockerfile` and `.dockerignore` (official `python:3.14-slim` base, non-root
  user, data volume, `--host 0.0.0.0` container opt-in, in-container smoke check).

## v0.5.x — verification, authentication, retrieval

- Check/install/deployment records computed from the actual file on disk against `pins.json`.
- Keyed authentication (HMAC-SHA256) with `record-key.txt` or `TICO_CONSOLE_RECORD_KEY`,
  `--verify-record` and `POST /api/verify-record`; records stay `UNAUTHENTICATED` without a key.
- `--recheck` re-verifies every pinned file and writes `recheck.json`.
- BM25 + phrase-boost document search with configurable limits, the minimum-score no-support gate,
  UNGROUNDED and marker-only marking; loopback runtime screens for chat, documents, benchmark and
  the three-question acceptance test.

## v0.4.0 — local runtime screens

- Chat, Document search, Speed measurement and Acceptance test against an owner-configured
  loopback runtime in `console/data/runtime.json`; `RUNTIME_FEATURE` switch; labelled synthetic
  fixture fallback.

## v0.3.0 — local data and data-source labels

- Local data directory loading, real file verification, keyed authentication groundwork, and a
  data-source banner on every screen.
