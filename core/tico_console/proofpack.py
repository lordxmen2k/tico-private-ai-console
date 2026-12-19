# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.proofpack — printable, self-contained proof pack (HTML).

One document that turns a check record and the deployment record into a
report that prints cleanly to PDF: machine facts, model file hash, speed
measurement, acceptance result, OS-update state, licence state, date and the
records' keyed authentication (HMAC-SHA256) tags with a plain explanation of
what a matching tag proves — the record was made with the record key and has
not changed — and what it does not prove — who made it.

The document is one HTML file with inline styles only: no scripts, no external
fonts, no links, no network resource of any kind. It works with no network
connection and everything in it is escaped before it is written.
"""

from __future__ import annotations

import html
import json
import re

from . import __version__

AUTH_EXPLANATION = (
    "These records are not publicly signed. Each carries keyed authentication "
    "(HMAC-SHA256). A matching tag proves the record was made with the record "
    "key and has not changed since it was tagged. It does not prove who made "
    "it — anyone holding the record key can produce a valid tag. It also does "
    "not prove that the facts in the record are true."
)
VERIFY_STEPS = (
    "Save the JSON block for a record from this pack to a file on this machine "
    "(for example check-record.json).",
    "Command line: from the console core directory run "
    "python -m tico_console --verify-record check-record.json with the same "
    "record key configured (TICO_CONSOLE_RECORD_KEY or "
    "console/data/record-key.txt). Exit 0 = match, 1 = unauthenticated, "
    "2 = mismatch or unreadable.",
    "Local console: POST the record JSON to the console's /api/verify-record "
    "route and read the status field — match means the content still matches "
    "its tag; mismatch means the record was edited after it was tagged or was "
    "tagged with a different key.",
    "No network connection is needed for either check — verification uses the "
    "record key on this machine only.",
)

_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#eef0ec;color:#1c2420;font:14px/1.5 sans-serif}
.pack{max-width:900px;margin:0 auto;padding:28px 26px 48px;background:#ffffff}
h1{font-size:24px;margin:4px 0 6px}
h2{font-size:16px;margin:26px 0 8px;padding-bottom:4px;border-bottom:1px solid #cfd6cf}
h3{font-size:13px;margin:14px 0 6px;text-transform:uppercase;letter-spacing:.05em;color:#4a564f}
p{margin:6px 0}
.kicker{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#3c6b52;font-weight:700}
.sub{color:#55625b;font-size:13px}
.mono{font-family:monospace;font-size:12px;word-break:break-all}
table{width:100%;border-collapse:collapse;margin:6px 0 12px}
th,td{text-align:left;vertical-align:top;padding:5px 8px;border-bottom:1px solid #e2e7e2;font-size:13px}
th{width:30%;color:#4a564f;font-weight:600}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:700;border:1px solid #9fb3a5}
.ok{background:#e6f2ea;color:#1c5a38;border-color:#8ec3a2}
.bad{background:#f8e7e4;color:#8a2415;border-color:#d8a59b}
.warn{background:#fbf1dc;color:#77530a;border-color:#ddc27a}
.note{border:1px solid #cfd6cf;background:#f7f9f6;padding:9px 12px;margin:8px 0;font-size:12px;color:#3d4a42}
.sample{border:2px solid #8a2415;background:#f8e7e4;color:#8a2415;padding:8px 12px;font-weight:700;margin:10px 0}
pre{background:#f5f7f4;border:1px solid #d8ded8;padding:10px;white-space:pre-wrap;word-break:break-all;font-family:monospace;font-size:11px;line-height:1.45}
ol,ul{margin:6px 0 6px 20px;padding:0}
li{margin:3px 0}
.small{font-size:12px;color:#55625b}
@media print{body{background:#ffffff}.pack{max-width:none;padding:0}h2{break-after:avoid}tr,pre,.note,.sample{break-inside:avoid}}
"""


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _v(value) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return _e(value)


def _num(value, unit: str = "") -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    rounded = round(float(value), 1)
    text = str(int(rounded)) if rounded == int(rounded) else f"{rounded:.1f}"
    return text + unit


def _rows(rows: list[tuple[str, str]]) -> str:
    body = "".join(
        f"<tr><th>{_e(label)}</th><td>{value}</td></tr>" for label, value in rows
    )
    return f"<table>{body}</table>"


def _pill(text: str, kind: str = "") -> str:
    return f'<span class="pill {kind}">{_e(text)}</span>'


def _auth_rows(record: dict, title: str) -> tuple[list[tuple[str, str]], str]:
    block = record.get("authentication") if isinstance(record, dict) else None
    block = block if isinstance(block, dict) else {}
    status = block.get("status") or "unauthenticated"
    authenticated = status == "authenticated" and bool(block.get("tag"))
    tag = block.get("tag")
    if authenticated:
        status_html = _pill("AUTHENTICATED", "ok")
    else:
        status_html = _pill("UNAUTHENTICATED", "warn")
    rows = [
        (f"{title} tag", f'<span class="mono">{_e(tag)}</span>' if tag else "—"),
        (f"{title} status", status_html),
        (f"{title} scheme", _v(block.get("scheme") or "HMAC-SHA256")),
    ]
    if block.get("key_source"):
        rows.append((
            f"{title} key source",
            "environment variable TICO_CONSOLE_RECORD_KEY"
            if block.get("key_source") == "environment"
            else "console/data/record-key.txt (git-ignored)",
        ))
    if not authenticated and block.get("reason"):
        rows.append((f"{title} reason", _v(block.get("reason"))))
    return rows, status


def _machine_section(deployment: dict) -> str:
    machine = deployment.get("machine") if isinstance(deployment.get("machine"), dict) else {}
    assessment = deployment.get("assessment") if isinstance(deployment.get("assessment"), dict) else {}
    scope = deployment.get("probe_scope") if isinstance(deployment.get("probe_scope"), dict) else {}
    rows = [
        ("Hostname", _v(machine.get("hostname"))),
        ("System", _v(machine.get("system"))),
        ("Supported", _v(machine.get("supported"))),
        ("GPU", _v(machine.get("gpu_name") or "none detected")),
        ("VRAM (GB)", _num(machine.get("vram_gb"))),
        ("RAM (GB)", _num(machine.get("ram_gb"))),
        ("Free disk (GB)", _num(machine.get("free_disk_gb"))),
        ("Readiness", _v(assessment.get("label") or assessment.get("headline"))),
        ("Probe scope", _v(scope.get("label") or scope.get("kind"))),
    ]
    warning = scope.get("warning") or deployment.get("scope_warning")
    note = f'<p class="note">{_e(warning)}</p>' if warning else ""
    return _rows(rows) + note


def _file_section(check: dict, deployment: dict) -> str:
    model = deployment.get("model") if isinstance(deployment.get("model"), dict) else {}
    file_info = deployment.get("file") if isinstance(deployment.get("file"), dict) else {}
    sha = model.get("sha256") or check.get("sha256") or file_info.get("sha256")
    expected = model.get("expected_sha256") or check.get("expected_sha256") or file_info.get("expected_sha256")
    if sha and expected:
        match_text = "yes" if sha == expected else "NO — the file does not match its pin"
    elif sha:
        match_text = "no expected-hash pin recorded"
    else:
        match_text = "—"
    size_bytes = file_info.get("size_bytes")
    if size_bytes is None and isinstance(model.get("size_bytes"), int):
        size_bytes = model.get("size_bytes")
    size_text = "—"
    if isinstance(size_bytes, int) and not isinstance(size_bytes, bool):
        size_text = f"{size_bytes:,} bytes" + (
            f" · {model['size_gb']} GB" if model.get("size_gb") is not None else ""
        )
    elif model.get("size_gb") is not None:
        size_text = f"{model.get('size_gb')} GB"
    verified = check.get("verified")
    status_word = check.get("status_label") or ("VERIFIED" if verified else "NOT VERIFIED")
    rows = [
        ("Model", _v(f"{model.get('name') or check.get('model_name') or '—'} · {model.get('quant') or check.get('quant') or '—'}")),
        ("File name", _v(model.get("file_name") or file_info.get("file_name") or check.get("file_name"))),
        ("Size", _e(size_text)),
        ("SHA-256 (computed on this machine)", f'<span class="mono">{_e(sha) if sha else "—"}</span>'),
        ("Expected SHA-256 pin", f'<span class="mono">{_e(expected) if expected else "—"}</span>'),
        ("Hash matches pin", _e(match_text)),
        ("Format", _v(check.get("format") or file_info.get("format_detail"))),
        ("Verification", f"{_e(status_word)} {_pill('VERIFIED' if verified else 'NOT VERIFIED', 'ok' if verified else 'bad')}"),
        ("Checks", _v(deployment.get("checks_label"))),
        ("Check record ID", _v(check.get("id"))),
        ("Checked at", _v(check.get("checked_at_label") or check.get("checked_at"))),
        ("Licence (as recorded)", _v(check.get("licence") or model.get("licence"))),
    ]
    return _rows(rows)


def _speed_section(deployment: dict) -> str:
    measured = deployment.get("measured") if isinstance(deployment.get("measured"), dict) else {}
    if not measured.get("measured"):
        label = measured.get("label") or "Not measured — no speed measurement is recorded"
        return f'<p class="note">{_e(label)}</p>'
    rows = [
        ("Prompt t/s", _num(measured.get("prompt_tps"))),
        ("Decode t/s (median token)", _num(measured.get("decode_tps"))),
        ("Overall t/s", _num(measured.get("overall_tps"))),
        ("First token (ms)", _num(measured.get("ttft_ms"))),
        ("VRAM used / total (GB)", f"{_num(measured.get('vram_used_gb'))} / {_num(measured.get('vram_total_gb'))}"),
        ("Runs", _v(measured.get("runs"))),
        ("Measured at", _v(measured.get("measured_at_label"))),
        ("Label", _v(measured.get("label"))),
    ]
    return _rows(rows)


def _acceptance_section(deployment: dict) -> str:
    acceptance = deployment.get("acceptance") if isinstance(deployment.get("acceptance"), dict) else {}
    questions = acceptance.get("questions") if isinstance(acceptance.get("questions"), list) else []
    head_rows = [
        ("Status", f"{_v(acceptance.get('label') or acceptance.get('status'))}"),
        ("Run at", _v(acceptance.get("run_at_label"))),
        ("Minimum answer words", _v(acceptance.get("min_answer_words"))),
    ]
    out = _rows(head_rows)
    if not questions:
        note = acceptance.get("note") or "No acceptance test result is in this record — NOT RUN."
        return out + f'<p class="note">{_e(note)}</p>'
    items = []
    for raw in questions:
        if not isinstance(raw, dict):
            continue
        number = raw.get("n") if raw.get("n") is not None else "?"
        question = raw.get("question") or "—"
        answer = raw.get("answer") or ""
        status = raw.get("answer_status") or "—"
        grounded = raw.get("grounded")
        citations = raw.get("citations") if isinstance(raw.get("citations"), list) else []
        parts = [
            f"<li><b>Q{_e(number)}:</b> {_e(question)}",
        ]
        if answer:
            parts.append(
                f'<div class="small">Answer: {_e(answer)}</div>'
            )
        detail = _e(f"status: {status} · grounded: {'yes' if grounded else 'no'} · citations: {len(citations)}")
        parts.append(f'<div class="small">{detail}</div>')
        if raw.get("error"):
            parts.append(f'<div class="small">Error: {_e(raw.get("error"))}</div>')
        if raw.get("reviewer_decision"):
            parts.append(f'<div class="small">Reviewer decision: {_e(raw.get("reviewer_decision"))}</div>')
        if raw.get("answered_at_label"):
            parts.append(f'<div class="small">Answered at: {_e(raw.get("answered_at_label"))}</div>')
        parts.append("</li>")
        items.append("".join(parts))
    out += f"<ol>{''.join(items)}</ol>"
    if acceptance.get("note"):
        out += f'<p class="note">{_e(acceptance.get("note"))}</p>'
    return out


def _os_updates_section(deployment: dict) -> str:
    osu = deployment.get("os_updates") if isinstance(deployment.get("os_updates"), dict) else {}
    if not osu:
        return '<p class="note">OS security updates were not checked for this snapshot.</p>'
    rows = [
        ("State", _v(osu.get("state_label") or osu.get("state"))),
        ("Summary", _v(osu.get("summary"))),
        ("Count", _v(osu.get("count"))),
        ("Source", _v(osu.get("source"))),
        ("Reason", _v(osu.get("reason"))),
        ("Checked at", _v(osu.get("checked_at"))),
    ]
    packages = osu.get("packages") if isinstance(osu.get("packages"), list) else []
    if packages:
        rows.append(("Packages (up to ten)", _v(", ".join(str(item) for item in packages))))
    if osu.get("list_command"):
        rows.append(("Administrator list command", f'<span class="mono">{_e(osu.get("list_command"))}</span>'))
    if osu.get("install_command"):
        rows.append(("Administrator install command", f'<span class="mono">{_e(osu.get("install_command"))}</span>'))
    note = (
        '<p class="note">Read-only check — the console checks pending OS security '
        'updates and never installs anything, asks for administrator rights or '
        'reboots. The commands above are text for the owner to run directly.</p>'
    )
    return _rows(rows) + note


def _licence_section(licence: dict) -> str:
    licence = licence if isinstance(licence, dict) else {}
    summary = licence.get("licence") if isinstance(licence.get("licence"), dict) else {}
    licensed = bool(licence.get("licensed"))
    rows = [
        ("Licence state", f'{_pill("LICENSED" if licensed else "NOT LICENSED", "ok" if licensed else "bad")} {_v(licence.get("reason"))}'),
        ("Reason code", _v(licence.get("reason_code"))),
        ("Product", _v(summary.get("product") or licence.get("product"))),
        ("Licence ID", _v(summary.get("licence_id"))),
        ("Customer", _v(summary.get("customer"))),
        ("Version line", _v(summary.get("version_line"))),
        ("Perpetual", _v(summary.get("perpetual"))),
        ("Expiry date", _v(summary.get("expiry_date") or ("does not expire" if summary.get("perpetual") else None))),
        ("Issue date", _v(summary.get("issue_date"))),
        ("Issuer key id", _v(summary.get("issuer_key_id"))),
        ("Console version", _v(licence.get("console_version") or __version__)),
        ("Machine binding", _v(licence.get("binding_label") or licence.get("binding"))),
        ("Machine code", f'<span class="mono">{_e(licence.get("machine_code")) if licence.get("machine_code") else "—"}</span>'),
        ("Fingerprint hash", f'<span class="mono">{_e(licence.get("fingerprint_hash")) if licence.get("fingerprint_hash") else "—"}</span>'),
    ]
    out = _rows(rows)
    if licence.get("weaker_binding"):
        out += (
            '<p class="note">Weaker machine binding — this licence is bound to a '
            'volume fingerprint, not stable hardware identity. Only salted '
            'hashes are kept; no raw hardware identifier is stored.</p>'
        )
    return out


def _auth_section(check: dict, deployment: dict) -> str:
    check_rows, _check_status = _auth_rows(check, "Check record")
    deploy_rows, _deploy_status = _auth_rows(deployment, "Deployment record")
    tags = _rows(check_rows + deploy_rows)
    steps = "".join(f"<li>{_e(step)}</li>" for step in VERIFY_STEPS)
    return (
        f'<p class="note">{_e(AUTH_EXPLANATION)}</p>'
        + tags
        + "<h3>How to verify a tag</h3>"
        + f"<ol>{steps}</ol>"
        + (
            '<p class="note">If a record shows UNAUTHENTICATED there is no tag to '
            'check: the console had no usable record key when the record was made, '
            'or the record is a synthetic sample. A record with a tag but no key '
            'on this machine cannot be verified here — the key is never stored in '
            'the record.</p>'
        )
    )


def render_proof_pack(*, check_record: dict, deployment: dict, licence: dict,
                      generated_at: str, sample: bool = False,
                      sample_notice: str | None = None) -> str:
    """Return the complete proof pack as one self-contained HTML document."""
    check = check_record if isinstance(check_record, dict) else {}
    deploy = deployment if isinstance(deployment, dict) else {}
    model = deploy.get("model") if isinstance(deploy.get("model"), dict) else {}
    model_name = model.get("name") or check.get("model_name") or "model"
    record_id = deploy.get("record_id") or "not yet recorded"
    blocked = bool(deploy.get("blocked"))
    console_version = (licence or {}).get("console_version") or __version__

    sample_banner = ""
    if sample:
        message = sample_notice or (
            "SAMPLE DATA — synthetic fixture. No real model, check record, "
            "licence or measurement is represented."
        )
        sample_banner = f'<div class="sample">SAMPLE — {_e(message)}</div>'

    if blocked:
        status_html = (
            _pill("BLOCKED — NOT A DEPLOYMENT RECORD YET", "bad")
            + f' <span class="small">{_e(deploy.get("blocked_reason") or "the model file is not verified")}</span>'
        )
    else:
        status_html = _pill("VERIFIED DEPLOYMENT RECORD", "ok") + ' <span class="small">unsigned in the public-key sense · keyed authentication only</span>'

    summary_rows = [
        ("Record ID", _v(record_id)),
        ("Status", status_html),
        ("Record date", _v(deploy.get("date"))),
        ("Generated", _v(generated_at)),
        ("Model", _v(f"{model_name} · {model.get('quant') or check.get('quant') or '—'}")),
        ("Console version", _v(console_version)),
        ("Need / context", _v(f"{deploy.get('need') or '—'} · {deploy.get('context_tokens') or '—'} tokens")),
    ]

    empty_acceptance = {
        "status": "not_run",
        "label": "NOT AVAILABLE",
        "questions": [],
        "note": "No deployment record exists yet because the model file is not verified.",
    }

    body = "".join([
        '<header>',
        f'<p class="kicker">TICO PRIVATE AI CONSOLE — PROOF PACK{" (SAMPLE)" if sample else ""}</p>',
        f"<h1>Deployment proof pack — {_e(model_name)}</h1>",
        f'<p class="sub">Generated {_e(generated_at)} · record {_e(record_id)} · console version {_e(console_version)}</p>',
        sample_banner,
        "</header>",
        "<h2>1. Summary</h2>",
        _rows(summary_rows),
        "<h2>2. Machine facts</h2>",
        _machine_section(deploy),
        "<h2>3. Model file and hash</h2>",
        _file_section(check, deploy),
        "<h2>4. Speed measurement</h2>",
        _speed_section(deploy),
        "<h2>5. Acceptance result</h2>",
        _acceptance_section(deploy if not blocked else {"acceptance": empty_acceptance}),
        "<h2>6. OS security updates (read-only state)</h2>",
        _os_updates_section(deploy),
        "<h2>7. Licence state</h2>",
        _licence_section(licence or {}),
        "<h2>8. Signature and how to verify it</h2>",
        _auth_section(check, deploy),
        "<h2>9. Records (JSON)</h2>",
        '<p class="small">Copy a block into a file for python -m tico_console --verify-record, '
        "or POST it to the local console's /api/verify-record route.</p>",
        "<h3>Check record</h3>",
        f"<pre>{_e(json.dumps(check, indent=2, ensure_ascii=True, default=str))}</pre>",
        "<h3>Deployment record</h3>",
        f"<pre>{_e(json.dumps(deploy, indent=2, ensure_ascii=True, default=str))}</pre>",
    ])
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>Proof pack — {_e(model_name)}</title>\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n"
        f'<div class="pack">{body}</div>\n'
        "</body>\n</html>\n"
    )


def filename(model_id: str | None, record_id: str | None = None) -> str:
    """Safe attachment file name for a proof pack."""
    parts = []
    for value in (model_id, record_id):
        if isinstance(value, str) and value.strip():
            cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._")
            if cleaned:
                parts.append(cleaned[:48])
    stem = "-".join(parts) if parts else "record"
    return f"proof-pack-{stem}.html"
