# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Model providers: config parsing, runtime tokens, read-only fetch, cache and APIs."""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import providers
from tico_console.server import create_server
from licence_testkit import licensed_verifier

TOKEN = "synth-token-ABCDEF1234567890"
ENV_NAME = "TICO_TEST_PROVIDER_TOKEN"
CATALOG_URL = "https://catalog.example.invalid/v1/models"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status = status
        self._body = body
        self.headers = headers or {}
        self.closed = False
        self.read_fail = None

    def read(self, amount=-1):
        if self.read_fail is not None:
            raise self.read_fail
        if amount is None or amount < 0:
            return self._body
        return self._body[:amount]

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.response


def _http_error(code, msg="error"):
    return urllib.error.HTTPError(CATALOG_URL, code, msg, {}, io.BytesIO(b""))


def write_providers(data_dir, entries):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "providers.json").write_text(
        json.dumps({"version": 1, "providers": entries}), encoding="utf-8"
    )
    return data_dir


def remote_entry(**overrides):
    entry = {
        "label": "Catalog One",
        "kind": "remote_catalog",
        "base_url": "https://catalog.example.invalid",
        "models_path": "/v1/models",
        "timeout_s": 4,
        "auth": {"type": "none"},
        "enabled": True,
    }
    entry.update(overrides)
    return entry


def local_entry(**overrides):
    entry = {
        "label": "Local One",
        "kind": "local_runtime",
        "base_url": "http://127.0.0.1:8788",
        "auth": {"type": "none"},
        "enabled": False,
    }
    entry.update(overrides)
    return entry


def load_one(data_dir, entry=None):
    if entry is not None:
        write_providers(data_dir, [entry])
    loaded, info = providers.load_providers(str(data_dir))
    assert info["error"] is None
    assert len(loaded) == 1, info
    return loaded[0]


def bearer_provider(data_dir, monkeypatch, *, use_file=False, token=TOKEN):
    if use_file:
        token_path = data_dir / "provider-token.txt"
        token_path.write_text(token + "\n", encoding="utf-8")
        auth = {"type": "bearer", "token_file": str(token_path)}
    else:
        monkeypatch.setenv(ENV_NAME, token)
        auth = {"type": "bearer", "token_env": ENV_NAME}
    return load_one(data_dir, remote_entry(auth=auth))


def models_body(entries):
    return json.dumps(entries).encode("utf-8")


# --------------------------------------------------------------------------- #
# Configuration parsing
# --------------------------------------------------------------------------- #

def test_missing_providers_file_means_no_providers(tmp_path):
    loaded, info = providers.load_providers(str(tmp_path))
    assert loaded == []
    assert info == {"present": False, "error": None, "errors": []}
    payload = providers.providers_payload(str(tmp_path))
    assert payload["providers"] == []
    assert payload["enabled_count"] == 0
    assert payload["outbound_enabled"] is False
    assert payload["providers_file_present"] is False


def test_no_data_dir_means_no_providers():
    loaded, info = providers.load_providers(None)
    assert loaded == [] and info["present"] is False


def test_valid_remote_and_local_entries_parse(tmp_path):
    data_dir = write_providers(tmp_path / "data", [
        remote_entry(enabled=False),
        local_entry(),
    ])
    loaded, info = providers.load_providers(str(data_dir))
    assert info["error"] is None and info["errors"] == []
    assert [p["label"] for p in loaded] == ["Catalog One", "Local One"]
    remote = loaded[0]
    assert remote["base_url"] == "https://catalog.example.invalid"
    assert remote["models_path"] == "/v1/models"
    assert remote["timeout_s"] == 4.0
    assert remote["enabled"] is False
    assert remote["auth"] == {"type": "none", "token_env": None, "token_file": None}
    local = loaded[1]
    assert local["kind"] == "local_runtime"
    assert local["models_path"] is None


def test_enabled_defaults_to_false_and_top_level_list_is_accepted(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    entry = remote_entry()
    del entry["enabled"]
    (data_dir / "providers.json").write_text(json.dumps([entry]), encoding="utf-8")
    loaded, info = providers.load_providers(str(data_dir))
    assert info["error"] is None
    assert loaded[0]["enabled"] is False


@pytest.mark.parametrize("raw,needle", [
    ("{not json", "not valid JSON"),
    ("", "is empty"),
    ('{"providers": "nope"}', "needs a providers list"),
    ("[]", None),
])
def test_bad_or_empty_providers_file_is_reported_without_raising(tmp_path, raw, needle):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "providers.json").write_text(raw, encoding="utf-8")
    loaded, info = providers.load_providers(str(data_dir))
    if needdoc := needle:
        assert info["error"] and needdoc in info["error"]
        assert loaded == []
    payload = providers.providers_payload(str(data_dir))
    assert payload["ok"] is True


def test_invalid_entries_are_skipped_and_reported(tmp_path):
    data_dir = write_providers(tmp_path / "data", [
        remote_entry(label="Good One", enabled=False),
        remote_entry(label="HTTP Remote", base_url="http://catalog.example.invalid"),
        remote_entry(label="User Info", base_url="https://user:pw@catalog.example.invalid"),
        remote_entry(label="Query Base", base_url="https://catalog.example.invalid?x=1"),
        remote_entry(label="Bad Path", models_path="v1/models"),
        remote_entry(label="Double Slash", models_path="//other.example/v1/models"),
        remote_entry(label="Bad Timeout", timeout_s=0.1),
        remote_entry(label="Bad Auth", auth={"type": "bearer"}),
        remote_entry(label="Bad Auth Type", auth={"type": "basic", "token_env": ENV_NAME}),
        local_entry(label="Remote Loopback", base_url="http://192.168.1.5:8788"),
        {"label": "Missing Kind", "base_url": "https://catalog.example.invalid"},
        {"label": "Good One", "kind": "local_runtime", "base_url": "http://127.0.0.1:8788"},
        "not an object",
    ])
    loaded, info = providers.load_providers(str(data_dir))
    assert info["error"] is None
    assert [p["label"] for p in loaded] == ["Good One"]
    joined = " | ".join(info["errors"])
    for needle in ("https://", "user information", "query or fragment", "must start with a single /",
                   "timeout_s", "token_env or token_file", "auth.type", "loopback",
                   "kind must be one of", "duplicate label", "must be an object"):
        assert needle in joined, needle


def test_local_runtime_accepts_loopback_http_and_https(tmp_path):
    data_dir = write_providers(tmp_path / "data", [
        local_entry(label="Loopback", base_url="http://127.0.0.1:8788"),
        local_entry(label="Localhost", base_url="http://localhost:8788"),
        local_entry(label="Https Local", base_url="https://127.0.0.1:8788"),
    ])
    loaded, info = providers.load_providers(str(data_dir))
    assert info["errors"] == []
    assert len(loaded) == 3


def test_bearer_token_file_relative_path_resolves_against_data_dir(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "token.txt").write_text(TOKEN, encoding="utf-8")
    provider = load_one(data_dir, remote_entry(auth={"type": "bearer", "token_file": "token.txt"}))
    assert provider["auth"]["token_file"] == str((data_dir / "token.txt").resolve())


def test_providers_file_larger_than_limit_is_rejected(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "providers.json").write_bytes(b" " * (providers.MAX_PROVIDERS_BYTES + 10))
    loaded, info = providers.load_providers(str(data_dir))
    assert loaded == [] and info["error"] and "too large" in info["error"]


# --------------------------------------------------------------------------- #
# Token resolution + redaction
# --------------------------------------------------------------------------- #

def test_token_from_environment(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    token, source, error = providers.resolve_token(provider)
    assert token == TOKEN and source == f"env:{ENV_NAME}" and error is None


def test_missing_environment_token_is_reported_not_raised(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_NAME, raising=False)
    provider = load_one(tmp_path / "data", remote_entry(auth={"type": "bearer", "token_env": ENV_NAME}))
    token, source, error = providers.resolve_token(provider)
    assert token is None and source == f"env:{ENV_NAME}"
    assert ENV_NAME in error


def test_token_from_file_takes_first_non_empty_line_and_strips_bom(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    token_path = data_dir / "token.txt"
    token_path.write_bytes(b"\xef\xbb\xbf\n  " + TOKEN.encode() + b"  \nsecond-line\n")
    provider = load_one(data_dir, remote_entry(auth={"type": "bearer", "token_file": str(token_path)}))
    token, source, error = providers.resolve_token(provider)
    assert token == TOKEN and source == "file" and error is None


def test_environment_token_takes_precedence_over_file(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    token_path = data_dir / "token.txt"
    token_path.write_text("file-token-value-000000", encoding="utf-8")
    monkeypatch.setenv(ENV_NAME, TOKEN)
    provider = load_one(data_dir, remote_entry(
        auth={"type": "bearer", "token_env": ENV_NAME, "token_file": str(token_path)}
    ))
    token, source, _ = providers.resolve_token(provider)
    assert token == TOKEN and source == f"env:{ENV_NAME}"


def test_missing_or_empty_token_file_is_reported(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    provider = load_one(data_dir, remote_entry(auth={"type": "bearer", "token_file": str(data_dir / "absent.txt")}))
    token, _, error = providers.resolve_token(provider)
    assert token is None and "not found" in error
    empty = data_dir / "empty.txt"
    empty.write_text("\n \n", encoding="utf-8")
    provider = load_one(data_dir, remote_entry(auth={"type": "bearer", "token_file": str(empty)}))
    token, _, error = providers.resolve_token(provider)
    assert token is None and "empty" in error


def test_token_status_never_includes_the_token(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    status = providers.token_status(provider)
    assert status["required"] is True
    assert status["configured"] is True
    assert status["source"] == f"env:{ENV_NAME}"
    assert TOKEN not in json.dumps(status)


def test_redact_masks_token_value_and_bearer_headers(monkeypatch):
    assert TOKEN not in providers.redact(f"failed with {TOKEN}", TOKEN)
    masked = providers.redact("Authorization: Bearer abcdefghijklmnop")
    assert "abcdefghijklmnop" not in masked
    assert "[redacted]" in masked
    assert providers.redact("plain message") == "plain message"


# --------------------------------------------------------------------------- #
# Read-only fetch behaviour with a fake opener
# --------------------------------------------------------------------------- #

def test_fetch_success_sends_one_get_with_bearer_and_short_timeout(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    body = models_body([
        {"id": "vendor/model-a", "downloads": 120, "likes": 4, "pipeline_tag": "text-generation", "private": False},
        {"modelId": "vendor/model-b", "name": "Vendor Model B"},
    ])
    opener = FakeOpener(FakeResponse(200, body))
    result = providers.fetch_provider_catalog(provider, opener=opener, now="2026-12-18T12:00:00-05:00")
    assert result["ok"] is True and result["status"] == "ok"
    assert result["http_status"] == 200
    assert result["fetched_at"] == "2026-12-18T12:00:00-05:00"
    assert [m["id"] for m in result["models"]] == ["vendor/model-a", "vendor/model-b"]
    assert result["models"][0]["downloads"] == 120
    assert TOKEN not in json.dumps(result)
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.get_method() == "GET"
    assert request.get_full_url() == CATALOG_URL
    assert request.get_header("Authorization") == "Bearer " + TOKEN
    assert opener.timeouts == [4.0]


def test_fetch_accepts_dict_shapes_and_skips_unusable_entries(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    opener = FakeOpener(FakeResponse(200, models_body({"data": [
        {"id": "remote-one"}, {"name": "remote-two"}, {"id": "  "}, "bad",
    ]})))
    result = providers.fetch_provider_catalog(provider, opener=opener)
    assert result["ok"] is True
    assert [m["id"] for m in result["models"]] == ["remote-one", "remote-two"]
    for key in ("models", "items"):
        opener = FakeOpener(FakeResponse(200, models_body({key: [{"id": "remote-x"}]})))
        assert providers.fetch_provider_catalog(provider, opener=opener)["ok"] is True


def test_fetch_without_token_omits_authorization_header(tmp_path):
    provider = load_one(tmp_path / "data", remote_entry(auth={"type": "none"}))
    opener = FakeOpener(FakeResponse(200, models_body([])))
    result = providers.fetch_provider_catalog(provider, opener=opener)
    assert result["ok"] is True
    assert opener.requests[0].get_header("Authorization") is None


@pytest.mark.parametrize("code,status", [
    (401, "auth_error"),
    (403, "auth_error"),
    (429, "rate_limited"),
    (500, "http_error"),
    (503, "http_error"),
    (302, "redirect"),
])
def test_http_error_codes_map_to_readable_states(tmp_path, monkeypatch, code, status):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    opener = FakeOpener(error=_http_error(code))
    result = providers.fetch_provider_catalog(provider, opener=opener)
    assert result["ok"] is False
    assert result["status"] == status
    assert result["http_status"] == code
    assert result["models"] == []
    assert result["error"]
    assert TOKEN not in json.dumps(result)


def test_redirect_handler_refuses_to_follow(tmp_path, monkeypatch):
    handler = providers._RefuseRedirect()
    with pytest.raises(providers._RedirectRefused):
        handler.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example/x")
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    result = providers.fetch_provider_catalog(provider, opener=FakeOpener(error=providers._RedirectRefused()))
    assert result["status"] == "redirect" and result["ok"] is False


def test_unreachable_and_timeout_are_reported_and_redacted(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    unreachable = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(error=urllib.error.URLError(f"name failed for {TOKEN}"))
    )
    assert unreachable["status"] == "unreachable"
    assert TOKEN not in json.dumps(unreachable)
    timed_out = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(error=urllib.error.URLError(TimeoutError("timed out")))
    )
    assert timed_out["status"] == "timeout"
    direct_timeout = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(error=TimeoutError("timed out"))
    )
    assert direct_timeout["status"] == "timeout"
    os_error = providers.fetch_provider_catalog(
        provider, opener=FakeOpener(error=OSError("connection reset"))
    )
    assert os_error["status"] == "unreachable"


@pytest.mark.parametrize("body", [
    b"<html>not json</html>",
    b'{"unexpected": true}',
    b'"a string"',
    b'[{"no": "id"}, 5]',
])
def test_malformed_responses_do_not_raise(tmp_path, monkeypatch, body):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    result = providers.fetch_provider_catalog(provider, opener=FakeOpener(FakeResponse(200, body)))
    assert result["ok"] is False
    assert result["status"] == "malformed"
    assert "malformed" in result["error"].lower()


def test_oversized_response_is_rejected_as_malformed(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    huge = b"[" + b" " * (providers.MAX_RESPONSE_BYTES + 5) + b"]"
    result = providers.fetch_provider_catalog(provider, opener=FakeOpener(FakeResponse(200, huge)))
    assert result["status"] == "malformed"
    assert "too large" in result["error"]


def test_read_failure_is_reported_and_response_closed(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    response = FakeResponse(200, b"[]")
    response.read_fail = OSError("socket reset")
    result = providers.fetch_provider_catalog(provider, opener=FakeOpener(response))
    assert result["status"] == "unreachable"
    assert response.closed is True


def test_missing_token_short_circuits_before_any_request(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_NAME, raising=False)
    provider = load_one(tmp_path / "data", remote_entry(auth={"type": "bearer", "token_env": ENV_NAME}))
    opener = FakeOpener(FakeResponse(200, models_body([])))
    result = providers.fetch_provider_catalog(provider, opener=opener)
    assert result["status"] == "token_missing"
    assert opener.requests == []
    assert ENV_NAME in result["error"]


def test_non_https_base_url_is_refused(tmp_path):
    provider = remote_entry(base_url="http://catalog.example.invalid")
    provider["base_url"] = "http://catalog.example.invalid"
    with pytest.raises(providers.ProviderConfigError):
        providers.catalog_url(provider)


def test_catalog_url_rejects_off_host_path():
    provider = remote_entry()
    provider["models_path"] = "/v1/models"
    assert providers.catalog_url(provider) == CATALOG_URL
    provider["base_url"] = "https://catalog.example.invalid/"
    assert providers.catalog_url(provider) == CATALOG_URL


def test_real_opener_disables_proxies_and_refuses_redirects():
    # An empty ProxyHandler installs no proxy hooks, so env/system proxies are ignored.
    proxy = urllib.request.ProxyHandler({})
    assert proxy.proxies == {}
    assert "http_open" not in dir(proxy)
    opener = providers._opener()
    handlers = opener.handlers
    assert any(isinstance(handler, providers._RefuseRedirect) for handler in handlers)
    assert all(type(handler).__name__ != "ProxyHandler" for handler in handlers)


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #

def test_refresh_success_writes_cache_and_replaces_models(tmp_path, monkeypatch):
    provider = bearer_provider(tmp_path / "data", monkeypatch)
    opener = FakeOpener(FakeResponse(200, models_body([{"id": "remote-first"}])))
    entry = providers.refresh_provider(str(tmp_path / "data"), provider, opener=opener, now="2026-12-18T12:00:00-05:00")
    assert entry["status"] == "ok"
    assert [m["id"] for m in entry["models"]] == ["remote-first"]
    cache_file = tmp_path / "data" / "provider-cache.json"
    assert cache_file.is_file()
    cached_text = cache_file.read_text(encoding="utf-8")
    assert TOKEN not in cached_text
    stored = json.loads(cached_text)
    assert stored["providers"]["Catalog One"]["fetched_at"] == "2026-12-18T12:00:00-05:00"

    opener2 = FakeOpener(FakeResponse(200, models_body([{"id": "remote-second"}])))
    entry2 = providers.refresh_provider(
        str(tmp_path / "data"), provider, opener=opener2, now="2026-12-18T12:05:00-05:00"
    )
    assert entry2["status"] == "ok"
    assert [m["id"] for m in entry2["models"]] == ["remote-second"]
    assert entry2["fetched_at"] == "2026-12-18T12:05:00-05:00"


def test_refresh_failure_keeps_last_good_list_and_fetch_time(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    provider = bearer_provider(data_dir, monkeypatch)
    good = FakeOpener(FakeResponse(200, models_body([{"id": "remote-kept"}])))
    providers.refresh_provider(str(data_dir), provider, opener=good, now="2026-12-18T12:00:00-05:00")

    failing = FakeOpener(error=_http_error(429))
    entry = providers.refresh_provider(
        str(data_dir), provider, opener=failing, now="2026-12-18T12:30:00-05:00"
    )
    assert entry["status"] == "rate_limited"
    assert [m["id"] for m in entry["models"]] == ["remote-kept"]
    assert entry["fetched_at"] == "2026-12-18T12:00:00-05:00"
    assert entry["last_attempt_at"] == "2026-12-18T12:30:00-05:00"


def test_corrupted_cache_is_tolerated(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "provider-cache.json").write_text("{broken", encoding="utf-8")
    cache, error = providers.load_cache(str(data_dir))
    assert cache == {"version": 1, "providers": {}}
    assert error and "could not be read" in error
    payload = providers.providers_payload(str(data_dir))
    assert payload["cache_error"]
    assert payload["ok"] is True


def test_cache_file_never_contains_the_token(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    provider = bearer_provider(data_dir, monkeypatch)
    opener = FakeOpener(FakeResponse(200, models_body([{"id": "remote-one"}])))
    providers.refresh_providers(str(data_dir), opener=opener)
    assert TOKEN not in (data_dir / "provider-cache.json").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Public payloads and refresh behaviour
# --------------------------------------------------------------------------- #

def test_providers_payload_never_returns_token_and_reports_states(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    provider = bearer_provider(data_dir, monkeypatch)
    payload = providers.providers_payload(str(data_dir))
    text = json.dumps(payload)
    assert TOKEN not in text
    row = payload["providers"][0]
    assert row["status"] == "never_fetched"
    assert row["auth"]["token_configured"] is True
    assert row["auth"]["source"] == f"env:{ENV_NAME}"
    assert payload["outbound_enabled"] is True
    assert row["models"] == []


def test_disabled_provider_makes_no_request_and_hides_models(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    write_providers(data_dir, [remote_entry(enabled=False)])
    payload = providers.providers_payload(str(data_dir))
    assert payload["outbound_enabled"] is False
    assert payload["providers"][0]["status"] == "disabled"
    opener = FakeOpener(FakeResponse(200, models_body([{"id": "remote-one"}])))
    result = providers.refresh_providers(str(data_dir), opener=opener)
    assert result["ok"] is True
    assert result["refreshed"] == []
    assert "No enabled remote catalog providers" in result["message"]
    assert opener.requests == []


def test_remote_catalog_payload_is_cache_backed_and_separate_from_local(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    write_providers(data_dir, [remote_entry(), local_entry()])
    cache = {
        "version": 1,
        "providers": {
            "Catalog One": {
                "label": "Catalog One", "status": "ok", "error": None,
                "http_status": 200, "fetched_at": "2026-12-18T12:00:00-05:00",
                "last_attempt_at": "2026-12-18T12:00:00-05:00",
                "models": [{"id": "remote-one", "name": "Remote One", "downloads": 5}],
            }
        },
    }
    (data_dir / "provider-cache.json").write_text(json.dumps(cache), encoding="utf-8")
    payload = providers.remote_catalog_payload(
        str(data_dir), now="2026-12-18T12:10:00-05:00"
    )
    assert [p["label"] for p in payload["providers"]] == ["Catalog One"]
    assert payload["providers"][0]["status"] == "ok"
    assert payload["providers"][0]["age_text"] == "10 min ago"
    assert [m["id"] for m in payload["models"]] == ["remote-one"]
    assert payload["models"][0]["provider"] == "Catalog One"
    assert payload["models"][0]["source"] == "remote_catalog"
    assert payload["providers"][0]["auth"]["type"] == "none"
    assert "message" in payload["providers"][0]["auth"]
    assert TOKEN not in json.dumps(payload)


def test_remote_catalog_payload_reflects_error_with_last_good_list(tmp_path):
    data_dir = tmp_path / "data"
    write_providers(data_dir, [remote_entry()])
    cache = {
        "version": 1,
        "providers": {
            "Catalog One": {
                "label": "Catalog One", "status": "unreachable", "error": "Provider unreachable: offline",
                "http_status": None, "fetched_at": "2026-12-18T12:00:00-05:00",
                "last_attempt_at": "2026-12-18T12:30:00-05:00",
                "models": [{"id": "remote-kept"}],
            }
        },
    }
    (data_dir / "provider-cache.json").write_text(json.dumps(cache), encoding="utf-8")
    payload = providers.remote_catalog_payload(str(data_dir), now="2026-12-18T12:31:00-05:00")
    row = payload["providers"][0]
    assert row["status"] == "unreachable"
    assert "last good list" in row["status_message"].lower()
    assert [m["id"] for m in payload["models"]] == ["remote-kept"]


def test_refresh_providers_validates_label(tmp_path):
    data_dir = write_providers(tmp_path / "data", [
        remote_entry(label="Off", enabled=False),
        local_entry(label="Local One"),
    ])
    unknown = providers.refresh_providers(str(data_dir), "Nope")
    assert unknown["ok"] is False and unknown["error_code"] == "unknown_provider"
    disabled = providers.refresh_providers(str(data_dir), "Off")
    assert disabled["ok"] is False and disabled["error_code"] == "provider_disabled"
    local = providers.refresh_providers(str(data_dir), "Local One")
    assert local["ok"] is False and local["error_code"] == "not_remote"


def test_refresh_providers_config_error_is_reported(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "providers.json").write_text("{broken", encoding="utf-8")
    result = providers.refresh_providers(str(data_dir))
    assert result["ok"] is False
    assert result["error_code"] == "providers_config_error"


# --------------------------------------------------------------------------- #
# Server API (local and fixture mode)
# --------------------------------------------------------------------------- #

def _machine():
    return {
        "captured_at": "2026-12-18T13:00:00-05:00",
        "hostname": "TEST-BOX",
        "system": "Contoso OS",
        "supported": True,
        "os": {"name": "Contoso OS 11", "version": "10.0.26300", "arch": "x64"},
        "cpu": {"model": "Local CPU (x64)", "logical_cores": 8},
        "memory_gb": 32.0,
        "gpus": [{"name": "RenderGPU Test 12GB", "vram_mb": 12288, "vram_gb": 12.0}],
        "disks": [{"mount": "C:\\", "free_gb": 500.0, "total_gb": 1000.0}],
        "elevated": False,
    }


def _make_local_data(tmp_path, entries):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    catalogue = {
        "version": 1,
        "models": [{
            "id": "local-one",
            "name": "Local One 7B",
            "quant": "Q4_K_M",
            "size_gb": 2.0,
            "params_b": 7.0,
            "needs": ["chat", "documents"],
            "licence": "Apache-2.0",
            "file": "models/local-one.gguf",
        }],
    }
    (data_dir / "catalogue.json").write_text(json.dumps(catalogue), encoding="utf-8")
    write_providers(data_dir, entries)
    return data_dir


class _Server:
    def __init__(self, data_dir):
        self.httpd = create_server(port=0, probe_fn=_machine, data_dir=str(data_dir), licence_verifier=licensed_verifier())
        host, port = self.httpd.server_address
        self.base = f"http://{host}:{port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def _call(url, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


@pytest.fixture
def local_server(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_NAME, TOKEN)
    data_dir = _make_local_data(tmp_path, [
        remote_entry(label="Catalog One", auth={"type": "bearer", "token_env": ENV_NAME}),
        remote_entry(label="Disabled One", enabled=False),
        local_entry(label="Local One"),
    ])
    server = _Server(data_dir)
    yield {"base": server.base, "data_dir": data_dir}
    server.close()


@pytest.fixture
def fixture_server(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    server = _Server(empty)
    yield {"base": server.base}
    server.close()


def test_api_providers_lists_config_without_tokens(local_server):
    status, body = _call(local_server["base"] + "/api/providers")
    assert status == 200
    assert TOKEN not in body
    payload = json.loads(body)
    assert payload["mode"] == "local"
    assert [p["label"] for p in payload["providers"]] == ["Catalog One", "Disabled One", "Local One"]
    catalog = payload["providers"][0]
    assert catalog["status"] == "never_fetched"
    assert catalog["auth"]["token_configured"] is True
    assert payload["providers"][1]["status"] == "disabled"
    assert payload["providers"][2]["status"] == "local_runtime"


def test_models_catalog_separates_local_and_remote_and_refresh_caches(local_server, monkeypatch):
    base = local_server["base"]
    status, body = _call(base + "/api/catalog?need=chat&context=8000")
    assert status == 200
    before = json.loads(body)
    local_ids_before = [m["id"] for m in before["models"]]
    assert local_ids_before == ["local-one"]
    assert before["remote_catalogs"]["models"] == []

    fake = FakeOpener(FakeResponse(200, models_body([
        {"id": "remote/model-x", "downloads": 10},
        {"id": "remote/model-y", "downloads": 5},
    ])))
    monkeypatch.setattr(providers, "_opener", lambda: fake)

    status, body = _call(base + "/api/providers/refresh", method="POST", payload={})
    assert status == 200
    assert TOKEN not in body
    result = json.loads(body)
    assert [item["label"] for item in result["refreshed"]] == ["Catalog One"]
    assert result["refreshed"][0]["status"] == "ok"
    assert result["refreshed"][0]["model_count"] == 2
    assert len(fake.requests) == 1
    assert fake.requests[0].get_method() == "GET"
    assert fake.requests[0].get_header("Authorization") == "Bearer " + TOKEN

    status, body = _call(base + "/api/catalog?need=chat&context=8000")
    after = json.loads(body)
    assert [m["id"] for m in after["models"]] == local_ids_before
    remote = after["remote_catalogs"]
    assert remote["providers"][0]["status"] == "ok"
    assert remote["providers"][0]["fetched_at"]
    assert [m["id"] for m in remote["models"]] == ["remote/model-x", "remote/model-y"]
    assert all(m["source"] == "remote_catalog" for m in remote["models"])
    assert len(fake.requests) == 1  # reading the catalog payload makes no request

    # A later failure keeps the cached list and reports the error state.
    failing = FakeOpener(error=urllib.error.URLError("network blocked"))
    monkeypatch.setattr(providers, "_opener", lambda: failing)
    status, body = _call(base + "/api/providers/refresh", method="POST", payload={})
    assert status == 200
    result = json.loads(body)
    assert result["refreshed"][0]["status"] == "unreachable"

    status, body = _call(base + "/api/catalog?need=chat&context=8000")
    after_failure = json.loads(body)
    assert [m["id"] for m in after_failure["models"]] == local_ids_before
    assert after_failure["remote_catalogs"]["providers"][0]["status"] == "unreachable"
    assert [m["id"] for m in after_failure["remote_catalogs"]["models"]] == [
        "remote/model-x", "remote/model-y",
    ]
    cache_text = (local_server["data_dir"] / "provider-cache.json").read_text(encoding="utf-8")
    assert "remote/model-x" in cache_text
    assert TOKEN not in cache_text


def test_refresh_caches_without_storing_token(local_server, monkeypatch):
    fake = FakeOpener(FakeResponse(200, models_body([{"id": "remote/model-x"}])))
    monkeypatch.setattr(providers, "_opener", lambda: fake)
    status, body = _call(local_server["base"] + "/api/providers/refresh", method="POST", payload={})
    assert status == 200
    assert TOKEN not in body
    assert TOKEN not in (local_server["data_dir"] / "provider-cache.json").read_text(encoding="utf-8")


def test_refresh_errors_for_unknown_disabled_local_and_bad_request(local_server, monkeypatch):
    base = local_server["base"]
    fake = FakeOpener(FakeResponse(200, models_body([])))
    monkeypatch.setattr(providers, "_opener", lambda: fake)

    status, body = _call(base + "/api/providers/refresh", method="POST", payload={"provider": "Nope"})
    assert status == 404 and json.loads(body)["error_code"] == "unknown_provider"
    status, body = _call(base + "/api/providers/refresh", method="POST", payload={"provider": "Disabled One"})
    assert status == 409 and json.loads(body)["error_code"] == "provider_disabled"
    status, body = _call(base + "/api/providers/refresh", method="POST", payload={"provider": "Local One"})
    assert status == 409 and json.loads(body)["error_code"] == "not_remote"
    status, body = _call(base + "/api/providers/refresh", method="POST", payload={"provider": 5})
    assert status == 400 and json.loads(body)["error_code"] == "bad_request"
    assert fake.requests == []


def test_single_provider_refresh_endpoint(local_server, monkeypatch):
    fake = FakeOpener(FakeResponse(200, models_body([{"id": "remote/one"}])))
    monkeypatch.setattr(providers, "_opener", lambda: fake)
    status, body = _call(
        local_server["base"] + "/api/providers/refresh", method="POST", payload={"provider": "Catalog One"}
    )
    assert status == 200
    result = json.loads(body)
    assert result["refreshed"][0]["label"] == "Catalog One"
    assert result["remote_catalogs"]["models"][0]["id"] == "remote/one"


def test_fixture_mode_has_no_providers_and_makes_no_request(fixture_server, monkeypatch):
    base = fixture_server["base"]
    fake = FakeOpener(FakeResponse(200, models_body([{"id": "remote/one"}])))
    monkeypatch.setattr(providers, "_opener", lambda: fake)

    status, body = _call(base + "/api/providers")
    assert status == 200
    payload = json.loads(body)
    assert payload["mode"] == "fixture"
    assert payload["providers"] == []
    assert payload["outbound_enabled"] is False
    assert "Local mode required" in payload["notice"]

    status, body = _call(base + "/api/providers/refresh", method="POST", payload={})
    assert status == 409 and json.loads(body)["error_code"] == "fixture_mode"

    status, body = _call(base + "/api/catalog?need=chat&context=8000")
    assert status == 200
    payload = json.loads(body)
    assert payload["remote_catalogs"]["providers"] == []
    assert payload["remote_catalogs"]["models"] == []
    assert fake.requests == []
