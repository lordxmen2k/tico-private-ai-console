# Tico Private AI Console — project folder

*A Tico Internet LLC product — ticointernet.com.*

**Repo:** <https://github.com/lordxmen2k/tico-private-ai-console> (private; this folder is the repo root).

The console is split into two folders by licence, so a public release contains only what we
choose to distribute.

| Folder | Licence | Contents | Distributed publicly? |
|---|---|---|---|
| [`core/`](core/README.md) | **Apache-2.0** (`core/LICENSE`) | The open-source core: live machine probe + readiness, and the seven-screen console (v0.3: real local file verification against `console/data`, labelled synthetic fixture fallback), tests | Yes |
| [`data/`](core/README.md#local-data-directory-never-committed) | **not distributed** | Your local data directory: catalogue, model files, expected-hash pins, optional feed. **Git-ignored — never committed.** | No |
| [`pro/`](pro/README.md) | **Proprietary commercial EULA** (`pro/LICENSE-EULA.md`) | Paid modules — verification feed client, scheduler/Ultra features, reports, licence gate, team console. **None built yet.** | No |

## The rule

A file is Apache-2.0 only when it carries `SPDX-License-Identifier: Apache-2.0`. Everything under
`pro/` — or any file without that header — is proprietary, all rights reserved, Tico Internet LLC.
Nothing in `pro/` may be copied into `core/` or into anything distributed publicly, and `core/`
must stay runnable on its own.

## Run v0.3 (all seven screens)

Needs Python 3.10+. No third-party packages, nothing to install.

```
cd core
python -m tico_console
```

Opens `http://127.0.0.1:8788/`. The console reads `console/data/` when it holds a catalogue file
(`catalogue.json`); otherwise it falls back to the synthetic fixture in
`core/tico_console/sample_data.py` and labels every screen as a synthetic fixture.

Tests: `cd core` then `python -m pytest -q` (130 pass).

The console makes no outbound network calls. Screen 1 is the live read-only machine probe; screen
4 (check record), 5 (install verification) and 6 (deployment record) are computed from the actual
file on disk and the expected-hash pins in `console/data/pins.json`; Home reads
`console/data/feed.json` or shows an explicit “no feed configured” state. Layout, schemas and how
to supply real data are in [`core/README.md`](core/README.md). Product and licence design in
`../services/PRODUCT-SUGGESTION.md` §5.
