# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
import json
import threading
import urllib.error
import urllib.request

import pytest

from tico_console import __version__, probe
from tico_console.server import create_server
from licence_testkit import licensed_verifier

FAKE_MACHINE = {
    "captured_at": "2026-12-18T13:00:00-05:00",
    "hostname": "TEST-BOX",
    "system": "Contoso OS",
    "supported": True,
    "os": {"name": "Contoso OS 11", "version": "10.0.26300", "arch": "x64"},
    "cpu": {"model": "Local CPU (x64)", "logical_cores": 28},
    "memory_gb": 63.7,
    "gpus": [{
        "name": "RenderGPU RX 4070 SUPER",
        "vram_mb": 12282,
        "vram_gb": 12.0,
        "driver": "32.0.16.1060",
    }],
    "disks": [{"mount": "D:\\", "free_gb": 5591.5, "total_gb": 7451.9}],
    "runtime_detection": probe.runtime_detection_not_configured("test fixture"),
    "elevated": False,
}


class _FakeProbe:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return dict(FAKE_MACHINE)


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    empty_data = tmp_path_factory.mktemp("empty-data")  # no catalogue.json -> fixture mode
    fake_probe = _FakeProbe()
    httpd = create_server(port=0, probe_fn=fake_probe, data_dir=str(empty_data), licence_verifier=licensed_verifier())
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
    assert payload["sample"] is False
    assert payload["data_source"] == "probe"
    assert payload["mode"] == "fixture"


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
    assert 'id="sourceChip"' in text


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


def test_post_is_rejected_on_read_only_routes(live_server):
    # Only the five local-runtime action routes accept POST; everything else is 404.
    request = urllib.request.Request(
        live_server["base"] + "/api/machine", data=b"{}", method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code == 404
    assert json.loads(error.value.read()) == {"error": "not_found"}


# --------------------------------------------------------------------------- #
# v0.3 fixture-mode routes (no local data directory configured)
# --------------------------------------------------------------------------- #

def _get_json(url):
    status, headers, body = _get(url)
    return status, headers, json.loads(body)


def test_csp_header_forbids_external_requests(live_server):
    for path in ("/", "/api/health", "/api/catalog", "/app.js"):
        _, headers, _ = _get(live_server["base"] + path)
        csp = headers.get("Content-Security-Policy", "")
        assert "default-src 'self'" in csp, path
        assert "connect-src 'self'" in csp, path
        assert "script-src 'self'" in csp, path


def test_needs_endpoint_is_fixture_labelled(live_server):
    status, _, payload = _get_json(live_server["base"] + "/api/needs")
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert "Synthetic fixture" in payload["data_source_label"]
    assert "SAMPLE DATA" in payload["notice"]
    assert [n["id"] for n in payload["needs"]] == ["chat", "documents", "fine_tune"]
    assert payload["context"]["default"] == 8000
    assert payload["package"]["sample"] is True
    assert payload["package"]["edition"] == "Enterprise"
    assert payload["package"]["expires"] is None
    assert "plan" not in payload


def test_catalog_endpoint_computes_fit_for_this_machine(live_server):
    before = live_server["probe"].calls
    status, _, payload = _get_json(
        live_server["base"] + "/api/catalog?need=documents&context=8000"
    )
    assert status == 200
    assert live_server["probe"].calls == before + 1
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert payload["context_tokens"] == 8000
    assert payload["counts"] == {
        "total": 6, "fits": 3, "partial": 2, "wont_fit": 1, "runnable": 5,
    }
    by_id = {row["id"]: row for row in payload["models"]}
    assert by_id["kestrel-3.5-9b"]["fit"]["verdict"] == "fits"
    assert by_id["kestrel-4-35b-a3b"]["fit"]["verdict"] == "streams"
    assert by_id["deepcurrent-r1-distill-32b"]["fit"]["verdict"] == "wont_fit"
    assert payload["machine"]["gpu_name"] == "RenderGPU RX 4070 SUPER"


def test_catalog_defaults_and_clamps_query(live_server):
    status, _, payload = _get_json(
        live_server["base"] + "/api/catalog?need=bogus&context=not-a-number"
    )
    assert status == 200
    assert payload["need"] == "documents"
    assert payload["context_tokens"] == 8000
    status, _, payload = _get_json(
        live_server["base"] + "/api/catalog?need=chat&context=999999"
    )
    assert payload["context_tokens"] == 32000


def test_catalog_fine_tune_is_empty(live_server):
    status, _, payload = _get_json(live_server["base"] + "/api/catalog?need=fine_tune")
    assert status == 200
    assert payload["models"] == []


def test_check_record_endpoint(live_server):
    status, _, payload = _get_json(
        live_server["base"] + "/api/check-record?model=kestrel-4-35b-a3b&context=8000"
    )
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert payload["id"] == "CR-SAMPLE-0005"
    assert payload["sha256"].startswith("sample-")
    assert payload["run_mode"] == "Streamed — model is larger than 12 GB VRAM"
    assert len(payload["checks"]) == 7
    assert payload["install_allowed"] is True


def test_check_record_unknown_model_is_404(live_server):
    status, headers, payload = _get_json(
        live_server["base"] + "/api/check-record?model=does-not-exist"
    )
    assert status == 404
    assert headers["Content-Type"].startswith("application/json")
    assert payload == {"error": "not_found"}
    status, _, payload = _get_json(live_server["base"] + "/api/check-record")
    assert status == 404 and payload == {"error": "not_found"}


def test_install_endpoint_is_fixture(live_server):
    status, _, payload = _get_json(
        live_server["base"] + "/api/install?model=kestrel-4-35b-a3b&need=documents&context=8000"
    )
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert "nothing is downloaded" in payload["install_note"]
    assert len(payload["test_questions"]) == 3
    assert any(step["key"] == "index" for step in payload["steps"])
    status, _, payload = _get_json(
        live_server["base"] + "/api/install?model=nope&need=documents"
    )
    assert status == 404 and payload == {"error": "not_found"}


def test_deployment_endpoint_is_fixture_and_uses_machine(live_server):
    status, _, payload = _get_json(
        live_server["base"] + "/api/deployment?model=kestrel-4-35b-a3b&need=documents&context=8000"
    )
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert "SAMPLE DATA" in payload["notice"]
    assert payload["model"]["sha256"].startswith("sample-")
    assert payload["measured"]["sample"] is True
    assert payload["machine"]["gpu_name"] == "RenderGPU RX 4070 SUPER"
    assert payload["acceptance"]["sample"] is True
    assert payload["package"]["sample"] is True
    assert payload["package"]["expires"] is None
    assert "plan" not in payload
    status, _, payload = _get_json(
        live_server["base"] + "/api/deployment?model=nope&need=documents"
    )
    assert status == 404 and payload == {"error": "not_found"}


def test_home_endpoint_is_fixture_with_sample_watch(live_server):
    status, _, payload = _get_json(live_server["base"] + "/api/home?context=8000")
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert payload["installed"]["sample"] is True
    assert all(item["sample"] is True for item in payload["items"])
    assert payload["stats"][2]["label"] == "Network checks"
    assert "Off" in payload["stats"][2]["value"]
    assert payload["stats"][3]["label"] == "Package"
    assert "1.x updates included" in payload["stats"][3]["value"]
    assert "Nothing expires" in payload["stats"][3]["sub"]
    watch_payload = payload["watch"]
    assert watch_payload["sample"] is True
    assert watch_payload["network_checks"] == "off"
    assert "Network checks are off" in watch_payload["network_message"]
    assert set(watch_payload["result"]["checks"]) == {
        "integrity", "load_safety", "advisories", "source_status", "suggestions",
        "os_updates",
    }
    assert all(check["sample"] is True for check in watch_payload["result"]["checks"].values())
    assert watch_payload["result"]["checks"]["source_status"]["state"] == "off"
    assert watch_payload["result"]["checks"]["suggestions"]["state"] == "off"
    assert watch_payload["result"]["checks"]["os_updates"]["state"] == "not_configured"
    assert watch_payload["scheduler"]["active"] is False
    status, _, payload = _get_json(
        live_server["base"] + "/api/home?model=does-not-exist"
    )
    assert status == 404 and payload == {"error": "not_found"}


def test_watch_endpoint_is_fixture_and_check_now_is_refused(live_server):
    status, _, payload = _get_json(live_server["base"] + "/api/watch")
    assert status == 200
    assert payload["sample"] is True
    assert payload["data_source"] == "fixture"
    assert payload["network_checks"] == "off"
    assert payload["checked_at"] is None
    assert payload["result"]["checked_at_label"] == "not run (sample)"
    assert payload["config"]["enabled"] is False
    request = urllib.request.Request(
        live_server["base"] + "/api/watch/check", data=b"{}", method="POST",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code == 409
    body = json.loads(error.value.read())
    assert body["error_code"] == "fixture_mode"


def test_index_has_all_seven_screens_and_source_banners(live_server):
    status, _, body = _get(live_server["base"] + "/")
    assert status == 200
    text = body.decode("utf-8")
    for route in ("check", "need", "models", "check-record", "install", "deployment", "home"):
        assert f'data-screen="{route}"' in text, route
    for banner in ("bannerCheck", "bannerNeed", "bannerModels", "bannerRecord",
                   "bannerInstall", "bannerDeployment", "bannerHome"):
        assert f'id="{banner}"' in text, banner
    assert "https://" not in text and "http://" not in text


def test_static_script_mentions_endpoints_and_sources(live_server):
    status, _, body = _get(live_server["base"] + "/app.js")
    assert status == 200
    text = body.decode("utf-8")
    for endpoint in ("/api/needs", "/api/catalog", "/api/check-record",
                     "/api/install", "/api/deployment", "/api/home",
                     "/api/watch", "/api/watch/check"):
        assert endpoint in text, endpoint
    for label in ("SYNTHETIC FIXTURE", "REAL LOCAL DATA", "LIVE PROBE"):
        assert label in text, label
    assert "Check now" in text
    assert "renderWatch" in text and "Security & model watch" in text


def test_machine_and_catalog_probe_counts_are_separate(live_server):
    before = live_server["probe"].calls
    _get(live_server["base"] + "/api/machine")
    _get(live_server["base"] + "/api/home")
    _get(live_server["base"] + "/api/check-record?model=kestrel-3.5-9b")
    assert live_server["probe"].calls == before + 3
