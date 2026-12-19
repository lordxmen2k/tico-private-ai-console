# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Runtime config + loopback-only transport tests."""

from __future__ import annotations

import json
import urllib.error

import pytest

from tico_console import runtime
from fake_runtime import FakeRuntime, DEFAULT_ANSWER, DEFAULT_USAGE


def write_runtime(data_dir, payload):
    (data_dir / "runtime.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture()
def fake_runtime():
    rt = FakeRuntime()
    yield rt
    rt.close()


# --------------------------------------------------------------------------- #
# Configuration + the single switch
# --------------------------------------------------------------------------- #

def test_missing_runtime_file_means_not_configured(tmp_path):
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False
    assert cfg["config_error"] is None
    assert cfg["notice"].startswith("No runtime configured")
    assert "runtime.json" in cfg["notice"]
    assert cfg["feature_enabled"] is True
    assert cfg["base_url"] is None and cfg["model"] is None
    assert runtime.LOOPBACK_HOSTS == ("127.0.0.1", "::1", "localhost")


@pytest.mark.parametrize("base_url,host_label", [
    ("http://127.0.0.1:11434", "127.0.0.1:11434"),
    ("http://localhost:8080/", "localhost:8080"),
    ("http://[::1]:9000", "[::1]:9000"),
    ("http://127.0.0.1:12345/v1", "127.0.0.1:12345"),
])
def test_load_runtime_config_accepts_loopback_hosts(tmp_path, base_url, host_label):
    write_runtime(tmp_path, {"base_url": base_url, "model": "local-runtime-model"})
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is True, cfg["config_error"]
    assert cfg["host_label"] == host_label
    assert cfg["model"] == "local-runtime-model"
    assert cfg["base_url"] == base_url.rstrip("/")
    assert cfg["timeout_s"] == runtime.DEFAULT_TIMEOUT_S
    assert cfg["notice"] is None


@pytest.mark.parametrize("base_url", [
    "http://example.com:11434",
    "http://192.168.1.10:11434",
    "http://10.0.0.5:11434",
    "http://0.0.0.0:11434",
    "http://127.0.0.1.evil.example:11434",
    "http://localhost.evil.example",
    "http://127.0.0.1@example.com:11434",
    "https://api.example.com",
    "ftp://127.0.0.1:21",
    "file:///etc/passwd",
    "ws://127.0.0.1:11434",
    "http://127.0.0.1:11434/?x=1",
])
def test_load_runtime_config_refuses_everything_but_loopback(tmp_path, base_url):
    write_runtime(tmp_path, {"base_url": base_url, "model": "m"})
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False
    assert cfg["config_error"] and cfg["config_error"].startswith("Refused:")
    assert cfg["notice"].startswith("No runtime configured")
    assert cfg["base_url"] is None


def test_load_runtime_config_refuses_bad_shapes(tmp_path):
    (tmp_path / "runtime.json").write_text("{not json", encoding="utf-8")
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False and "invalid JSON" in cfg["config_error"]

    (tmp_path / "runtime.json").write_text("[]", encoding="utf-8")
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False and "JSON object" in cfg["config_error"]

    write_runtime(tmp_path, {"base_url": "http://127.0.0.1:1"})
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False and "model" in cfg["config_error"]

    write_runtime(tmp_path, {"model": "m"})
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False and "base_url" in cfg["config_error"]


def test_load_runtime_config_clamps_timeout(tmp_path):
    write_runtime(tmp_path, {"base_url": "http://127.0.0.1:11434", "model": "m", "timeout_s": 9999})
    assert runtime.load_runtime_config(str(tmp_path))["timeout_s"] == runtime.MAX_TIMEOUT_S
    write_runtime(tmp_path, {"base_url": "http://127.0.0.1:11434", "model": "m", "timeout_s": 0.01})
    assert runtime.load_runtime_config(str(tmp_path))["timeout_s"] == runtime.MIN_TIMEOUT_S


def test_single_switch_disables_runtime_even_when_configured(tmp_path, monkeypatch):
    write_runtime(tmp_path, {"base_url": "http://127.0.0.1:11434", "model": "m"})
    monkeypatch.setattr(runtime, "RUNTIME_FEATURE", False)
    assert runtime.feature_enabled() is False
    cfg = runtime.load_runtime_config(str(tmp_path))
    assert cfg["configured"] is False
    assert cfg["feature_enabled"] is False
    assert "No runtime configured" in cfg["notice"]
    assert "disabled" in cfg["notice"]


# --------------------------------------------------------------------------- #
# Loopback guard
# --------------------------------------------------------------------------- #

def test_loopback_error_accepts_loopback_and_names_the_problem():
    assert runtime.loopback_error("http://127.0.0.1:11434/v1/chat/completions") is None
    assert runtime.loopback_error("http://localhost:8080") is None
    assert runtime.loopback_error("http://[::1]:8080") is None
    assert "not loopback" in runtime.loopback_error("http://example.com")
    assert "not loopback" in runtime.loopback_error("http://127.0.0.1.evil.example")
    assert "scheme" in runtime.loopback_error("file:///etc/passwd")
    assert "credentials" in runtime.loopback_error("http://user:pw@127.0.0.1:8080")
    assert "query" in runtime.loopback_error("http://127.0.0.1:8080/?a=1")


def test_transport_refuses_non_loopback_before_any_connection(monkeypatch):
    def explode():
        raise AssertionError("opener must not be built for a non-loopback host")

    monkeypatch.setattr(runtime, "_opener", explode)
    for url in ("http://example.com", "http://192.168.0.5:11434", "http://127.0.0.1.evil.example:1"):
        with pytest.raises(runtime.RuntimeCallError) as error:
            runtime.complete(url, "m", [{"role": "user", "content": "hi"}], timeout_s=1)
        assert error.value.kind == "refused"
        assert "Refused:" in str(error.value)


# --------------------------------------------------------------------------- #
# Transport against the loopback fake runtime
# --------------------------------------------------------------------------- #

def test_stream_completion_sse_measures_timings_and_usage(fake_runtime):
    pieces = []
    result = runtime.stream_completion(
        fake_runtime.base_url, "local-runtime-model",
        [{"role": "user", "content": "hello"}],
        max_tokens=32, timeout_s=10, on_delta=pieces.append,
    )
    assert result["answer"] == DEFAULT_ANSWER
    assert "".join(pieces) == DEFAULT_ANSWER
    assert result["streamed"] is True
    assert result["usage"] == DEFAULT_USAGE
    assert result["chunks"] >= 2
    assert result["finish_reason"] == "stop"
    assert 0 < result["ttft_ms"] <= result["total_ms"]
    request = fake_runtime.requests[-1]
    assert request["path"] == "/v1/chat/completions"
    assert request["body"]["model"] == "local-runtime-model"
    assert request["body"]["stream"] is True
    assert request["body"]["max_tokens"] == 32
    assert request["body"]["messages"] == [{"role": "user", "content": "hello"}]
    # Streaming servers omit usage unless asked; the request must ask for it.
    assert request["body"]["stream_options"] == {"include_usage": True}
    assert "authorization" not in request["headers"]  # no credential is ever sent


def test_stream_completion_reads_usage_only_final_chunk(fake_runtime):
    # Compatible servers answer include_usage with a final chunk that has an
    # empty choices list and only the usage object.
    fake_runtime.usage_only_final = True
    pieces = []
    result = runtime.stream_completion(
        fake_runtime.base_url, "local-runtime-model",
        [{"role": "user", "content": "hello"}],
        max_tokens=32, timeout_s=10, on_delta=pieces.append,
    )
    assert result["answer"] == DEFAULT_ANSWER
    assert "".join(pieces) == DEFAULT_ANSWER
    assert result["usage"] == DEFAULT_USAGE
    assert result["finish_reason"] == "stop"
    assert result["chunks"] >= 2
    assert fake_runtime.requests[-1]["body"]["stream_options"] == {"include_usage": True}


def test_stream_completion_json_fallback(fake_runtime):
    fake_runtime.mode = "json"
    result = runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert result["answer"] == DEFAULT_ANSWER
    assert result["streamed"] is False
    assert result["ttft_ms"] is None
    assert result["total_ms"] > 0
    assert result["usage"] == DEFAULT_USAGE


def test_stream_completion_without_usage_reports_none(fake_runtime):
    fake_runtime.usage = None
    result = runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert result["answer"] == DEFAULT_ANSWER
    assert result["usage"] is None


def test_http_error_is_plain_and_never_retried(fake_runtime):
    fake_runtime.mode = "http_error"
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert error.value.kind == "http"
    assert "HTTP 503" in str(error.value)
    assert "model not loaded" in str(error.value)
    assert len(fake_runtime.requests) == 1


def test_redirect_is_refused_and_never_retried(fake_runtime):
    fake_runtime.mode = "redirect"
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert error.value.kind == "refused"
    assert "redirect" in str(error.value).lower()
    assert len(fake_runtime.requests) == 1


def test_runtime_error_event_is_plain(fake_runtime):
    fake_runtime.mode = "error_event"
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert error.value.kind == "protocol"
    assert "out of memory" in str(error.value)


def test_empty_answer_is_a_protocol_error(fake_runtime):
    fake_runtime.mode = "empty"
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=10)
    assert error.value.kind == "protocol"
    assert "no answer text" in str(error.value)


def test_timeout_is_reported_plainly(fake_runtime):
    fake_runtime.mode = "slow"
    fake_runtime.sleep_s = 1.5
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete(fake_runtime.base_url, "m", [{"role": "user", "content": "hi"}], timeout_s=0.3)
    assert error.value.kind == "timeout"
    assert "timed out" in str(error.value)
    assert len(fake_runtime.requests) == 1


class _FailingOpener:
    def __init__(self, exc):
        self.exc = exc

    def open(self, *args, **kwargs):
        raise self.exc


def test_connection_refused_is_reported_plainly(monkeypatch):
    exc = urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
    monkeypatch.setattr(runtime, "_opener", lambda: _FailingOpener(exc))
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete("http://127.0.0.1:9", "m", [{"role": "user", "content": "hi"}], timeout_s=2)
    assert error.value.kind == "connect"
    assert "Could not reach the runtime at http://127.0.0.1:9" in str(error.value)
    assert "Connection refused" in str(error.value)


def test_connect_timeout_is_reported_plainly(monkeypatch):
    exc = urllib.error.URLError(TimeoutError("timed out"))
    monkeypatch.setattr(runtime, "_opener", lambda: _FailingOpener(exc))
    with pytest.raises(runtime.RuntimeCallError) as error:
        runtime.complete("http://127.0.0.1:9", "m", [{"role": "user", "content": "hi"}], timeout_s=2.5)
    assert error.value.kind == "timeout"
    assert "timed out after 2.5 s" in str(error.value)


def test_normalize_usage_shapes():
    assert runtime.normalize_usage(None) is None
    assert runtime.normalize_usage({"prompt_tokens": "x"}) is None
    assert runtime.normalize_usage({"prompt_tokens": 5, "completion_tokens": 7}) == {
        "prompt_tokens": 5, "completion_tokens": 7, "total_tokens": None,
    }
    assert runtime.normalize_usage({"prompt_tokens": True}) is None
