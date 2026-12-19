# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.catalog — pure screen logic for the console (steps 2–6 + Home).

Everything here is a pure function over (catalogue records, machine snapshot,
user choices). No I/O, no network. The fixture catalogue, check records,
licence copy, advisories and acceptance questions come from ``sample_data.py``;
every fixture response carries ``"sample": True`` and the synthetic-fixture
notice. Real local data (``localdata.py``) reuses the fit maths, the machine
summary and the copy helpers in this module.

Fit and speed are **planning estimates** for this machine class, not
measurements: model specs are combined with the probed GPU/VRAM, RAM and free
disk. A real deployment measures the machine.
"""

from __future__ import annotations

import copy

from . import product, recordauth, sample_data
from .assess import assess
from .probe import runtime_detection_from_machine, scope_from_machine

DEFAULT_MODEL_ID = "kestrel-4-35b-a3b"

_VERDICT_PILL = {
    "fits": "ok",
    "partial": "warn",
    "streams": "warn",
    "wont_fit": "bad",
}

FIT_BASIS = (
    "Planning estimate: model weights + KV cache at the chosen context, minus "
    "headroom kept for the system. Model specs from the catalogue — not a measurement."
)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

def fixture_fields() -> dict:
    """Data-source fields shared by every synthetic-fixture response."""
    return {
        "sample": True,
        "notice": sample_data.SAMPLE_NOTICE,
        "data_source": "fixture",
        "data_source_label": product.SOURCE_LABELS["fixture"],
        "mode": "fixture",
    }


def _model(model_id: str | None) -> dict | None:
    for model in sample_data.MODELS:
        if model["id"] == model_id:
            return model
    return None


def _public_model(model: dict) -> dict:
    """Model fields that are safe to send to the screens (no internal knobs)."""
    keys = (
        "id", "name", "quant", "size_gb", "params_b", "active_b", "licence",
        "licence_note", "verified", "check_record_id", "sample",
    )
    return {key: model[key] for key in keys if key in model}


def normalise_need(need: str | None) -> str:
    valid = {item["id"] for item in product.NEEDS}
    return need if need in valid else "documents"


def clamp_context(value) -> int:
    spec = product.CONTEXT
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return int(spec["default"])
    return max(int(spec["min"]), min(int(spec["max"]), number))


def context_spec() -> dict:
    return copy.deepcopy(product.CONTEXT)


def needs() -> list[dict]:
    return copy.deepcopy(product.NEEDS)


def best_gpu(machine: dict | None) -> dict | None:
    gpus = (machine or {}).get("gpus") or []
    if not gpus:
        return None
    return max(gpus, key=lambda g: g.get("vram_mb") or 0)


def _vram_gb(machine: dict | None) -> float:
    gpu = best_gpu(machine)
    if not gpu or not gpu.get("vram_mb"):
        return 0.0
    return round(float(gpu["vram_mb"]) / 1024.0, 1)


def _ram_gb(machine: dict | None) -> float:
    return float((machine or {}).get("memory_gb") or 0.0)


def _free_disk_gb(machine: dict | None) -> float:
    disks = (machine or {}).get("disks") or []
    return round(max((float(d.get("free_gb") or 0.0) for d in disks), default=0.0), 1)


def machine_summary(machine: dict | None) -> dict:
    machine = machine or {}
    gpu = best_gpu(machine)
    scope = scope_from_machine(machine)
    return {
        "hostname": machine.get("hostname") or "",
        "system": machine.get("system") or "",
        "supported": machine.get("supported") is True,
        "gpu_name": (gpu or {}).get("name") or None,
        "vram_gb": _vram_gb(machine) or None,
        "ram_gb": round(_ram_gb(machine), 1),
        "free_disk_gb": _free_disk_gb(machine),
        "has_gpu": gpu is not None and bool(gpu.get("vram_mb")),
        "runtime_detection": runtime_detection_from_machine(machine),
        "scope": scope,
        "scope_kind": scope["kind"],
        "scope_warning": scope["warning"],
    }


def _fmt_number(value: float) -> str:
    rounded = round(value, 1)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.1f}"


# --------------------------------------------------------------------------- #
# Fit (pure, estimate)
# --------------------------------------------------------------------------- #

def fit_model(model: dict, machine: dict | None, context_tokens=None,
              sample: bool = True) -> dict:
    """Return the fit verdict for one model on this machine (estimate)."""
    context = clamp_context(context_tokens)
    headroom = float(product.CONTEXT["headroom_gb"])
    vram_gb = _vram_gb(machine)
    ram_gb = _ram_gb(machine)
    free_disk_gb = _free_disk_gb(machine)
    budget = round(max(vram_gb - headroom, 0.0), 2)
    kv_gb = round(float(model["kv_gb_per_1k"]) * context / 1000.0, 2)
    gpu_need_exact = round(float(model["size_gb"]) + kv_gb, 2)
    gpu_need = round(gpu_need_exact, 1)
    mode = model["fit_mode"]

    verdict = "wont_fit"
    label = "Won't fit"
    detail = f"needs {gpu_need:g} GB GPU memory"
    tps: float | None = None

    if vram_gb <= 0:
        label = "Won't fit"
        detail = "no compatible GPU detected — run the Machine check"
    elif gpu_need_exact <= budget:
        verdict = "fits"
        label = "Fits on GPU"
        scale = max(0.5, min(2.0, vram_gb / float(model["ref_vram_gb"])))
        tps = round(float(model["ref_decode_tps"]) * scale, 1)
        detail = f"≈ {_fmt_number(tps)} t/s decode (estimate)"
    elif mode == "offload_ok":
        required_ram = round(float(model["size_gb"]) * 0.6, 1)
        if ram_gb >= required_ram:
            verdict = "partial"
            label = "Partial"
            tps = round(float(model["ref_decode_tps"]), 1)
            detail = f"≈ {_fmt_number(tps)} t/s decode (estimate) · some layers on RAM"
        else:
            detail = (
                f"needs ≥ {required_ram:g} GB system RAM for offload "
                f"(has {ram_gb:g} GB)"
            )
    elif mode == "stream_ok":
        required_disk = round(float(model["size_gb"]) + 10.0, 1)
        if ram_gb < 16.0:
            detail = f"needs ≥ 16 GB system RAM for streamed experts (has {ram_gb:g} GB)"
        elif free_disk_gb < required_disk:
            detail = (
                f"needs ≥ {required_disk:g} GB free disk "
                f"(has {free_disk_gb:g} GB)"
            )
        else:
            verdict = "streams"
            label = "Partial — streams"
            tps = round(float(model["ref_decode_tps"]), 1)
            detail = (
                f"≈ {_fmt_number(tps)} t/s decode (estimate) · "
                "expert weights read from disk"
            )
    # gpu_only models that do not fit keep the default "needs X GB" detail.

    return {
        "model_id": model["id"],
        "verdict": verdict,
        "label": label,
        "pill": _VERDICT_PILL[verdict],
        "detail": detail,
        "gpu_need_gb": gpu_need,
        "budget_gb": round(budget, 1),
        "kv_gb": kv_gb,
        "context_tokens": context,
        "est_decode_tps": tps,
        "estimated": True,
        "estimate_basis": FIT_BASIS,
        "sample": bool(sample),
    }


def catalogue(need: str | None, machine: dict | None, context_tokens=None) -> dict:
    """The Choose-a-model screen payload for one need and context length."""
    need_id = normalise_need(need)
    context = clamp_context(context_tokens)
    headroom = float(product.CONTEXT["headroom_gb"])

    rows = []
    fits = partial = won = 0
    for model in sample_data.MODELS:
        if need_id == "fine_tune" or need_id not in model["needs"]:
            continue
        fit = fit_model(model, machine, context)
        if fit["verdict"] == "fits":
            fits += 1
        elif fit["verdict"] in ("partial", "streams"):
            partial += 1
        else:
            won += 1
        row = _public_model(model)
        row["fit"] = fit
        rows.append(row)

    runnable = fits + partial
    return {
        **fixture_fields(),
        "need": need_id,
        "context_tokens": context,
        "headroom_gb": headroom,
        "fit_basis": FIT_BASIS,
        "models": rows,
        "counts": {
            "total": len(rows),
            "fits": fits,
            "partial": partial,
            "wont_fit": won,
            "runnable": runnable,
        },
        "machine": machine_summary(machine),
    }


# --------------------------------------------------------------------------- #
# Check record (step 4)
# --------------------------------------------------------------------------- #

def run_mode_text(fit: dict, vram_gb: float) -> str:
    verdict = fit["verdict"]
    if verdict == "fits":
        return "Fully on the GPU"
    if verdict == "partial":
        return "Partial — some layers on system RAM"
    if verdict == "streams":
        return f"Streamed — model is larger than {vram_gb:g} GB VRAM"
    return "Not installable on this machine"


def check_record(model_id: str | None, machine: dict | None = None,
                 context_tokens=None) -> dict | None:
    model = _model(model_id)
    if model is None:
        return None
    record = copy.deepcopy(sample_data.CHECK_RECORDS[model["id"]])
    record["model_name"] = model["name"]
    record["quant"] = model["quant"]
    record["size_gb"] = model["size_gb"]
    fit = fit_model(model, machine, context_tokens)
    record["run_mode"] = (
        run_mode_text(fit, _vram_gb(machine)) if machine is not None
        else "Set at fit time for this machine"
    )
    record["fit"] = fit
    record.update(fixture_fields())
    record["verified"] = True
    record["install_allowed"] = fit["verdict"] != "wont_fit"
    record["refusal_reason"] = None if record["install_allowed"] else f"Refused: {fit['detail']} on this machine."
    scope = scope_from_machine(machine)
    record["runtime_detection"] = runtime_detection_from_machine(machine)
    record["probe_scope"] = scope
    record["scope_warning"] = scope["warning"]
    record["authentication"] = recordauth.sample_authentication("check")
    return record


# --------------------------------------------------------------------------- #
# Install plan (step 5)
# --------------------------------------------------------------------------- #

def install_plan(model_id: str | None, need: str | None,
                 machine: dict | None = None, context_tokens=None) -> dict | None:
    model = _model(model_id)
    if model is None:
        return None
    need_id = normalise_need(need)
    record = sample_data.CHECK_RECORDS[model["id"]]
    fit = fit_model(model, machine, context_tokens)
    summary = machine_summary(machine)

    if fit["verdict"] == "fits":
        loaded_meta = (
            f"{summary['vram_gb'] or '—'} GB VRAM · sample"
        )
        loaded_label = "Model loaded (fully on the GPU)"
    elif fit["verdict"] in ("partial", "streams"):
        running_mode = run_mode_text(fit, summary["vram_gb"] or 0.0)
        loaded_meta = f"{running_mode} · sample"
        loaded_label = f"Model loaded ({'streamed from disk' if fit['verdict'] == 'streams' else 'partial offload'})"
    else:
        loaded_meta = "fit failed on this machine · sample"
        loaded_label = "Model load skipped (fit failed)"

    steps = [
        {
            "key": "runtime",
            "label": "Runtime <b>pinned runtime build (sample)</b> installed",
            "meta": "sample package",
            "sample": True,
        },
        {
            "key": "download",
            "label": f"Model download <b>{model['size_gb']:g} GB</b> — 100%",
            "meta": "sample",
            "sample": True,
        },
        {
            "key": "hash",
            "label": "Hash check — SHA-256 matches the record",
            "meta": record["sha256"],
            "sample": True,
        },
        {
            "key": "loaded",
            "label": loaded_label,
            "meta": loaded_meta,
            "sample": True,
        },
        {
            "key": "chat",
            "label": "Chat window ready — <b>localhost:3000</b>",
            "meta": "local only",
            "sample": True,
        },
    ]
    if need_id == "documents":
        data = sample_data.INSTALL_DATA_SUMMARY
        steps.append({
            "key": "index",
            "label": (
                f"Reading your data — <b>{data['label']}</b> · building the index"
            ),
            "meta": "sample · 100%",
            "sample": True,
        })
        steps.append({
            "key": "tests",
            "label": "Test questions on your data",
            "meta": "3 of 3 answered (sample)",
            "sample": True,
        })
    else:
        steps.append({
            "key": "nofolder",
            "label": "No folder read — chat only",
            "meta": "sample",
            "sample": True,
        })
        steps.append({
            "key": "tests",
            "label": "Sample prompts",
            "meta": "3 of 3 answered (sample)",
            "sample": True,
        })

    questions = copy.deepcopy(
        sample_data.TEST_QUESTIONS["documents" if need_id == "documents" else "chat"]
    )
    return {
        **fixture_fields(),
        "install_note": (
            "SAMPLE simulation — no local data directory is configured; nothing is "
            "downloaded, installed or indexed. The steps, timings and answers are "
            "placeholder content."
        ),
        "awaiting_file": False,
        "expected_file": None,
        "file_arg": None,
        "verification": None,
        "install_allowed": True,
        "refusal_reason": None,
        "model_id": model["id"],
        "model_name": model["name"],
        "quant": model["quant"],
        "need": need_id,
        "context_tokens": clamp_context(context_tokens),
        "fit": fit,
        "steps": steps,
        "test_questions": questions,
        "acceptance_note": (
            "These three questions are the sample acceptance test. The answers, "
            "timings and cited rows are placeholder content for the deployment record."
        ),
    }


# --------------------------------------------------------------------------- #
# Deployment record (step 6)
# --------------------------------------------------------------------------- #

def deployment_record(model_id: str | None, need: str | None,
                      machine: dict | None, context_tokens=None) -> dict | None:
    model = _model(model_id)
    if model is None:
        return None
    need_id = normalise_need(need)
    context = clamp_context(context_tokens)
    fit = fit_model(model, machine, context)
    summary = machine_summary(machine)
    assessment = assess(machine or {})
    record = sample_data.CHECK_RECORDS[model["id"]]
    base = sample_data.DEPLOYMENT

    decode = fit["est_decode_tps"]
    if decode is None:
        decode = round(float(model["ref_decode_tps"]), 1)
    prompt = round(decode * 7.05, 1)
    vram_total = summary["vram_gb"] or 12.0
    vram_used = round(max(vram_total - 0.6, 0.0), 1)

    if need_id == "documents":
        data_label = (
            f"{sample_data.INSTALL_DATA_SUMMARY['label']} indexed locally · "
            "nothing uploaded (sample)"
        )
    else:
        data_label = "No folder read — chat only (sample)"

    questions = copy.deepcopy(
        sample_data.TEST_QUESTIONS["documents" if need_id == "documents" else "chat"]
    )
    scope = scope_from_machine(machine)

    return {
        **fixture_fields(),
        "record_id": base["record_id"],
        "date": base["date"],
        "blocked": False,
        "client": copy.deepcopy(sample_data.CLIENT),
        "machine": summary,
        "runtime_detection": summary["runtime_detection"],
        "os_updates": copy.deepcopy(sample_data.OS_UPDATES_SAMPLE),
        "probe_scope": scope,
        "scope_warning": scope["warning"],
        "assessment": {
            "label": assessment["label"],
            "tier": assessment["tier"],
            "headline": assessment["headline"],
        },
        "model": {
            "id": model["id"],
            "name": model["name"],
            "quant": model["quant"],
            "file_name": record["file_name"],
            "sha256": record["sha256"],
            "licence": model["licence"],
            "licence_note": model["licence_note"],
            "size_gb": model["size_gb"],
        },
        "need": need_id,
        "context_tokens": context,
        "fit": fit,
        "runtime": base["runtime"],
        "measured": {
            "prompt_tps": prompt,
            "decode_tps": round(decode, 1),
            "vram_used_gb": vram_used,
            "vram_total_gb": vram_total,
            "warm_start_s": 4,
            "cold_start_s": 61,
            "label": "SAMPLE measurement — not measured on this machine",
            "sample": True,
        },
        "startup": base["startup"],
        "data": {"label": data_label, "sample": True},
        "checks_label": base["checks_label"],
        "rollback": base["rollback"],
        "acceptance": {
            "status": "passed",
            "label": base["acceptance_label"],
            "questions": questions,
            "note": "Sample acceptance result — no real test was run.",
            "sample": True,
        },
        "package": copy.deepcopy(sample_data.PACKAGE),
        "installed_by": base["installed_by"],
        "accepted_by": base["accepted_by"],
        "next_check": None,
        "authentication": recordauth.sample_authentication("deployment"),
    }


# --------------------------------------------------------------------------- #
# Home — local status + watch (step 7)
# --------------------------------------------------------------------------- #

def home(model_id: str | None, machine: dict | None,
         context_tokens=None, need: str | None = None) -> dict | None:
    if model_id is None:
        model = _model(DEFAULT_MODEL_ID)
    else:
        model = _model(model_id)
        if model is None:
            return None
    assert model is not None
    need_id = normalise_need(need)
    context = clamp_context(context_tokens)
    fit = fit_model(model, machine, context)
    summary = machine_summary(machine)
    record = sample_data.CHECK_RECORDS[model["id"]]
    package = sample_data.PACKAGE
    spark = sample_data.HOME_SPARKLINE

    decode = fit["est_decode_tps"] or round(float(model["ref_decode_tps"]), 1)
    prompt = round(decode * 7.05, 1)
    vram_total = summary["vram_gb"] or 12.0
    vram_used = round(max(vram_total - 0.6, 0.0), 1)
    disk_label = (
        f"{summary['free_disk_gb']:,.0f} GB (this machine)"
        if summary["free_disk_gb"]
        else "not reported"
    )

    items = []
    for index, raw in enumerate(copy.deepcopy(sample_data.WATCH_NOTIFICATIONS)):
        items.append({
            "id": raw.get("key") or f"notification-{index}",
            "kind": raw.get("category") or "watch",
            "pill": {"ok": "ok", "warn": "warn", "bad": "bad"}.get(raw.get("level"), "acc"),
            "label": str(raw.get("level") or "info").upper(),
            "title": raw.get("title") or "",
            "body": raw.get("body") or "",
            "at_label": raw.get("at_label"),
            "action": None,
            "action_route": None,
            "sample": True,
        })

    return {
        **fixture_fields(),
        "empty_state": None,
        "installed": {
            "model_id": model["id"],
            "model_name": model["name"],
            "quant": model["quant"],
            "sha256": record["sha256"],
            "state": "SAMPLE — simulated install",
            "loaded": "2 h 14 min (sample)",
            "sample": True,
        },
        "stats": [
            {
                "label": "Model on this machine",
                "value": f"{model['name']} · {model['quant']}",
                "sub": "● running (sample)",
            },
            {
                "label": "GPU memory",
                "value": f"{vram_used:g} of {vram_total:g} GB in use (sample)",
                "sub": f"{_fmt_number(decode)} t/s decode · {_fmt_number(prompt)} t/s prompt (sample)",
            },
            {
                "label": "Network checks",
                "value": "Off (sample)",
                "sub": "fixture mode checks no remote source — nothing is sent anywhere",
            },
            {
                "label": "Package",
                "value": f"{package['edition']} · {package['updates']}",
                "sub": f"{package['expires_label']} · self-contained (sample)",
            },
        ],
        "items": items,
        "machine": {
            **summary,
            "disk_label": disk_label,
            "gpu_memory_label": f"{vram_used:g} / {vram_total:g} GB (sample)",
            "last_check": "today 12:50 — passed (sample)",
            "rollback": "snapshot S-0000 · 12:47 (sample)",
            "model_loaded": "2 h 14 min (sample)",
            "installed_label": "18 Dec 2026 (sample) · record DR-SAMPLE-0000",
        },
        "sparkline_points": spark["sparkline_points"],
        "sparkline_caption": spark["sparkline_caption"],
        "sparkline_today": f"{_fmt_number(decode)} t/s today (sample)",
        "verified_models": len(sample_data.MODELS),
        "footer": (
            "Self-contained package (sample) · nothing expires · " +
            str(len(sample_data.MODELS)) + " sample models · network checks off"
        ),
        "need": need_id,
        "context_tokens": context,
    }
