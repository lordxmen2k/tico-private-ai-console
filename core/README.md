# Tico Private AI Console — core (v0.1: Machine check)

A Tico Internet LLC product · ticointernet.com

**Licence: Apache-2.0** (`LICENSE`). This is the open-source core folder; proprietary paid modules
live in `../pro/` (commercial EULA) and are never part of this tree.

This is the first working slice of the seven mockup screens: **step 1 of 6, the Machine check**.
It reads this machine (read-only), shows what it found, and returns a readiness verdict with what
that means for the buyer. It is a real local app, not a mockup: the numbers on screen come from
this machine at the moment you click *Re-run probe*.

## Status

- **Built and tested (v0.1):** the read-only probe, the readiness assessment, the local server
  and the live Machine check screen. 43 tests pass.
- **Designed, not built yet:** steps 2–6 (need → model fit → check record → install & wire →
  deployment record), the Home feed, the licence. See `../../mockups/` for the screens and
  `../../services/PRODUCT-SUGGESTION.md` for the product rules.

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

## What it reads — and what it never does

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
answers `GET`/`HEAD` only, serves static files from `web/` behind a path-traversal guard, and
sends `Cache-Control: no-store` on every response.

## Readiness rules (the thresholds)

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
returns `"measured": false` and the screen prints the basis under *What this means for you*.
The install step (step 5, not built) is what measures the real machine.

## HTTP API

| Route | Returns |
|---|---|
| `GET /api/health` | `{"ok": true, "service": "tico-console", "version": "0.1.0"}` |
| `GET /api/machine` | `{"machine": <probe snapshot>, "assessment": <verdict, tiles, lines, basis>}` — runs a fresh probe on each call |
| `GET /` | the Machine check screen (`web/index.html`, `app.js`, `console.css`) |

## Tests

```
cd console/core
python -m pytest -q
```

43 tests: nvidia-smi / os-release / meminfo / cpuinfo / Windows product-name / arch parsers with
fixture text; nvidia-smi failure handling; every assessment tier boundary and tile rule; a live
probe against this host; every server route, the traversal guard, response headers, HEAD, and
POST rejection. `verification/live-machine-check.png` is the live screen rendered against this
machine (Windows 11 Home, RTX 4070 SUPER 12 GB, i7-14700F, 63.7 GB RAM, Ollama + Docker present).

## Layout

```
console/
  core/              ← this folder — Apache-2.0
    tico_console/
      __init__.py      version
      probe.py         read-only machine facts (pure parsers + collectors)
      assess.py        readiness verdict and screen copy (pure function)
      server.py        threaded localhost HTTP server: API + static
      __main__.py      `python -m tico_console`
    web/
      index.html       Machine check screen
      app.js           fetches /api/machine and fills the screen
      console.css      shared styles (same palette as ../../mockups)
    tests/             pytest suite
    verification/      live-screen evidence screenshot
    pyproject.toml     metadata + pytest config (no runtime dependencies)
    LICENSE            Apache-2.0
  pro/               proprietary paid modules — commercial EULA (../pro/README.md)
```

## Next

1. Step 2 — *What you need* (chat · documents/CSV · fine-tune hand-off), stored locally.
2. Step 3–4 — model fit against a catalog that carries real check records (source commit,
   SHA-256, format, licence, scanner result); never a catalog with placeholder hashes.
3. Step 5–6 — pinned install via Ollama, hash check after download, test questions on the
   client's data, the Deployment Record PDF.
4. Licence file (Ed25519, offline) and the Pro/Ultra feature gates from
   `../../services/PRODUCT-SUGGESTION.md` — paid modules live in `../pro/`.

## Licence

Apache License 2.0 — Copyright 2026 Tico Internet LLC. See `LICENSE`; source files carry
`SPDX-License-Identifier: Apache-2.0`. Paid modules (verification feed client, scheduler/Ultra
features, reports, licence gate, team console) are proprietary under `../pro/LICENSE-EULA.md`.
