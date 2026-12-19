# Changelog

All notable changes to Tico Private AI Console. Version numbers match
`tico_console.__version__`, `/api/health` and `core/pyproject.toml`.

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
