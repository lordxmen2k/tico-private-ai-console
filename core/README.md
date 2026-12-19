# Tico Private AI Console — core (v0.3: local file verification + fixture fallback)

A Tico Internet LLC product · ticointernet.com

**Licence: Apache-2.0** (`LICENSE`). This is the open-source core folder; proprietary paid modules
live in `../pro/` (commercial EULA) and are never part of this tree.

v0.3 works against a git-ignored local data directory (`console/data`). The check record, install
verification and deployment record are computed from the **actual file on disk** — real size,
streamed SHA-256, header format detection, real timestamps and the licence field from the local
catalogue. A file is verified only when its computed hash matches the expected-hash pin. Nothing
is downloaded. When no local data directory is configured, the screens fall back to the synthetic
fixture in `sample_data.py` and label every screen as a synthetic fixture.

## Status

- **Built and tested (v0.3):** 130 tests. Live read-only machine probe + readiness (step 1);
  What you need (2); Choose a model with fit for this machine (3); Check record computed from the
  actual file on disk (4); Install & wire — verifies the file you point at, refuses on any
  mismatch, downloads nothing (5); Deployment record built from real verified state and marked
  unsigned (6); Home feed from the local feed file or an explicit “no feed configured” state (7).
  Every screen states its data source.
- **Not built:** runtime start-up/measurement (tokens/s), folder indexing, chat window, acceptance
  tests, signing of the deployment record, licence/entitlement gate, scheduled re-checks, a feed
  service, capacity scheduler. The fixture mode shows placeholder content for those steps and
  labels it SAMPLE.
- **No outbound network calls:** the server binds `127.0.0.1`, answers GET/HEAD only, and sends
  `Content-Security-Policy: default-src 'self'; connect-src 'self'` so the browser UI can only call
  the local server.

## Run

Needs Python 3.10+ (tested on 3.14). No third-party packages, no network access, nothing to install.

```
cd console/core
python -m tico_console
```

It prints the URL and opens your default browser on `http://127.0.0.1:8788/`.

| Flag | Meaning |
|---|---|
| `--port N` | Port on 127.0.0.1 (default 8788; `0` picks a free port) |
| `--data-dir PATH` | Local data directory (default `console/data`; also `$TICO_CONSOLE_DATA_DIR`) |
| `--no-open` | Do not open a browser |
| `--verbose` | Log every request |
| `--version` | Print the version |

Stop it with Ctrl+C. It binds `127.0.0.1` only — it is not reachable from other machines.

## Local data directory (never committed)

`console/data/` is git-ignored (`.gitignore`: `data/`) and is never committed or pushed. The
console reads it when `catalogue.json` exists there; otherwise it uses the labelled fixture.

```
console/data/
  catalogue.json     model catalogue (what models exist, licence, file, fit specs)
  pins.json          expected-hash pins (the SHA-256 each file must have)
  models/<file>      the model files the catalogue points at
  feed.json          optional Home feed items ("optional feed file")
```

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
      "ref_vram_gb": 12.0
    }
  ]
}
```

Required per model: `id`, `name`. Everything else has a safe default; `file` defaults to
`models/<id>.gguf` and may be relative to the data directory or absolute. `fit_mode` is one of
`gpu_only`, `offload_ok`, `stream_ok`.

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

### `feed.json` (optional)

```json
{
  "version": 1,
  "next_check": "2026-12-25",
  "items": [
    {
      "id": "item-1",
      "kind": "new",
      "pill": "acc",
      "label": "NEW IN FEED",
      "title": "…",
      "body": "…",
      "action": "Review",
      "action_route": "#/models"
    }
  ]
}
```

When `feed.json` is missing, Home shows an explicit **“No feed configured”** state and invents no
items. `pill` is one of `acc`, `warn`, `ok`.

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
   computed hash, real verification timestamp and this machine's probe — and it says **unsigned**
   because no signing key exists.

## The seven screens

| # | Screen | Route | Data source shown on screen |
|---|---|---|---|
| 1 | Machine check | `#/check` | **Live probe** of this machine (read-only, real facts) |
| 2 | What you need (chat · documents/CSV · fine-tune hand-off) | `#/need` | **Static console options** (product copy) |
| 3 | Choose a model — context slider, fit for this machine | `#/models` | **Local data** catalogue + **live** machine fit estimate (or **synthetic fixture**) |
| 4 | Check record — computed from the actual file | `#/check-record` | **Local data** real file verification (or **synthetic fixture**) |
| 5 | Install & wire — verify a pointed file; refuses mismatch | `#/install` | **Local data** file verification; nothing downloaded (or **fixture simulation**) |
| 6 | Deployment record — real hash/time/machine, unsigned | `#/deployment` | **Local data** verified state (or **synthetic fixture**) |
| 7 | Home & feed — status, feed items or “No feed configured” | `#/home` | **Local data** feed file / explicit no-feed state (or **synthetic fixture**) |

Every screen has a data-source banner (LIVE PROBE / STATIC OPTIONS / REAL LOCAL DATA / SYNTHETIC
FIXTURE) filled from the API payload, and the topbar carries a persistent source chip. Fixture
screens always read `SAMPLE DATA — synthetic fixture…`. The sidebar shows whether the console is
in local-data mode or synthetic-fixture mode. The user's choices (need, model, context length,
pointed file, “verified”) are kept in browser `localStorage` only.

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

Never: writes files, installs anything, changes settings, opens outbound connections. The server
answers `GET`/`HEAD` only, serves static files from `web/` behind a path-traversal guard, sends
`Cache-Control: no-store` on every response and a same-origin CSP on every response.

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

- **Local data** (`localdata.py`): `console/data/catalogue.json`, `pins.json`, `feed.json`,
  `models/`. Everything in local mode is computed from these files.
- **Synthetic fixture** (`sample_data.py`), one place, clearly labelled:
  `MODELS`, `CHECK_RECORDS`, `TEST_QUESTIONS`, `INSTALL_DATA_SUMMARY`, `DEPLOYMENT`, `PLAN`,
  `CLIENT`, `FEED`; hashes and commits start with `sample-`. `SAMPLE_NOTICE` is sent in every
  fixture API payload.
- **Static product options** (`product.py`): the three needs and the context-length limits —
  product copy, not fixture data.

## HTTP API

| Route | Returns |
|---|---|
| `GET /api/health` | `{"ok": true, "service": "tico-console", "version": "0.3.0"}` |
| `GET /api/machine` | `{"machine": <probe snapshot>, "assessment": <verdict…>, "data_source": "probe"}` — fresh probe each call |
| `GET /api/needs` | needs + context spec + plan/client (`data_source: "local"` or `"fixture"`) |
| `GET /api/catalog?need=&context=` | catalogue with fit against this machine (`data_source`, `mode`, `counts`, `models`) |
| `GET /api/check-record?model=&context=[&file=]` | local: record computed from the actual file; fixture: sample record (404 unknown model) |
| `GET /api/install?model=&need=&context=[&file=]` | local: file verification + steps; `awaiting_file` when no file given; fixture: sample install plan |
| `GET /api/deployment?model=&need=&context=[&file=]` | local: unsigned record from verified state, or `blocked: true` with `blocked_reason`; fixture: sample record |
| `GET /api/feed?model=&need=&context=` | local: feed file or explicit `empty_state`; fixture: sample feed |
| `GET /` | the app (`web/index.html`, `app.js`, `console.css`) |

All `/api/*` responses are JSON, `Cache-Control: no-store`, with the same-origin CSP header. Every
screen payload carries `data_source` (`probe` / `static` / `local` / `fixture`) and
`data_source_label`; every payload also carries `mode` (`local` or `fixture`).

## Tests

```
cd console/core
python -m pytest -q
```

**130 tests**:

- `test_probe.py` / `test_assess.py` — pure parsers, generic hardware labels, live probe against
  this host, every readiness tier boundary, synthetic copy.
- `test_sample_data.py` — fixture objects are flagged; hashes/commits/records are obviously fake;
  static product options are separate.
- `test_catalog.py` — fit boundaries at 8/12/24 GB, context slider boundary, no-GPU/disk/RAM
  cases, catalogue counts, check-record run modes, install plans, deployment record, feed.
- `test_localdata.py` — data-directory resolution, catalogue/pins/feed loading, GGUF vs
  archive/pickle/executable format detection, SHA-256 + size pin matching, plain refusals on hash
  mismatch / missing pin / size mismatch / wrong format / missing file, local screen payloads,
  unsigned deployment record built from verified state, feed file vs explicit “No feed
  configured”, and the HTTP server in local mode.
- `test_server.py` — every route in fixture mode, unknown-model 404s, CSP header, seven screens +
  source banners, traversal guard, HEAD, POST rejection, fresh probe on each call.
- `test_core_rules.py` — Apache-2.0 headers, stdlib-only imports, **no imports from `pro/`**, no
  network-client code in `tico_console/`, no third-party vendor names in core code/UI, no external
  URLs or `XMLHttpRequest`/`WebSocket` in `web/`, fixture data isolated to `sample_data.py`.

`verification/` holds 1280×800 captures of the screens driven in a headless browser against the local
data directory: `v03-01-machine-check.png` … `v03-07-home-feed.png`, plus
`v03-08-home-no-feed.png` (the explicit “No feed configured” state). Mockup captures live in
`../../mockups/screens/`.

## Layout

```
console/
  core/                ← this folder — Apache-2.0
    tico_console/
      __init__.py        version
      probe.py           read-only machine facts, generic labels (pure parsers + collectors)
      assess.py          readiness verdict and screen copy (pure function)
      product.py         static product options (needs, context limits)
      sample_data.py     ALL synthetic fixture data (clearly labelled; one place to replace)
      localdata.py       local data dir loading, file hashing/format detection, local payloads
      catalog.py         pure fit / fixture screen logic (steps 2–6 + Home)
      server.py          threaded localhost HTTP server: API + static + CSP, local/fixture routing
      __main__.py        `python -m tico_console`
    web/
      index.html         all seven screens (single-page, hash routes)
      app.js             hash router, data-source banners, local verification UI, fixture simulation
      console.css        shared styles (same palette as ../../mockups)
    tests/               pytest suite (130 tests)
    verification/        screen captures (v0.3)
    pyproject.toml       metadata + pytest config (no runtime dependencies)
    LICENSE              Apache-2.0
  data/                ← git-ignored local data directory (never committed)
  pro/                 ← proprietary paid modules — commercial EULA (../pro/README.md)
```

## Next

1. Start a runtime on the verified file and record real measured tokens/sec and start-up times in
   the deployment record.
2. Folder indexing and a chat window with cited answers; real acceptance questions.
3. Offline licence file (Ed25519) and the Pro/Ultra gates; advisory feed and weekly digest.
4. Sign deployment records and make the weekly re-check automatic.

## Licence

Apache License 2.0 — Copyright 2026 Tico Internet LLC. See `LICENSE`; source files carry
`SPDX-License-Identifier: Apache-2.0`. Paid modules (verification feed client, scheduler/Ultra
features, reports, licence gate, team console) are proprietary under `../pro/LICENSE-EULA.md`.
