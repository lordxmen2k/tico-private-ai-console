# Verification captures

These PNGs are screenshots of the console's own web UI, driven in a headless browser against the
console server on `127.0.0.1` and a temporary copy of the git-ignored local data directory
(`console/data`) containing synthetic demo data. They are UI-state evidence: they show what each
screen **displays** in a given state. They are not benchmarks, not end-to-end product proofs, and
not evidence of answer quality.

## Stub-runtime disclosure (v04-05 through v04-09)

**Captures `v04-05-chat-answer.png` through `v04-09-deployment-record.png` were taken against a
loopback stub runtime** — the console's own test stand-in (`tests/fake_runtime.py`), serving on
`127.0.0.1` on an ephemeral port and configured as `local-runtime-demo` in the temporary
`runtime.json`.

- The stub returns a fixed answer and a **synthetic usage report** (42 prompt / 12 completion /
  54 total tokens) in a few milliseconds. Every token count, TTFT, total time and tokens/sec
  figure in those five images is therefore **synthetic**.
- The "Measured on this machine — decode ~378 t/s" label and the per-question timings in
  `v04-07`, `v04-08` and `v04-09` are **not this machine's performance** and must not be read as
  a benchmark of any model or hardware. They only prove that the screens display the measured
  fields after a run completes.
- **No real runtime has been exercised yet.** The console has been tested only against this stub
  on loopback; real timings require a real runtime behind `console/data/runtime.json`.
- Each of the five images now carries a visible banner along the bottom:
  `STUB RUNTIME — synthetic timings; NOT this machine's measured performance`.

## Stub-runtime disclosure (v05-05 and v05-06)

**Captures `v05-05-documents-ungrounded.png` and `v05-06-acceptance-ungrounded-no-support.png`
were taken against the same loopback stub runtime** (`tests/fake_runtime.py`, configured as
`local-runtime-demo` in a temporary `runtime.json`). The stub answered with a fixed marker-less
text and its synthetic usage report, so every timing and tokens/sec figure in those two images is
**synthetic** — not this machine's measured performance. Both carry the amber banner
`STUB RUNTIME — synthetic timings; NOT this machine's measured performance`.

`v05-04-documents-no-support.png` was taken with the stub configured as the runtime, but the stub
was **never called** (0 requests): the no-support gate stops the question before any runtime call.
It carries the amber banner `STUB RUNTIME configured but never called (0 requests) — nothing was
sent to the runtime`.

`v05-01`, `v05-02`, `v05-03` and `v05-07` used no runtime at all (the runtime chip reads
"No runtime configured" where the header shows it); the deployment captures show `Not measured`
and `NOT RUN` acceptance, and the re-check state comes from the real `recheck.run_recheck` run on
the temporary copy. The temporary record key for `v05-02`/`v05-03` was a synthetic demo string
written only into the temporary `data/record-key.txt` and deleted with the temp directory; no key
value is shown in any capture.

## Real-runtime discovery check (18 Dec 2026)

On 18 Dec 2026 a read-only discovery pass was made on the console host, looking for an inference
runtime already installed or already listening on loopback, and for local model files already
present. No inference process was running and no loopback port commonly used by local inference
servers was listening, so **no real runtime was exercised during this check**. Nothing was started,
installed, downloaded or changed, and `console/data/runtime.json` was not created. The runtime
screens therefore remain **stub/fixture-only** in every capture listed below.

The identity of whatever runtimes or model files exist on the host, and the prompts, documents and
results of any future real run, are deliberately kept out of this repository. A real run's
screenshots, records and reports live only in the git-ignored `console/data/` directory.

## Real-runtime smoke run (18 Dec 2026)

Later on 18 Dec 2026, with the operator's go-ahead, one real inference server was started on the
host, bound to `127.0.0.1` only, using a real local model file already on disk. The console was
exercised end-to-end against it: chat, document ask, the three-run speed measurement and the
three-question acceptance test. The run exposed two console defects the stub could not show: the
console never asked the runtime to include token usage in its streamed response, so the real
runtime reported no token counts and the speed measurement showed timings only; and the Documents
screen's answered/failed summary hint was immediately overwritten by the readiness refresh. The
runtime request now sends `stream_options: {"include_usage": true}` and reads a usage-only final
chunk (empty `choices`, usage object), and the Documents hint keeps its result text; both are
covered by tests. After the fixes the measured run reported token counts and a decode tokens/sec
figure.

The runtime identity, model name, prompts, documents, answers and all measured numbers from this
run are deliberately kept out of the repository. Its logs, records and any screenshots live only in
the git-ignored `console/data/real-run/` directory. No capture in this folder comes from the real
run; every image below remains the stub, fixture or demo-data capture disclosed above.

## Marker-only grounded check (18 Dec 2026)

A review of the real run's recorded acceptance output showed a case the grounded check
accepted wrongly: an answer that was only a citation marker (no prose at all) was recorded as
grounded, because the check only looked for a `[n]` marker. The check now strips every `[n]`
marker and counts the remaining words; an answer with a marker but fewer than
`MIN_ANSWER_WORDS = 3` remaining words is classified **marker only — no answer text** (amber in
the Documents screen and in each acceptance entry, citations still listed). An answer with no
marker is still **UNGROUNDED**, and the no-support gate is unchanged. The acceptance test is
**RECORDED** only when every question is answered with prose that carries a citation; a
marker-only answer keeps it **INCOMPLETE**. Each acceptance entry now records `marker_only`,
`answer_status` (`grounded`, `marker_only`, `ungrounded`, `no_support`, `error` or
`not_answered`) and `prose_words` alongside `grounded` and `no_support`. The UI copy states that
the console checks for prose plus a citation, not whether the cited passage really supports the
answer.

This change was verified with **stub tests only**: no runtime was started for it. The new tests
cover a bare marker, prose with a marker, prose without a marker, the server-streamed answer
summary, and an acceptance run where one of three answers is marker-only. The real run's
identities, prompts, answers and numbers remain only in the git-ignored `console/data/`
directory and are not shown in any capture.

## Container verification (19 Dec 2026)

The console was packaged as a container image and run for real on the host. The image is built
from the official `python:3.14-slim` base; the build needed the network to pull that base image
and to install pytest at build time (the console itself is standard library only). The container
runs as a non-root user (uid 10001), mounts a named volume at `/app/console/data` so nothing is
written into the repository, and publishes its port to the host loopback address `127.0.0.1`
only. The console answered on the published loopback port and reported version `0.6.0`.

The full test suite ran inside the container: **244 tests passed**. A separate in-container smoke
check (`tests/container_smoke.py`) created a synthetic data directory in a temporary folder,
started the loopback test stub and the console server in the same container, and exercised the
Chat, Document search, Speed measurement, Acceptance test and Deployment routes against the stub
(12 checks passed, 8 loopback runtime calls). All answers, tokens, timings and scores in that
check are the stub's synthetic values, not a real model's.

A real runtime was not exercised inside the container and no runtime or model file was
downloaded: a real runtime inside a container would need a runtime build for the container's
operating system, which is not installed here. The loopback-only runtime rule is unchanged — the
container does not reach a runtime in another container. No screenshots were added from this run;
the captures in this folder remain the earlier stub, fixture and demo-data captures disclosed
above.

## Container scope verification (19 Dec 2026, v0.6.1)

The console now reports whether it is running inside a container. Detection is standard library
only and needs no root: a marker file (`/.dockerenv`, `/run/.containerenv`), container tokens in
`/proc/1/cgroup` or `/proc/self/cgroup`, or the override `TICO_CONSOLE_SCOPE=container` /
`TICO_CONSOLE_SCOPE=host`. The scope reason names only the marker found, never a container or host
identity. In container scope the Machine check screen shows an amber banner, marks host-dependent
facts as the container's view, and states that the verdict and advice apply to the container only
(the hardware line says no hardware decision can be made from inside the container instead of
recommending an upgrade). Check and deployment records carry `probe_scope` and `scope_warning`,
covered by the keyed authentication tag. On a host run there is no banner and the screen is
unchanged.

Verified in the rebuilt container image: the suite passed inside the container (**255 tests**) and
the in-container smoke check now asserts that the machine check API and the UI index report
container scope. The host run was checked separately and reports `scope.kind: "host"` with no
banner. No screenshot was added for this change; it is covered by tests and the container run's
recorded output. Run identities, container IDs and hostnames are not recorded here.

## Runtime detection wording (19 Dec 2026, v0.6.2)

The Runtimes row on the Machine check screen previously named placeholder runtimes and reported
them "not installed" / "not found" on any machine that did not have them, which was a claim the
console cannot make. Runtime detection is now unconfigured by default: with no
`console/data/probe.json` the snapshot, the Runtimes row and both records say *Runtime detection is
not configured in this build … the console uses the runtime named in console/data/runtime.json.*
An owner may supply `label` + `executable` entries in the git-ignored
`console/data/probe.json`; each is looked up on `PATH` (win32 hosts use `PATHEXT`) and reported by
label as found or not found. Missing, unreadable, empty, malformed or invalid files fall back to
the unconfigured wording with a short reason. The shipped package and UI no longer contain
placeholder runtime names, and the sidebar footer shows the version from `/api/health` rather than
a hardcoded old label.

Verified by the unit suite on the host (**301 passed, 1 POSIX-only test skipped**; 302 tests) and
by restarting only the console against the same local data directory to confirm the Runtimes row
shows the unconfigured wording with no `probe.json` present. No screenshot was added for this
change and no capture, record or other artefact from the live host run is stored in the repository.

## v0.7.0 — model providers

Providers are owner-configured only in the git-ignored `console/data/providers.json`; every
provider ships disabled and the shipped example (`console/providers.example.json`) carries
placeholders only. The live check on port 8791 ran the console against the local data directory
with one owner-enabled read-only remote catalog: the Models screen showed the unchanged **Local
models** list above a separate **Remote catalogs** section with the provider state and its cached
entries flagged as informational, the **Refresh catalogs** action re-read the provider's catalog
and updated the cached list and fetch time, and the **Settings — providers** screen showed the
provider state, auth source and cache age without displaying any token. With the provider host
unreachable, the same screens kept showing the last good cached list with its age and the
provider's error state, and the local model list was unchanged. Offline behaviour was also checked
against the cached list without a refresh. Captures from the live run contain real catalog names
and stay under the git-ignored `console/data/local-run/`; none are committed, and no token value
appears in any payload, log, cache or capture. The suite covers config parsing, env and file
tokens, redaction, unreachable/rate-limited/malformed/bad-token/redirect cases, cache retention
and the provider API routes; see `core/README.md` §Tests.

## v1.0.0 — offline machine-bound licence and security & model watch (19 Dec 2026)

The console now verifies a signed licence file at `console/data/licence.json` offline (Ed25519 with
the issuer public key embedded in `core/tico_console/licensing.py`; no Tico server contacted,
nothing reported). A licence was issued for this machine with the operator-only issuer CLI
(`python -m tico_console.licence_tool issue`; its private key is kept outside the repository) and
placed in the git-ignored `console/data/`. Live checks on the worktree build (port 8791, same local
data directory):

- **Unlicensed (no `licence.json`).** `GET /api/licence` returned `licensed: false`, `reason_code:
  missing` and the machine code; `GET /` served the licence page; `/api/health` and `/app.js`
  answered `403` with `error_code: "unlicensed"`.
- **Issuing the licence while the server was running** flipped `GET /api/licence` to `licensed:
  true` (hardware binding, firmware UUID primary) without a restart; `/api/health`, `/`, `/licence`,
  `/app.js`, `/api/home`, `/api/watch` and `/api/providers` answered `200`, and `POST
  /api/licence/check` returned the licensed status.
- **Moving `licence.json` aside** flipped the running server back to `licensed: false`
  (`reason_code: missing`) with `/api/health` → `403` and `/` serving the licence page (machine code
  and Copy button present); restoring the file flipped it back to licensed, again without a restart.
- **Headless browser.** The licence page showed Licensed, the licence id, customer label, version
  line `1.x`, term "Perpetual for version line 1.x", issuer key id and the machine code. Unlicensed,
  `/` showed the licence page with status Not licensed, the reason, the machine code, Copy / Check
  now buttons, and the "Open the console" link hidden. The main app sidebar showed the Licence link
  and `v1.0.0` from `/api/health` when licensed.
- **Network blocked.** In a process where `socket.socket.connect`, `socket.create_connection` and
  `socket.getaddrinfo` were replaced by a raiser, `licensing.LicenceChecker(...).status(force=True)`
  on the same data directory returned `licensed: true` — licence verification makes no network call.
- **Private key absent.** The issuer private key value and its prefix were searched across the
  worktree, the main `console/` folder and the data directory: 0 hits; the public key is embedded in
  `licensing.py` as intended.

Captures from the live run contain the real machine code and host facts and stay under the
git-ignored `console/data/local-run/` (`v100-licence-licensed.png`,
`v100-licence-unlicensed.png`, `v100-home-licensed.png`); none are committed. No raw hardware
identifier appears in any payload, log, capture or record — the machine code carries salted hashes
only. The unit suite in the worktree: **604 passed, 1 skipped** (605 tests).

## v1.0.1 — runtime start/stop and read-only OS security updates (19 Dec 2026)

Live checks on the worktree build (port 8791, same git-ignored `console/data`; a second temporary
data directory on port 8792 for the start/stop run):

- **Version and read-only state on 8791.** `GET /api/health` returned `version: "1.0.1"`. With no
  `runtime-control.json` in the real data directory, `GET /api/runtime/control` reported the
  configured loopback runtime as `running` (endpoint reachable), `configured: false`,
  `can_start: false`, `can_stop: false`, manager "outside this console" and the note that no local
  start action is configured; the payload contained no `command`, `args` or `cwd` key.
  `POST /api/runtime/start` with a body naming another command/path/argument answered `409
  not_configured` without echoing the body, and `POST /api/runtime/stop` answered `409 not_tracked`;
  the running runtime stayed reachable and no `runtime-process.json` was created.
- **Start/stop on the temporary instance (port 8792).** With a temporary data directory (copy of
  the licence and catalogue, loopback `runtime.json` on an unused port and a `runtime-control.json`
  whose start command is a harmless loopback child process that only sleeps), `GET
  /api/runtime/control` showed `stopped`, `can_start: true`, `can_stop: false`. `POST
  /api/runtime/start` with a body naming another command was answered `200` with a started PID and
  the body ignored; the control payload then showed `running`, `can_stop: true`, the tracked PID
  matching, and `runtime-process.json` existed with `pid` and `identity` and no command text.
  `POST /api/runtime/stop` (again with a foreign body) answered `200`, `stopped: true`, `forced:
  false`, `graceful_delivered: true` in about 1.1 s; the record was removed, the child process was
  gone, the control payload showed `stopped`, and a second stop answered `409 not_tracked`.
- **OS security updates on 8791.** `GET /api/machine` carried `os_updates` from the host's local
  update cache: `state: "unavailable"`, `count: null`, the plain reason that no completed local
  update scan was found, and the admin list and install commands as text (the install command is
  multi-line). `GET /api/check-record` and `GET /api/deployment` carried the same `os_updates`
  section. The watch's startup check ran the sixth check (`os_updates`, state unavailable, mapped
  to UNAVAILABLE) and added the local notification `OS security updates — UNAVAILABLE`; the saved
  result lists all six checks. Nothing was installed, no administrator rights were requested and
  nothing was rebooted.
- **Headless browser on 8791.** Home showed the **Local runtime — start / stop** card with
  `RUNNING`, the endpoint state, "not started by this console — it is never stopped from here" and
  no visible Start/Stop buttons; the Machine check showed the `OS security updates` block with the
  `UNAVAILABLE` state, the reason and two admin command blocks; the watch panel listed the OS
  security updates check; no page errors.

Captures from this run (`v101-home.png`, `v101-machine-check.png`) contain real host facts and stay
under the git-ignored `console/data/local-run/`; none are committed. The temporary data directory
was deleted after the run. No real command output is committed: unit tests use synthetic text only.
The unit suite in the worktree: **667 passed, 1 skipped** (668 tests).

## v1.0.2 — proof pack, model licence ledger, boundary proof (19 Dec 2026)

Live checks on the worktree build (port 8791 against the same git-ignored `console/data`; a second
temporary data directory on port 8792 with a loopback stub runtime and zero enabled providers):

- **Version on 8791.** `GET /api/health` returned `version: "1.0.2"`.
- **Model licence ledger on 8791.** `GET /api/licence-ledger` returned `data_source: "local"`,
  `sample: false`, `owner_file.present: false` with the note pointing at
  `model-licences.example.json`, and two model rows hashed live from disk (64-character SHA-256
  matching the pin in `pins.json`, format GGUF, source label "Local file — no provider source
  recorded", added-at from the file's modification time labelled as such, licence name taken from
  `catalogue.json`, restriction "Not recorded — the owner has not stated whether this licence
  restricts commercial use"). `provider_statements` listed the one enabled provider and its 30
  cached catalog models, every row labelled "Provider's statement — not checked by this
  console" with licence "not stated" where the provider reported none. The disclaimer states the
  console does not fetch, read or interpret licence terms and that nothing is legal advice.
- **Boundary proof on 8791.** The enabled provider's startup watch refresh made one read-only
  HTTPS GET (purpose `watch_suggestions`, outcome ok, HTTP 200); `GET /api/boundary` showed
  `total_entries: 1`, one destination (scheme https, 1 request), `providers.enabled: 1`,
  `outbound_possible: true`, and statements for what leaves and what never leaves the machine.
  The log line holds only `time`, `scheme`, `host`, `path`, `purpose`, `provider`, `method`,
  `outcome`, `http_status` — no query string, token, header or body. `POST
  /api/boundary/acceptance` with the real data directory answered `409 providers_enabled` (the
  provider stays enabled), added no egress entry and recorded nothing; `providers.json` was not
  touched.
- **Proof pack on 8791.** `GET /api/proof-pack?model=local-demo-7b&need=documents&context=8000`
  answered `200 text/html; charset=utf-8` with
  `Content-Disposition: attachment; filename="proof-pack-local-demo-7b-DR-LOCAL-20261219-c6b8a4ea.html"`
  (30,385 bytes): no `<script`, no `<link`, no external URL, no `@import`, inline `@media print`
  CSS, the "made with the record key" and "does not prove who made" wording, the tag-verify steps
  and the AUTHENTICATED record block.
- **No-network acceptance on the temporary instance (port 8792).** With a temporary data
  directory (licence, catalogue, pins, model files and docs copied; a synthetic
  `model-licences.json` recording one model as restricting commercial use; no `providers.json`;
  a loopback stub runtime) `GET /api/licence-ledger` showed `owner_file.present: true`,
  `recorded_count: 1` and `summary: {total: 2, restricts: 1, does_not_restrict: 0, not_recorded: 1}`.
  Document indexing returned 3 indexed / 3 skipped. `POST /api/boundary/acceptance` answered
  `200`, status `recorded`, with `no_network: {requested: true, providers_enabled: 0,
  providers_configured: 0, egress_entries_before: 0, egress_entries_after: 0, outbound_requests:
  0, verified: true}`; the stub runtime received exactly 3 calls, no `egress-log.jsonl` was
  created, the saved `acceptance.json` carried the same `no_network.verified: true`, and
  `GET /api/boundary` afterwards showed `total_entries: 0`, `providers.enabled: 0`,
  `outbound_possible: false`. The temporary directory was deleted after the run.
- **Headless browser on 8791.** The sidebar shows **Model licence ledger** and **Boundary proof**
  under Records; the ledger screen shows the REAL LOCAL DATA banner, the summary, both model
  cards (size, SHA-256 with pin match, format, source, added-at, licence, commercial-use flag,
  recorded by) and the provider-reported licences card (bounded to 38vh with its own scroll, each
  row labelled as the provider's statement); the boundary screen shows the never-leaves and
  leaves statements, the destination card with the logged request, the recent-requests line, the
  no-network acceptance card with the honest status "1 provider(s) enabled — disable them in
  console/data/providers.json to run the no-network test", and the egress log footer; Deployment
  shows the **Download proof pack (HTML)** button; no page errors. A layout overlap found in the
  first pass (the long provider-reported card squeezing the model list) was fixed in
  `console.css` and re-checked.

Captures from this run (`v102-ledger.png`, `v102-boundary.png`, `v102-ledger-models.png`) contain
real host and provider data and stay under the git-ignored `console/data/local-run/`; none are
committed. The unit suite in the worktree: **697 passed, 1 skipped** (698 tests).

## Pre-v0.4 captures (v03-*) are fixture or demo-data captures

The `v03-*` images were taken before the runtime screens existed. They use the labelled synthetic
fixture (`sample_data.py`) or the synthetic demo data in the git-ignored `console/data`:
demo catalogue, demo pins, demo feed and a synthetic `Local Demo 7B (synthetic)` model file. Model
names, check records, hashes and timings shown there are demo content, not real model or vendor
data. `v03-01-machine-check.png` is the only capture whose header facts come from the capture
host's real read-only machine probe (shown with generic hardware labels).

## Captures

| File | What it shows | What it does not prove |
|---|---|---|
| `v03-01-machine-check.png` | Live read-only probe screen on the capture host: generic OS/CPU/GPU/disk labels, real core count / VRAM / disk free, readiness verdict. | Anything about model speed or a real deployment; it is a probe snapshot. |
| `v03-02-need.png` | "What you need" screen with a need selected (static product copy). | Any plan, price or client data (none configured locally). |
| `v03-03-models.png` | Model chooser with fit estimate against the live probe, using the demo catalogue. | Real model availability or real fit for any real model file. |
| `v03-04-check-record.png` | Check record for `local-demo-7b` computed from the demo file on disk against the demo pin. | Any real model's licence, size or verification. |
| `v03-05-install.png` | Install & wire screen with the demo file verified against its demo pin; nothing downloaded. | That any model was downloaded or installed. |
| `v03-06-deployment-record.png` | v0.3 unsigned local deployment record (before runtime wiring; measured "Not measured", acceptance "not run"). | Any measurement or acceptance result. |
| `v03-07-home-feed.png` | Home & feed with the demo feed item from `console/data/feed.json`. | A live feed service (none exists). |
| `v03-08-home-no-feed.png` | Home & feed with the explicit "No feed configured" empty state. | Feed behavior for any real feed. |
| `v03-09-install-refused.png` | Install screen refusing a pointed file whose hash/pin did not match (demo data). | Real tamper detection against a real model's pin. |
| `v04-01-chat-no-runtime.png` | Chat screen with no `runtime.json`: "No runtime configured" chip and note, input and Send disabled. | That a runtime was absent on any other machine; it is the unconfigured state. |
| `v04-02-documents-no-runtime.png` | Document search with no runtime: local index of the demo `docs` folder (3 files / 4 chunks indexed, 3 skipped with reasons); Ask disabled with the notice. | Retrieval quality or that any question was answered. |
| `v04-03-benchmark-no-runtime.png` | Speed measurement with no runtime: Run disabled, "Not measured" state. | Any timing. |
| `v04-04-acceptance-no-runtime.png` | Acceptance test with no runtime: readiness ticks (runtime ✕, model ✓, index ✓), Run disabled, `NOT RUN`. | Any acceptance result. |
| `v04-05-chat-answer.png` | Chat answer **streamed from the loopback stub runtime**; verified model record tied to the chat (demo file SHA-256); **banner: stub runtime, synthetic timings**. | Any real model output, real timing, or real runtime compatibility. |
| `v04-06-documents-ask.png` | Document search index, question and answer **from the stub runtime** with two chunk citations (file, lines, score, "cited in answer"); **banner: stub runtime, synthetic timings**. | Answer correctness, retrieval quality, or real timing. |
| `v04-07-benchmark.png` | Speed-measurement layout after 3 runs against the **stub runtime**: per-run table, medians, token source; **banner: stub runtime, synthetic timings**. | **This machine's performance** — the ~378 t/s figures are synthetic stub output. |
| `v04-08-acceptance.png` | Acceptance screen after 3 questions against the **stub runtime**: per-question answer, citations, synthetic timings, reviewer decision "not recorded"; **banner: stub runtime, synthetic timings**. | Correctness of answers or real timing; no reviewer decision was made. |
| `v04-09-deployment-record.png` | Un-signed deployment record showing the stub-runtime measured label, indexed data line and recorded acceptance test; **banner: stub runtime, synthetic timings**. | That the record is signed or that the performance figures are real. |
| `v04-10-non-loopback-refused.png` | Chat screen with `runtime.json` pointing at a non-loopback host (`192.168.1.10`): refused before any connection with `No runtime configured — Refused: …`; Send disabled. | That any host was contacted (none was). |
| `v05-01-check-record-unauthenticated.png` | Check record with no record key configured: `Record authentication` panel shows `UNAUTHENTICATED`, the reason (set `TICO_CONSOLE_RECORD_KEY` or create the git-ignored `console/data/record-key.txt`), the "keyed authentication (HMAC-SHA256), not a public signature; anyone holding the key can produce a valid tag" note, and Verify tag / Save JSON buttons. | That any key exists or that the tag is a public signature. |
| `v05-02-check-record-authenticated-verified.png` | Same check record in a temp copy with a temporary synthetic `record-key.txt`: `AUTHENTICATED` pill, HMAC-SHA256 scheme, tag, key source "console/data/record-key.txt", after clicking **Verify tag** → `✓ Tag match — the record content matches its HMAC-SHA256 tag (file key)`. No key value is displayed. | That the key belongs to the owner, that a hand edit was tested in this image (unit/CLI tests and the exercise do that), or that this is a public signature. |
| `v05-03-deployment-recheck-authenticated.png` | Deployment record after `recheck.run_recheck` on the temp copy: `Latest re-check — MATCHED — 1 of 1 pinned files match · latest re-check …`; signature note explaining unsigned + keyed HMAC-SHA256; `Record authentication` panel `AUTHENTICATED` with tag and `✓ Tag match` after Verify tag; measured `Not measured`, acceptance `NOT RUN`. | Any measurement, acceptance result, or public signature. |
| `v05-04-documents-no-support.png` | Document search with retrieval config line `BM25 (k1=1.5, b=0.75) · phrase boost 0.5 · min score 0.15 · top 4 · config defaults`; question "weather forecast tomorrow" → amber `No supporting passage was found. The best chunk score is 0, below the minimum 0.15. Nothing was sent to the runtime — no answer was attempted.`; **banner: stub runtime configured but never called (0 requests)**. | Retrieval quality in general; the stub was configured but the console never contacted it. |
| `v05-05-documents-ungrounded.png` | Document search answer **from the stub runtime** with a marker-less response: amber `UNGROUNDED — the answer cited no retrieved chunk (no [n] marker in the answer)` notice, citations listed with `sent, not cited`; **banner: stub runtime, synthetic timings**. | Answer correctness, retrieval quality, or real timing (stub answer; synthetic timings). |
| `v05-06-acceptance-ungrounded-no-support.png` | Acceptance screen after three questions against the **stub runtime**: Q1/Q2 answered marker-less and marked `UNGROUNDED` (amber blocks, "sent, not cited"), Q3 recorded as `NO SUPPORT` — "No supporting passage was found — the best chunk score (0.0) is below the minimum (0.15). Nothing was sent to the runtime."; status INCOMPLETE; **banner: stub runtime, synthetic timings**. | Correctness of answers, real timing, or that a real runtime was used. |
| `v05-07-deployment-recheck-changed.png` | Deployment screen blocked after the temp copy's model file was altered: `NOT VERIFIED`, refusal with computed vs pinned SHA-256, and `Latest re-check — CHANGED OR MISSING — 1 of 1 pinned files failed re-check (local-demo-7b) · latest …`. | That the real demo model was modified (only a temporary copy was) or that this is a completed deployment record. |

## Not shown by any capture

- Real runtime behavior, real model answers, real tokens/sec, start-up time, memory use, or
  compatibility with any specific runtime implementation.
- A public-key signature over records: records carry keyed authentication (HMAC-SHA256) when a
  record key is configured, and anyone holding the key can produce a valid tag. (Licence files use
  the pure-stdlib Ed25519 in `licensing.py`; the live licence states are described in the v1.0.0
  section above.) There is no live feed, no scheduling daemon and no downloads.
