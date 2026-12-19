# pro/ — retired split notes (no code)

**Copyright 2026 Tico Internet LLC. All rights reserved.**

As of **v1.0.0** the console ships as **one self-contained Enterprise package**. The former
free-core/paid-modules split is retired: there is no paid feed, no plan tiers, no subscription and
nothing depends on a Tico server. This folder is kept for history only — it holds **no code** (only
this note and a mirrored copy of the Enterprise package licence), is not a separate distribution,
and `core/` never imports from it.

## Disposition of the planned modules

| Planned module | Disposition in v1.0.0 |
|---|---|
| Licence check (offline machine-bound Ed25519 licence) | **Built into the single package.** `core/tico_console/licensing.py` verifies a signed `console/data/licence.json` offline against the embedded issuer public key; unlicensed, the console serves only the licence page (`/licence`) and the licence API. Operator-only issuer CLI: `core/tico_console/licence_tool.py`. No Tico server is contacted and the private key never ships. See [`../LICENSING.md`](../LICENSING.md). |
| Verification feed client + signed records | **No feed.** There is no Tico server. Records keep keyed authentication (HMAC-SHA256 in `core/tico_console/recordauth.py`), unchanged. Local status and owner-supplied advisories are handled by the in-console security & model watch (`core/tico_console/watch.py`). |
| Reports / attestation (Deployment Record, quarterly report) | **Folded into the single package.** The deployment record, on-demand re-check and acceptance results are built into `core/` (`runtime_jobs.py`, `localdata.py`, `recheck.py`). No separate quarterly-report module is built in v1.0.0. |
| Capacity scheduler (roles, concurrent residency, fallback, priority queue) | **Not part of v1.0.0. Not built.** |
| Team console | **Not part of v1.0.0. Not built.** |

## Current documentation

- Overview and quick start: [`../README.md`](../README.md)
- Application and data schemas: [`../core/README.md`](../core/README.md)
- Enterprise package licence: [`../LICENSE-EULA.md`](../LICENSE-EULA.md)
- Licensing guide: [`../LICENSING.md`](../LICENSING.md)
- Version history: [`../CHANGELOG.md`](../CHANGELOG.md)
- Mirrored copy of the package licence kept here: [`LICENSE-EULA.md`](LICENSE-EULA.md)
