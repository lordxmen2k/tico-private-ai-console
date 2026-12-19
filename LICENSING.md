# Licensing — Tico Private AI Console

Plain-language guide for a customer running the console. The legal terms are in
[`LICENSE-EULA.md`](LICENSE-EULA.md); this page explains what the licence file is, how to get one
and what happens when hardware changes.

## What the licence is

The console is one self-contained Enterprise package. A licence is a small signed JSON file
(`licence.json`) that says who the licence is for, which version line it covers and which machine it
is bound to. The console checks it locally at start and whenever you press **Check now** on the
licence page.

- **No Tico server is contacted.** The signature is verified with an Ed25519 public key built into
  the console; verification works with the network off.
- **The licence file is bound to one machine.** The console builds a fingerprint of this machine
  from stable identifiers and stores only salted SHA-256 hashes of them — raw identifiers never
  leave the machine and never appear in the licence, the licence page or the logs.
- **Nothing is reported anywhere.** There is no usage reporting, telemetry or phone-home.

A licence carries these fields:

| Field | Meaning |
|---|---|
| `licence_id` | Unique identifier for this licence |
| `customer` | Customer label shown on the licence page |
| `machine_fingerprint` | SHA-256 of the canonical machine fingerprint (salted hashes only) |
| `version_line` | Version line covered — for this release, `1.x` |
| `perpetual` | `true` when the licence never expires within that version line |
| `expiry_date` | For a yearly licence only (for example a future 2.x line); `null` for a perpetual 1.x licence |
| `issue_date` | Date the licence was issued |
| `issuer_key_id` | Which Tico issuer key signed the file |

The file also carries the machine binding itself (binding kind, primary component and salted
component hashes) and the Ed25519 signature over all of it.

## Find your machine code

1. Start the console (`cd core`, then `python -m tico_console`) and open `http://127.0.0.1:8788/`.
2. Click **Licence** in the sidebar, or open `http://127.0.0.1:8788/licence` directly.
3. The **This machine** card shows the **machine code** — a long code that starts with `TICO1-`
   and contains only salted hashes. Press **Copy machine code**.

The licence page works even when the console is not licensed, so you can always read the machine
code and the plain reason the console is refusing to run. If the licence file is missing or
unreadable, the page shows the machine code for a reissue.

## What to send Tico

Email the machine code, your organisation name (the customer label you want on the licence) and
your order reference to **contact@ticointernet.com**. Tico signs a licence for that machine code
with the issuer private key (kept outside the console and never shipped) and sends you back one
`licence.json` file. The operator-only issuer tool that signs licences is not part of the console
runtime and refuses to run without an explicit private-key path.

## Where to put the licence file

Save it as:

```
console/data/licence.json
```

The data directory is the one the console uses (default `console/data` beside `core/`; override
with `--data-dir` or `TICO_CONSOLE_DATA_DIR`). It is git-ignored and never committed. The licence
page **Check now** button re-reads the file immediately; you do not need to restart the console.

## What a licensed console shows

Open `/licence` and you should see:

- the banner **Licensed for this machine**;
- **Status: Licensed**, the reason, licence id, customer, version line (`1.x`), term
  (**Perpetual for version line 1.x**), issue date and issuer key id;
- **Binding** — for example `TPM 2.0 endorsement key` or `Hardware identifiers (firmware UUID,
  CPU, system disk, graphics)`; and
- the same machine code as before.

With a valid licence every screen and API route works as before.

## What happens when it is not licensed

The console still starts, but it serves **only** the licence page and its API:

- `/`, `/licence`, `/licence.html`, the page's script and stylesheet;
- `GET /api/licence` and `POST /api/licence/check`.

Every other page and every other API route is refused with the HTTP status `403` and a plain
reason (for example *"No licence file was found in the console data directory…"*). There is no
override switch, no command-line flag and no environment variable to bypass this. When a valid
licence file for this machine is in place, the other screens return without a restart.

## How the machine binding works

The console chooses the binding at runtime, in this order:

1. **TPM binding** — when a TPM 2.0 endorsement key is present and reachable, the licence is bound
   to a salted hash of it. The raw endorsement-key value is never stored or sent.
2. **Hardware binding** — otherwise the console uses the weighted set **firmware UUID** (the
   primary identifier when readable), **CPU**, **system disk** and **graphics adapters**. Only
   salted SHA-256 hashes are kept.
3. **Volume binding (weaker)** — inside a container there is no stable hardware identity. The
   licence page says this plainly and the console binds the licence to a random data-volume
   identity token stored in the data directory (`console/data/volume-id`) instead. The same weaker
   binding is used on a host where no hardware identifier is readable. Keep the data directory
   intact; moving to a new volume needs a reissue.

### The tolerance rule (one rule, always the same)

- The binding kind must match (a TPM-bound licence is not accepted on a hardware-bound machine and
  vice versa).
- For TPM and volume bindings the anchor hash must match exactly.
- For a hardware binding the **primary** component (firmware UUID when readable, otherwise the
  system disk) must match exactly, and **at most one secondary component** (CPU, the other disk,
  graphics) may differ. A missing component counts as different.

So changing one graphics adapter or one secondary disk keeps the licence working. Changing the
primary identifier or the TPM endorsement key does not; ask for a reissue with the new machine
code.

## Hardware change and reissue

If the machine code changed beyond the tolerance rule, the licence page shows **Not licensed** with
the plain reason that the licence was issued for a different machine and displays the new machine
code. Email that machine code to Tico for a reissue. If the old licence was a perpetual 1.x
licence, the reissued licence is perpetual for `1.x` as well unless the order says otherwise.

## Updates within 1.x and new version lines

- The Enterprise licence is **perpetual for the version line it covers (1.x)**. Every 1.x update
  is included, and nothing expires within 1.x. A 1.x licence has no expiry date.
- A future major version line (2.0 and later) is **not** covered by a 1.x licence. It needs its
  own yearly licence, which carries an `expiry_date`; when that date has passed the console shows
  **expired** on the licence page and returns to the licence-page-only state until a new licence
  for the new version line is installed. A licence for `2.x` is refused by a `1.x` console (and
  the other way round) with the plain reason showing both version lines.

## Honest limits

- **An administrator who can modify the software on this machine can bypass an offline check.**
  The console ships no bypass, no override flag and no key inside the package, but it cannot
  prevent someone with full control of the machine and its files from editing the code. The
  licence is a commercial term and an honesty check, not tamper-proof DRM.
- **Nothing is reported.** The console makes no outbound call to check the licence and cannot
  detect offline tampering from outside.
- **The issuer private key must never be placed in the console data directory.** The console
  refuses to start if it finds issuer private-key material inside its data directory. Keep it in
  the operator's own store, outside the repository and outside `console/data/`.
- **Salted hashes, not raw identifiers.** The machine code, licence file and API contain only
  salted SHA-256 hashes; raw hardware identifiers never leave the machine and are never written to
  the licence, logs or API responses.
