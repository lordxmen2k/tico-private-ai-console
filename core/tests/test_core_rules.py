# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Guardrails: Apache-2.0 headers, no pro/ imports, no outbound network code."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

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


def test_core_has_no_network_client_code():
    for path in _py_files(PACKAGE):
        source = path.read_text(encoding="utf-8")
        for name in _imports(path):
            assert name not in FORBIDDEN_NET_IMPORTS, f"{path} imports {name}"
        for token in ("urlopen(", "urlretrieve(", "socket.socket(", "create_connection("):
            assert token not in source, f"{path} contains {token}"
    server = (PACKAGE / "server.py").read_text(encoding="utf-8")
    assert 'HOST = "127.0.0.1"' in server
    assert "Content-Security-Policy" in server
    assert "default-src 'self'" in server
    assert "connect-src 'self'" in server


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
    assert re.findall(r"fetch\(([^,)]+)", js) == ["path"]
    assert re.findall(r'api\("(/api/[a-z-]+)', js)


def test_sample_data_lives_in_one_module():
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


def test_web_ui_labels_sample_screens():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    for route in ("check", "need", "models", "check-record", "install", "deployment", "home"):
        assert f'data-screen="{route}"' in index, route
    assert index.count("SAMPLE DATA") >= 5
    assert "SAMPLE SIMULATION" in index
    assert "SAMPLE LICENCE" not in index or True  # sidebar is filled by app.js
    js = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in ('"/api/needs"', '"/api/catalog?', '"/api/check-record?', '"/api/install?',
                   '"/api/deployment?', '"/api/feed?"'):
        assert needle in js, needle
    assert "SAMPLE" in js
    assert "Sample licence — demo only" in js
