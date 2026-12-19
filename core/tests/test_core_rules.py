# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Guardrails: Apache-2.0 headers, no pro/ imports, no outbound network code."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1]
PACKAGE = CORE / "tico_console"
WEB = CORE / "web"
TESTS = CORE / "tests"

FORBIDDEN_NET_IMPORTS = {
    "socket", "ssl", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib",
    "xmlrpc", "http.client", "requests", "httpx", "aiohttp", "websockets",
    "urllib.request", "urllib.error",
}


def _py_files(root: Path):
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                found.add("tico_console" + (("." + node.module) if node.module else ""))
            elif node.module:
                found.add(node.module)
            else:
                for alias in node.names:
                    found.add(alias.name)
    return found


def test_every_core_python_file_has_apache_header():
    files = _py_files(PACKAGE) + _py_files(TESTS)
    assert files
    for path in files:
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:3])
        assert "Copyright 2026 Tico Internet LLC" in head, path
        assert "SPDX-License-Identifier: Apache-2.0" in head, path


def test_web_assets_have_apache_header():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in index
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in app_js
    css = (WEB / "console.css").read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: Apache-2.0" in css


def test_core_never_imports_from_pro():
    for path in _py_files(PACKAGE):
        for name in _imports(path):
            parts = name.split(".")
            assert parts[0] != "pro", path
            assert "pro" not in parts, f"{path} imports {name}"
            assert not name.startswith("tico_pro"), path
    source = "\n".join(p.read_text(encoding="utf-8") for p in _py_files(PACKAGE))
    assert "pro/" not in source
    assert "../pro" not in source


def test_core_imports_stdlib_only():
    allowed_local = {"tico_console"}
    for path in _py_files(PACKAGE):
        for name in _imports(path):
            top = name.split(".")[0]
            if top in allowed_local or top == "__future__":
                continue
            assert top in sys.stdlib_module_names, f"{path} imports non-stdlib {name}"


NETWORK_MODULE = "runtime.py"
PROVIDERS_MODULE = "providers.py"


def test_core_has_no_network_client_code():
    for path in _py_files(PACKAGE):
        source = path.read_text(encoding="utf-8")
        for token in ("urlopen(", "urlretrieve(", "socket.socket(", "create_connection("):
            assert token not in source, f"{path} contains {token}"
        if path.name in (NETWORK_MODULE, PROVIDERS_MODULE):
            continue
        for name in _imports(path):
            assert name not in FORBIDDEN_NET_IMPORTS, f"{path} imports {name}"
            # urllib.parse is URL string parsing, not a network client.
            assert not (name.startswith("urllib") and name != "urllib.parse"), f"{path} imports {name}"
    server = (PACKAGE / "server.py").read_text(encoding="utf-8")
    assert 'HOST = "127.0.0.1"' in server
    assert "Content-Security-Policy" in server
    assert "default-src 'self'" in server
    assert "connect-src 'self'" in server


def test_only_runtime_module_talks_to_the_loopback_runtime():
    """runtime.py is loopback-only; only providers.py may call an owner-enabled remote host."""
    runtime_path = PACKAGE / NETWORK_MODULE
    runtime_source = runtime_path.read_text(encoding="utf-8")
    runtime_imports = _imports(runtime_path)
    assert "urllib.request" in runtime_imports
    assert runtime_imports & {"socket", "http.client", "ssl"} == set(), runtime_imports
    assert 'LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")' in runtime_source
    assert "RUNTIME_FEATURE = True" in runtime_source
    assert "ProxyHandler({})" in runtime_source
    assert "_RefuseRedirect" in runtime_source
    assert "require_loopback(url)" in runtime_source
    # No other module may import any network client, except the providers module
    # which is guarded separately below.
    for path in _py_files(PACKAGE):
        if path.name in (NETWORK_MODULE, PROVIDERS_MODULE):
            continue
        imported = _imports(path)
        assert not any(name.startswith("urllib") and name != "urllib.parse" for name in imported), path
        assert "http.client" not in imported, path
        assert "socket" not in imported, path


def test_providers_module_is_https_get_only_with_redaction_and_no_proxy():
    """providers.py is the only remote client: HTTPS GET, no proxy, no redirect, redacted."""
    path = PACKAGE / PROVIDERS_MODULE
    source = path.read_text(encoding="utf-8")
    imported = _imports(path)
    assert "urllib.request" in imported and "urllib.error" in imported
    assert imported & {"socket", "http.client", "ssl", "requests", "httpx"} == set(), imported
    assert not any(name.startswith("urllib") and name not in ("urllib.request", "urllib.error", "urllib.parse")
                   for name in imported), imported
    assert "ProxyHandler({})" in source
    assert "_RefuseRedirect" in source
    assert "timeout=timeout_s" in source
    assert 'method="GET"' in source
    assert re.search(r"method\s*=\s*[\"'](POST|PUT|PATCH|DELETE)", source) is None
    assert 'if final_parts.scheme != "https":' in source
    assert 'if parts.scheme != "https":' in source
    assert "MIN_TIMEOUT_S" in source and "MAX_TIMEOUT_S" in source
    assert "def redact(" in source and "REDACTED" in source
    assert "Authorization" in source and "Bearer " in source
    assert "print(" not in source
    assert "logging" not in imported
    # No shipped default provider URL, no personal token path in the package.
    assert re.search(r"https://[A-Za-z0-9.-]+\.(com|org|net|io)/", source) is None
    assert "HF_" + "Token" not in source
    assert "providers.json" in source and "provider-cache.json" in source


def test_providers_example_is_placeholder_only_and_disabled():
    example = CORE.parent / "providers.example.json"
    text = example.read_text(encoding="utf-8")
    doc = json.loads(text)
    entries = doc["providers"]
    assert entries
    assert all(entry["enabled"] is False for entry in entries)
    for entry in entries:
        base = entry["base_url"]
        assert base.startswith("https://") or base.startswith("http://127.0.0.1")
        if base.startswith("https://"):
            assert base.endswith(".invalid"), base
        auth = entry.get("auth") or {}
        assert "token_file" not in auth
        assert "token_env" in auth or auth.get("type") == "none"
    assert "EXAMPLE_PROVIDER_TOKEN" in text
    assert re.search(r"sk-[A-Za-z0-9]{8,}|\bhf_[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9]{10,}", text) is None
    assert "G:\\\\" not in text and "C:\\\\" not in text
    # The example is the only committed provider config; the real one is git-ignored.
    gitignore = (CORE.parent / ".gitignore").read_text(encoding="utf-8")
    assert "data/" in gitignore
    for name in ("providers.json", "provider-cache.json"):
        assert name in (PACKAGE / PROVIDERS_MODULE).read_text(encoding="utf-8")


def test_core_has_no_third_party_vendor_names():
    """Core code, tests and fixture must not carry real third-party brand names."""
    forbidden = re.compile(
        "|".join([
            "NVID" + "IA", "Ge" + "Force", r"\bR" + r"TX\b", r"\bA" + r"MD\b",
            "Ry" + "zen", "Rad" + "eon", r"\bIn" + r"tel\b", r"\bOl" + r"lama\b",
            "ll" + "ama" + r"\.cpp", r"\bDo" + r"cker\b", "Un" + "sloth", r"\bQw" + r"en\b",
            "Ge" + "mma", "Deep" + "Seek", "gpt" + "-oss", "Hug" + "ging", "Open" + "AI",
            "Anthro" + "pic", "Micro" + "soft", r"\bWin" + r"dows\b", r"\bLi" + r"nux\b",
            "mac" + "OS", r"\bChr" + r"ome\b", r"\bFire" + r"fox\b", r"\bCUD" + r"A\b",
            r"\bGit" + r"Hub\b", r"\bSaf" + r"ari\b",
        ])
    )
    # Scans the shipped package and web assets (this guard file necessarily
    # names the tokens it forbids, so it is not part of its own scan).
    for path in _py_files(PACKAGE):
        text = path.read_text(encoding="utf-8")
        assert forbidden.search(text) is None, f"{path}: {forbidden.search(text).group(0)}"
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "console.css").read_text(encoding="utf-8")
    for name, text in (("index.html", index), ("app.js", app_js), ("console.css", css)):
        assert forbidden.search(text) is None, f"{name}: {forbidden.search(text).group(0)}"


def _strip_svg_namespace(text: str) -> str:
    return text.replace("http://www.w3.org/2000/svg", "")


def test_web_assets_make_no_external_requests():
    for path in WEB.iterdir():
        if not path.is_file():
            continue
        text = _strip_svg_namespace(path.read_text(encoding="utf-8"))
        assert not re.search(r"https?://", text), f"external URL in {path}"
        assert "XMLHttpRequest" not in text, path
        assert "WebSocket" not in text, path
        assert "sendBeacon" not in text, path
    js = (WEB / "app.js").read_text(encoding="utf-8")
    fetch_calls = re.findall(r"fetch\(([^,)]+)", js)
    assert fetch_calls and all(call.strip() == "path" for call in fetch_calls), fetch_calls
    assert re.findall(r'api\("(/api/[a-z-]+)', js)


def test_fixture_data_lives_in_one_module():
    for path in _py_files(PACKAGE):
        text = path.read_text(encoding="utf-8")
        if path.name != "sample_data.py":
            assert "SAMPLE_NOTICE =" not in text, path
            assert "MODELS = [" not in text, path
            assert "CHECK_RECORDS = {" not in text, path
    sample = (PACKAGE / "sample_data.py").read_text(encoding="utf-8")
    assert "SAMPLE DATA" in sample
    assert "MODELS = [" in sample
    assert "CHECK_RECORDS = {" in sample


def test_web_ui_states_data_source_on_every_screen():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    routes = (
        "check", "need", "models", "check-record", "install", "deployment", "home",
        "chat", "documents", "benchmark", "acceptance", "settings",
    )
    for route in routes:
        assert f'data-screen="{route}"' in index, route
    for banner in ("bannerCheck", "bannerNeed", "bannerModels", "bannerRecord",
                   "bannerInstall", "bannerDeployment", "bannerHome",
                   "bannerChat", "bannerDocs", "bannerBench", "bannerAccept",
                   "bannerSettings"):
        assert f'id="{banner}"' in index, banner
    assert 'id="sourceChip"' in index
    assert 'id="runtimeChip"' in index
    assert 'id="installVerify"' in index and 'id="fileInput"' in index
    assert 'id="remoteCatalogCard"' in index
    assert 'id="refreshProviders"' in index and 'id="refreshAllProviders"' in index
    assert 'id="providersList"' in index and 'id="providersStatus"' in index
    assert 'data-route="settings"' in index
    assert "SAMPLE DATA" not in index  # banners are filled from the live payload
    for note in ("chatRuntimeNote", "docsRuntimeNote", "benchRuntimeNote", "acceptRuntimeNote"):
        assert f'id="{note}"' in index, note
    js = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in ('"/api/needs"', '"/api/catalog?', '"/api/check-record?', '"/api/install?',
                   '"/api/deployment?', '"/api/feed?"', '"/api/runtime"', '"/api/chat',
                   '"/api/documents', '"/api/benchmark', '"/api/acceptance',
                   '"/api/providers"', '"/api/providers/refresh"'):
        assert needle in js, needle
    for label in ("SYNTHETIC FIXTURE", "REAL LOCAL DATA", "LIVE PROBE", "STATIC OPTIONS",
                  "No runtime configured", "REMOTE CATALOG", "LIVE CATALOG", "NOT FETCHED",
                  "AUTH FAILED", "REDIRECT REFUSED", "Remote catalogs"):
        assert label in js or label in index, label


def test_web_ui_keeps_docs_answer_summary_after_readiness_refresh():
    """The Documents result hint must survive the updateDocsAskState() call in finally."""
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'const resultHint = $("docsAskHint").textContent;' in js
    assert 'if (resultHint) $("docsAskHint").textContent = resultHint;' in js


def test_no_conflicting_console_data_in_data_dir_is_required():
    """The console must not ship a committed data directory."""
    data = CORE.parent / "data"
    if data.exists():
        assert (CORE.parent / ".gitignore").read_text(encoding="utf-8").find("data/") >= 0


def test_cli_host_bind_is_an_explicit_container_opt_in():
    """The server stays loopback-only unless 0.0.0.0 is chosen explicitly."""
    from tico_console.__main__ import main

    source = (PACKAGE / "__main__.py").read_text(encoding="utf-8")
    assert 'choices=(HOST, "0.0.0.0")' in source
    assert "create_server(port=args.port, host=args.host" in source
    with pytest.raises(SystemExit) as caught:
        main(["--host", "not-a-bind-address"])
    assert caught.value.code == 2


def test_web_ui_has_container_scope_copy():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "console.css").read_text(encoding="utf-8")
    assert 'id="scopeBanner"' in index
    assert "CONTAINER SCOPE" in js
    assert "container view" in js
    assert "probe_scope" in js
    assert ".scope-banner" in css


def test_core_has_no_placeholder_runtime_names():
    """The placeholder runtime names are gone from shipped code and web assets."""
    placeholder = re.compile("runes" + "tone|contain" + "erkit", re.IGNORECASE)
    for path in _py_files(PACKAGE):
        text = path.read_text(encoding="utf-8")
        assert placeholder.search(text) is None, f"{path}: {placeholder.search(text).group(0)}"
    for name in ("index.html", "app.js", "console.css"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert placeholder.search(text) is None, f"{name}: {placeholder.search(text).group(0)}"


def test_web_ui_has_runtime_detection_copy():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "Runtime detection is not configured in this build" in js
    assert "console/data/runtime.json" in js
    assert "runtime_detection" in js
    assert "Runtime detection" in js
    assert "runtimeDetectionText" in js


def test_web_ui_sidebar_version_comes_from_health():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert 'id="sideMode">reading data source…' in index
    assert 'api("/api/health")' in js
    assert "appVersion" in js
    assert "version unknown" in js
    assert 'v0.5 ·' not in js
    assert "v0.5 ·" not in index
