# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.providers — owner-configured model providers and live catalogs.

Providers exist only in the git-ignored ``console/data/providers.json``. The
shipped code defines no provider, and every provider is disabled unless the
owner sets ``"enabled": true``, so a fresh installation makes no outbound
request.

Remote catalogs are read-only ``GET`` requests over HTTPS only (short timeout,
proxies disabled, redirects refused) and are cached in
``console/data/provider-cache.json`` with the fetch time. A failed refresh
keeps the last good list. Bearer tokens are read at request time from the
configured environment variable or file, sent only to the provider host as an
``Authorization: Bearer`` header, and are never returned, logged, cached or
included in error messages. Local runtime model lists come from
``console/data/catalogue.json`` and are not fetched here.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, egress

PROVIDERS_FILE = "providers.json"
CACHE_FILE = "provider-cache.json"
KINDS = ("remote_catalog", "local_runtime")
AUTH_TYPES = ("none", "bearer")
DEFAULT_MODELS_PATH = "/v1/models"
DEFAULT_TIMEOUT_S = 6.0
MIN_TIMEOUT_S = 1.0
MAX_TIMEOUT_S = 20.0
MAX_PROVIDERS_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_MODELS = 200
REDACTED = "[redacted]"
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")

PROVIDER_NOTICE = (
    "Providers are configured in console/data/providers.json (git-ignored). "
    "Every provider is disabled by default; no request is made until an owner "
    "enables one. Bearer tokens are read at request time from the configured "
    "environment variable or file and are never shown."
)
LOCAL_RUNTIME_MESSAGE = (
    "Local runtime — the local model list comes from console/data/catalogue.json; "
    "no network request is made for this provider."
)


class ProviderConfigError(ValueError):
    """A provider entry cannot be used for a request."""


class _RedirectRefused(Exception):
    """Raised by the opener when a provider answers with a redirect."""


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise _RedirectRefused()


def _opener():
    # ProxyHandler({}) disables every proxy so a bearer token can only reach
    # the configured provider host; redirects are refused for the same reason.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _RefuseRedirect())


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

def _now_iso(now=None) -> str:
    if now is None:
        moment = datetime.datetime.now().astimezone()
    elif isinstance(now, str):
        return now
    else:
        moment = now if now.tzinfo is not None else now.astimezone()
    return moment.isoformat(timespec="seconds")


def _age_text(stamp, now=None) -> str | None:
    if not stamp:
        return None
    try:
        moment = datetime.datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
    if now is None:
        current = datetime.datetime.now().astimezone()
    elif isinstance(now, str):
        try:
            current = datetime.datetime.fromisoformat(now)
        except ValueError:
            current = datetime.datetime.now().astimezone()
    else:
        current = now if now.tzinfo is not None else now.astimezone()
    if current.tzinfo is None:
        current = current.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
    seconds = max(0, int((current - moment).total_seconds()))
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"


def redact(text, token=None) -> str:
    """Remove any bearer token from a message before it is shown or stored."""
    out = str(text or "")
    if token:
        out = out.replace(str(token), REDACTED)
    out = _BEARER_RE.sub(r"\1" + REDACTED, out)
    return out


# --------------------------------------------------------------------------- #
# Provider configuration (console/data/providers.json)
# --------------------------------------------------------------------------- #

def _check_base_url(value, kind):
    if value is None or (isinstance(value, str) and not value.strip()):
        if kind == "local_runtime":
            return "", None
        return None, "base_url is required for a remote_catalog provider"
    if not isinstance(value, str):
        return None, "base_url must be a string"
    url = value.strip().rstrip("/")
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None, "base_url is not a valid URL"
    if "@" in parts.netloc or parts.username or parts.password:
        return None, "base_url must not contain user information"
    if parts.query or parts.fragment:
        return None, "base_url must not contain a query or fragment"
    if not parts.hostname:
        return None, "base_url needs a host name"
    try:
        _ = parts.port
    except ValueError:
        return None, "base_url has an invalid port"
    if kind == "remote_catalog":
        if parts.scheme != "https":
            return None, "remote_catalog base_url must use https://"
    else:
        if parts.scheme not in ("http", "https"):
            return None, "base_url must use http:// or https://"
        if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "::1", "localhost"):
            return None, "a local_runtime base_url must be a loopback address"
    return url, None


def _check_models_path(value):
    if value is None:
        return DEFAULT_MODELS_PATH, None
    if not isinstance(value, str) or not value.strip():
        return None, "models_path must be a non-empty string"
    path = value.strip()
    if not path.startswith("/") or path.startswith("//"):
        return None, "models_path must start with a single /"
    if "://" in path or any(ch in path for ch in ("\r", "\n", "\x00", "\\")):
        return None, "models_path must stay on the provider host"
    return path, None


def _check_auth(raw_auth, data_dir):
    if raw_auth is None:
        return {"type": "none", "token_env": None, "token_file": None}, None
    if not isinstance(raw_auth, dict):
        return None, "auth must be an object"
    auth_type = raw_auth.get("type", "none")
    if not isinstance(auth_type, str) or auth_type.strip().lower() not in AUTH_TYPES:
        return None, "auth.type must be 'none' or 'bearer'"
    auth_type = auth_type.strip().lower()
    if auth_type == "none":
        return {"type": "none", "token_env": None, "token_file": None}, None

    env_name = None
    raw_env = raw_auth.get("token_env")
    if raw_env is not None:
        if not isinstance(raw_env, str) or not raw_env.strip():
            return None, "auth.token_env must be a non-empty environment variable name"
        env_name = raw_env.strip()
        if any(ch in env_name for ch in ("=", " ", "\t", "\r", "\n", "\x00")):
            return None, "auth.token_env must be an environment variable name"

    file_path = None
    raw_file = raw_auth.get("token_file")
    if raw_file is not None:
        if not isinstance(raw_file, str) or not raw_file.strip():
            return None, "auth.token_file must be a non-empty file path"
        expanded = os.path.expanduser(raw_file.strip())
        if not os.path.isabs(expanded):
            expanded = os.path.join(data_dir or "", expanded)
        file_path = os.path.abspath(expanded)

    if not env_name and not file_path:
        return None, "bearer auth needs token_env or token_file"
    return {"type": "bearer", "token_env": env_name, "token_file": file_path}, None


def _parse_provider(raw, index, data_dir):
    if not isinstance(raw, dict):
        return None, f"entry {index}: must be an object"
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None, f"entry {index}: needs a label"
    label = " ".join(label.split())

    kind = raw.get("kind")
    if not isinstance(kind, str) or kind.strip() not in KINDS:
        return None, f"{label}: kind must be one of {', '.join(KINDS)}"
    kind = kind.strip()

    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        return None, f"{label}: enabled must be true or false"

    base_url, problem = _check_base_url(raw.get("base_url"), kind)
    if problem:
        return None, f"{label}: {problem}"

    models_path = None
    timeout_s = DEFAULT_TIMEOUT_S
    if kind == "remote_catalog":
        models_path, problem = _check_models_path(raw.get("models_path"))
        if problem:
            return None, f"{label}: {problem}"
        raw_timeout = raw.get("timeout_s", DEFAULT_TIMEOUT_S)
        if (isinstance(raw_timeout, bool)
                or not isinstance(raw_timeout, (int, float))
                or not math.isfinite(raw_timeout)
                or not (MIN_TIMEOUT_S <= float(raw_timeout) <= MAX_TIMEOUT_S)):
            return None, (
                f"{label}: timeout_s must be a number between "
                f"{MIN_TIMEOUT_S:g} and {MAX_TIMEOUT_S:g}"
            )
        timeout_s = float(raw_timeout)

    auth, problem = _check_auth(raw.get("auth"), data_dir)
    if problem:
        return None, f"{label}: {problem}"

    return {
        "label": label,
        "kind": kind,
        "base_url": base_url,
        "models_path": models_path,
        "timeout_s": timeout_s,
        "auth": auth,
        "enabled": enabled,
    }, None


def load_providers(data_dir: str | None) -> tuple[list[dict], dict]:
    """Read console/data/providers.json; never raises.

    Returns ``(providers, info)`` where info carries ``present``, a file-level
    ``error`` and per-entry ``errors``. Invalid entries are skipped so one bad
    entry cannot break the Models page. No provider exists unless it is in
    this file and valid.
    """
    info = {"present": False, "error": None, "errors": []}
    if not data_dir:
        return [], info
    path = os.path.join(data_dir, PROVIDERS_FILE)
    if not os.path.isfile(path):
        return [], info
    info["present"] = True
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_PROVIDERS_BYTES + 1)
    except OSError:
        info["error"] = f"{PROVIDERS_FILE} could not be read"
        return [], info
    if len(raw) > MAX_PROVIDERS_BYTES:
        info["error"] = f"{PROVIDERS_FILE} is too large"
        return [], info
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        info["error"] = f"{PROVIDERS_FILE} is not valid UTF-8"
        return [], info
    if not text.strip():
        info["error"] = f"{PROVIDERS_FILE} is empty"
        return [], info
    try:
        doc = json.loads(text)
    except ValueError:
        info["error"] = f"{PROVIDERS_FILE} is not valid JSON"
        return [], info
    if isinstance(doc, dict):
        entries = doc.get("providers")
    elif isinstance(doc, list):
        entries = doc
    else:
        entries = None
    if not isinstance(entries, list):
        info["error"] = f"{PROVIDERS_FILE} needs a providers list"
        return [], info

    providers: list[dict] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        provider, error = _parse_provider(entry, index, data_dir)
        if error:
            info["errors"].append(error)
            continue
        if provider["label"] in seen:
            info["errors"].append(f"{provider['label']}: duplicate label ignored")
            continue
        seen.add(provider["label"])
        providers.append(provider)
    return providers, info


# --------------------------------------------------------------------------- #
# Token handling (never exposed)
# --------------------------------------------------------------------------- #

def resolve_token(provider: dict) -> tuple[str | None, str, str | None]:
    """Return ``(token, source, error)``. Callers must not log or return the token."""
    auth = provider.get("auth") or {}
    if auth.get("type") != "bearer":
        return None, "none", None
    env_name = auth.get("token_env")
    if env_name:
        value = (os.environ.get(env_name) or "").strip()
        if not value:
            return None, f"env:{env_name}", (
                f"Token environment variable {env_name} is not set or empty."
            )
        return value, f"env:{env_name}", None
    path = auth.get("token_file")
    if path:
        if not os.path.isfile(path):
            return None, "file", f"Token file not found: {path}"
        try:
            with open(path, encoding="utf-8-sig") as handle:
                raw = handle.read(8192)
        except (OSError, UnicodeDecodeError):
            return None, "file", f"Token file could not be read: {path}"
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        value = lines[0] if lines else ""
        if not value:
            return None, "file", f"Token file is empty: {path}"
        return value, "file", None
    return None, "none", "Bearer auth is configured but no token_env or token_file is set."


def token_status(provider: dict) -> dict:
    """Describe whether a token is configured without returning its value."""
    auth = provider.get("auth") or {}
    if auth.get("type") != "bearer":
        return {
            "required": False,
            "configured": True,
            "source": "none",
            "token_env": None,
            "token_file": None,
            "message": "No authentication configured (auth.type: none).",
        }
    token, source, error = resolve_token(provider)
    configured = token is not None
    del token
    if configured:
        if source.startswith("env:"):
            message = f"Bearer token configured from environment variable {auth.get('token_env')}."
        else:
            message = f"Bearer token configured from file {auth.get('token_file')}."
    else:
        message = redact(error or "Token is not configured.")
    return {
        "required": True,
        "configured": configured,
        "source": source,
        "token_env": auth.get("token_env"),
        "token_file": auth.get("token_file"),
        "message": message,
    }


# --------------------------------------------------------------------------- #
# Remote catalog fetch (read-only, HTTPS only, no redirects, no proxies)
# --------------------------------------------------------------------------- #

def catalog_url(provider: dict) -> str:
    """Build the catalog URL and keep it on the configured provider host."""
    base = str(provider.get("base_url") or "").rstrip("/")
    path = str(provider.get("models_path") or DEFAULT_MODELS_PATH)
    url = base + path
    base_parts = urllib.parse.urlsplit(base)
    final_parts = urllib.parse.urlsplit(url)
    if final_parts.scheme != "https":
        raise ProviderConfigError("the catalog URL must use https://")
    if final_parts.username or final_parts.password:
        raise ProviderConfigError("the catalog URL must not contain user information")
    if final_parts.netloc != base_parts.netloc:
        raise ProviderConfigError("models_path must stay on the provider host")
    return url


def _extract_licence(item: dict):
    """Read a licence name from a catalog entry (top level or card metadata)."""
    sources = [item]
    for nested_key in ("cardData", "card_data", "metadata"):
        nested = item.get(nested_key)
        if isinstance(nested, dict):
            sources.append(nested)
    for source in sources:
        for key in ("license", "licence"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                for inner in ("name", "id", "label"):
                    text = value.get(inner)
                    if isinstance(text, str) and text.strip():
                        return text.strip()
            if isinstance(value, list):
                names = [str(part).strip() for part in value if isinstance(part, str) and part.strip()]
                if names:
                    return ", ".join(names)
    return None


def _extract_size_bytes(item: dict):
    """Read an approximate model size in bytes when the catalog provides one."""
    def as_size(value):
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
        if isinstance(value, float) and not isinstance(value, bool) and value > 0:
            return int(value)
        return None

    for key in ("size_bytes", "size", "usedStorage", "used_storage", "storage_size"):
        found = as_size(item.get(key))
        if found:
            return found
    safetensors = item.get("safetensors")
    if isinstance(safetensors, dict):
        found = as_size(safetensors.get("total"))
        if found:
            return found
    size = item.get("size")
    if isinstance(size, dict):
        found = as_size(size.get("bytes"))
        if found:
            return found
    return None


def _extract_date(item: dict, keys) -> str | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _extract_models(doc):
    if isinstance(doc, list):
        raw = doc
    elif isinstance(doc, dict):
        raw = None
        for key in ("models", "data", "items"):
            if isinstance(doc.get(key), list):
                raw = doc[key]
                break
        if raw is None:
            return None, "Provider returned malformed data — no models list in the JSON."
    else:
        return None, "Provider returned malformed data — JSON is not a model list."

    models: list[dict] = []
    for item in raw[:MAX_MODELS]:
        if not isinstance(item, dict):
            continue
        model_id = None
        for key in ("id", "modelId", "name"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                model_id = value.strip()
                break
        if not model_id:
            continue

        def as_int(value):
            return value if isinstance(value, int) and not isinstance(value, bool) else None

        gated = item.get("gated")
        size_bytes = _extract_size_bytes(item)
        models.append({
            "id": model_id,
            "name": model_id,
            "downloads": as_int(item.get("downloads")),
            "likes": as_int(item.get("likes")),
            "pipeline_tag": item.get("pipeline_tag") if isinstance(item.get("pipeline_tag"), str) else None,
            "private": item.get("private") if isinstance(item.get("private"), bool) else None,
            "gated": gated if isinstance(gated, (bool, str)) else None,
            "created_at": _extract_date(item, ("createdAt", "created_at")),
            "last_modified": _extract_date(item, ("lastModified", "last_modified")),
            "licence": _extract_licence(item),
            "size_bytes": size_bytes,
            "size_gb": round(size_bytes / (1024 ** 3), 2) if size_bytes else None,
        })
    if raw and not models:
        return None, "Provider returned malformed data — no usable model entries."
    return models, None


def provider_url(provider: dict, path: str) -> str:
    """Build a URL for one path on the configured provider host (HTTPS only)."""
    cleaned = None
    if isinstance(path, str):
        candidate = path.strip()
        if candidate and not any(ch in candidate for ch in ("\r", "\n", "\x00", "\\")):
            cleaned = candidate
    if cleaned is None or not cleaned.startswith("/") or cleaned.startswith("//"):
        raise ProviderConfigError("the request path must start with a single /")
    if "://" in cleaned or "?" in cleaned or "#" in cleaned:
        raise ProviderConfigError("the request path must stay on the provider host")
    base = str(provider.get("base_url") or "").rstrip("/")
    url = base + cleaned
    base_parts = urllib.parse.urlsplit(base)
    final_parts = urllib.parse.urlsplit(url)
    if final_parts.scheme != "https":
        raise ProviderConfigError("the provider URL must use https://")
    if final_parts.username or final_parts.password:
        raise ProviderConfigError("the provider URL must not contain user information")
    if final_parts.netloc != base_parts.netloc:
        raise ProviderConfigError("the request path must stay on the provider host")
    return url


def _http_error_result(code: int, token) -> dict:
    if code in (401, 403):
        status = "auth_error"
        message = f"Authentication failed (HTTP {code}) — the provider rejected the token."
    elif code == 429:
        status = "rate_limited"
        message = "Rate limited by the provider (HTTP 429) — try again later."
    elif 300 <= code < 400:
        status = "redirect"
        message = "The provider answered with a redirect — redirects are not followed."
    else:
        status = "http_error"
        message = f"The provider answered HTTP {code}."
    return {
        "ok": False,
        "status": status,
        "http_status": code,
        "models": [],
        "error": redact(message, token),
    }


def fetch_provider_catalog(provider: dict, *, opener=None, now=None,
                           data_dir: str | None = None,
                           purpose: str | None = None) -> dict:
    """Fetch one remote provider's catalog (read-only GET). Never raises.

    Returns ``{ok, status, http_status, models, error, fetched_at}``. Error
    messages are redacted; the token never appears in any return value. When
    ``data_dir`` is given, one entry is appended to the local egress log for
    the request attempt (see ``egress.py``) — never for a config or token
    refusal, because no request was attempted then.
    """
    if provider.get("kind") != "remote_catalog":
        return {
            "ok": False, "status": "config_error", "http_status": None,
            "models": [], "error": "This provider kind is not a remote catalog.",
        }
    token, _source, token_error = resolve_token(provider)
    if token_error:
        return {
            "ok": False, "status": "token_missing", "http_status": None,
            "models": [], "error": redact(token_error),
        }
    try:
        url = catalog_url(provider)
    except (ProviderConfigError, ValueError) as error:
        return {
            "ok": False, "status": "config_error", "http_status": None,
            "models": [], "error": redact(error),
        }
    timeout_s = float(provider.get("timeout_s") or DEFAULT_TIMEOUT_S)
    headers = {
        "Accept": "application/json",
        "User-Agent": f"TicoConsole/{__version__}",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers, method="GET")
    client = _opener() if opener is None else opener
    attempted = False

    def finish(result: dict) -> dict:
        if attempted:
            egress.log_provider_result(
                data_dir, provider, url, result,
                purpose=purpose or egress.PURPOSE_PROVIDER_CATALOG, now=now,
            )
        return result

    try:
        attempted = True
        response = client.open(request, timeout=timeout_s)
    except urllib.error.HTTPError as error:
        return finish(_http_error_result(int(getattr(error, "code", 0) or 0), token))
    except _RedirectRefused:
        return finish({
            "ok": False, "status": "redirect", "http_status": None,
            "models": [],
            "error": "The provider answered with a redirect — redirects are not followed.",
        })
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            return finish({
                "ok": False, "status": "timeout", "http_status": None,
                "models": [],
                "error": redact(f"Provider request timed out after {timeout_s:g} s.", token),
            })
        return finish({
            "ok": False, "status": "unreachable", "http_status": None,
            "models": [],
            "error": redact(f"Provider unreachable: {reason}", token),
        })
    except TimeoutError:
        return finish({
            "ok": False, "status": "timeout", "http_status": None,
            "models": [],
            "error": redact(f"Provider request timed out after {timeout_s:g} s.", token),
        })
    except OSError as error:
        return finish({
            "ok": False, "status": "unreachable", "http_status": None,
            "models": [],
            "error": redact(f"Provider unreachable: {error}", token),
        })

    try:
        status_code = int(getattr(response, "status", 200) or 200)
        body = response.read(MAX_RESPONSE_BYTES + 1)
    except Exception as error:  # noqa: BLE001 - network reads can fail in many ways
        return finish({
            "ok": False, "status": "unreachable", "http_status": None,
            "models": [],
            "error": redact(f"Provider unreachable: {error}", token),
        })
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - closing a failed response
                pass

    if status_code != 200:
        return finish(_http_error_result(status_code, token))
    if len(body) > MAX_RESPONSE_BYTES:
        return finish({
            "ok": False, "status": "malformed", "http_status": status_code,
            "models": [], "error": "Provider returned malformed data — response too large.",
        })
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return finish({
            "ok": False, "status": "malformed", "http_status": status_code,
            "models": [], "error": "Provider returned malformed data — not valid JSON.",
        })
    models, problem = _extract_models(doc)
    if problem:
        return finish({
            "ok": False, "status": "malformed", "http_status": status_code,
            "models": [], "error": problem,
        })
    return finish({
        "ok": True,
        "status": "ok",
        "http_status": status_code,
        "models": models,
        "error": None,
        "fetched_at": _now_iso(now),
    })


def fetch_provider_json(provider: dict, path: str, *, opener=None, now=None,
                        data_dir: str | None = None,
                        purpose: str | None = None) -> dict:
    """Fetch one JSON document from an enabled provider host (read-only GET).

    Uses the same safety rules as ``fetch_provider_catalog``: remote_catalog
    providers only, HTTPS only, proxies disabled, redirects refused, short
    timeout, response capped, token read at request time and redacted from
    every error. Never raises. Returns ``{ok, status, http_status, doc, error,
    fetched_at}``; a 404 is reported as ``status="not_found"``. When
    ``data_dir`` is given, one egress-log entry is appended for the attempt.
    """
    empty = {"ok": False, "status": "config_error", "http_status": None, "doc": None, "error": None}
    if provider.get("kind") != "remote_catalog":
        return {**empty, "error": "This provider kind is not a remote catalog."}
    token, _source, token_error = resolve_token(provider)
    if token_error:
        return {**empty, "status": "token_missing", "error": redact(token_error)}
    try:
        url = provider_url(provider, path)
    except (ProviderConfigError, ValueError) as error:
        return {**empty, "error": redact(error)}
    timeout_s = float(provider.get("timeout_s") or DEFAULT_TIMEOUT_S)
    headers = {
        "Accept": "application/json",
        "User-Agent": f"TicoConsole/{__version__}",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers, method="GET")
    client = _opener() if opener is None else opener
    attempted = False

    def finish(result: dict) -> dict:
        if attempted:
            egress.log_provider_result(
                data_dir, provider, url, result,
                purpose=purpose or egress.PURPOSE_PROVIDER_CATALOG, now=now,
            )
        return result

    try:
        attempted = True
        response = client.open(request, timeout=timeout_s)
    except urllib.error.HTTPError as error:
        code = int(getattr(error, "code", 0) or 0)
        if code == 404:
            return finish({
                "ok": False, "status": "not_found", "http_status": 404, "doc": None,
                "error": "The provider answered HTTP 404 — the page no longer exists.",
            })
        result = _http_error_result(code, token)
        return finish({**result, "doc": None})
    except _RedirectRefused:
        return finish({
            **empty, "status": "redirect", "doc": None,
            "error": "The provider answered with a redirect — redirects are not followed.",
        })
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            return finish({
                **empty, "status": "timeout",
                "error": redact(f"Provider request timed out after {timeout_s:g} s.", token),
            })
        return finish({
            **empty, "status": "unreachable",
            "error": redact(f"Provider unreachable: {reason}", token),
        })
    except TimeoutError:
        return finish({
            **empty, "status": "timeout",
            "error": redact(f"Provider request timed out after {timeout_s:g} s.", token),
        })
    except OSError as error:
        return finish({
            **empty, "status": "unreachable",
            "error": redact(f"Provider unreachable: {error}", token),
        })

    try:
        status_code = int(getattr(response, "status", 200) or 200)
        body = response.read(MAX_RESPONSE_BYTES + 1)
    except Exception as error:  # noqa: BLE001 - network reads can fail in many ways
        return finish({
            **empty, "status": "unreachable",
            "error": redact(f"Provider unreachable: {error}", token),
        })
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - closing a failed response
                pass

    if status_code == 404:
        return finish({
            "ok": False, "status": "not_found", "http_status": 404, "doc": None,
            "error": "The provider answered HTTP 404 — the page no longer exists.",
        })
    if status_code != 200:
        result = _http_error_result(status_code, token)
        return finish({**result, "doc": None})
    if len(body) > MAX_RESPONSE_BYTES:
        return finish({
            **empty, "status": "malformed", "http_status": status_code, "doc": None,
            "error": "Provider returned malformed data — response too large.",
        })
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return finish({
            **empty, "status": "malformed", "http_status": status_code, "doc": None,
            "error": "Provider returned malformed data — not valid JSON.",
        })
    if not isinstance(doc, dict):
        return finish({
            **empty, "status": "malformed", "http_status": status_code, "doc": None,
            "error": "Provider returned malformed data — JSON is not an object.",
        })
    return finish({
        "ok": True,
        "status": "ok",
        "http_status": status_code,
        "doc": doc,
        "error": None,
        "fetched_at": _now_iso(now),
    })


# --------------------------------------------------------------------------- #
# Cache (console/data/provider-cache.json)
# --------------------------------------------------------------------------- #

def load_cache(data_dir: str | None) -> tuple[dict, str | None]:
    empty = {"version": 1, "providers": {}}
    if not data_dir:
        return empty, None
    path = os.path.join(data_dir, CACHE_FILE)
    if not os.path.isfile(path):
        return empty, None
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return empty, f"{CACHE_FILE} could not be read — using live state only."
    if not isinstance(doc, dict) or not isinstance(doc.get("providers"), dict):
        return empty, f"{CACHE_FILE} is not a valid cache — using live state only."
    return {"version": 1, "providers": doc["providers"]}, None


def save_cache(data_dir: str, cache: dict) -> None:
    path = os.path.join(data_dir, CACHE_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(cache, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def refresh_provider(data_dir: str, provider: dict, *, opener=None, now=None,
                     purpose: str | None = None) -> dict:
    """Fetch one provider and merge the result into the cache.

    On success the models and fetch time are replaced. On failure the previous
    last-good models and time are kept and only the error state is updated.
    """
    cache, _cache_error = load_cache(data_dir)
    entries = cache.setdefault("providers", {})
    existing = entries.get(provider["label"])
    existing = existing if isinstance(existing, dict) else {}
    attempt = _now_iso(now)
    result = fetch_provider_catalog(
        provider, opener=opener, now=now, data_dir=data_dir,
        purpose=purpose or egress.PURPOSE_PROVIDER_CATALOG,
    )
    if result["ok"]:
        entry = {
            "label": provider["label"],
            "status": "ok",
            "error": None,
            "http_status": result["http_status"],
            "fetched_at": attempt,
            "last_attempt_at": attempt,
            "models": result["models"],
        }
    else:
        old_models = existing.get("models")
        entry = {
            "label": provider["label"],
            "status": result["status"],
            "error": redact(result["error"]),
            "http_status": result["http_status"],
            "fetched_at": existing.get("fetched_at"),
            "last_attempt_at": attempt,
            "models": old_models if isinstance(old_models, list) else [],
        }
    entries[provider["label"]] = entry
    cache["providers"] = entries
    save_cache(data_dir, cache)
    return entry


# --------------------------------------------------------------------------- #
# Public payloads (token value never included)
# --------------------------------------------------------------------------- #

def _cached_models(entry: dict) -> list[dict]:
    raw = entry.get("models") if isinstance(entry, dict) else None
    if not isinstance(raw, list):
        return []
    models = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        size_bytes = item.get("size_bytes")
        size_bytes = size_bytes if isinstance(size_bytes, int) and not isinstance(size_bytes, bool) and size_bytes > 0 else None
        models.append({
            "id": item["id"],
            "name": item.get("name") if isinstance(item.get("name"), str) else item["id"],
            "downloads": item.get("downloads") if isinstance(item.get("downloads"), int) else None,
            "likes": item.get("likes") if isinstance(item.get("likes"), int) else None,
            "pipeline_tag": item.get("pipeline_tag") if isinstance(item.get("pipeline_tag"), str) else None,
            "private": item.get("private") if isinstance(item.get("private"), bool) else None,
            "gated": item.get("gated") if isinstance(item.get("gated"), (bool, str)) else None,
            "created_at": item.get("created_at") if isinstance(item.get("created_at"), str) else None,
            "last_modified": item.get("last_modified") if isinstance(item.get("last_modified"), str) else None,
            "licence": item.get("licence") if isinstance(item.get("licence"), str) else None,
            "size_bytes": size_bytes,
            "size_gb": round(size_bytes / (1024 ** 3), 2) if size_bytes else None,
        })
    return models


def _status_message(provider: dict, status: str, error, age_text, model_count: int, auth: dict) -> str:
    if provider["kind"] == "local_runtime":
        return LOCAL_RUNTIME_MESSAGE
    if not provider["enabled"]:
        return "Disabled in console/data/providers.json — no request is made."
    if status == "never_fetched":
        return "Not fetched yet — press Refresh catalogs."
    if status == "ok":
        age = age_text or "time unknown"
        return f"Live catalog cached · last fetched {age}."
    reason = error or "The provider refresh failed."
    if model_count:
        age = age_text or "time unknown"
        return f"{reason} Showing the last good list ({model_count} models · fetched {age})."
    return reason


def provider_public(provider: dict, cache_entry, *, now=None) -> dict:
    auth = token_status(provider)
    entry = cache_entry if isinstance(cache_entry, dict) else {}
    cached = _cached_models(entry)
    fetched_at = entry.get("fetched_at") if isinstance(entry.get("fetched_at"), str) else None
    last_attempt_at = entry.get("last_attempt_at") if isinstance(entry.get("last_attempt_at"), str) else None
    error = entry.get("error") if isinstance(entry.get("error"), str) else None
    http_status = entry.get("http_status") if isinstance(entry.get("http_status"), int) else None
    if provider["kind"] == "local_runtime":
        status = "local_runtime"
    elif not provider["enabled"]:
        status = "disabled"
    elif entry.get("status"):
        status = str(entry["status"])
    else:
        status = "never_fetched"
    age_text = _age_text(fetched_at, now)
    attempt_age = _age_text(last_attempt_at, now)
    return {
        "label": provider["label"],
        "kind": provider["kind"],
        "base_url": provider["base_url"] or None,
        "models_path": provider["models_path"] if provider["kind"] == "remote_catalog" else None,
        "enabled": provider["enabled"],
        "auth": {
            "type": provider["auth"]["type"],
            "source": auth["source"],
            "token_env": provider["auth"].get("token_env"),
            "token_file": provider["auth"].get("token_file"),
            "token_configured": auth["configured"],
            "message": auth["message"],
        },
        "status": status,
        "error": error,
        "http_status": http_status,
        "fetched_at": fetched_at,
        "last_attempt_at": last_attempt_at,
        "age_text": age_text,
        "last_attempt_age_text": attempt_age,
        "model_count": len(cached),
        "models": cached if provider["enabled"] and provider["kind"] == "remote_catalog" else [],
        "status_message": _status_message(provider, status, error, age_text, len(cached), auth),
    }


def providers_payload(data_dir: str | None, *, now=None) -> dict:
    providers, info = load_providers(data_dir)
    cache, cache_error = load_cache(data_dir)
    entries = cache.get("providers") or {}
    items = [
        provider_public(provider, entries.get(provider["label"]), now=now)
        for provider in providers
    ]
    return {
        "ok": True,
        "data_source": "local",
        "providers_file": PROVIDERS_FILE,
        "providers_file_present": info["present"],
        "config_error": info["error"],
        "config_errors": list(info["errors"]),
        "cache_error": cache_error,
        "providers": items,
        "enabled_count": sum(1 for provider in providers if provider["enabled"]),
        "outbound_enabled": any(
            provider["enabled"] and provider["kind"] == "remote_catalog"
            for provider in providers
        ),
        "notice": PROVIDER_NOTICE,
    }


def remote_catalog_payload(data_dir: str | None, *, now=None) -> dict:
    """Cache-backed view for the Models page (no network request is made here)."""
    providers, info = load_providers(data_dir)
    cache, cache_error = load_cache(data_dir)
    entries = cache.get("providers") or {}
    provider_rows = []
    models = []
    for provider in providers:
        if provider["kind"] != "remote_catalog":
            continue
        public = provider_public(provider, entries.get(provider["label"]), now=now)
        provider_rows.append({
            "label": public["label"],
            "enabled": public["enabled"],
            "status": public["status"],
            "error": public["error"],
            "status_message": public["status_message"],
            "fetched_at": public["fetched_at"],
            "last_attempt_at": public["last_attempt_at"],
            "age_text": public["age_text"],
            "last_attempt_age_text": public["last_attempt_age_text"],
            "model_count": public["model_count"],
            "auth": dict(public["auth"]),
            "token_configured": public["auth"]["token_configured"],
            "token_source": public["auth"]["source"],
        })
        if not provider["enabled"]:
            continue
        for model in public["models"]:
            models.append({
                "id": model["id"],
                "name": model.get("name") or model["id"],
                "provider": provider["label"],
                "source": "remote_catalog",
                "downloads": model.get("downloads"),
                "likes": model.get("likes"),
                "pipeline_tag": model.get("pipeline_tag"),
                "private": model.get("private"),
                "gated": model.get("gated"),
                "created_at": model.get("created_at"),
                "last_modified": model.get("last_modified"),
                "licence": model.get("licence"),
                "size_bytes": model.get("size_bytes"),
                "size_gb": model.get("size_gb"),
            })
    return {
        "providers": provider_rows,
        "models": models,
        "config_error": info["error"],
        "config_errors": list(info["errors"]),
        "cache_error": cache_error,
        "enabled_count": sum(1 for provider in providers if provider["enabled"]),
        "outbound_enabled": any(
            provider["enabled"] and provider["kind"] == "remote_catalog"
            for provider in providers
        ),
        "notice": (
            "Remote catalogs are read-only and cached under console/data; selecting a remote "
            "entry downloads nothing — the console keeps using the model named in "
            "console/data/runtime.json."
        ),
    }


def empty_catalog_payload() -> dict:
    return {
        "providers": [],
        "models": [],
        "config_error": None,
        "config_errors": [],
        "cache_error": None,
        "enabled_count": 0,
        "outbound_enabled": False,
        "notice": "Synthetic fixture mode — no providers are read.",
    }


def refresh_providers(data_dir: str | None, label: str | None = None, *,
                      opener=None, now=None, purpose: str | None = None) -> dict:
    """Refresh one provider, or every enabled remote provider when label is None.

    Returns the updated provider payload with ``remote_catalogs`` and a
    ``refreshed`` list. Never returns a token.
    """
    providers, info = load_providers(data_dir)
    if info["error"]:
        return {
            "ok": False,
            "error_code": "providers_config_error",
            "error": info["error"],
        }
    if label is not None:
        match = next((item for item in providers if item["label"] == label), None)
        if match is None:
            return {
                "ok": False,
                "error_code": "unknown_provider",
                "error": "No provider with that label is configured in console/data/providers.json.",
            }
        if match["kind"] != "remote_catalog":
            return {
                "ok": False,
                "error_code": "not_remote",
                "error": f"{match['label']} is a local runtime provider — no network request is made.",
            }
        if not match["enabled"]:
            return {
                "ok": False,
                "error_code": "provider_disabled",
                "error": f"{match['label']} is disabled in console/data/providers.json — no request is made.",
            }
        targets = [match]
    else:
        targets = [
            item for item in providers
            if item["enabled"] and item["kind"] == "remote_catalog"
        ]

    refreshed = []
    for target in targets:
        entry = refresh_provider(
            data_dir, target, opener=opener, now=now, purpose=purpose
        )
        refreshed.append({
            "label": target["label"],
            "status": entry["status"],
            "error": entry["error"],
            "model_count": len(entry["models"]) if isinstance(entry.get("models"), list) else 0,
            "fetched_at": entry.get("fetched_at"),
            "last_attempt_at": entry.get("last_attempt_at"),
        })

    payload = providers_payload(data_dir, now=now)
    payload["remote_catalogs"] = remote_catalog_payload(data_dir, now=now)
    payload["refreshed"] = refreshed
    if not refreshed:
        payload["message"] = "No enabled remote catalog providers — no request was made."
    return payload
