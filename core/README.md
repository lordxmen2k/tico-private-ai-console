# Tico Private AI Console — core (v0.2: all seven screens)

A Tico Internet LLC product · ticointernet.com

**Licence: Apache-2.0** (`LICENSE`). This is the open-source core folder; proprietary paid modules
live in `../pro/` (commercial EULA) and are never part of this tree.

This is the working slice of the seven mockup screens: **the live Machine check (step 1)** and
**sample-driven steps 2–6 plus Home**. Step 1 is real: it reads this machine read-only and returns
a readiness verdict. Steps 2–6 and Home use **synthetic sample data** (the model catalogue, check
records, advisories, acceptance test and licence are not real yet) and are labelled **SAMPLE** in
the UI and in every API response.

## Status

- **Built and tested (v0.2):** 101 tests. Live read-only probe + readiness (step 1); What you need
  (2); Choose a model with fit for this machine (3); Check record (4); Install & wire — a clearly
  labelled **sample simulation** (5); Deployment record (6); Home feed (7).
- **Explicitly sample-only, not built for real:** verified model feed, check-record pipeline,
  advisory feed, licence/entitlement gate, capacity scheduler, real downloads/installs, real
  measurements and acceptance tests. They are driven by `tico_console/sample_data.py` and labelled
  in the UI.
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
| `--no-open` | Do not open a browser |
| `--verbose` | Log every request |
| `--version` | Print the version |

Stop it with Ctrl+C. It binds `127.0.0.1` only — it is not reachable from other machines.

## The seven screens

| # | Screen | Route | Data |
|---|---|---|---|
| 1 | Machine check | `#/check` | **Live** read-only probe + readiness assessment |
| 2 | What you need (chat · documents/CSV · fine-tune hand-off) | `#/need` | **Sample** (`NEEDS`) |
| 3 | Choose a model — context slider, fit for this machine | `#/models` | **Sample** models + **live** machine fit estimate |
| 4 | Check record — source, commit, SHA-256, checks, refused uploads | `#/check-record` | **Sample** (`CHECK_RECORDS`) |
| 5 | Install & wire — animated sample simulation, test questions | `#/install` | **Sample** (`TEST_QUESTIONS`) |
| 6 | Deployment record — model, measurements, acceptance, plan | `#/deployment` | **Sample** + real machine summary |
| 7 | Home & feed — status, new model, advisory, update, re-check | `#/home` | **Sample** (`FEED`, `PLAN`) |

Every screen from 2 to 7 shows a persistent `SAMPLE DATA` chip in the topbar and a dashed
`SAMPLE DATA` (or `SAMPLE SIMULATION`) banner. The sidebar plan card reads `PRO · SAMPLE` /
`Sample licence — demo only`. The user's choices (need, model, context length, "installed") are
kept in browser `localStorage` only.

## What the live probe reads — and what it never does

| Reads | How |
|---|---|
| OS name, version, architecture | Windows registry (`ProductName`, build → 11) · `/etc/os-release` |
| CPU model and logical cores | Registry `ProcessorNameString` · `/proc/cpuinfo` (+ `os.cpu_count()`) |
| Physical memory | `GlobalMemoryStatusEx` · `/proc/meminfo` |
| GPU name, VRAM, driver | `nvidia-smi` when present; no NVIDIA tooling → "No NVIDIA GPU found" |
| Disks (free / total) | `os.listdrives()` + `shutil.disk_usage` · `/` on Linux |
| Runtimes on PATH | `ollama`, `docker` (presence only) |
| Elevated or not | Windows `IsUserAnAdmin` · `geteuid() == 0` |

Never: writes files, installs anything, changes settings, opens outbound connections. The server
answers `GET`/`HEAD` only, serves static files from `web/` behind a path-traversal guard, sends
`Cache-Control: no-store` on every response and a same-origin CSP on every response.

## Readiness rules (live, step 1)

The verdict uses the **best single NVIDIA GPU** (largest VRAM) and total system RAM:

| Condition | Verdict | Tier |
|---|---|---|
| ≥ 16 GB VRAM | READY | `large` — 14B–32B fully on the GPU |
| 10–16 GB VRAM | READY | `medium` — 7B–14B on the GPU; 27B–35B mixture-of-experts streamed from disk |
| 6–10 GB VRAM | READY | `small` — 4B–8B on the GPU |
| 4–6 GB VRAM | PARTIAL | `small_gpu` — 3B–8B at short context |
| < 4 GB VRAM, or no GPU, with ≥ 16 GB RAM | PARTIAL | `cpu` — small models on the CPU |
| < 4 GB VRAM, or no GPU, with < 16 GB RAM | NOT READY | `not_ready` |
| OS not Windows or Linux | UNSUPPORTED | `unsupported` |

Every speed range on the screen is a **planning estimate for the hardware class** — the API
returns `"measured": false`.

## Model fit rules (step 3, estimate over sample specs)

`catalog.fit_model` is a pure function over the probed machine and a sample model's specs:

- budget = GPU VRAM − 1.5 GB headroom; need = model size + KV cache at the chosen context
  (2,000–32,000 tokens, default 8,000).
- **fits** — need ≤ budget. Speed is the sample reference t/s scaled by VRAM (0.5×–2×).
- **partial** — `offload_ok` model (gpt-oss 20B): only if system RAM ≥ 0.6 × model size; some
  layers on RAM, slower.
- **streams** — `stream_ok` mixture-of-experts model (Qwen4-35B-A3B): only if RAM ≥ 16 GB and
  free disk ≥ model size + 10 GB; expert weights read from disk.
- **won't fit** — dense models (`gpu_only`) need to fit the GPU budget; no GPU means nothing fits.

All fit rows carry `"estimated": true` and `"sample": true`. The install step in the real product
would replace these estimates with measurements on the client's machine.

## Sample data — one place to replace

Everything synthetic lives in **`tico_console/sample_data.py`**:

| Constant | Screen | What it holds |
|---|---|---|
| `NEEDS` | 2 | The three jobs and their copy |
| `MODELS` | 3 | Six sample models, quantisation, size, KV rate, licence, fit mode, reference t/s |
| `CHECK_RECORDS` | 4 | Seven checks, refused uploads; SHA-256 and commit values start with `sample-` |
| `TEST_QUESTIONS`, `INSTALL_DATA_SUMMARY` | 5, 6 | Three acceptance questions and sample index summary |
| `DEPLOYMENT`, `PLAN`, `CLIENT` | 6, Home | Sample record fields, sample Pro plan ($199/mo · $1,990/yr), fictional client |
| `FEED` | 7 | New model, advisory, update, re-check, sparkline |

`SAMPLE_NOTICE` is sent in every sample API payload. A real feed client can replace the contents
of `sample_data.py` (or swap the functions in `catalog.py` to read a verified feed) without
touching the server routes or the screens. Unverified uploads never appear in the catalogue.

## HTTP API

| Route | Returns |
|---|---|
| `GET /api/health` | `{"ok": true, "service": "tico-console", "version": "0.2.0"}` |
| `GET /api/machine` | `{"machine": <probe snapshot>, "assessment": <verdict, tiles, lines, basis>}` — fresh probe each call |
| `GET /api/needs` | sample needs + context spec + sample plan/client |
| `GET /api/catalog?need=&context=` | sample catalogue with fit computed against this machine |
| `GET /api/check-record?model=&context=` | sample check record (404 unknown model) |
| `GET /api/install?model=&need=&context=` | sample install steps + test questions (404 unknown model) |
| `GET /api/deployment?model=&need=&context=` | sample deployment record + real machine summary |
| `GET /api/feed?model=&need=&context=` | sample Home feed + status |
| `GET /` | the app (`web/index.html`, `app.js`, `console.css`) |

All `/api/*` responses are JSON, `Cache-Control: no-store`, with the same-origin CSP header. Every
route except `/api/health` and `/api/machine` carries `"sample": true` and `"notice": "SAMPLE
DATA — …"`.

## Tests

```
cd console/core
python -m pytest -q
```

**101 tests**:

- `test_probe.py` / `test_assess.py` — parsers, failure handling, every readiness tier boundary,
  live probe against this host (unchanged from v0.1).
- `test_sample_data.py` — every sample object is flagged; hashes/commits/records are obviously fake.
- `test_catalog.py` — fit boundaries at 8/12/24 GB, context slider boundary, no-GPU/disk/RAM
  cases, catalogue counts, check-record run modes, install plans, deployment record, feed.
- `test_server.py` — every route, unknown-model 404s, CSP header, seven screens, traversal guard,
  HEAD, POST rejection, fresh probe on each call.
- `test_core_rules.py` — Apache-2.0 headers, stdlib-only imports, **no imports from `pro/`**, no
  network-client code in `tico_console/`, no external URLs or `XMLHttpRequest`/`WebSocket` in
  `web/`, sample data isolated to `sample_data.py`.

`verification/` holds 1280×800 captures of the live screens driven in headless Chrome:
`v02-01-machine-check.png` … `v02-07-home-feed.png` (the check screen is live on this machine;
screens 2–7 are labelled sample). `verification/live-machine-check.png` is the v0.1 capture.

## Layout

```
console/
  core/              ← this folder — Apache-2.0
    tico_console/
      __init__.py      version
      probe.py         read-only machine facts (pure parsers + collectors)
      assess.py        readiness verdict and screen copy (pure function)
      sample_data.py   ALL synthetic sample data (clearly labelled; one place to replace)
      catalog.py       pure fit / check-record / install / deployment / feed logic
      server.py        threaded localhost HTTP server: API + static + CSP
      __main__.py      `python -m tico_console`
    web/
      index.html       all seven screens (single-page, hash routes)
      app.js           hash router, screens, sample-simulation animation, localStorage state
      console.css      shared styles (same palette as ../../mockups)
    tests/             pytest suite (101 tests)
    verification/      live-screen evidence screenshots (v0.1 + v0.2)
    pyproject.toml     metadata + pytest config (no runtime dependencies)
    LICENSE            Apache-2.0
  pro/               proprietary paid modules — commercial EULA (../pro/README.md)
```

## Next

1. Replace `sample_data.py` with a signed verified-feed client and real check-record pipeline
   (proprietary — lives in `../pro/`).
2. Real pinned install through Ollama/llama.cpp with post-download SHA-256 verification, real
   document indexing and real measured tokens/sec in the deployment record.
3. Offline licence file (Ed25519) and the Pro/Ultra gates; advisory feed and weekly digest.
4. Capacity scheduler for Ultra (multi-model residency, role routing, queue).

## Licence

Apache License 2.0 — Copyright 2026 Tico Internet LLC. See `LICENSE`; source files carry
`SPDX-License-Identifier: Apache-2.0`. Paid modules (verification feed client, scheduler/Ultra
features, reports, licence gate, team console) are proprietary under `../pro/LICENSE-EULA.md`.
