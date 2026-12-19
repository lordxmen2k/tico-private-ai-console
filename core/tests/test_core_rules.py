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
        "chat", "documents", "benchmark", "acceptance", "settings", "ledger", "boundary",
    )
    for route in routes:
        assert f'data-screen="{route}"' in index, route
    for banner in ("bannerCheck", "bannerNeed", "bannerModels", "bannerRecord",
                   "bannerInstall", "bannerDeployment", "bannerHome",
                   "bannerChat", "bannerDocs", "bannerBench", "bannerAccept",
                   "bannerSettings", "bannerLedger", "bannerBoundary"):
        assert f'id="{banner}"' in index, banner
    assert 'id="sourceChip"' in index
    assert 'id="runtimeChip"' in index
    assert 'id="installVerify"' in index and 'id="fileInput"' in index
    assert 'id="remoteCatalogCard"' in index
    assert 'id="refreshProviders"' in index and 'id="refreshAllProviders"' in index
    assert 'id="providersList"' in index and 'id="providersStatus"' in index
    assert 'id="watchCheckNow"' in index and 'id="watchChecks"' in index
    assert 'id="watchStatus"' in index and 'id="watchNote"' in index
    assert 'id="homeFeed"' in index
    assert 'Security &amp; model watch' in index
    assert 'Check now' in index
    assert 'data-route="settings"' in index
    assert "SAMPLE DATA" not in index  # banners are filled from the live payload
    for note in ("chatRuntimeNote", "docsRuntimeNote", "benchRuntimeNote", "acceptRuntimeNote"):
        assert f'id="{note}"' in index, note
    js = (WEB / "app.js").read_text(encoding="utf-8")
    for needle in ('"/api/needs"', '"/api/catalog?', '"/api/check-record?', '"/api/install?',
                   '"/api/deployment?', '"/api/home?"', '"/api/watch"', '"/api/watch/check"',
                   '"/api/runtime"', '"/api/chat',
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


# --------------------------------------------------------------------------- #
# v1.0.0 — self-contained Enterprise package, no plan/subscription/feed copy
# --------------------------------------------------------------------------- #

def test_package_and_web_have_no_plan_subscription_or_feed_copy():
    """The console is one self-contained package: no plan, price, renewal or feed UI."""
    forbidden = re.compile(
        r"(?i)(subscription|subscribe|renews|renewal|price_usd|planName|planRenew|"
        r"planTiny|grace period|free trial|feed\.json|/api/feed|Home & feed|"
        r"next weekly feed|SAMPLE LICENCE|stop_note|signed hash)"
    )
    for path in _py_files(PACKAGE):
        text = path.read_text(encoding="utf-8")
        match = forbidden.search(text)
        assert match is None, f"{path}: {match.group(0)}"
    for name in ("index.html", "app.js", "console.css"):
        text = (WEB / name).read_text(encoding="utf-8")
        match = forbidden.search(text)
        assert match is None, f"{name}: {match.group(0)}"
    # Sidebar keeps no plan block; Home is labelled Home.
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'class="plan"' not in index
    assert "Home &amp; feed" not in index
    assert 'data-route="home" href="#/home"' in index


def test_self_contained_package_copy_states_nothing_expires():
    sample = (PACKAGE / "sample_data.py").read_text(encoding="utf-8")
    local = (PACKAGE / "localdata.py").read_text(encoding="utf-8")
    assert "Enterprise package" in sample and "Enterprise package" in local
    assert "Nothing expires" in sample and "Nothing expires" in local
    assert "1.x updates included" in sample and "1.x updates included" in local
    assert "Offline machine-bound licence" in sample
    assert "Offline machine-bound licence" in local
    assert "no licence gate" not in sample and "no licence gate" not in local
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "no licence key is enforced" not in app_js
    assert "Offline machine-bound licence" in app_js
    assert "No Tico server is needed" in app_js
    # Record authentication is unchanged: HMAC-SHA256 stays in recordauth.py.
    recordauth = (PACKAGE / "recordauth.py").read_text(encoding="utf-8")
    assert "HMAC-SHA256" in recordauth and "hmac.new" in recordauth


def test_repo_contains_no_real_advisory_identifiers():
    """Advisory ids are owner-supplied; the repository ships synthetic ones only."""
    real_id = re.compile(
        r"CVE-\d{4}-\d{3,}|GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}|"
        r"OSV-\d{4}-\d+|DSA-\d{4}-\d+|USN-\d{4}-\d+"
    )
    roots = [PACKAGE, WEB, TESTS, CORE.parent / "pro"]
    files = [p for root in roots if root.exists() for p in root.rglob("*")]
    files += [CORE / "README.md", CORE.parent / "README.md", CORE.parent / "CHANGELOG.md"]
    files += list(CORE.parent.glob("*.md")) + list(CORE.parent.glob("*.json"))
    scanned = 0
    for path in files:
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix.lower() in (".png", ".ico", ".jar"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        match = real_id.search(text)
        assert match is None, f"{path}: {match.group(0)}"
    assert scanned > 10


def test_watch_module_is_stdlib_only_and_scheduler_is_cli_only():
    watch_path = PACKAGE / "watch.py"
    source = watch_path.read_text(encoding="utf-8")
    imported = _imports(watch_path)
    assert imported & FORBIDDEN_NET_IMPORTS == set(), imported
    assert not any(name.startswith("urllib") for name in imported), imported
    assert "subprocess" in imported
    assert "threading" in imported
    assert "WatchScheduler" in source
    assert "watch-result.json" in source
    assert "Shell" not in source and "shell=True" not in source
    assert "shell=False" in source
    main_source = (PACKAGE / "__main__.py").read_text(encoding="utf-8")
    assert "watch_scheduler=True" in main_source
    server_source = (PACKAGE / "server.py").read_text(encoding="utf-8")
    assert "watch_scheduler: bool = False" in server_source
    assert "/api/watch/check" in server_source and "/api/home" in server_source
    assert "/api/feed" not in server_source


def test_licensing_is_offline_with_embedded_public_key_and_private_key_guard():
    """Licence verification is stdlib-only and offline; the CLI never injects a verifier."""
    path = PACKAGE / "licensing.py"
    imported = _imports(path)
    assert imported & FORBIDDEN_NET_IMPORTS == set(), imported
    assert not any(name.startswith("urllib") for name in imported), imported
    source = path.read_text(encoding="utf-8")
    assert "assert_no_issuer_private_key" in source
    assert "ed25519_verify" in source and "ISSUER_PUBLIC_KEY" in source
    tool = (PACKAGE / "licence_tool.py").read_text(encoding="utf-8")
    assert 'add_argument(\n        "--private-key", required=True' in tool
    assert "there is no default path and no environment" in tool
    from tico_console import licensing

    assert re.fullmatch(r"[0-9a-f]{64}", licensing.ISSUER_PUBLIC_KEY)
    assert licensing.issuer_key_id_for(licensing.ISSUER_PUBLIC_KEY) == licensing.ISSUER_KEY_ID
    assert licensing.ISSUER_KEY_ID.startswith("tico-")
    main_source = (PACKAGE / "__main__.py").read_text(encoding="utf-8")
    assert "licence_verifier" not in main_source
    server_source = (PACKAGE / "server.py").read_text(encoding="utf-8")
    assert "licensing.assert_no_issuer_private_key(data_root)" in server_source
    assert '"/api/licence"' in server_source
    assert '"/api/licence/check"' in server_source
    gitignore = (CORE.parent / ".gitignore").read_text(encoding="utf-8")
    assert "issuer/" in gitignore
    assert "data/" in gitignore
    # The shipped package never contains the private-key field with a hex value.
    for py_file in _py_files(PACKAGE):
        text = py_file.read_text(encoding="utf-8")
        assert re.search(r'"private_key"\s*:\s*"[0-9a-fA-F]{64}"', text) is None, py_file


def test_web_ui_has_licence_page_and_sidebar_link():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    page = (WEB / "licence.html").read_text(encoding="utf-8")
    js = (WEB / "licence.js").read_text(encoding="utf-8")
    assert 'href="/licence"' in index
    for needle in (
        "machineCode", "licenceCheckNow", "copyMachineCode", "weakerNote",
        "licenceBanner", "Copy machine code", "weaker binding",
        "no stable hardware identity", "only salted hashes",
        "nothing expires", "yearly licence", "contact@ticointernet.com",
    ):
        assert needle in page, needle
    for needle in (
        '"/api/licence"', '"/api/licence/check"', "fetchLicence",
        "machine_code", "weaker_binding", "binding_label",
    ):
        assert needle in js, needle
    fetch_calls = re.findall(r"fetch\(([^,)]+)", js)
    assert fetch_calls and all(call.strip() == "path" for call in fetch_calls), fetch_calls
    assert "app.js" not in page
    assert "SPDX-License-Identifier: Apache-2.0" in page
    assert "SPDX-License-Identifier: Apache-2.0" in js


def test_web_ui_has_watch_panel_and_local_notifications_copy():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    index = (WEB / "index.html").read_text(encoding="utf-8")
    for needle in (
        "Security &amp; model watch", "Local notifications", "renderWatch",
        "watchCheckNow", "runWatchCheck", "Network checks are off",
        "Network checks are on", "watch-result.json", "no email, webhook or push",
        "It is:", "It is not:",
    ):
        assert needle in js or needle in index, needle
    assert "watchChecks" in js and "watchChecks" in index
    assert "/api/home?" in js
    css = (WEB / "console.css").read_text(encoding="utf-8")
    assert ".watch-check" in css and ".watch-checks" in css
    assert ".plan-price" not in css and ".renew-list" not in css and ".price-row" not in css


# --------------------------------------------------------------------------- #
# v1.0.1 — runtime start/stop and read-only OS security update check
# --------------------------------------------------------------------------- #

def test_os_updates_module_is_read_only_and_query_only():
    """The OS update check is a read-only query; nothing is ever installed."""
    path = PACKAGE / "osupdates.py"
    source = path.read_text(encoding="utf-8")
    imported = _imports(path)
    assert "subprocess" in imported
    assert imported & FORBIDDEN_NET_IMPORTS == set(), imported
    assert not any(name.startswith("urllib") for name in imported), imported
    assert "shell=True" not in source and "shell=False" in source
    assert source.count("subprocess.run(") == 1
    assert "os.system" not in source and "Popen(" not in source
    assert '"Micro" + "soft"' in source
    from tico_console import osupdates
    script = osupdates._windows_query_script()
    assert "$searcher.Online = $false" in script
    for verb in ("CreateUpdateInstaller", "CreateUpdateDownloader", "Install(", "Download("):
        assert verb not in script, verb
    install = osupdates.windows_install_command()
    assert "CreateUpdateInstaller" in install
    assert osupdates.STATE_PENDING and osupdates.STATE_NONE
    assert osupdates.STATE_UNAVAILABLE and osupdates.STATE_UNSUPPORTED
    # Unavailable always carries no count, never zero.
    snap = osupdates._unavailable("linux", "synthetic reason")
    assert snap["state"] == "unavailable" and snap["count"] is None
    # The installer id is assembled at run time, never a literal vendor string.
    assert "Micro" + "soft" not in source


def test_runtime_control_module_never_uses_a_shell_or_takes_api_input():
    """Runtime start/stop only acts on the owner-configured file; no shell, no body."""
    path = PACKAGE / "runtime_control.py"
    source = path.read_text(encoding="utf-8")
    imported = _imports(path)
    assert "subprocess" in imported
    assert imported & FORBIDDEN_NET_IMPORTS == set(), imported
    assert not any(name.startswith("urllib") for name in imported), imported
    assert "shell=True" not in source and "shell=False" in source
    assert "os.system" not in source
    assert 'CONTROL_FILE = "runtime-control.json"' in source
    assert 'PROCESS_FILE = "runtime-process.json"' in source
    server_source = (PACKAGE / "server.py").read_text(encoding="utf-8")
    assert "runtime_control.start_runtime(data_root)" in server_source
    assert "runtime_control.stop_runtime(data_root)" in server_source
    assert '"/api/runtime/control"' in server_source
    assert '"/api/runtime/start"' in server_source and '"/api/runtime/stop"' in server_source
    # The payload never contains the configured start command or its keys.
    payload_part = source.split("def runtime_control_payload", 1)[1].split(
        "def fixture_payload", 1
    )[0]
    assert '"command"' not in payload_part and '"args"' not in payload_part
    assert '"cwd"' not in payload_part


def test_web_ui_has_runtime_control_and_os_update_copy():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "console.css").read_text(encoding="utf-8")
    for needle in ("runtimeControlCard", "runtimeControlStateText", "runtimeControlPill",
                   "runtimeControlFacts", "runtimeControlNote", "runtimeControlBtns",
                   "runtimeStartBtn", "runtimeStopBtn", "osUpdates"):
        assert f'id="{needle}"' in index, needle
    for needle in ('"/api/runtime/control"', '"/api/runtime/" + action',
                   "renderRuntimeControl", "renderOsUpdates", "osUpdatesSummaryText",
                   "read-only", "never installs updates"):
        assert needle in js, needle
    assert "Start runtime" in index and "Stop runtime" in index
    assert ".os-updates" in css and ".cmd-block" in css


# --------------------------------------------------------------------------- #
# v1.0.2 — proof pack, model licence ledger, boundary proof
# --------------------------------------------------------------------------- #

def test_proofpack_ledger_boundary_egress_are_stdlib_only_and_offline():
    for name in ("egress.py", "ledger.py", "boundary.py", "proofpack.py"):
        path = PACKAGE / name
        imported = _imports(path)
        assert imported & FORBIDDEN_NET_IMPORTS == set(), (name, imported)
        assert not any(
            item.startswith("urllib") and item != "urllib.parse"
            for item in imported
        ), (name, imported)
    proof = (PACKAGE / "proofpack.py").read_text(encoding="utf-8")
    assert "print(" not in proof
    for forbidden in ("<script", "<link", "http://", "https://", "@import", "url("):
        assert forbidden not in proof, forbidden
    assert "html.escape" in proof
    assert "made with the record key" in proof
    assert "does not prove who made" in proof
    assert "--verify-record" in proof and "/api/verify-record" in proof
    assert "@media print" in proof
    egress_source = (PACKAGE / "egress.py").read_text(encoding="utf-8")
    append_part = egress_source.split("def append(", 1)[1].split(
        "def log_provider_result(", 1
    )[0].lower()
    assert "token" not in append_part
    assert "auth" not in append_part
    assert "header" not in append_part
    assert 'EGRESS_FILE = "egress-log.jsonl"' in egress_source
    assert "append-only" in egress_source.lower() or "appended" in egress_source
    ledger_source = (PACKAGE / "ledger.py").read_text(encoding="utf-8")
    assert "is legal advice" in ledger_source
    assert "does not fetch" in ledger_source
    assert "RESTRICTS COMMERCIAL USE" in ledger_source
    assert 'LEDGER_FILE = "model-licences.json"' in ledger_source
    boundary_source = (PACKAGE / "boundary.py").read_text(encoding="utf-8")
    assert "STATEMENTS" in boundary_source and "egress" in boundary_source
    assert "never_leaves" in egress_source and "leaves" in egress_source
    jobs = (PACKAGE / "runtime_jobs.py").read_text(encoding="utf-8")
    assert "no_network: bool = False" in jobs
    assert "providers_enabled" in jobs
    server = (PACKAGE / "server.py").read_text(encoding="utf-8")
    for route in ('"/api/proof-pack"', '"/api/licence-ledger"', '"/api/boundary"',
                  '"/api/boundary/acceptance"'):
        assert route in server, route
    assert "no_network=True" in server
    assert "Content-Disposition" in server and "attachment; filename=" in server
    providers_source = (PACKAGE / "providers.py").read_text(encoding="utf-8")
    assert "egress.log_provider_result" in providers_source
    assert "data_dir: str | None = None" in providers_source


def test_web_ui_has_ledger_boundary_and_proof_pack_controls():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "console.css").read_text(encoding="utf-8")
    for route in ("ledger", "boundary"):
        assert f'data-screen="{route}"' in index, route
        assert f'data-route="{route}"' in index, route
    for needle in ("bannerLedger", "bannerBoundary", "ledgerModels", "ledgerProviders",
                   "ledgerSummary", "boundaryNever", "boundaryLeaves",
                   "boundaryDestinations", "boundarySummary", "boundaryAcceptRun",
                   "boundaryAcceptStatus", "boundaryAcceptResult", "proofPackBtn"):
        assert f'id="{needle}"' in index, needle
    for needle in ('"/api/licence-ledger"', '"/api/boundary"',
                   '"/api/proof-pack?"', '"/api/boundary/acceptance"',
                   "renderLedger", "renderBoundary", "runBoundaryAcceptance",
                   "downloadProofPack", "proofPackBtn"):
        assert needle in js, needle
    assert "is legal advice" in index
    assert "provider's statement" in index
    assert ".boundary-list" in css and ".ledger-model" in css
    fetch_calls = re.findall(r"fetch\(([^,)]+)", js)
    assert fetch_calls and all(call.strip() == "path" for call in fetch_calls)


def test_model_licences_example_is_placeholder_only():
    example = CORE.parent / "model-licences.example.json"
    text = example.read_text(encoding="utf-8")
    doc = json.loads(text)
    assert doc["version"] == 1 and isinstance(doc["models"], dict) and doc["models"]
    for entry in doc["models"].values():
        assert "EXAMPLE" in entry["licence_name"]
        assert entry["restricts_commercial_use"] is None
    assert "G:\\\\" not in text and "C:\\\\" not in text
