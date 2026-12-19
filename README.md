# Tico Private AI Console — project folder

*A Tico Internet LLC product — ticointernet.com.*

**Repo:** <https://github.com/lordxmen2k/tico-private-ai-console> (private; this folder is the repo root).

The console is split into two folders by licence, so a public release contains only what we
choose to distribute.

| Folder | Licence | Contents | Distributed publicly? |
|---|---|---|---|
| [`core/`](core/README.md) | **Apache-2.0** (`core/LICENSE`) | The open-source core: live machine probe + readiness, and the eleven-screen console (v0.4: real local file verification against `console/data`, loopback-only runtime configuration with chat, document search, speed measurement and the three-question acceptance test; labelled synthetic fixture fallback), tests | Yes |
| [`data/`](core/README.md#local-data-directory-never-committed) | **not distributed** | Your local data directory: catalogue, model files, expected-hash pins, optional feed, optional `runtime.json` and documents folder. **Git-ignored — never committed.** | No |
| [`pro/`](pro/README.md) | **Proprietary commercial EULA** (`pro/LICENSE-EULA.md`) | Paid modules — verification feed client, scheduler/Ultra features, reports, licence gate, team console. **None built yet.** | No |

## The rule

A file is Apache-2.0 only when it carries `SPDX-License-Identifier: Apache-2.0`. Everything under
`pro/` — or any file without that header — is proprietary, all rights reserved, Tico Internet LLC.
Nothing in `pro/` may be copied into `core/` or into anything distributed publicly, and `core/`
must stay runnable on its own.

## Run v0.4 (all eleven screens)

Needs Python 3.10+. No third-party packages, nothing to install.

```
cd core
python -m tico_console
```

Opens `http://127.0.0.1:8788/`. The console reads `console/data/` when it holds a catalogue file
(`catalogue.json`); otherwise it falls back to the synthetic fixture in
`core/tico_console/sample_data.py` and labels every screen as a synthetic fixture.

Tests: `cd core` then `python -m pytest -q` (200 pass).

The console makes no external network calls. When a local runtime is configured, the optional
`console/data/runtime.json` may point only at a loopback address (`127.0.0.1`, `::1`, `localhost`);
any other host is refused before a connection is opened. Without `runtime.json` every runtime
screen says “No runtime configured” and invents nothing. Screen 1 is the live read-only machine
probe; screens 4 (check record), 5 (install verification) and 6 (deployment record) are computed
from the actual file on disk and the expected-hash pins in `console/data/pins.json`; Home reads
`console/data/feed.json` or shows an explicit “no feed configured” state; Chat, Document search,
Speed measurement and the Acceptance test talk only to the configured loopback runtime and write
results into the deployment record, which stays UNSIGNED. Layout, schemas and how to supply real
data are in [`core/README.md`](core/README.md). Product and licence design in
`../services/PRODUCT-SUGGESTION.md` §5.
