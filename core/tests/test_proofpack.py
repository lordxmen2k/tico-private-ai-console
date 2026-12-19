# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v1.0.2: printable self-contained proof pack (HTML) from check + deployment records."""

from __future__ import annotations

from tico_console import proofpack

GENERATED_AT = "19 Dec 2026, 09:30:00 (local)"
MODEL_SHA = "a" * 64
CHECK_TAG = "b" * 64
DEPLOY_TAG = "c" * 64


def sample_auth(**over):
    block = {
        "scheme": "HMAC-SHA256",
        "label": "Keyed authentication (HMAC-SHA256), not a public signature",
        "status": "authenticated",
        "tag": CHECK_TAG,
        "key_source": "file",
        "reason": None,
        "note": "Keyed authentication (HMAC-SHA256), not a public signature.",
    }
    block.update(over)
    return block


def sample_check(**over):
    record = {
        "id": "CR-LOCAL-demo-7b",
        "model_name": "Demo Local 7B",
        "quant": "Q4_K_M",
        "file_name": "demo-7b.gguf",
        "sha256": MODEL_SHA,
        "expected_sha256": MODEL_SHA,
        "status_label": "✓ VERIFIED",
        "verified": True,
        "pin_ok": True,
        "format": "GGUF — weights only, no executable code",
        "licence": "Apache-2.0 — Synthetic note",
        "checked_at_label": "18 Dec 2026, 12:00:00 (local)",
        "authentication": sample_auth(),
    }
    record.update(over)
    return record


def sample_deployment(**over):
    record = {
        "record_id": "DR-LOCAL-20261218-aaaaaaaa",
        "date": "18 Dec 2026, 12:00:00 (local)",
        "blocked": False,
        "verified": True,
        "checks_label": "7 of 7 checks passed · verified 18 Dec 2026, 12:00:00 (local)",
        "need": "documents",
        "context_tokens": 8000,
        "machine": {
            "hostname": "TEST-BOX",
            "system": "Contoso OS",
            "supported": True,
            "gpu_name": "RenderGPU 12 GB",
            "vram_gb": 12.0,
            "ram_gb": 63.7,
            "free_disk_gb": 5591.5,
        },
        "assessment": {
            "label": "Ready", "tier": "ok", "headline": "Ready to run on this machine",
        },
        "probe_scope": {"kind": "host", "label": "host machine", "warning": ""},
        "scope_warning": "",
        "model": {
            "id": "demo-7b",
            "name": "Demo Local 7B",
            "quant": "Q4_K_M",
            "file_name": "demo-7b.gguf",
            "sha256": MODEL_SHA,
            "expected_sha256": MODEL_SHA,
            "licence": "Apache-2.0",
            "licence_note": "Synthetic note",
            "size_gb": 2.0,
            "size_bytes": 123456,
        },
        "measured": {
            "measured": True,
            "prompt_tps": 420.5,
            "decode_tps": 61.2,
            "overall_tps": 78.4,
            "ttft_ms": 120.0,
            "vram_used_gb": 11.4,
            "vram_total_gb": 12.0,
            "runs": 3,
            "measured_at_label": "18 Dec 2026, 12:05:00 (local)",
            "label": "Measured on this machine",
        },
        "acceptance": {
            "status": "recorded",
            "label": "RECORDED",
            "run_at_label": "18 Dec 2026, 12:10:00 (local)",
            "min_answer_words": 3,
            "questions": [{
                "n": 1,
                "question": "What is the returns window?",
                "answer": "Items may be returned within 30 days [1].",
                "answer_status": "grounded",
                "grounded": True,
                "citations": [{"marker": 1, "file": "returns.md"}],
                "error": None,
                "reviewer_decision": "not_recorded",
                "answered_at_label": "18 Dec 2026, 12:10:05 (local)",
            }],
            "note": "Acceptance note from the record.",
        },
        "os_updates": {
            "supported": True,
            "state": "pending",
            "state_label": "PENDING",
            "count": 2,
            "summary": "2 security updates pending",
            "source": "apt",
            "reason": None,
            "packages": ["pkg-example-a", "pkg-example-b"],
            "list_command": "apt list --upgradable",
            "install_command": "sudo apt-get update && sudo apt-get upgrade",
            "read_only": True,
            "checked_at": "2026-12-18T13:00:00-05:00",
        },
        "authentication": sample_auth(tag=DEPLOY_TAG, key_source="environment"),
    }
    record.update(over)
    return record


def sample_licence(**over):
    record = {
        "licensed": True,
        "reason_code": "licensed",
        "reason": "Licensed for version line 1.x, perpetual for this version line, bound to this machine.",
        "console_version": "1.0.2",
        "product": "synthetic-product",
        "machine_code": "TICO-XXXX-YYYY-ZZZZ",
        "binding": "hardware",
        "binding_label": "Hardware fingerprint",
        "weaker_binding": False,
        "fingerprint_hash": "d" * 64,
        "licence": {
            "licence_id": "LIC-TEST-0001",
            "customer": "Synthetic Customer (test)",
            "product": "synthetic-product",
            "version_line": "1.x",
            "perpetual": True,
            "expiry_date": None,
            "issue_date": "2026-12-19",
            "issuer_key_id": "tico-test-0000",
        },
    }
    record.update(over)
    return record


def render(**over):
    kwargs = {
        "check_record": sample_check(),
        "deployment": sample_deployment(),
        "licence": sample_licence(),
        "generated_at": GENERATED_AT,
        "sample": False,
        "sample_notice": None,
    }
    kwargs.update(over)
    return proofpack.render_proof_pack(**kwargs)


def test_pack_is_self_contained_printable_html_with_every_required_section():
    html = render()
    assert html.startswith("<!DOCTYPE html>")
    assert "<style>" in html and "@media print" in html
    for forbidden in ("<script", "<link", "@import", "url(", "http://", "https://",
                      "XMLHttpRequest", "WebSocket", "sendBeacon"):
        assert forbidden not in html, forbidden

    # Machine facts, file hash, speed, acceptance, OS updates, licence, date.
    for needle in (
        "TEST-BOX", "Contoso OS", "RenderGPU 12 GB", "63.7", "5591.5",
        MODEL_SHA, "demo-7b.gguf", "Demo Local 7B", "Q4_K_M",
        "420.5", "61.2", "78.4", "120", "11.4", "Measured on this machine",
        "What is the returns window?", "Items may be returned within 30 days",
        "RECORDED", "Acceptance note from the record.",
        "PENDING", "2 security updates pending", "pkg-example-a",
        "apt list --upgradable", "sudo apt-get update",
        "LIC-TEST-0001", "Synthetic Customer (test)", "TICO-XXXX-YYYY-ZZZZ",
        "Hardware fingerprint", "1.0.2",
        "DR-LOCAL-20261218-aaaaaaaa", GENERATED_AT,
    ):
        assert needle in html, needle

    # Both tags, the plain explanation of what a matching tag proves and how to verify.
    assert CHECK_TAG in html and DEPLOY_TAG in html
    assert html.count("AUTHENTICATED") >= 2
    for needle in (
        "A matching tag proves the record was made with the record key and has not changed since it was tagged",
        "It does not prove who made it",
        "anyone holding the record key can produce a valid tag",
        "--verify-record",
        "/api/verify-record",
        "TICO_CONSOLE_RECORD_KEY",
        "console/data/record-key.txt",
        "No network connection is needed",
        "&quot;record_id&quot;: &quot;DR-LOCAL-20261218-aaaaaaaa&quot;",
        "&quot;sha256&quot;: &quot;" + MODEL_SHA + "&quot;",
    ):
        assert needle in html, needle
    assert ">None<" not in html


def test_pack_escapes_untrusted_values():
    html = render(
        check_record=sample_check(model_name='<script>alert("x")</script>'),
        deployment=sample_deployment(
            model={"id": "demo-7b", "name": '<b>Bad</b> & "Name"', "quant": "Q4",
                   "sha256": MODEL_SHA},
            machine={"hostname": "HOST<b>x</b>", "system": "OS & <img src=x>"},
        ),
    )
    assert "<script" not in html
    assert "<img" not in html
    assert "<b>Bad</b>" not in html
    assert "&lt;script&gt;" in html
    assert "&lt;b&gt;Bad&lt;/b&gt; &amp; &quot;Name&quot;" in html
    assert "HOST&lt;b&gt;x&lt;/b&gt;" in html


def test_unauthenticated_records_are_plain():
    unauth = {
        "scheme": "HMAC-SHA256",
        "label": "Keyed authentication (HMAC-SHA256), not a public signature",
        "status": "unauthenticated",
        "tag": None,
        "key_source": None,
        "reason": "No record key configured — set TICO_CONSOLE_RECORD_KEY or create console/data/record-key.txt.",
        "note": "Keyed authentication (HMAC-SHA256), not a public signature.",
    }
    html = render(
        check_record=sample_check(authentication=unauth),
        deployment=sample_deployment(authentication=unauth),
    )
    assert html.count("UNAUTHENTICATED") >= 2
    assert "No record key configured" in html
    assert CHECK_TAG not in html and DEPLOY_TAG not in html
    assert "A matching tag proves the record was made with the record key" in html


def test_blocked_deployment_still_produces_plain_pack():
    html = render(deployment={
        "blocked": True,
        "verified": False,
        "blocked_reason": "SHA-256 does not match the pin in console/data/pins.json.",
        "record_id": None,
        "model": {"id": "demo-7b", "name": "Demo Local 7B", "quant": "Q4_K_M"},
        "machine": {"hostname": "TEST-BOX", "system": "Contoso OS"},
        "authentication": sample_auth(status="unauthenticated", tag=None, reason="No record key."),
    })
    assert "BLOCKED" in html
    assert "NOT A DEPLOYMENT RECORD YET" in html
    assert "SHA-256 does not match the pin" in html
    assert "NOT AVAILABLE" in html
    assert "No deployment record exists yet because the model file is not verified." in html
    assert "<script" not in html


def test_not_measured_and_not_run_states_are_plain():
    html = render(deployment=sample_deployment(
        measured={"measured": False, "label": "Not measured — run Speed measurement to record real timings"},
        acceptance={
            "status": "not_run", "label": "NOT RUN", "questions": [],
            "note": "No acceptance test was run.",
        },
    ))
    assert "Not measured — run Speed measurement to record real timings" in html
    assert "NOT RUN" in html
    assert "No acceptance test was run." in html
    assert ">None<" not in html


def test_sample_flag_banner_and_sample_notice():
    html = render(sample=True, sample_notice="SAMPLE DATA — synthetic fixture for the console screens.")
    assert "(SAMPLE)" in html
    assert "SAMPLE DATA — synthetic fixture for the console screens." in html
    assert 'class="sample"' in html


def test_filename_is_safe():
    assert proofpack.filename("demo-7b", "DR-LOCAL-20261218-aaaaaaaa") == (
        "proof-pack-demo-7b-DR-LOCAL-20261218-aaaaaaaa.html"
    )
    unsafe = proofpack.filename("../bad/name<script>", "id with spaces")
    assert unsafe.startswith("proof-pack-") and unsafe.endswith(".html")
    assert "/" not in unsafe and "\\" not in unsafe and "<" not in unsafe
    assert " " not in unsafe
    assert proofpack.filename(None, None) == "proof-pack-record.html"
