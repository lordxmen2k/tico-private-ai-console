# Tico Private AI Console — project folder

*A Tico Internet LLC product — ticointernet.com.*

**Repo:** <https://github.com/lordxmen2k/tico-private-ai-console> (private; this folder is the repo root).

The console is split into two folders by licence, so a public release contains only what we
choose to distribute.

| Folder | Licence | Contents | Distributed publicly? |
|---|---|---|---|
| [`core/`](core/README.md) | **Apache-2.0** (`core/LICENSE`) | The open-source core: live machine probe + readiness, and the seven-screen console (v0.2: Machine check live; steps 2–6 + Home sample-driven and labelled SAMPLE), tests | Yes |
| [`pro/`](pro/README.md) | **Proprietary commercial EULA** (`pro/LICENSE-EULA.md`) | Paid modules — verification feed client, scheduler/Ultra features, reports, licence gate, team console. **None built yet.** | No |

## The rule

A file is Apache-2.0 only when it carries `SPDX-License-Identifier: Apache-2.0`. Everything under
`pro/` — or any file without that header — is proprietary, all rights reserved, Tico Internet LLC.
Nothing in `pro/` may be copied into `core/` or into anything distributed publicly, and `core/`
must stay runnable on its own.

## Run v0.2 (all seven screens)

Needs Python 3.10+. No third-party packages, nothing to install.

```
cd core
python -m tico_console
```

Opens `http://127.0.0.1:8788/`. Tests: `cd core` then `python -m pytest -q` (101 pass).

Screens 2–6 and Home use synthetic sample data from `core/tico_console/sample_data.py` and are
labelled SAMPLE in the UI and API. The console makes no outbound network calls. Details in
`core/README.md`. Product and licence design in `../services/PRODUCT-SUGGESTION.md` §5.
