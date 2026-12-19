# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.runtime_jobs — chat, document answers, benchmark and acceptance.

Everything here needs three things, in this order: a loopback runtime defined in
``runtime.json``, a verified model file (check record) and — for document work —
an index built from a local folder. When any of them is missing the job refuses
plainly and invents nothing. No job retries a failed runtime call, no job stores
anything outside the data directory, and every result records when it was
actually produced.
"""

from __future__ import annotations

import json
import os
import re

from . import docsearch, egress, localdata, product, providers, runtime

BENCHMARK_FILE = localdata.BENCHMARK_FILE
ACCEPTANCE_FILE = localdata.ACCEPTANCE_FILE

BENCH_PROMPT = (
    "Explain, in two short sentences, what a local language-model runtime does "
    "on a single machine. Use plain language."
)
BENCH_RUNS = 3
BENCH_MAX_TOKENS = 64
CHAT_MAX_TOKENS = 512
ASK_MAX_TOKENS = 384
ACCEPT_MAX_TOKENS = 320
MAX_HISTORY = 16
MAX_QUESTION_CHARS = 2000
ACCEPT_QUESTION_CHARS = 500
MIN_ANSWER_WORDS = 3
MARKER_ONLY_LABEL = "marker only — no answer text"


class JobRefusal(Exception):
    """A plain refusal before a job runs. Never retried, never softened."""

    _STATUS = {
        "no_runtime": 409,
        "not_verified": 409,
        "no_index": 409,
        "fixture_mode": 409,
        "providers_enabled": 409,
        "providers_config_error": 409,
        "bad_request": 400,
    }

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = self._STATUS.get(code, 409)

    def payload(self) -> dict:
        return {
            "ok": False,
            "error_code": self.code,
            "error": self.message,
            **_local_base(),
        }


def transport_refusal(error: runtime.RuntimeCallError, local: bool = True) -> dict:
    base = _local_base() if local else {}
    return {
        "ok": False,
        "error_code": "runtime_error",
        "kind": getattr(error, "kind", "runtime"),
        "error": str(error),
        **base,
    }


def _local_base() -> dict:
    return {
        "sample": False,
        "mode": "local",
        "data_source": "local",
        "data_source_label": product.SOURCE_LABELS["local"],
        "notice": localdata.LOCAL_NOTICE,
    }


def _text(value) -> str:
    return str(value).strip() if isinstance(value, str) else ""


def _file_arg(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _rnd(value, places: int = 1):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value), places)


_MARKER_RE = re.compile(r"\[\d+\]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")


def prose_word_count(answer: str) -> int:
    """Count words left in an answer after every [n] citation marker is removed."""
    return len(_WORD_RE.findall(_MARKER_RE.sub(" ", str(answer or ""))))


def grounding_fields(answer: str, citations: list[dict]) -> dict:
    """Classify an answer: prose plus a citation, marker only, or no citation.

    A bare marker (``[1]``) cites a chunk but contains no answer, so it is not
    grounded: at least ``MIN_ANSWER_WORDS`` words must remain after every ``[n]``
    marker is stripped. The console checks for prose plus a citation — it does
    not check whether the cited passage really supports the answer.
    """
    text = str(answer or "")
    cited_markers = []
    for citation in citations or []:
        if not isinstance(citation, dict):
            continue
        marker = citation.get("marker")
        if marker is not None and f"[{marker}]" in text:
            cited_markers.append(marker)
    prose_words = prose_word_count(text)
    if not cited_markers:
        answer_status = "ungrounded"
    elif prose_words < MIN_ANSWER_WORDS:
        answer_status = "marker_only"
    else:
        answer_status = "grounded"
    return {
        "grounded": answer_status == "grounded",
        "marker_only": answer_status == "marker_only",
        "answer_status": answer_status,
        "cited_markers": cited_markers,
        "prose_words": prose_words,
    }


# --------------------------------------------------------------------------- #
# Preconditions
# --------------------------------------------------------------------------- #

def _require_runtime(data_dir: str) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    if not cfg["configured"]:
        raise JobRefusal("no_runtime", cfg["notice"] or "No runtime configured.")
    return cfg


def _verify(data_dir: str, model_id: str | None, file_arg: str | None):
    models, _error = localdata.load_catalogue(data_dir)
    model = localdata._model_by_id(models, model_id)
    if model is None:
        return None, None
    pins, _pin_error = localdata.load_pins(data_dir)
    ver = localdata.verify_model(data_dir, model, pins, file_arg)
    return model, ver


def _require_model_verified(data_dir: str, model_id: str | None, file_arg: str | None):
    if not model_id:
        raise JobRefusal("bad_request", "No model selected.")
    model, ver = _verify(data_dir, model_id, file_arg)
    if model is None:
        raise JobRefusal("not_verified", f"Model '{model_id}' is not in console/data/catalogue.json.")
    if not ver["verified"]:
        raise JobRefusal("not_verified", f"The model file is not verified — {ver['reason']}")
    return model, ver


def _record(model: dict, ver: dict, cfg: dict) -> dict:
    return {
        "record_id": model["check_record_id"],
        "model_id": model["id"],
        "model_name": model["name"],
        "quant": model["quant"],
        "file_name": ver["file_name"],
        "sha256": ver["sha256"],
        "expected_sha256": ver["expected_sha256"],
        "verified_at_label": ver["checked_at_label"],
        "runtime_model": cfg["model"],
        "host_label": cfg["host_label"],
    }


def rate_fields(result: dict) -> dict:
    """Real timings and rates from one completed runtime call."""
    usage = result.get("usage") or {}
    completion = usage.get("completion_tokens")
    prompt = usage.get("prompt_tokens")
    total_tokens = usage.get("total_tokens")
    total_ms = result.get("total_ms")
    ttft_ms = result.get("ttft_ms")
    decode_tps = None
    overall_tps = None
    if isinstance(completion, int) and completion > 0 and isinstance(total_ms, (int, float)) and total_ms > 0:
        overall_tps = completion / (total_ms / 1000.0)
        if isinstance(ttft_ms, (int, float)) and total_ms > ttft_ms:
            decode_tps = completion / ((total_ms - ttft_ms) / 1000.0)
        elif ttft_ms is None:
            decode_tps = overall_tps
    return {
        "ttft_ms": _rnd(ttft_ms),
        "total_ms": _rnd(total_ms),
        "prompt_tokens": prompt if isinstance(prompt, int) else None,
        "completion_tokens": completion if isinstance(completion, int) else None,
        "total_tokens": total_tokens if isinstance(total_tokens, int) else None,
        "decode_tps": _rnd(decode_tps),
        "overall_tps": _rnd(overall_tps),
        "chunks": result.get("chunks"),
        "finish_reason": result.get("finish_reason"),
    }


# --------------------------------------------------------------------------- #
# Saved results (data directory only)
# --------------------------------------------------------------------------- #

def _saved_path(data_dir: str, filename: str) -> str:
    return os.path.join(data_dir, filename)


def load_saved(data_dir: str, filename: str) -> dict:
    path = _saved_path(data_dir, filename)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            obj = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(obj, dict) or not isinstance(obj.get("results"), dict):
        return {}
    return obj


def _save_result(data_dir: str, filename: str, model_id: str, payload: dict) -> str:
    path = _saved_path(data_dir, filename)
    doc = load_saved(data_dir, filename) or {"version": 1, "results": {}}
    doc["version"] = 1
    doc["results"][model_id] = payload
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(doc, handle, indent=2)
    return path


# --------------------------------------------------------------------------- #
# Runtime status (shared by the screens)
# --------------------------------------------------------------------------- #

def runtime_payload(data_dir: str) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    return {
        **_local_base(),
        "configured": cfg["configured"],
        "feature_enabled": cfg["feature_enabled"],
        "base_url": cfg["base_url"],
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "config_error": cfg["config_error"],
        "runtime_notice": cfg["notice"],
        "runtime_file": cfg["runtime_file"],
        "loopback_only": True,
        "allowed_hosts": list(runtime.LOOPBACK_HOSTS),
    }


# --------------------------------------------------------------------------- #
# Chat
# --------------------------------------------------------------------------- #

def _clean_history(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    cleaned: list[dict] = []
    for item in raw[-MAX_HISTORY:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            continue
        cleaned.append({"role": role, "content": content.strip()[:4000]})
    return cleaned


def chat_status(data_dir: str, model_id: str | None, file_arg: str | None = None) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    out = {
        **_local_base(),
        "configured": cfg["configured"],
        "runtime_notice": cfg["notice"],
        "config_error": cfg["config_error"],
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "loopback_only": True,
        "allowed_hosts": list(runtime.LOOPBACK_HOSTS),
        "allowed": False,
        "refusal": None,
        "record": None,
    }
    if not model_id:
        out["refusal"] = cfg["notice"] if not cfg["configured"] else "No model selected — choose a model first."
        return out
    model, ver = _verify(data_dir, model_id, file_arg)
    if model is not None and ver is not None and ver["verified"]:
        out["record"] = _record(model, ver, cfg)
    if not cfg["configured"]:
        out["refusal"] = cfg["notice"]
    elif model is None:
        out["refusal"] = f"Model '{model_id}' is not in console/data/catalogue.json."
    elif not ver["verified"]:
        out["refusal"] = f"The model file is not verified — {ver['reason']}"
    else:
        out["allowed"] = True
    return out


def chat_prepare(data_dir: str, body: dict) -> dict:
    """Validate a chat request. Returns the runtime call plan; never calls out."""
    model_id = _text(body.get("model"))
    file_arg = _file_arg(body.get("file"))
    question = _text(body.get("question"))
    if not question:
        raise JobRefusal("bad_request", "Type a question first.")
    if len(question) > MAX_QUESTION_CHARS:
        raise JobRefusal("bad_request", f"The question is too long (limit {MAX_QUESTION_CHARS} characters).")
    cfg = _require_runtime(data_dir)
    if not model_id:
        raise JobRefusal("bad_request", "No model selected.")
    model, ver = _require_model_verified(data_dir, model_id, file_arg)
    history = _clean_history(body.get("messages"))
    messages = history + [{"role": "user", "content": question}]
    meta = {
        "record": _record(model, ver, cfg),
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "question": question,
    }
    return {"cfg": cfg, "messages": messages, "meta": meta}


# --------------------------------------------------------------------------- #
# Document search
# --------------------------------------------------------------------------- #

def documents_status(data_dir: str, model_id: str | None, file_arg: str | None = None) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    index = docsearch.load_index(data_dir)
    summary = docsearch.index_summary(index) if index else None
    out = {
        **_local_base(),
        "configured": cfg["configured"],
        "runtime_notice": cfg["notice"],
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "loopback_only": True,
        "has_index": bool(index and index.get("chunks")),
        "index": summary,
        "search_config": docsearch.config_public(docsearch.load_search_config(data_dir)),
        "min_answer_words": MIN_ANSWER_WORDS,
        "ask_allowed": False,
        "ask_refusal": None,
    }
    if not cfg["configured"]:
        out["ask_refusal"] = cfg["notice"]
        return out
    if not model_id:
        out["ask_refusal"] = "No model selected — choose a model first."
        return out
    model, ver = _verify(data_dir, model_id, file_arg)
    if model is None:
        out["ask_refusal"] = f"Model '{model_id}' is not in console/data/catalogue.json."
    elif not ver["verified"]:
        out["ask_refusal"] = f"The model file is not verified — {ver['reason']}"
    elif not out["has_index"]:
        out["ask_refusal"] = "No folder indexed yet — index a folder of text files first."
    else:
        out["ask_allowed"] = True
    return out


def documents_index(data_dir: str, body: dict) -> dict:
    folder = _text(body.get("folder"))
    if not folder:
        raise JobRefusal("bad_request", "Enter a folder path to index.")
    resolved = docsearch.resolve_folder(data_dir, folder)
    label = localdata.display_path(data_dir, resolved)
    built = docsearch.build_index(data_dir, resolved, label)
    if not built["ok"]:
        raise JobRefusal("bad_request", built["error"])
    return {
        "ok": True,
        **_local_base(),
        "folder_label": label,
        "indexed": built["indexed"],
        "skipped": built["skipped"],
        "stats": built["stats"],
        "indexed_at": built["indexed_at"],
        "indexed_at_label": built["indexed_at_label"],
        "index": docsearch.index_summary(docsearch.load_index(data_dir)),
        "search_config": docsearch.config_public(docsearch.load_search_config(data_dir)),
    }


def ask_prepare(data_dir: str, body: dict) -> dict:
    """Validate a document question. Returns citations + runtime call plan."""
    question = _text(body.get("question"))
    if not question:
        raise JobRefusal("bad_request", "Type a question about the indexed files first.")
    if len(question) > MAX_QUESTION_CHARS:
        raise JobRefusal("bad_request", f"The question is too long (limit {MAX_QUESTION_CHARS} characters).")
    cfg = _require_runtime(data_dir)
    model_id = _text(body.get("model"))
    file_arg = _file_arg(body.get("file"))
    if not model_id:
        raise JobRefusal("bad_request", "No model selected.")
    model, ver = _require_model_verified(data_dir, model_id, file_arg)
    index = docsearch.load_index(data_dir)
    if not index or not index.get("chunks"):
        raise JobRefusal("no_index", "No folder indexed yet — index a folder of text files first.")
    config = docsearch.load_search_config(data_dir)
    found = docsearch.search(index, question, config=config)
    if not found["ok"]:
        raise JobRefusal("bad_request", found["error"])
    hits = found["hits"]
    if found.get("no_support"):
        meta = {
            "record": _record(model, ver, cfg),
            "host_label": cfg["host_label"],
            "runtime_model": cfg["model"],
            "question": question,
            "citations": [],
            "index_folder": index.get("folder_label") or index.get("folder"),
            "index_chunks": len(index.get("chunks") or []),
            "no_matches": True,
            "best_score": found.get("best_score"),
            "min_score": found.get("min_score"),
        }
        return {
            "no_support": True,
            "cfg": cfg,
            "messages": None,
            "meta": meta,
            "hits": 0,
            "best_score": found.get("best_score"),
            "min_score": found.get("min_score"),
        }
    messages = docsearch.build_rag_messages(question, hits)
    citations = docsearch.citations_from_hits(hits)
    meta = {
        "record": _record(model, ver, cfg),
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "question": question,
        "citations": citations,
        "index_folder": index.get("folder_label") or index.get("folder"),
        "index_chunks": len(index.get("chunks") or []),
        "no_matches": not hits,
        "best_score": found.get("best_score"),
        "min_score": found.get("min_score"),
    }
    return {"cfg": cfg, "messages": messages, "meta": meta, "hits": len(hits)}


def no_support_payload(prepared: dict) -> dict:
    """Response when the best chunk is below the threshold: no answer is attempted."""
    meta = prepared["meta"]
    best = meta.get("best_score")
    threshold = meta.get("min_score")
    return {
        "ok": False,
        "error_code": "no_support",
        "no_support": True,
        "error": (
            "No supporting passage was found in the indexed documents for this "
            f"question — the best chunk score ({best}) is below the minimum "
            f"({threshold}). Nothing was sent to the runtime."
        ),
        "question": meta["question"],
        "best_score": best,
        "min_score": threshold,
        "citations": [],
        "index_folder": meta["index_folder"],
        "index_chunks": meta["index_chunks"],
        "record": meta["record"],
        **_local_base(),
    }


# --------------------------------------------------------------------------- #
# Speed measurement
# --------------------------------------------------------------------------- #

def _median(values: list) -> float | None:
    numbers = sorted(v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool))
    if not numbers:
        return None
    count = len(numbers)
    middle = count // 2
    if count % 2:
        return float(numbers[middle])
    return (numbers[middle - 1] + numbers[middle]) / 2.0


def benchmark_status(data_dir: str, model_id: str | None, file_arg: str | None = None) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    out = {
        **_local_base(),
        "configured": cfg["configured"],
        "runtime_notice": cfg["notice"],
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "loopback_only": True,
        "allowed": False,
        "refusal": None,
        "measured": False,
        "result": None,
        "label": "Not measured — no benchmark has been run for this model.",
    }
    if model_id:
        saved = load_saved(data_dir, BENCHMARK_FILE).get("results", {}).get(model_id)
        if isinstance(saved, dict) and saved.get("measured"):
            out["measured"] = True
            out["result"] = saved
            out["label"] = saved.get("label") or "Measured"
    if not cfg["configured"]:
        out["refusal"] = cfg["notice"]
        return out
    if not model_id:
        out["refusal"] = "No model selected — choose a model first."
        return out
    model, ver = _verify(data_dir, model_id, file_arg)
    if model is None:
        out["refusal"] = f"Model '{model_id}' is not in console/data/catalogue.json."
    elif not ver["verified"]:
        out["refusal"] = f"The model file is not verified — {ver['reason']}"
    else:
        out["allowed"] = True
    return out


def run_benchmark(data_dir: str, body: dict) -> dict:
    model_id = _text(body.get("model"))
    if not model_id:
        raise JobRefusal("bad_request", "No model selected.")
    cfg = _require_runtime(data_dir)
    model, ver = _require_model_verified(data_dir, model_id, _file_arg(body.get("file")))
    messages = [{"role": "user", "content": BENCH_PROMPT}]
    runs: list[dict] = []
    for run_number in range(1, BENCH_RUNS + 1):
        result = runtime.complete(
            cfg["base_url"], cfg["model"], messages,
            max_tokens=BENCH_MAX_TOKENS, timeout_s=cfg["timeout_s"],
        )
        rates = rate_fields(result)
        runs.append({
            "run": run_number,
            "characters": len(result["answer"]),
            **rates,
        })
    summary = {
        "decode_tps_median": _rnd(_median([r["decode_tps"] for r in runs])),
        "overall_tps_median": _rnd(_median([r["overall_tps"] for r in runs])),
        "ttft_ms_median": _rnd(_median([r["ttft_ms"] for r in runs])),
        "total_ms_median": _rnd(_median([r["total_ms"] for r in runs])),
        "prompt_tokens_median": _rnd(_median([r["prompt_tokens"] for r in runs])),
        "completion_tokens_median": _rnd(_median([r["completion_tokens"] for r in runs])),
        "runs": len(runs),
        "token_source": "runtime usage report" if any(r["completion_tokens"] is not None for r in runs) else "not reported by the runtime",
    }
    if summary["decode_tps_median"] is not None:
        label = (
            f"Measured on this machine — decode {summary['decode_tps_median']:g} t/s median "
            f"over {len(runs)} runs"
        )
    elif summary["total_ms_median"] is not None:
        label = (
            f"Measured on this machine — timings only over {len(runs)} runs "
            "(the runtime did not report token counts)"
        )
    else:
        label = f"Measured on this machine — {len(runs)} runs completed"
    _now, iso, stamp_label = localdata._stamp()
    measured_at_label = f"{stamp_label}"
    payload = {
        "ok": True,
        **_local_base(),
        "measured": True,
        "measured_at": iso,
        "measured_at_label": measured_at_label,
        "model": {
            "model_id": model["id"],
            "model_name": model["name"],
            "quant": model["quant"],
            "sha256": ver["sha256"],
            "record_id": model["check_record_id"],
        },
        "runtime": {
            "host_label": cfg["host_label"],
            "runtime_model": cfg["model"],
            "base_url": cfg["base_url"],
        },
        "prompt": BENCH_PROMPT,
        "max_tokens": BENCH_MAX_TOKENS,
        "runs": runs,
        "summary": summary,
        "label": label,
        "note": (
            f"Fixed prompt, {BENCH_RUNS} runs, at most {BENCH_MAX_TOKENS} tokens each. "
            "Timings are measured with a monotonic clock around real requests to the "
            "loopback runtime. Token counts come from the runtime's usage report; when "
            "it reports none, no tokens/sec figure is shown. Decode tokens/sec = "
            "completion tokens / (total time - time to first token). Prefill tokens/sec "
            "is not separable from time to first token over this contract."
        ),
    }
    _save_result(data_dir, BENCHMARK_FILE, model_id, payload)
    return payload


# --------------------------------------------------------------------------- #
# Acceptance test (three questions, recorded into the deployment record)
# --------------------------------------------------------------------------- #

def acceptance_status(data_dir: str, model_id: str | None, file_arg: str | None = None) -> dict:
    cfg = runtime.load_runtime_config(data_dir)
    index = docsearch.load_index(data_dir)
    chunks = len(index.get("chunks") or []) if index else 0
    indexed = index.get("indexed") if isinstance(index, dict) and isinstance(index.get("indexed"), list) else []
    out = {
        **_local_base(),
        "configured": cfg["configured"],
        "runtime_notice": cfg["notice"],
        "host_label": cfg["host_label"],
        "runtime_model": cfg["model"],
        "loopback_only": True,
        "model_verified": False,
        "model_refusal": None,
        "record": None,
        "index": {
            "ready": bool(chunks),
            "files": len(indexed),
            "chunks": chunks,
            "folder": (index.get("folder_label") or index.get("folder")) if index else None,
        },
        "ready": False,
        "not_ready_reason": None,
        "result": None,
        "question_count": 3,
        "min_answer_words": MIN_ANSWER_WORDS,
    }
    if model_id:
        saved = load_saved(data_dir, ACCEPTANCE_FILE).get("results", {}).get(model_id)
        if isinstance(saved, dict) and isinstance(saved.get("questions"), list):
            out["result"] = saved
    model, ver = _verify(data_dir, model_id, file_arg) if model_id else (None, None)
    if model is not None and ver is not None and ver["verified"]:
        out["model_verified"] = True
        out["record"] = _record(model, ver, cfg)
    if not model_id:
        out["model_refusal"] = "No model selected — choose a model first."
    elif model is None:
        out["model_refusal"] = f"Model '{model_id}' is not in console/data/catalogue.json."
    elif not ver["verified"]:
        out["model_refusal"] = f"The model file is not verified — {ver['reason']}"

    reasons: list[str] = []
    if not cfg["configured"]:
        reasons.append(cfg["notice"])
    if not out["model_verified"]:
        reasons.append(out["model_refusal"] or "The model is not verified.")
    if not out["index"]["ready"]:
        reasons.append("No folder indexed yet — index a folder in Document search first.")
    out["ready"] = not reasons
    out["not_ready_reason"] = reasons[0] if reasons else None
    return out


def run_acceptance(data_dir: str, body: dict, *, no_network: bool = False) -> dict:
    model_id = _text(body.get("model"))
    if not model_id:
        raise JobRefusal("bad_request", "No model selected.")
    raw_questions = body.get("questions")
    if not isinstance(raw_questions, list) or len(raw_questions) != 3:
        raise JobRefusal("bad_request", "The acceptance test needs exactly three questions.")
    questions = [_text(item) for item in raw_questions]
    if any(not question for question in questions):
        raise JobRefusal("bad_request", "Enter all three questions before running the test.")
    if any(len(question) > ACCEPT_QUESTION_CHARS for question in questions):
        raise JobRefusal("bad_request", f"Each question must be {ACCEPT_QUESTION_CHARS} characters or fewer.")

    provider_count = 0
    outbound_before = 0
    if no_network:
        provider_list, provider_info = providers.load_providers(data_dir)
        if provider_info.get("error"):
            raise JobRefusal(
                "providers_config_error",
                "console/data/providers.json could not be read — cannot show that "
                "every provider is disabled: " + str(provider_info.get("error")),
            )
        provider_count = len(provider_list)
        enabled = [
            provider for provider in provider_list if provider.get("enabled")
        ]
        if enabled:
            raise JobRefusal(
                "providers_enabled",
                "Every provider must be disabled for the no-network acceptance test — "
                f"{len(enabled)} provider(s) are still enabled in "
                "console/data/providers.json. Disable them there and run the test again.",
            )
        outbound_before = egress.record_count(data_dir)

    cfg = _require_runtime(data_dir)
    model, ver = _require_model_verified(data_dir, model_id, _file_arg(body.get("file")))
    index = docsearch.load_index(data_dir)
    if not index or not index.get("chunks"):
        raise JobRefusal("no_index", "No folder indexed yet — index a folder in Document search first.")

    config = docsearch.load_search_config(data_dir)
    _now, iso, stamp_label = localdata._stamp()
    records: list[dict] = []
    for number, question in enumerate(questions, 1):
        entry = {
            "n": number,
            "question": question,
            "answer": None,
            "citations": [],
            "citations_ok": False,
            "cited_markers": [],
            "grounded": False,
            "marker_only": False,
            "answer_status": "not_answered",
            "prose_words": None,
            "no_support": False,
            "best_score": None,
            "min_score": None,
            "ttft_ms": None,
            "total_ms": None,
            "prompt_tokens": None,
            "completion_tokens": None,
            "decode_tps": None,
            "overall_tps": None,
            "reviewer_decision": "not_recorded",
            "reviewer_note": "",
            "error": None,
            "answered_at": None,
            "answered_at_label": None,
        }
        found = docsearch.search(index, question, config=config)
        hits = found["hits"] if found.get("ok") else []
        entry["citations"] = docsearch.citations_from_hits(hits)
        entry["citations_ok"] = bool(hits)
        entry["best_score"] = found.get("best_score")
        entry["min_score"] = found.get("min_score")
        if not found.get("ok") or found.get("no_support"):
            entry["no_support"] = True
            entry["answer_status"] = "no_support" if found.get("no_support") else "error"
            if not found.get("ok"):
                entry["error"] = (
                    f"{found.get('error') or 'No searchable words in the question'} — "
                    "nothing was sent to the runtime."
                )
            else:
                entry["error"] = (
                    "No supporting passage was found — the best chunk score "
                    f"({found.get('best_score')}) is below the minimum "
                    f"({found.get('min_score')}). Nothing was sent to the runtime."
                )
            entry["answered_at"] = iso
            entry["answered_at_label"] = stamp_label
            records.append(entry)
            continue
        messages = docsearch.build_rag_messages(question, hits)
        try:
            result = runtime.complete(
                cfg["base_url"], cfg["model"], messages,
                max_tokens=ACCEPT_MAX_TOKENS, timeout_s=cfg["timeout_s"],
            )
        except runtime.RuntimeCallError as error:
            entry["error"] = str(error)
            entry["answer_status"] = "error"
            entry["answered_at"] = iso
            entry["answered_at_label"] = stamp_label
            records.append(entry)
            continue
        rates = rate_fields(result)
        answer = result["answer"].strip()
        grounding = grounding_fields(answer, entry["citations"])
        entry.update({
            "answer": answer,
            "cited_markers": grounding["cited_markers"],
            "grounded": grounding["grounded"],
            "marker_only": grounding["marker_only"],
            "answer_status": grounding["answer_status"],
            "prose_words": grounding["prose_words"],
            **rates,
            "answered_at": iso,
            "answered_at_label": stamp_label,
        })
        records.append(entry)

    # Acceptance reads as RECORDED only when every question is answered with prose
    # that carries a citation; a marker-only, ungrounded, no-support or failed
    # question keeps the run INCOMPLETE.
    all_ok = all(
        record["error"] is None and record["grounded"] is True for record in records
    )
    status = "recorded" if all_ok else "incomplete"
    status_label = (
        "RECORDED" if all_ok
        else "INCOMPLETE — not every question was answered with prose that carries a citation"
    )
    payload = {
        "ok": all_ok,
        **_local_base(),
        "status": status,
        "status_label": status_label,
        "run_at": iso,
        "run_at_label": stamp_label,
        "model": {
            "model_id": model["id"],
            "model_name": model["name"],
            "quant": model["quant"],
            "sha256": ver["sha256"],
            "record_id": model["check_record_id"],
        },
        "runtime": {
            "host_label": cfg["host_label"],
            "runtime_model": cfg["model"],
            "base_url": cfg["base_url"],
        },
        "index": {
            "folder": index.get("folder_label") or index.get("folder"),
            "files": len(index.get("indexed") or []),
            "chunks": len(index.get("chunks") or []),
        },
        "questions": records,
        "reviewer_decision": "not_recorded",
        "min_answer_words": MIN_ANSWER_WORDS,
        "note": (
            "Three-question acceptance test from the statement of work. Answers were "
            "generated by the configured loopback runtime from the indexed chunks; "
            "timings and cited sources are recorded as they occurred and all three "
            "results are kept. An answer counts as grounded only when it cites at "
            f"least one retrieved chunk and at least {MIN_ANSWER_WORDS} words of prose "
            "remain after every [n] marker is removed — the console checks for prose "
            "plus a citation, not whether the cited passage really supports the answer. "
            "An answer citing no retrieved chunk is marked UNGROUNDED; an answer with "
            f"fewer than {MIN_ANSWER_WORDS} remaining words is marked 'marker only — "
            "no answer text'; a question whose best chunk scores below the retrieval "
            "minimum is recorded as no supporting passage found and nothing is sent "
            "to the runtime. The status is RECORDED only when every question is "
            "answered with prose that carries a citation; otherwise it is INCOMPLETE. "
            "The reviewer decision is recorded as 'not recorded'. Saved to "
            "console/data/acceptance.json and shown in the deployment record; the "
            "record is keyed-authenticated (HMAC-SHA256) when a record key is "
            "configured, never publicly signed."
        ),
    }
    if no_network:
        outbound_after = egress.record_count(data_dir)
        added = max(0, outbound_after - outbound_before)
        payload["no_network"] = {
            "requested": True,
            "providers_enabled": 0,
            "providers_configured": provider_count,
            "egress_entries_before": outbound_before,
            "egress_entries_after": outbound_after,
            "outbound_requests": added,
            "verified": added == 0,
            "note": (
                "Every provider was disabled before this run. The runtime was "
                "reached on its loopback address only and the local egress log "
                + (
                    "gained no entry — no outbound request was made."
                    if added == 0 else
                    f"gained {added} entry/entries during the run — treat this "
                    "no-network result as not verified."
                )
            ),
        }
    _save_result(data_dir, ACCEPTANCE_FILE, model_id, payload)
    return payload


# --------------------------------------------------------------------------- #
# Deployment-record enrichment
# --------------------------------------------------------------------------- #

def deployment_payload(data_dir: str, model_id: str | None, need: str | None,
                       machine: dict | None, context_tokens=None,
                       file_arg: str | None = None) -> dict | None:
    """Deployment record built from verified state plus recorded local results."""
    runtime_state = runtime_payload(data_dir)
    benchmarks = load_saved(data_dir, BENCHMARK_FILE).get("results", {})
    acceptances = load_saved(data_dir, ACCEPTANCE_FILE).get("results", {})
    index = docsearch.load_index(data_dir)
    return localdata.deployment_payload(
        data_dir, model_id, need, machine, context_tokens, file_arg=file_arg,
        runtime_state=runtime_state, benchmarks=benchmarks,
        acceptances=acceptances, index=index,
    )
