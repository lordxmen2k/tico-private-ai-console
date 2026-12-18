# pro/ — proprietary modules

**Copyright 2026 Tico Internet LLC. All rights reserved.** Not open source — see
[`LICENSE-EULA.md`](LICENSE-EULA.md).

Paid modules live here and only here, so the open-source `core/` never carries them and a public
release of `core/` does not distribute them.

| Planned module | Tier | Status |
|---|---|---|
| Licence gate (offline Ed25519 licence check) | all paid tiers | not built |
| Verification feed client + signed records | Pro / Ultra | not built |
| Reports / attestation (Deployment Record, quarterly report) | Pro / Ultra | not built |
| Capacity scheduler (roles, concurrent residency, fallback, priority queue) | Ultra | not built |
| Team console | Ultra | not built |

Rules:

- Never import from `pro/` inside `core/`; `core/` must stay runnable as Apache-2.0 on its own.
- Nothing here gets copied into `core/` or into any public release or public repo.
- Product design: `../../services/PRODUCT-SUGGESTION.md` §4.3 and §5.
