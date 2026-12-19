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
    assert re.findall(r"fetch\(([^,)]+)", js) == ["path"]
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
    for route in ("check", "need", "models", "check-record", "install", "deployment", "home"):
        assert f'data-screen="{route}"' in index, route
    for banner in ("bannerCheck", "bannerNeed", "bannerModels", "bannerRecord",
                   "bannerInstall", "bannerDeployment", "bannerHome"):
        assert f'id="{banner}"' in index, banner
    assert 'id="sourceChip"' in index
    assert 'id="installVerify"' in index and 'id="fileInput"' in index
    assert "SAMPLE DATA" not in index  # banners are filled from the live payload
    js = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in ('"/api/needs"', '"/api/catalog?', '"/api/check-record?', '"/api/install?',
                   '"/api/deployment?', '"/api/feed?"'):
        assert needle in js, needle
    for label in ("SYNTHETIC FIXTURE", "REAL LOCAL DATA", "LIVE PROBE", "STATIC OPTIONS"):
        assert label in js, label


def test_no_conflicting_console_data_in_data_dir_is_required():
    """The console must not ship a committed data directory."""
    data = CORE.parent / "data"
    if data.exists():
        assert (CORE.parent / ".gitignore").read_text(encoding="utf-8").find("data/") >= 0
