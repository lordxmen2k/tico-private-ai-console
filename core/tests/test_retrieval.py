# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""v0.5 tests: BM25 + phrase boost retrieval, configurable limits, no-support gate."""

from __future__ import annotations

import json

import pytest

from tico_console import docsearch, runtime_jobs
from fake_runtime import FakeRuntime, DEFAULT_ANSWER
from test_localdata import make_data_dir, machine
from test_runtime_jobs import (
    THREE_QUESTIONS,
    add_docs,
    http_json,
    http_ndjson,
    indexed_data,
    running_server,
    write_runtime_config,
)


def chunk(chunk_id, text, file="doc.txt"):
    return {
        "id": chunk_id, "file": file, "chunk": 1, "start_line": 1, "end_line": 1,
        "chars": len(text), "text": text,
    }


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


# --------------------------------------------------------------------------- #
# BM25 + phrase boost
# --------------------------------------------------------------------------- #

def test_phrase_boost_rewards_adjacent_query_words():
    index = {"chunks": [
        chunk("c1", "red fox jumps high"),
        chunk("c2", "red jumps fox high"),
    ]}
    found = docsearch.search(index, "red fox", min_score=0.0)
    assert found["ok"] is True and len(found["hits"]) == 2
    first, second = found["hits"]
    assert first["id"] == "c1" and second["id"] == "c2"
    assert first["phrase_hits"] == 1 and second["phrase_hits"] == 0
    assert first["score"] > second["score"]
    assert first["bm25"] == second["bm25"]  # same terms, same length -> phrase boost decides

    unboosted = docsearch.search(
        index, "red fox", min_score=0.0, config={"phrase_boost": 0.0}
    )
    assert unboosted["hits"][0]["score"] == unboosted["hits"][1]["score"]
    assert unboosted["hits"][0]["phrase_hits"] == 1


def test_bm25_rare_term_outranks_common_term():
    index = {"chunks": [
        chunk("c1", "alpha beta"),
        chunk("c2", "alpha gamma"),
        chunk("c3", "alpha delta"),
    ]}
    rare = docsearch.search(index, "beta", min_score=0.0)
    common = docsearch.search(index, "alpha", min_score=0.0)
    assert rare["best_score"] > common["best_score"]
    # A term present in every chunk scores below the default threshold -> no support.
    gated = docsearch.search(index, "alpha")
    assert gated["ok"] is True
    assert gated["no_support"] is True and gated["hits"] == []
    assert gated["best_score"] < gated["min_score"]


def test_demo_docs_rank_expected_files_with_phrase_boost(configured_data):
    docsearch.build_index(str(configured_data), str(configured_data / "docs"), "docs")
    index = docsearch.load_index(str(configured_data))

    found = docsearch.search(index, "What is the returns policy?")
    assert found["ok"] is True and found["no_support"] is False
    top = found["hits"][0]
    assert top["file"] == "policies/returns.md"
    assert top["phrase_hits"] >= 1
    assert top["score"] > top["bm25"]  # phrase boost applied
    assert found["best_score"] >= found["min_score"] == 0.15

    found = docsearch.search(index, "standard shipping days")
    assert found["hits"][0]["file"] == "rates.csv"
    assert found["no_support"] is False

    found = docsearch.search(index, "when does the warehouse close")
    assert found["hits"][0]["file"] == "notes.txt"
    assert found["no_support"] is False
    assert all(hit["score"] >= found["min_score"] for hit in found["hits"])


def test_hits_below_min_score_are_filtered_out():
    index = {"chunks": [
        chunk("c1", "red fox road"),
        chunk("c2", "red mountain trail north"),
        chunk("c3", "unrelated words entirely elsewhere"),
    ]}
    found = docsearch.search(index, "red fox", min_score=0.0)
    scores = {hit["id"]: hit["score"] for hit in found["hits"]}
    assert "c1" in scores and "c2" in scores
    threshold = (scores["c1"] + scores["c2"]) / 2
    filtered = docsearch.search(index, "red fox", min_score=threshold)
    ids = [hit["id"] for hit in filtered["hits"]]
    assert ids == ["c1"]
    assert all(hit["score"] >= threshold for hit in filtered["hits"])
    assert filtered["no_support"] is False


# --------------------------------------------------------------------------- #
# Configurable limits from console/data/docsearch.json
# --------------------------------------------------------------------------- #

def test_search_config_defaults_label_and_public_view(tmp_path):
    config = docsearch.load_search_config(str(tmp_path))
    assert config["source"] == "defaults"
    assert config["config_error"] is None
    assert config["warnings"] == []
    assert config["top_k"] == 4
    assert config["bm25_k1"] == 1.5 and config["bm25_b"] == 0.75
    assert config["phrase_boost"] == 0.5 and config["min_score"] == 0.15
    assert config["chunk_chars"] == 900
    assert "BM25 (k1=1.5, b=0.75)" in config["label"]
    assert "phrase boost 0.5" in config["label"]
    assert "min score 0.15" in config["label"]
    assert "top 4" in config["label"]
    assert "config defaults" in config["label"]
    public = docsearch.config_public(config)
    assert public["top_k"] == 4 and public["label"] == config["label"]
    assert public["defaults"]["min_score"] == 0.15


def test_search_config_reads_valid_values_and_warns_on_bad_ones(tmp_path):
    (tmp_path / "docsearch.json").write_text(json.dumps({
        "top_k": 2,
        "bm25_k1": 1.2,
        "min_score": 0.3,
        "phrase_boost": 0,
        "chunk_chars": 400,
        "bm25_b": 5,
        "top_k_typo": 9,
        "max_files": "many",
    }), encoding="utf-8")
    config = docsearch.load_search_config(str(tmp_path))
    assert config["source"] == "docsearch.json"
    assert config["config_error"] is None
    assert config["top_k"] == 2
    assert config["bm25_k1"] == 1.2
    assert config["min_score"] == 0.3
    assert config["phrase_boost"] == 0.0
    assert config["chunk_chars"] == 400
    assert config["bm25_b"] == 0.75  # invalid -> default kept
    assert config["max_files"] == 500
    assert any("unknown key 'top_k_typo'" in warning for warning in config["warnings"])
    assert any("invalid bm25_b" in warning for warning in config["warnings"])
    assert any("invalid max_files" in warning for warning in config["warnings"])
    assert "config console/data/docsearch.json" in config["label"]
    assert "top 2" in config["label"] and "min score 0.3" in config["label"]


def test_search_config_reports_unreadable_and_non_object_files(tmp_path):
    (tmp_path / "docsearch.json").write_text("{not json", encoding="utf-8")
    config = docsearch.load_search_config(str(tmp_path))
    assert config["source"] == "defaults"
    assert "Could not read" in config["config_error"]
    assert config["top_k"] == 4

    (tmp_path / "docsearch.json").write_text("[1, 2, 3]", encoding="utf-8")
    config = docsearch.load_search_config(str(tmp_path))
    assert config["source"] == "defaults"
    assert "must contain a JSON object" in config["config_error"]


def test_search_config_clamps_out_of_range_values(tmp_path):
    (tmp_path / "docsearch.json").write_text(json.dumps({
        "top_k": 999, "bm25_k1": -1, "min_score": 50, "chunk_chars": 5,
    }), encoding="utf-8")
    config = docsearch.load_search_config(str(tmp_path))
    assert config["top_k"] == 4
    assert config["bm25_k1"] == 1.5
    assert config["min_score"] == 0.15
    assert config["chunk_chars"] == 900
    assert len(config["warnings"]) == 4


def test_configurable_chunk_size_top_k_and_file_limit(configured_data):
    (configured_data / "docsearch.json").write_text(
        json.dumps({"chunk_chars": 50, "top_k": 1}), encoding="utf-8"
    )
    built = docsearch.build_index(
        str(configured_data), str(configured_data / "docs"), "docs"
    )
    assert built["stats"]["chunk_chars"] == 50
    assert built["chunks"] and all(len(item["text"]) <= 50 for item in built["chunks"])
    index = docsearch.load_index(str(configured_data))
    assert index["limits"]["chunk_chars"] == 50
    found = docsearch.search(index, "What is the returns policy?")
    assert len(found["hits"]) == 1

    (configured_data / "docsearch.json").write_text(
        json.dumps({"max_files": 1}), encoding="utf-8"
    )
    limited = docsearch.build_index(
        str(configured_data), str(configured_data / "docs"), "docs"
    )
    reasons = " ".join(item["reason"] for item in limited["skipped"])
    assert "file limit 1 reached" in reasons
    assert limited["stats"]["max_files"] == 1


def test_min_score_override_and_no_support_result(configured_data):
    docsearch.build_index(str(configured_data), str(configured_data / "docs"), "docs")
    index = docsearch.load_index(str(configured_data))

    none_found = docsearch.search(index, "weather forecast tomorrow")
    assert none_found["ok"] is True
    assert none_found["no_support"] is True
    assert none_found["hits"] == []
    assert none_found["best_score"] == 0.0
    assert none_found["min_score"] == 0.15

    strict = docsearch.search(index, "What is the returns policy?", min_score=0.9)
    assert strict["no_support"] is True and strict["hits"] == []
    assert strict["best_score"] > 0
    assert strict["min_score"] == 0.9

    relaxed = docsearch.search(index, "What is the returns policy?", min_score=0.05)
    assert relaxed["no_support"] is False and relaxed["hits"]

    (configured_data / "docsearch.json").write_text(
        json.dumps({"min_score": 0.9}), encoding="utf-8"
    )
    configured = docsearch.search(index, "What is the returns policy?", config=docsearch.load_search_config(str(configured_data)))
    assert configured["no_support"] is True and configured["min_score"] == 0.9


def test_documents_status_and_index_expose_search_config(configured_data):
    result = indexed_data(configured_data)
    assert "search_config" in result
    assert "BM25 (k1=1.5, b=0.75)" in result["search_config"]["label"]
    status = runtime_jobs.documents_status(str(configured_data), "demo-7b")
    assert status["search_config"]["top_k"] == 4
    assert status["search_config"]["source"] == "defaults"

    (configured_data / "docsearch.json").write_text(
        json.dumps({"top_k": 3, "min_score": 0.25}), encoding="utf-8"
    )
    status = runtime_jobs.documents_status(str(configured_data), "demo-7b")
    assert status["search_config"]["top_k"] == 3
    assert status["search_config"]["min_score"] == 0.25
    assert status["search_config"]["source"] == "docsearch.json"
    assert "config console/data/docsearch.json" in status["search_config"]["label"]


# --------------------------------------------------------------------------- #
# ask_prepare + server: no supporting passage, grounded markers
# --------------------------------------------------------------------------- #

def test_ask_prepare_no_support_returns_plan_without_any_runtime_call(configured_data, fake_runtime):
    indexed_data(configured_data)
    prepared = runtime_jobs.ask_prepare(str(configured_data), {
        "model": "demo-7b", "question": "weather forecast tomorrow",
    })
    assert prepared["no_support"] is True
    assert prepared["messages"] is None
    assert prepared["hits"] == 0
    assert prepared["meta"]["citations"] == []
    assert prepared["meta"]["no_matches"] is True
    assert prepared["meta"]["best_score"] == 0.0
    assert prepared["meta"]["min_score"] == 0.15
    assert fake_runtime.requests == []

    payload = runtime_jobs.no_support_payload(prepared)
    assert payload["ok"] is False
    assert payload["error_code"] == "no_support"
    assert payload["no_support"] is True
    assert "No supporting passage was found" in payload["error"]
    assert "Nothing was sent to the runtime" in payload["error"]
    assert payload["citations"] == []
    assert payload["best_score"] == 0.0 and payload["min_score"] == 0.15
    assert payload["record"]["record_id"] == "CR-LOCAL-demo-7b"
    assert payload["sample"] is False and payload["mode"] == "local"


def test_server_ask_no_support_is_json_and_never_calls_runtime(configured_data, fake_runtime):
    with running_server(configured_data) as base:
        http_json(base + "/api/documents/index", "POST", {"folder": "docs"})
        status, headers, payload = http_json(base + "/api/documents/ask", "POST", {
            "model": "demo-7b", "question": "weather forecast tomorrow",
        })
        assert status == 200
        assert headers["content-type"].startswith("application/json")
        assert payload["ok"] is False
        assert payload["error_code"] == "no_support"
        assert payload["no_support"] is True
        assert "No supporting passage was found" in payload["error"]
        assert payload["best_score"] == 0.0 and payload["min_score"] == 0.15
        assert payload["citations"] == []
        assert payload["index_folder"] == "docs"
        assert fake_runtime.requests == []

        # With a stricter configured threshold the matching question is refused too.
        (configured_data / "docsearch.json").write_text(
            json.dumps({"min_score": 0.9}), encoding="utf-8"
        )
        status, headers, payload = http_json(base + "/api/documents/ask", "POST", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
        assert status == 200 and payload["error_code"] == "no_support"
        assert payload["best_score"] > 0 and payload["min_score"] == 0.9
        assert fake_runtime.requests == []


def test_server_ask_done_reports_grounded_and_cited_markers(configured_data, fake_runtime):
    with running_server(configured_data) as base:
        http_json(base + "/api/documents/index", "POST", {"folder": "docs"})
        status, _, events = http_ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
        assert status == 200
        meta = events[0]
        assert meta["type"] == "meta"
        assert meta["best_score"] >= meta["min_score"]
        done = events[-1]
        assert done["type"] == "done"
        assert done["grounded"] is True
        assert done["cited_markers"] == [1]
        assert done["best_score"] == meta["best_score"]
        assert done["min_score"] == meta["min_score"]
        assert "".join(e["text"] for e in events if e["type"] == "delta") == DEFAULT_ANSWER

        # An answer that cites no retrieved chunk is marked ungrounded.
        fake_runtime.answer = "Returns are accepted within thirty days of delivery."
        fake_runtime.pieces = [fake_runtime.answer]
        status, _, events = http_ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
        assert status == 200
        done = events[-1]
        assert done["type"] == "done"
        assert done["grounded"] is False
        assert done["cited_markers"] == []
        assert meta["citations"], "citations were still offered to the runtime"


def test_server_ask_grounded_true_with_any_marker_when_several_citations(configured_data, fake_runtime):
    (configured_data / "docsearch.json").write_text(
        json.dumps({"min_score": 0.01}), encoding="utf-8"
    )
    fake_runtime.answer = "Only the second source was used [2]."
    fake_runtime.pieces = [fake_runtime.answer]
    with running_server(configured_data) as base:
        http_json(base + "/api/documents/index", "POST", {"folder": "docs"})
        status, _, events = http_ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "standard days",
        })
        assert status == 200
        done = events[-1]
        assert len(events[0]["citations"]) >= 2
        assert done["grounded"] is True
        assert done["cited_markers"] == [2]


# --------------------------------------------------------------------------- #
# Acceptance + deployment grounding
# --------------------------------------------------------------------------- #

def test_run_acceptance_records_grounded_answers(configured_data, fake_runtime):
    indexed_data(configured_data)
    result = runtime_jobs.run_acceptance(str(configured_data), {
        "model": "demo-7b", "questions": THREE_QUESTIONS,
    })
    assert result["ok"] is True and result["status"] == "recorded"
    for entry in result["questions"]:
        assert entry["grounded"] is True
        assert entry["no_support"] is False
        assert entry["cited_markers"]
        assert entry["error"] is None
    assert len(fake_runtime.requests) == 3


def test_run_acceptance_marks_ungrounded_and_no_support_without_sending_it(configured_data, fake_runtime):
    indexed_data(configured_data)
    fake_runtime.answer = "Answers here carry no citation markers at all."
    fake_runtime.pieces = [fake_runtime.answer]
    questions = [
        "What is the returns policy?",
        "How many standard shipping days does the north zone take?",
        "What is the weather forecast tomorrow?",
    ]
    result = runtime_jobs.run_acceptance(str(configured_data), {
        "model": "demo-7b", "questions": questions,
    })
    assert result["ok"] is False
    assert result["status"] == "incomplete"
    assert len(result["questions"]) == 3
    first, second, third = result["questions"]
    for entry in (first, second):
        assert entry["answer"] == fake_runtime.answer
        assert entry["error"] is None
        assert entry["grounded"] is False
        assert entry["cited_markers"] == []
        assert entry["no_support"] is False
        assert entry["citations"]
    assert third["answer"] is None
    assert third["no_support"] is True
    assert third["grounded"] is False
    assert third["citations"] == []
    assert "No supporting passage was found" in third["error"]
    assert "Nothing was sent to the runtime" in third["error"]
    assert third["best_score"] == 0.0 and third["min_score"] == 0.15
    assert len(fake_runtime.requests) == 2  # the no-support question never reached the runtime

    record = runtime_jobs.deployment_payload(
        str(configured_data), "demo-7b", "documents", machine(), 8000
    )
    acceptance = record["acceptance"]
    assert acceptance["status"] == "incomplete"
    kept = acceptance["questions"]
    assert [entry["grounded"] for entry in kept] == [False, False, False]
    assert [entry["no_support"] for entry in kept] == [False, False, True]
    assert "No supporting passage was found" in kept[2]["error"]
    assert kept[0]["answer"] == fake_runtime.answer


# --------------------------------------------------------------------------- #
# Marker-only answers (v0.5.3)
# --------------------------------------------------------------------------- #

def test_grounding_fields_requires_prose_and_a_citation():
    assert runtime_jobs.MIN_ANSWER_WORDS == 3
    citations = [{"marker": 1}, {"marker": 2}]

    # Only markers — no answer text.
    assert runtime_jobs.prose_word_count("[1]") == 0
    assert runtime_jobs.prose_word_count("[1] [2]") == 0
    bare = runtime_jobs.grounding_fields("[1]", citations)
    assert bare == {
        "grounded": False,
        "marker_only": True,
        "answer_status": "marker_only",
        "cited_markers": [1],
        "prose_words": 0,
    }
    too_short = runtime_jobs.grounding_fields("Yes [1]", citations)
    assert too_short["marker_only"] is True and too_short["prose_words"] == 1

    # Prose with a marker is grounded.
    prose = runtime_jobs.grounding_fields("The returns window is thirty days [1].", citations)
    assert prose["grounded"] is True and prose["marker_only"] is False
    assert prose["answer_status"] == "grounded"
    assert prose["cited_markers"] == [1] and prose["prose_words"] == 6

    # Prose without any marker is ungrounded, not marker only.
    no_marker = runtime_jobs.grounding_fields(
        "The returns window is thirty days.", citations
    )
    assert no_marker == {
        "grounded": False,
        "marker_only": False,
        "answer_status": "ungrounded",
        "cited_markers": [],
        "prose_words": 6,
    }


def test_server_ask_marks_marker_only_answer(configured_data, fake_runtime):
    fake_runtime.answer = "[1]"
    fake_runtime.pieces = ["[1]"]
    with running_server(configured_data) as base:
        http_json(base + "/api/documents/index", "POST", {"folder": "docs"})
        status, _, events = http_ndjson(base + "/api/documents/ask", {
            "model": "demo-7b", "question": "What is the returns policy?",
        })
    assert status == 200
    meta = events[0]
    done = events[-1]
    assert meta["citations"], "citations are still listed"
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "[1]"
    assert done["type"] == "done"
    assert done["grounded"] is False
    assert done["marker_only"] is True
    assert done["answer_status"] == "marker_only"
    assert done["cited_markers"] == [1]
    assert done["prose_words"] == 0
    assert done["min_answer_words"] == runtime_jobs.MIN_ANSWER_WORDS


def test_run_acceptance_one_marker_only_answer_keeps_run_incomplete(
    configured_data, fake_runtime, monkeypatch
):
    indexed_data(configured_data)
    answers = [
        "Returns are accepted within thirty days [1].",
        "[1]",
        "The warehouse closes at six on weekdays [1].",
    ]
    calls = {"n": 0}

    def fake_complete(base_url, model, messages, **kwargs):
        text = answers[calls["n"]]
        calls["n"] += 1
        return {
            "answer": text,
            "ttft_ms": 10.0,
            "total_ms": 20.0,
            "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38},
            "chunks": 1,
            "finish_reason": "stop",
        }

    monkeypatch.setattr(runtime_jobs.runtime, "complete", fake_complete)
    result = runtime_jobs.run_acceptance(str(configured_data), {
        "model": "demo-7b", "questions": THREE_QUESTIONS,
    })
    assert result["ok"] is False
    assert result["status"] == "incomplete"
    assert result["status_label"].startswith("INCOMPLETE")
    first, second, third = result["questions"]
    assert [q["grounded"] for q in result["questions"]] == [True, False, True]
    assert [q["marker_only"] for q in result["questions"]] == [False, True, False]
    assert [q["answer_status"] for q in result["questions"]] == [
        "grounded", "marker_only", "grounded",
    ]
    assert second["answer"] == "[1]"
    assert second["cited_markers"] == [1]
    assert second["citations"], "citations recorded for the marker-only answer"
    assert second["prose_words"] == 0
    assert first["prose_words"] >= runtime_jobs.MIN_ANSWER_WORDS
    assert third["prose_words"] >= runtime_jobs.MIN_ANSWER_WORDS
    assert result["min_answer_words"] == 3
    assert "prose plus a citation" in result["note"]

    record = runtime_jobs.deployment_payload(
        str(configured_data), "demo-7b", "documents", machine(), 8000
    )
    acceptance = record["acceptance"]
    assert acceptance["status"] == "incomplete"
    assert acceptance["min_answer_words"] == 3
    kept = acceptance["questions"]
    assert [q["marker_only"] for q in kept] == [False, True, False]
    assert [q["answer_status"] for q in kept] == [
        "grounded", "marker_only", "grounded",
    ]
    assert kept[1]["cited_markers"] == [1]
    assert kept[1]["citations"]
