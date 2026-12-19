# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.4 tests: document search, chat/benchmark/acceptance jobs, server routes."""

from __future__ import annotations

import contextlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import docsearch, localdata, runtime, runtime_jobs
from tico_console.server import create_server
from licence_testkit import licensed_verifier
from fake_runtime import FakeRuntime, DEFAULT_ANSWER
from test_localdata import make_data_dir, machine, sha256, MODEL_BYTES


def write_runtime_config(data_dir, base_url, model="local-runtime-model", **extra):
    (data_dir / "runtime.json").write_text(
        json.dumps({"base_url": base_url, "model": model, **extra}), encoding="utf-8"
    )


def add_docs(data_dir):
    docs = data_dir / "docs"
    (docs / "policies").mkdir(parents=True)
    (docs / "policies" / "returns.md").write_text(
        "Returns policy: items may be returned within 30 days of delivery.\n"
        "Refunds go back to the original payment method.\n",
        encoding="utf-8",
    )
    (docs / "rates.csv").write_text(
        "zone,standard_days,express_days\nnorth,3,1\nsouth,5,2\n", encoding="utf-8"
    )
    (docs / "notes.txt").write_text(
        "The warehouse closes at 18:00 on weekdays.\n", encoding="utf-8"
    )
    (docs / "empty.txt").write_text("", encoding="utf-8")
    (docs / "scan.pdf").write_bytes(b"%PDF-1.4 fake binary scan")
    (docs / "mystery.xyz").write_text("unknown format here", encoding="utf-8")
    (docs / "binary.txt").write_bytes(b"text\x00with nul bytes")
    (docs / "latin1.txt").write_bytes("caf\xe9".encode("latin-1"))
    return docs


@pytest.fixture()
def fake_runtime():
    rt = FakeRuntime()
    yield rt
    rt.close()


@pytest.fixture()
def configured_data(tmp_path, fake_runtime):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, fake_runtime.base_url)
    add_docs(data_dir)
    return data_dir


def indexed_data(data_dir):
    result = runtime_jobs.documents_index(str(data_dir), {"folder": "docs"})
    assert result["ok"] is True
    return result


# --------------------------------------------------------------------------- #
# Document search (stdlib only)
# --------------------------------------------------------------------------- #

def test_chunk_text_keeps_line_references_and_size_limit():
    text = "first line\n\nsecond line\n" + ("word " * 300).strip() + "\nlast line\n"
    chunks = docsearch.chunk_text(text, chunk_chars=100)
    assert len(chunks) > 3
    assert all(len(chunk["text"]) <= 100 for chunk in chunks)
    assert chunks[0]["start_line"] == 1 and chunks[0]["end_line"] == 3
    long_chunk_lines = [c for c in chunks if c["start_line"] == 4]
    assert len(long_chunk_lines) > 1
    assert all(c["start_line"] == c["end_line"] == 4 for c in long_chunk_lines)
    assert chunks[-1]["start_line"] == 5 and chunks[-1]["text"] == "last line"


def test_index_folder_indexes_text_and_lists_every_skip(tmp_path):
    docs = add_docs(tmp_path)
    built = docsearch.index_folder(str(docs))
    assert built["ok"] is True
    indexed_files = {item["file"] for item in built["indexed"]}
    assert indexed_files == {"policies/returns.md", "rates.csv", "notes.txt"}
    assert built["stats"]["files_indexed"] == 3
    assert built["stats"]["chunks"] == len(built["chunks"])
    skipped = {item["file"]: item["reason"] for item in built["skipped"]}
    assert skipped["empty.txt"] == "empty file"
    assert skipped["scan.pdf"] == "binary format refused"
    assert skipped["mystery.xyz"] == "unknown format refused"
    assert skipped["binary.txt"] == "binary content refused (NUL bytes)"
    assert skipped["latin1.txt"] == "not UTF-8 text"
    assert built["stats"]["files_skipped"] == 5
    ids = [chunk["id"] for chunk in built["chunks"]]
    assert ids == [f"c{n}" for n in range(1, len(ids) + 1)]
    for chunk in built["chunks"]:
        assert chunk["start_line"] <= chunk["end_line"]
        assert chunk["chars"] == len(chunk["text"])


def test_index_folder_rejects_missing_folder(tmp_path):
    built = docsearch.index_folder(str(tmp_path / "nope"))
    assert built["ok"] is False
    assert "Folder not found or not a directory" in built["error"]


def test_build_index_persists_in_data_dir_and_roundtrips(configured_data):
    built = docsearch.build_index(str(configured_data), str(configured_data / "docs"), "docs")
    assert built["ok"] is True
    assert (configured_data / "index.json").is_file()
    index = docsearch.load_index(str(configured_data))
    assert index["folder_label"] == "docs"
    assert len(index["chunks"]) == built["stats"]["chunks"]
    summary = docsearch.index_summary(index)
    assert summary["files"] == 3
    assert summary["chunks"] == built["stats"]["chunks"]
    assert summary["indexed_at_label"]
    assert summary["skipped_count"] == 5
    # The indexed folder itself is never written to.
    assert not (configured_data / "docs" / "index.json").exists()


def test_search_prefers_matching_chunk_and_builds_citations(configured_data):
    docsearch.build_index(str(configured_data), str(configured_data / "docs"), "docs")
    index = docsearch.load_index(str(configured_data))
    found = docsearch.search(index, "What is the returns policy?")
    assert found["ok"] is True and found["hits"]
    assert found["hits"][0]["file"] == "policies/returns.md"
    assert found["hits"][0]["score"] > 0
    assert found["hits"][0]["snippet"]
    found = docsearch.search(index, "standard shipping days")
    assert found["hits"][0]["file"] == "rates.csv"
    found = docsearch.search(index, "when does the warehouse close")
    assert found["hits"][0]["file"] == "notes.txt"
    found = docsearch.search(index, "zzzznonexistenttoken")
    assert found["ok"] is True and found["hits"] == []
    citations = docsearch.citations_from_hits(docsearch.search(index, "returns policy")["hits"])
    assert citations[0]["marker"] == 1
    assert citations[0]["file"] == "policies/returns.md"
    assert citations[0]["start_line"] >= 1


def test_search_refuses_question_without_searchable_words(configured_data):
    docsearch.build_index(str(configured_data), str(configured_data / "docs"), "docs")
    index = docsearch.load_index(str(configured_data))
    found = docsearch.search(index, "the and of")
    assert found["ok"] is False
    assert "no searchable words" in found["error"]


def test_build_rag_messages_contains_numbered_sources():
    hits = [{
        "id": "c1", "file": "policy.txt", "chunk": 1, "start_line": 2, "end_line": 4,
        "score": 1.5, "snippet": "snippet", "text": "Returns are accepted within 30 days.",
    }]
    messages = docsearch.build_rag_messages("What is the returns policy?", hits)
    assert messages[0]["role"] == "system"
    assert "[1]" in messages[0]["content"]
    user = messages[1]["content"]
    assert "[1] policy.txt (lines 2-4):" in user
    assert "Returns are accepted within 30 days." in user
    assert "Question: What is the returns policy?" in user
    empty = docsearch.build_rag_messages("anything", [])
    assert "No matching chunks" in empty[1]["content"]


# --------------------------------------------------------------------------- #
# Runtime status + chat preparation
# --------------------------------------------------------------------------- #

def test_runtime_payload_reports_not_configured(tmp_path):
    data_dir = make_data_dir(tmp_path)
    payload = runtime_jobs.runtime_payload(str(data_dir))
    assert payload["configured"] is False
    assert payload["runtime_notice"].startswith("No runtime configured")
    assert payload["loopback_only"] is True
    assert payload["allowed_hosts"] == ["127.0.0.1", "::1", "localhost"]
    assert payload["data_source"] == "local" and payload["sample"] is False


def test_chat_status_without_runtime_says_no_runtime_configured(tmp_path):
    data_dir = make_data_dir(tmp_path)
    status = runtime_jobs.chat_status(str(data_dir), "demo-7b")
    assert status["configured"] is False
    assert status["allowed"] is False
    assert status["refusal"].startswith("No runtime configured")


def test_chat_status_requires_verified_model(tmp_path, fake_runtime):
    data_dir = make_data_dir(tmp_path, pin="bad")
    write_runtime_config(data_dir, fake_runtime.base_url)
    status = runtime_jobs.chat_status(str(data_dir), "demo-7b")
    assert status["configured"] is True
    assert status["allowed"] is False
    assert "not verified" in status["refusal"]
    assert status["record"] is None


def test_chat_status_ready_ties_to_check_record(configured_data, fake_runtime):
    status = runtime_jobs.chat_status(str(configured_data), "demo-7b")
    assert status["allowed"] is True
    assert status["refusal"] is None
    record = status["record"]
    assert record["record_id"] == "CR-LOCAL-demo-7b"
    assert record["sha256"] == sha256(MODEL_BYTES)
    assert record["expected_sha256"] == sha256(MODEL_BYTES)
    assert record["runtime_model"] == "local-runtime-model"
    assert record["host_label"] == f"127.0.0.1:{fake_runtime.port}"
    assert record["verified_at_label"]


def test_chat_prepare_keeps_history_and_last_question(configured_data):
    prepared = runtime_jobs.chat_prepare(str(configured_data), {
        "model": "demo-7b",
        "question": "  What is private AI?  ",
        "messages": [
            {"role": "system", "content": "ignored role"},
            {"role": "user", "content": "earlier question"},
            {"role": "assistant", "content": "earlier answer"},
            {"role": "user", "content": "   "},
        ],
    })
    assert prepared["cfg"]["base_url"].startswith("http://127.0.0.1:")
    messages = prepared["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[-1]["content"] == "What is private AI?"
    assert prepared["meta"]["record"]["record_id"] == "CR-LOCAL-demo-7b"


def test_chat_prepare_refuses_missing_question(configured_data):
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.chat_prepare(str(configured_data), {"model": "demo-7b", "question": "  "})
    assert refusal.value.code == "bad_request"
    assert refusal.value.status == 400


# --------------------------------------------------------------------------- #
# Documents: index + ask
# --------------------------------------------------------------------------- #

def test_documents_index_and_status_with_and_without_runtime(configured_data, tmp_path):
    result = indexed_data(configured_data)
    assert result["ok"] is True
    assert result["folder_label"] == "docs"
    assert len(result["indexed"]) == 3
    assert len(result["skipped"]) == 5
    assert result["stats"]["chunks"] >= 3
    assert result["indexed_at_label"]

    status = runtime_jobs.documents_status(str(configured_data), "demo-7b")
    assert status["configured"] is True
    assert status["has_index"] is True
    assert status["index"]["folder"] == "docs"
    assert status["index"]["files"] == 3
    assert status["ask_allowed"] is True
    assert status["ask_refusal"] is None

    plain = make_data_dir(tmp_path / "plain")
    status = runtime_jobs.documents_status(str(plain), "demo-7b")
    assert status["configured"] is False
    assert status["has_index"] is False
    assert status["ask_allowed"] is False
    assert status["ask_refusal"].startswith("No runtime configured")


def test_documents_index_requires_a_folder(configured_data):
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.documents_index(str(configured_data), {"folder": "  "})
    assert refusal.value.code == "bad_request"
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.documents_index(str(configured_data), {"folder": "does-not-exist"})
    assert refusal.value.code == "bad_request"
    assert "Folder not found" in refusal.value.message


def test_ask_prepare_citations_and_rag_prompt(configured_data):
    indexed_data(configured_data)
    prepared = runtime_jobs.ask_prepare(str(configured_data), {
        "model": "demo-7b", "question": "What is the returns policy?",
    })
    meta = prepared["meta"]
    assert meta["citations"]
    assert meta["citations"][0]["marker"] == 1
    assert meta["citations"][0]["file"] == "policies/returns.md"
    assert meta["citations"][0]["snippet"]
    assert meta["index_folder"] == "docs"
    assert meta["no_matches"] is False
    assert meta["record"]["record_id"] == "CR-LOCAL-demo-7b"
    user_message = prepared["messages"][-1]["content"]
    assert "[1] policies/returns.md" in user_message
    assert "Question: What is the returns policy?" in user_message


def test_ask_prepare_refusals(configured_data, tmp_path):
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.ask_prepare(str(configured_data), {"model": "demo-7b", "question": "returns policy"})
    assert refusal.value.code == "no_index"  # nothing indexed yet

    indexed_data(configured_data)
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.ask_prepare(str(configured_data), {"model": "demo-7b", "question": "the and of"})
    assert refusal.value.code == "bad_request"

    plain = make_data_dir(tmp_path / "plain")
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.ask_prepare(str(plain), {"model": "demo-7b", "question": "returns policy"})
    assert refusal.value.code == "no_runtime"
    assert refusal.value.message.startswith("No runtime configured")


# --------------------------------------------------------------------------- #
# Speed measurement
# --------------------------------------------------------------------------- #

def test_rate_fields_handles_usage_and_missing_usage():
    fields = runtime_jobs.rate_fields({
        "answer": "x", "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        "ttft_ms": 100.0, "total_ms": 1100.0, "chunks": 4, "finish_reason": "stop",
    })
    assert fields["decode_tps"] == 20.0
    assert fields["overall_tps"] == 18.2
    assert fields["completion_tokens"] == 20
    missing = runtime_jobs.rate_fields({
        "answer": "x", "usage": None, "ttft_ms": 50.0, "total_ms": 500.0, "chunks": 2, "finish_reason": "stop",
    })
    assert missing["decode_tps"] is None and missing["overall_tps"] is None
    assert missing["completion_tokens"] is None


def test_run_benchmark_measures_real_timings_and_saves(configured_data, fake_runtime):
    before = runtime_jobs.benchmark_status(str(configured_data), "demo-7b")
    assert before["measured"] is False and before["result"] is None

    payload = runtime_jobs.run_benchmark(str(configured_data), {"model": "demo-7b"})
    assert payload["ok"] is True and payload["measured"] is True
    assert payload["label"].startswith("Measured on this machine")
    assert len(payload["runs"]) == 3
    for index, run in enumerate(payload["runs"], 1):
        assert run["run"] == index
        assert run["completion_tokens"] == 12
        assert run["decode_tps"] is not None and run["decode_tps"] > 0
        assert run["overall_tps"] is not None and run["overall_tps"] > 0
        assert 0 < run["ttft_ms"] <= run["total_ms"]
    summary = payload["summary"]
    assert summary["runs"] == 3
    assert summary["decode_tps_median"] is not None and summary["decode_tps_median"] > 0
    assert summary["ttft_ms_median"] is not None
    assert summary["token_source"] == "runtime usage report"
    assert payload["model"]["sha256"] == sha256(MODEL_BYTES)
    assert payload["measured_at_label"]

    saved = json.loads((configured_data / "benchmark.json").read_text(encoding="utf-8"))
    assert saved["results"]["demo-7b"]["measured"] is True
    after = runtime_jobs.benchmark_status(str(configured_data), "demo-7b")
    assert after["measured"] is True and after["result"]["label"] == payload["label"]

    assert len(fake_runtime.requests) == 3  # exactly three real runs, no retries
    body = fake_runtime.requests[0]["body"]
    assert body["model"] == "local-runtime-model"
    assert body["stream"] is True
    assert body["max_tokens"] == runtime_jobs.BENCH_MAX_TOKENS
    assert body["stream_options"] == {"include_usage": True}


def test_run_benchmark_without_runtime_refused_and_nothing_saved(tmp_path):
    data_dir = make_data_dir(tmp_path)
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_benchmark(str(data_dir), {"model": "demo-7b"})
    assert refusal.value.code == "no_runtime"
    assert refusal.value.message.startswith("No runtime configured")
    assert not (data_dir / "benchmark.json").exists()


def test_run_benchmark_runtime_failure_is_plain_not_measured_and_not_retried(configured_data, fake_runtime):
    fake_runtime.mode = "http_error"
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime_jobs.run_benchmark(str(configured_data), {"model": "demo-7b"})
    assert error.value.kind == "http" and "HTTP 503" in str(error.value)
    assert len(fake_runtime.requests) == 1
    assert not (configured_data / "benchmark.json").exists()
    status = runtime_jobs.benchmark_status(str(configured_data), "demo-7b")
    assert status["measured"] is False and status["result"] is None


def test_run_benchmark_without_usage_reports_timings_only(configured_data, fake_runtime):
    fake_runtime.usage = None
    payload = runtime_jobs.run_benchmark(str(configured_data), {"model": "demo-7b"})
    assert payload["measured"] is True
    assert all(run["decode_tps"] is None for run in payload["runs"])
    assert payload["summary"]["decode_tps_median"] is None
    assert payload["summary"]["token_source"] == "not reported by the runtime"
    assert "timings only" in payload["label"]
    assert payload["runs"][0]["total_ms"] is not None


# --------------------------------------------------------------------------- #
# Acceptance test
# --------------------------------------------------------------------------- #

THREE_QUESTIONS = [
    "What is the returns policy?",
    "How many standard shipping days does the north zone take?",
    "When does the warehouse close on weekdays?",
]


def test_run_acceptance_records_three_questions_with_citations_and_timings(configured_data, fake_runtime):
    indexed_data(configured_data)
    status = runtime_jobs.acceptance_status(str(configured_data), "demo-7b")
    assert status["ready"] is True
    assert status["result"] is None
    assert status["index"]["ready"] is True and status["index"]["chunks"] >= 3

    result = runtime_jobs.run_acceptance(str(configured_data), {
        "model": "demo-7b", "questions": THREE_QUESTIONS,
    })
    assert result["ok"] is True
    assert result["status"] == "recorded" and result["status_label"] == "RECORDED"
    assert len(result["questions"]) == 3
    expected_files = ["policies/returns.md", "rates.csv", "notes.txt"]
    for entry, question, expected_file in zip(result["questions"], THREE_QUESTIONS, expected_files):
        assert entry["question"] == question
        assert entry["answer"] == DEFAULT_ANSWER
        assert entry["error"] is None
        assert entry["citations"], question
        assert entry["citations"][0]["file"] == expected_file
        assert entry["citations_ok"] is True
        assert 1 in entry["cited_markers"]
        assert entry["ttft_ms"] is not None and entry["total_ms"] >= entry["ttft_ms"]
        assert entry["completion_tokens"] == 12
        assert entry["decode_tps"] is not None and entry["decode_tps"] > 0
        assert entry["reviewer_decision"] == "not_recorded"
        assert entry["answered_at_label"]
    saved = json.loads((configured_data / "acceptance.json").read_text(encoding="utf-8"))
    assert saved["results"]["demo-7b"]["status"] == "recorded"
    assert len(saved["results"]["demo-7b"]["questions"]) == 3
    assert len(fake_runtime.requests) == 3  # three questions, three calls, no retries
    last_prompt = fake_runtime.requests[0]["body"]["messages"][-1]["content"]
    assert "policies/returns.md" in last_prompt and THREE_QUESTIONS[0] in last_prompt

    after = runtime_jobs.acceptance_status(str(configured_data), "demo-7b")
    assert after["result"]["status"] == "recorded"


def test_run_acceptance_requires_exactly_three_questions(configured_data):
    indexed_data(configured_data)
    for bad in (["one", "two"], ["one", "two", "three", "four"], None, "three"):
        with pytest.raises(runtime_jobs.JobRefusal) as refusal:
            runtime_jobs.run_acceptance(str(configured_data), {"model": "demo-7b", "questions": bad})
        assert refusal.value.code == "bad_request"
        assert "exactly three" in refusal.value.message
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(configured_data), {
            "model": "demo-7b", "questions": ["one", "", "three"],
        })
    assert refusal.value.code == "bad_request"
    assert "all three questions" in refusal.value.message


def test_run_acceptance_preconditions(configured_data, tmp_path):
    # no index yet
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(configured_data), {"model": "demo-7b", "questions": THREE_QUESTIONS})
    assert refusal.value.code == "no_index"

    plain = make_data_dir(tmp_path / "plain")
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(plain), {"model": "demo-7b", "questions": THREE_QUESTIONS})
    assert refusal.value.code == "no_runtime"
    assert refusal.value.message.startswith("No runtime configured")

    bad_pin = make_data_dir(tmp_path / "badpin", pin="bad")
    with pytest.raises(runtime_jobs.JobRefusal) as refusal:
        runtime_jobs.run_acceptance(str(bad_pin), {"model": "demo-7b", "questions": THREE_QUESTIONS})
    assert refusal.value.code == "no_runtime"  # runtime checked before the model

    status = runtime_jobs.acceptance_status(str(plain), "demo-7b")
    assert status["ready"] is False
    assert status["not_ready_reason"].startswith("No runtime configured")


def test_run_acceptance_records_failures_without_retry(configured_data, fake_runtime):
    indexed_data(configured_data)
    fake_runtime.mode = "error_event"
    result = runtime_jobs.run_acceptance(str(configured_data), {
        "model": "demo-7b", "questions": THREE_QUESTIONS,
    })
    assert result["ok"] is False
    assert result["status"] == "incomplete"
    assert "INCOMPLETE" in result["status_label"]
    assert len(result["questions"]) == 3
    for entry in result["questions"]:
        assert entry["answer"] is None
        assert "out of memory" in entry["error"]
        assert entry["citations"]  # sources were still retrieved and recorded
    assert len(fake_runtime.requests) == 3  # each question tried once, never retried
    saved = json.loads((configured_data / "acceptance.json").read_text(encoding="utf-8"))
    assert saved["results"]["demo-7b"]["status"] == "incomplete"


# --------------------------------------------------------------------------- #
# Deployment record enrichment
# --------------------------------------------------------------------------- #

def test_deployment_record_shows_measured_acceptance_and_stays_unsigned(configured_data, fake_runtime):
    indexed_data(configured_data)
    runtime_jobs.run_benchmark(str(configured_data), {"model": "demo-7b"})
    runtime_jobs.run_acceptance(str(configured_data), {"model": "demo-7b", "questions": THREE_QUESTIONS})

    record = runtime_jobs.deployment_payload(str(configured_data), "demo-7b", "documents", machine(), 8000)
    assert record["blocked"] is False
    assert record["unsigned"] is True
    assert record["signature"]["signed"] is False
    assert "unsigned" in record["signature"]["note"].lower()
    assert record["verified"] is True
    assert record["model"]["sha256"] == sha256(MODEL_BYTES)
    assert "Runtime configured on loopback at 127.0.0.1:" in record["runtime"]
    assert "local-runtime-model" in record["runtime"]
    assert record["measured"]["measured"] is True
    assert record["measured"]["decode_tps"] is not None and record["measured"]["decode_tps"] > 0
    assert record["measured"]["runs"] == 3
    assert record["measured"]["label"].startswith("Measured on this machine")
    assert record["data"]["indexed"] is True
    assert "Indexed 3 files" in record["data"]["label"]
    assert record["data"]["folder"] == "docs"
    acceptance = record["acceptance"]
    assert acceptance["status"] == "recorded"
    assert acceptance["label"] == "RECORDED"
    assert len(acceptance["questions"]) == 3
    first = acceptance["questions"][0]
    assert first["question"] == THREE_QUESTIONS[0]
    assert first["answer"] == DEFAULT_ANSWER
    assert first["citations"][0]["file"] == "policies/returns.md"
    assert first["ttft_ms"] is not None and first["total_ms"] is not None
    assert first["decode_tps"] is not None
    assert first["seconds"] is not None
    assert first["reviewer_decision"] == "not_recorded"
    assert acceptance["sample"] is False and record["sample"] is False


def test_deployment_record_without_runs_stays_not_measured_not_run(tmp_path, fake_runtime):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, fake_runtime.base_url)
    record = runtime_jobs.deployment_payload(str(data_dir), "demo-7b", "documents", machine(), 8000)
    assert record["unsigned"] is True
    assert "Runtime configured on loopback at 127.0.0.1:" in record["runtime"]
    assert record["measured"]["measured"] is False
    assert record["measured"]["decode_tps"] is None
    assert "Not measured" in record["measured"]["label"]
    assert record["acceptance"]["status"] == "not_run"
    assert record["acceptance"]["questions"] == []
    assert record["data"]["indexed"] is False
    assert "Not indexed" in record["data"]["label"]

    plain = make_data_dir(tmp_path / "plain")
    record = runtime_jobs.deployment_payload(str(plain), "demo-7b", "documents", machine(), 8000)
    assert record["runtime"].startswith("No runtime configured")


# --------------------------------------------------------------------------- #
# HTTP server integration
# --------------------------------------------------------------------------- #

@contextlib.contextmanager
def running_server(data_dir):
    httpd = create_server(port=0, probe_fn=machine, data_dir=str(data_dir), licence_verifier=licensed_verifier())
    host, port = httpd.server_address
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield f"http://{host}:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _headers(response):
    return {key.lower(): value for key, value in response.headers.items()}


def http_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, _headers(response), json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _headers(error), json.loads(error.read())


def http_ndjson(url, body):
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
            events = [json.loads(line) for line in raw.splitlines() if line.strip()]
            return response.status, _headers(response), events
    except urllib.error.HTTPError as error:
        return error.code, _headers(error), json.loads(error.read())


def test_server_runtime_and_chat_stream(configured_data, fake_runtime):
    with running_server(configured_data) as base:
        status, _, payload = http_json(base + "/api/runtime?model=demo-7b")
        assert status == 200
        assert payload["configured"] is True
        assert payload["host_label"] == f"127.0.0.1:{fake_runtime.port}"
        assert payload["runtime_model"] == "local-runtime-model"
        assert payload["data_source"] == "local"

        status, _, payload = http_json(base + "/api/chat?model=demo-7b")
        assert status == 200
        assert payload["allowed"] is True
        assert payload["record"]["record_id"] == "CR-LOCAL-demo-7b"

        status, headers, events = http_ndjson(base + "/api/chat", {
            "model": "demo-7b", "question": "What is private AI?",
            "messages": [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}],
        })
        assert status == 200
        assert headers["content-type"].startswith("text/x-ndjson")
        assert "default-src 'self'" in headers["content-security-policy"]
        assert events[0]["type"] == "meta"
        assert events[0]["record"]["sha256"] == sha256(MODEL_BYTES)
        assert events[0]["record"]["record_id"] == "CR-LOCAL-demo-7b"
        deltas = "".join(event["text"] for event in events if event["type"] == "delta")
        assert deltas == DEFAULT_ANSWER
        done = events[-1]
        assert done["type"] == "done"
        assert done["completion_tokens"] == 12
        assert done["decode_tps"] is not None and done["decode_tps"] > 0
        assert done["ttft_ms"] is not None and done["total_ms"] >= done["ttft_ms"]
        body = fake_runtime.requests[-1]["body"]
        assert body["messages"][-1] == {"role": "user", "content": "What is private AI?"}
        assert body["messages"][0] == {"role": "user", "content": "earlier"}


def test_server_chat_no_runtime_returns_not_configured(tmp_path):
    data_dir = make_data_dir(tmp_path / "plain")
    with running_server(data_dir) as base:
        status, _, payload = http_json(base + "/api/chat?model=demo-7b")
        assert status == 200
        assert payload["configured"] is False
        assert payload["allowed"] is False
        assert payload["refusal"].startswith("No runtime configured")

        status, _, payload = http_json(base + "/api/chat", "POST", {
            "model": "demo-7b", "question": "hi",
        })
        assert status == 409
        assert payload["ok"] is False
        assert payload["error_code"] == "no_runtime"
        assert payload["error"].startswith("No runtime configured")


def test_server_documents_index_and_ask_stream(configured_data, fake_runtime):
    with running_server(configured_data) as base:
        status, _, payload = http_json(base + "/api/documents/index", "POST", {"folder": "docs"})
        assert status == 200
        assert payload["ok"] is True
        assert payload["folder_label"] == "docs"
        assert len(payload["indexed"]) == 3
        assert len(payload["skipped"]) == 5
        assert payload["index"]["chunks"] == payload["stats"]["chunks"]

        status, _, payload = http_json(base + "/api/documents?model=demo-7b")
        assert status == 200
        assert payload["has_index"] is True
        assert payload["ask_allowed"] is True
        assert payload["index"]["folder"] == "docs"

        status, headers, events = http_ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
        assert status == 200
        assert headers["content-type"].startswith("text/x-ndjson")
        meta = events[0]
        assert meta["type"] == "meta"
        assert meta["record"]["record_id"] == "CR-LOCAL-demo-7b"
        assert meta["citations"][0]["file"] == "policies/returns.md"
        assert meta["citations"][0]["marker"] == 1
        assert meta["index_folder"] == "docs"
        deltas = "".join(event["text"] for event in events if event["type"] == "delta")
        assert deltas == DEFAULT_ANSWER
        assert events[-1]["type"] == "done"
        assert events[-1]["completion_tokens"] == 12
        prompt = fake_runtime.requests[-1]["body"]["messages"][-1]["content"]
        assert "[1] policies/returns.md" in prompt

        # A missing folder or unknown model is a plain JSON refusal, not a stream.
        status, _, payload = http_json(base + "/api/documents/index", "POST", {"folder": "nope"})
        assert status == 400 and payload["error_code"] == "bad_request"
        status, _, payload = http_json(base + "/api/documents/ask", "POST", {
            "model": "nope", "question": "returns policy",
        })
        assert status == 409 and payload["error_code"] == "not_verified"


def test_server_benchmark_acceptance_and_deployment(configured_data, fake_runtime):
    with running_server(configured_data) as base:
        http_json(base + "/api/documents/index", "POST", {"folder": "docs"})

        status, _, payload = http_json(base + "/api/benchmark?model=demo-7b")
        assert status == 200 and payload["measured"] is False
        status, _, payload = http_json(base + "/api/benchmark", "POST", {"model": "demo-7b"})
        assert status == 200 and payload["ok"] is True and payload["measured"] is True
        assert len(payload["runs"]) == 3
        status, _, payload = http_json(base + "/api/benchmark?model=demo-7b")
        assert status == 200 and payload["measured"] is True
        assert payload["result"]["summary"]["decode_tps_median"] is not None

        status, _, payload = http_json(base + "/api/acceptance?model=demo-7b")
        assert status == 200 and payload["ready"] is True and payload["result"] is None
        status, _, payload = http_json(base + "/api/acceptance", "POST", {
            "model": "demo-7b", "questions": THREE_QUESTIONS,
        })
        assert status == 200 and payload["ok"] is True
        assert payload["status"] == "recorded"
        assert len(payload["questions"]) == 3
        assert all(entry["citations"] for entry in payload["questions"])

        status, _, record = http_json(base + "/api/deployment?model=demo-7b&need=documents&context=8000")
        assert status == 200
        assert record["blocked"] is False and record["unsigned"] is True
        assert record["measured"]["measured"] is True
        assert record["acceptance"]["status"] == "recorded"
        assert len(record["acceptance"]["questions"]) == 3
        assert record["data"]["indexed"] is True
        assert "Runtime configured on loopback at 127.0.0.1:" in record["runtime"]


def test_server_fixture_mode_new_routes_labelled(tmp_path):
    empty = tmp_path / "empty-data"
    empty.mkdir()
    with running_server(empty) as base:
        for path in ("/api/runtime", "/api/chat?model=x", "/api/documents?model=x",
                     "/api/benchmark?model=x", "/api/acceptance?model=x"):
            status, _, payload = http_json(base + path)
            assert status == 200, path
            assert payload["sample"] is True, path
            assert payload["data_source"] == "fixture", path
            assert payload["configured"] is False, path
            assert payload["runtime_notice"].startswith("No runtime configured"), path
            assert payload["error_code"] == "fixture_mode", path

        for path, body in (
            ("/api/chat", {"model": "kestrel-4-35b-a3b", "question": "hi"}),
            ("/api/documents/index", {"folder": "docs"}),
            ("/api/documents/ask", {"model": "kestrel-4-35b-a3b", "question": "hi"}),
            ("/api/benchmark", {"model": "kestrel-4-35b-a3b"}),
            ("/api/acceptance", {"model": "kestrel-4-35b-a3b", "questions": ["a", "b", "c"]}),
        ):
            status, _, payload = http_json(base + path, "POST", body)
            assert status == 409, path
            assert payload["sample"] is True and payload["error_code"] == "fixture_mode", path


def test_server_post_validation_and_unknown_route(configured_data):
    with running_server(configured_data) as base:
        request = urllib.request.Request(
            base + "/api/chat", data=b"{not json", method="POST",
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=5)
        assert error.value.code == 400
        payload = json.loads(error.value.read())
        assert payload["error_code"] == "bad_request"

        status, _, payload = http_json(base + "/api/chat", "POST", {"model": "demo-7b"})
        assert status == 400 and "Type a question first" in payload["error"]

        status, _, payload = http_json(base + "/api/anything", "POST", {})
        assert status == 404 and payload == {"error": "not_found"}


def test_server_refuses_non_loopback_runtime_config(tmp_path):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, "http://example.com:11434")
    with running_server(data_dir) as base:
        status, _, payload = http_json(base + "/api/runtime?model=demo-7b")
        assert status == 200
        assert payload["configured"] is False
        assert payload["config_error"].startswith("Refused:")
        assert "not loopback" in payload["config_error"]
        assert payload["runtime_notice"].startswith("No runtime configured")

        status, _, payload = http_json(base + "/api/chat", "POST", {
            "model": "demo-7b", "question": "hi",
        })
        assert status == 409 and payload["error_code"] == "no_runtime"
        assert "not loopback" in payload["error"]
        assert not (data_dir / "benchmark.json").exists()


def test_server_feature_switch_off_disables_everything(tmp_path, fake_runtime, monkeypatch):
    data_dir = make_data_dir(tmp_path)
    write_runtime_config(data_dir, fake_runtime.base_url)
    monkeypatch.setattr(runtime, "RUNTIME_FEATURE", False)
    with running_server(data_dir) as base:
        status, _, payload = http_json(base + "/api/runtime?model=demo-7b")
        assert status == 200
        assert payload["configured"] is False
        assert payload["feature_enabled"] is False
        assert "disabled" in payload["runtime_notice"]
        status, _, payload = http_json(base + "/api/chat", "POST", {
            "model": "demo-7b", "question": "hi",
        })
        assert status == 409 and payload["error_code"] == "no_runtime"
        assert "disabled" in payload["error"]
    assert fake_runtime.requests == []  # nothing ever reached the runtime
