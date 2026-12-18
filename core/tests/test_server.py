# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import __version__
from tico_console.server import create_server

FAKE_MACHINE = {
    "captured_at": "2026-12-18T13:00:00-05:00",
    "hostname": "TEST-BOX",
    "system": "Windows",
    "supported": True,
    "os": {"name": "Windows 11 Home", "version": "10.0.26300", "arch": "x64"},
    "cpu": {"model": "Intel(R) Core(TM) i7-14700F", "logical_cores": 28},
    "memory_gb": 63.7,
    "gpus": [{
        "name": "NVIDIA GeForce RTX 4070 SUPER",
        "vram_mb": 12282,
        "vram_gb": 12.0,
        "driver": "610.60",
        "vendor": "nvidia",
    }],
    "disks": [{"mount": "D:\\", "free_gb": 5591.5, "total_gb": 7451.9}],
    "runtimes": {"ollama": True, "docker": True},
    "elevated": False,
}


class _FakeProbe:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return dict(FAKE_MACHINE)


@pytest.fixture(scope="module")
def live_server():
    fake_probe = _FakeProbe()
    httpd = create_server(port=0, probe_fn=fake_probe)
    host, port = httpd.server_address
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield {"base": f"http://{host}:{port}", "probe": fake_probe, "httpd": httpd}
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def _get(url, method="GET"):
    request = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def test_server_binds_to_loopback(live_server):
    assert live_server["httpd"].server_address[0] == "127.0.0.1"


def test_health(live_server):
    status, headers, body = _get(live_server["base"] + "/api/health")
    assert status == 200
    assert headers["Content-Type"].startswith("application/json")
    assert json.loads(body) == {"ok": True, "service": "tico-console", "version": __version__}


def test_machine_endpoint_returns_probe_and_assessment(live_server):
    status, _, body = _get(live_server["base"] + "/api/machine")
    assert status == 200
    payload = json.loads(body)
    assert payload["machine"]["hostname"] == "TEST-BOX"
    assert payload["assessment"]["label"] == "READY"
    assert payload["assessment"]["tier"] == "medium"


def test_machine_endpoint_runs_a_fresh_probe_on_every_call(live_server):
    before = live_server["probe"].calls
    _get(live_server["base"] + "/api/machine")
    _get(live_server["base"] + "/api/machine")
    assert live_server["probe"].calls == before + 2


def test_index_html_is_served(live_server):
    status, headers, body = _get(live_server["base"] + "/")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    text = body.decode("utf-8")
    assert "Tico Private AI Console" in text
    assert "Machine check" in text
    assert 'src="app.js"' in text


def test_static_assets_are_served(live_server):
    status, headers, body = _get(live_server["base"] + "/app.js")
    assert status == 200
    assert headers["Content-Type"].startswith("text/javascript")
    assert "/api/machine" in body.decode("utf-8")

    status, headers, _ = _get(live_server["base"] + "/console.css")
    assert status == 200
    assert headers["Content-Type"].startswith("text/css")


def test_api_and_pages_send_no_cache_headers(live_server):
    _, headers, _ = _get(live_server["base"] + "/api/health")
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_unknown_api_route_returns_json_404(live_server):
    status, headers, body = _get(live_server["base"] + "/api/does-not-exist")
    assert status == 404
    assert headers["Content-Type"].startswith("application/json")
    assert json.loads(body) == {"error": "not_found"}


def test_unknown_page_returns_404(live_server):
    status, _, body = _get(live_server["base"] + "/no-such-page.html")
    assert status == 404
    assert b"Not found" in body


def test_path_traversal_is_blocked(live_server):
    for path in (
        "/%2e%2e/README.md",
        "/..%2f..%2fpyproject.toml",
        "/%2e%2e%2f%2e%2e%2ftico_console%2fserver.py",
        "/..%5c..%5cREADME.md",
    ):
        status, _, body = _get(live_server["base"] + path)
        assert status == 404, path
        assert body == b"Not found", path


def test_head_request_has_no_body(live_server):
    status, headers, body = _get(live_server["base"] + "/api/health", method="HEAD")
    assert status == 200
    assert body == b""
    assert int(headers["Content-Length"]) > 0


def test_post_is_rejected(live_server):
    request = urllib.request.Request(
        live_server["base"] + "/api/machine", data=b"{}", method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code == 501
