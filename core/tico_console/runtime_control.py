# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""tico_console.runtime_control — start and stop the local model runtime.

The owner configures the start command in the git-ignored
``console/data/runtime-control.json``::

    {
      "version": 1,
      "managed_by": "optional description of how the runtime is managed",
      "start": {
        "command": "<executable>",
        "args": ["<argument>", "..."],
        "cwd": "<optional working directory>"
      },
      "stop_timeout_s": 15
    }

Nothing in that file is ever accepted from the browser: ``POST
/api/runtime/start`` and ``POST /api/runtime/stop`` ignore their request body
and only act on this owner-configured file. The console starts the runtime with
``shell=False``, records the process PID and a process-identity token in
``console/data/runtime-process.json``, and stops **only** the process it started
when that identity token still matches. A runtime started by a system service
or by hand is never stopped by this console: when no start command is
configured the console only shows the state and how the runtime is managed.

Runtime output is appended to ``console/data/runtime-process.log`` (local,
git-ignored). The runtime endpoint itself must still be a loopback address in
``console/data/runtime.json``; the console never talks to any other host.
"""

from __future__ import annotations

import datetime
import json
import os
import signal
import subprocess
import threading
import time

from . import localdata, product, runtime, sample_data

CONTROL_FILE = "runtime-control.json"
PROCESS_FILE = "runtime-process.json"
LOG_FILE = "runtime-process.log"
MAX_CONTROL_BYTES = 64 * 1024
DEFAULT_STOP_TIMEOUT_S = 15.0
MIN_STOP_TIMEOUT_S = 1.0
MAX_STOP_TIMEOUT_S = 300.0
MAX_ARGS = 64
MAX_ARG_CHARS = 4096
ENDPOINT_PROBE_TIMEOUT_S = 1.0
POST_STOP_EXIT_WAIT_S = 2.0
POLL_INTERVAL_S = 0.05

_LOCK = threading.Lock()
_CHILDREN: dict[int, object] = {}


# --------------------------------------------------------------------------- #
# Configuration (owner file, git-ignored)
# --------------------------------------------------------------------------- #

def _default_control() -> dict:
    return {
        "file": CONTROL_FILE,
        "present": False,
        "configured": False,
        "managed_by": None,
        "command": None,
        "args": [],
        "cwd": None,
        "stop_timeout_s": DEFAULT_STOP_TIMEOUT_S,
        "error": None,
    }


def _with_error(info: dict, message: str) -> dict:
    info = dict(info)
    info.update({
        "configured": False,
        "command": None,
        "args": [],
        "cwd": None,
        "error": message,
    })
    return info


def load_control_config(data_dir: str) -> dict:
    """Read ``runtime-control.json``; never raises. Invalid means no controls."""
    info = _default_control()
    path = os.path.join(data_dir, CONTROL_FILE)
    if not os.path.isfile(path):
        return info
    info["present"] = True
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_CONTROL_BYTES + 1)
    except OSError as error:
        return _with_error(info, f"could not read {CONTROL_FILE}: {error.strerror or 'read error'}")
    if len(raw) > MAX_CONTROL_BYTES:
        return _with_error(info, f"{CONTROL_FILE} is too large")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _with_error(info, f"{CONTROL_FILE} is not valid UTF-8")
    if not text.strip():
        return _with_error(info, f"{CONTROL_FILE} is empty")
    try:
        doc = json.loads(text)
    except ValueError as error:
        return _with_error(info, f"invalid JSON in {CONTROL_FILE}: {error}")
    if not isinstance(doc, dict):
        return _with_error(info, f"{CONTROL_FILE} must contain a JSON object")

    if "managed_by" in doc and doc.get("managed_by") is not None:
        managed_by = doc.get("managed_by")
        if not isinstance(managed_by, str):
            return _with_error(info, "managed_by must be a string")
        managed_by = " ".join(managed_by.split())
        info["managed_by"] = managed_by or None

    if "stop_timeout_s" in doc and doc.get("stop_timeout_s") is not None:
        raw_timeout = doc.get("stop_timeout_s")
        if (not isinstance(raw_timeout, (int, float)) or isinstance(raw_timeout, bool)
                or not (MIN_STOP_TIMEOUT_S <= float(raw_timeout) <= MAX_STOP_TIMEOUT_S)):
            return _with_error(
                info,
                f"stop_timeout_s must be a number between {MIN_STOP_TIMEOUT_S:g} and {MAX_STOP_TIMEOUT_S:g}",
            )
        info["stop_timeout_s"] = float(raw_timeout)

    start = doc.get("start")
    if start is None:
        return info
    if not isinstance(start, dict):
        return _with_error(info, "start must be an object with a command")

    command = start.get("command")
    if not isinstance(command, str) or not command.strip():
        return _with_error(info, "start.command must be a non-empty string")
    command = command.strip()

    raw_args = start.get("args", [])
    if raw_args is None:
        raw_args = []
    if not isinstance(raw_args, list) or len(raw_args) > MAX_ARGS:
        return _with_error(info, f"start.args must be a list of at most {MAX_ARGS} strings")
    args: list[str] = []
    for item in raw_args:
        if not isinstance(item, str) or len(item) > MAX_ARG_CHARS:
            return _with_error(info, "start.args must contain only strings")
        args.append(item)

    cwd = start.get("cwd")
    if cwd is not None:
        if not isinstance(cwd, str) or not cwd.strip():
            return _with_error(info, "start.cwd must be a non-empty string when present")
        cwd = cwd.strip()

    info.update({
        "configured": True,
        "command": command,
        "args": args,
        "cwd": cwd,
        "error": None,
    })
    return info


def _manager_note(control: dict) -> str:
    if control["error"]:
        return "Runtime control configuration is invalid — " + control["error"]
    if control["configured"]:
        return (
            "The runtime is started and stopped from this console. Only the "
            "process this console started is stopped; a runtime started "
            "elsewhere is never stopped."
        )
    if control["managed_by"]:
        return (
            "No local start action is configured — the runtime is managed outside "
            "this console: " + control["managed_by"] + ". No start or stop "
            "controls are offered."
        )
    return (
        "No local start action is configured — the runtime is managed outside "
        "this console (for example by a system service). No start or stop "
        "controls are offered."
    )


# --------------------------------------------------------------------------- #
# Process identity + record (so only our own process is ever stopped)
# --------------------------------------------------------------------------- #

def _posix_identity(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as handle:
            text = handle.read(4096)
    except OSError:
        return None
    close = text.rfind(")")
    if close < 0:
        return None
    fields = text[close + 2:].split()
    if len(fields) <= 19:
        return None
    if fields[0] == "Z":
        return None
    return "proc:" + fields[19]


def _win_identity(pid: int) -> str | None:
    try:
        import ctypes
        from ctypes import wintypes
    except (ImportError, ValueError):
        return None

    class _FileTime(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    handle = kernel32.OpenProcess(0x1000 | 0x00100000, False, int(pid))
    if not handle:
        return None
    try:
        # A terminated process can stay queryable while a handle to it is
        # still open; its kernel object is signaled once it has exited.
        if kernel32.WaitForSingleObject(handle, 0) == 0:  # WAIT_OBJECT_0
            return None
        created = _FileTime()
        exited = _FileTime()
        kernel = _FileTime()
        user = _FileTime()
        ok = kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited),
            ctypes.byref(kernel), ctypes.byref(user),
        )
        if not ok:
            return None
        return f"win:{created.dwHighDateTime:08x}{created.dwLowDateTime:08x}"
    finally:
        kernel32.CloseHandle(handle)


def process_identity(pid: int, *, is_windows: bool | None = None) -> str | None:
    """Return a start-time identity token for a live process, or ``None``."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    try:
        return _win_identity(pid) if win else _posix_identity(pid)
    except Exception:  # noqa: BLE001 - an unreadable identity means "unknown"
        return None


def _identity_fn_or_default(identity_fn, is_windows):
    if identity_fn is not None:
        return identity_fn
    if is_windows is None:
        return process_identity
    return lambda pid: process_identity(pid, is_windows=is_windows)


def load_process_record(data_dir: str) -> dict | None:
    path = os.path.join(data_dir, PROCESS_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    pid = doc.get("pid")
    identity = doc.get("identity")
    if (not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
            or not isinstance(identity, str) or not identity):
        return None
    return {
        "pid": pid,
        "identity": identity,
        "started_at": doc.get("started_at"),
        "started_at_label": doc.get("started_at_label"),
        "log_file": doc.get("log_file") or LOG_FILE,
    }


def _save_process_record(data_dir: str, record: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, PROCESS_FILE)
    tmp = path + ".tmp"
    doc = {"version": 1, **record}
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(doc, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def _clear_process_record(data_dir: str) -> None:
    try:
        os.remove(os.path.join(data_dir, PROCESS_FILE))
    except FileNotFoundError:
        pass
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Payload (never includes the configured command, arguments or directory)
# --------------------------------------------------------------------------- #

def _default_endpoint_check(base_url: str, timeout_s: float) -> dict:
    return runtime.probe_endpoint(base_url, timeout_s=timeout_s)


def _probe_endpoint(checker, base_url: str) -> dict:
    try:
        result = checker(base_url, ENDPOINT_PROBE_TIMEOUT_S)
    except Exception as error:  # noqa: BLE001 - a probe failure is "unreachable"
        return {
            "reachable": False,
            "status": None,
            "detail": f"endpoint check failed ({error})",
        }
    if not isinstance(result, dict):
        return {"reachable": False, "status": None, "detail": "endpoint check returned no answer"}
    return {
        "reachable": bool(result.get("reachable")),
        "status": result.get("status"),
        "detail": result.get("detail"),
    }


def runtime_control_payload(data_dir: str, *, endpoint_check=None,
                            identity_fn=None, is_windows: bool | None = None) -> dict:
    control = load_control_config(data_dir)
    cfg = runtime.load_runtime_config(data_dir)
    configured = bool(control["configured"] and not control["error"])
    ident_fn = _identity_fn_or_default(identity_fn, is_windows)

    endpoint = {"reachable": False, "status": None, "detail": None}
    if cfg["configured"]:
        endpoint = _probe_endpoint(
            endpoint_check or _default_endpoint_check, cfg["base_url"]
        )
    endpoint_reachable = bool(endpoint["reachable"])

    tracked = None
    record = load_process_record(data_dir)
    if record is not None:
        current = ident_fn(record["pid"])
        if current is not None and current == record["identity"]:
            tracked = {
                "started_by_console": True,
                "pid": record["pid"],
                "alive": True,
                "identity_matches": True,
                "started_at": record.get("started_at"),
                "started_at_label": record.get("started_at_label"),
                "log_file": record.get("log_file") or LOG_FILE,
            }

    running = tracked is not None or endpoint_reachable
    if tracked is not None:
        manager = "this console"
    elif control["managed_by"]:
        manager = control["managed_by"]
    else:
        manager = "outside this console"
    can_start = bool(configured and cfg["configured"] and not running)
    can_stop = bool(tracked is not None)
    return {
        "ok": True,
        "sample": False,
        "mode": "local",
        "data_source": "local",
        "data_source_label": product.SOURCE_LABELS["local"],
        "notice": localdata.LOCAL_NOTICE,
        "control_file": CONTROL_FILE,
        "control_file_present": bool(control["present"]),
        "configured": configured,
        "config_error": control["error"],
        "managed_by": control["managed_by"],
        "manager": manager,
        "manager_note": _manager_note(control),
        "runtime_configured": bool(cfg["configured"]),
        "runtime_notice": cfg["notice"],
        "runtime_file": cfg["runtime_file"],
        "endpoint_label": cfg["host_label"],
        "endpoint_reachable": endpoint_reachable,
        "endpoint_status": endpoint.get("status"),
        "endpoint_detail": endpoint.get("detail"),
        "state": "running" if running else "stopped",
        "running": running,
        "process": tracked,
        "can_start": can_start,
        "can_stop": can_stop,
        "stop_timeout_s": control["stop_timeout_s"],
        "process_file": PROCESS_FILE,
        "log_file": LOG_FILE,
        "loopback_only": True,
    }


def fixture_payload() -> dict:
    message = (
        "Local mode required — synthetic fixture mode has no runtime to start or "
        "stop. Create console/data/catalogue.json and verify a model first."
    )
    return {
        "ok": False,
        "sample": True,
        "mode": "fixture",
        "data_source": "fixture",
        "data_source_label": product.SOURCE_LABELS["fixture"],
        "notice": sample_data.SAMPLE_NOTICE,
        "error_code": "fixture_mode",
        "error": message,
        "control_file": CONTROL_FILE,
        "control_file_present": False,
        "configured": False,
        "config_error": None,
        "managed_by": None,
        "manager": "outside this console",
        "manager_note": message,
        "runtime_configured": False,
        "runtime_notice": message,
        "runtime_file": runtime.RUNTIME_FILE,
        "endpoint_label": None,
        "endpoint_reachable": False,
        "endpoint_status": None,
        "endpoint_detail": None,
        "state": "stopped",
        "running": False,
        "process": None,
        "can_start": False,
        "can_stop": False,
        "stop_timeout_s": DEFAULT_STOP_TIMEOUT_S,
        "process_file": PROCESS_FILE,
        "log_file": LOG_FILE,
        "loopback_only": True,
    }


# --------------------------------------------------------------------------- #
# Start
# --------------------------------------------------------------------------- #

def _stamp(now=None) -> tuple[str, str]:
    if now is None:
        moment = datetime.datetime.now().astimezone()
    elif isinstance(now, str):
        moment = datetime.datetime.fromisoformat(now)
        if moment.tzinfo is None:
            moment = moment.astimezone()
    else:
        moment = now if now.tzinfo is not None else now.astimezone()
    return (
        moment.isoformat(timespec="seconds"),
        moment.strftime("%d %b %Y, %H:%M:%S (local)"),
    )


def _spawn_default(argv: list[str], cwd: str | None, data_dir: str):
    os.makedirs(data_dir, exist_ok=True)
    log_path = os.path.join(data_dir, LOG_FILE)
    kwargs = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
        "cwd": cwd or None,
        "close_fds": True,
    }
    if os.name == "nt":
        # Own process group so a console break can be sent to it; it shares
        # the console of this process (stdio is redirected to the log file, so
        # no window appears) and Ctrl+C aimed at the console's own group does
        # not reach it.
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if flags:
            kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "ab") as log_handle:
        kwargs["stdout"] = log_handle
        kwargs["stderr"] = subprocess.STDOUT
        return subprocess.Popen(argv, **kwargs)


def _error_response(data_dir: str, status: int, code: str, message: str, *,
                    endpoint_check=None, identity_fn=None,
                    is_windows: bool | None = None) -> tuple[int, dict]:
    payload = runtime_control_payload(
        data_dir, endpoint_check=endpoint_check,
        identity_fn=identity_fn, is_windows=is_windows,
    )
    payload.update({"ok": False, "error_code": code, "error": message})
    return status, payload


def start_runtime(data_dir: str, *, spawn=None, endpoint_check=None,
                  identity_fn=None, is_windows: bool | None = None,
                  now=None) -> tuple[int, dict]:
    """Start the owner-configured runtime command. Returns ``(status, payload)``."""
    with _LOCK:
        control = load_control_config(data_dir)
        if control["error"]:
            return _error_response(
                data_dir, 409, "control_config_error",
                "Runtime control configuration is invalid — " + control["error"],
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        if not control["configured"]:
            return _error_response(
                data_dir, 409, "not_configured", _manager_note(control),
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        cfg = runtime.load_runtime_config(data_dir)
        if not cfg["configured"]:
            return _error_response(
                data_dir, 409, "runtime_not_configured",
                cfg["notice"] or "No runtime configured.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        current = runtime_control_payload(
            data_dir, endpoint_check=endpoint_check,
            identity_fn=identity_fn, is_windows=is_windows,
        )
        if current["process"] is not None:
            return _error_response(
                data_dir, 409, "already_running",
                "The runtime is already running — it was started by this console.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        if current["endpoint_reachable"]:
            return _error_response(
                data_dir, 409, "already_running",
                "The runtime endpoint is already answering at "
                + str(cfg["host_label"] or "the configured address")
                + " — this console did not start it and will not start a second one.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        argv = [control["command"], *control["args"]]
        cwd = control["cwd"] or None
        try:
            proc = (
                _spawn_default(argv, cwd, data_dir)
                if spawn is None else spawn(argv, cwd)
            )
        except OSError as error:
            reason = getattr(error, "strerror", None) or error.__class__.__name__
            return _error_response(
                data_dir, 500, "start_failed",
                "Could not start the runtime: " + str(reason),
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        except Exception as error:  # noqa: BLE001 - never leak a traceback into the API
            return _error_response(
                data_dir, 500, "start_failed",
                "Could not start the runtime (" + error.__class__.__name__ + ").",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        try:
            pid = int(proc.pid)
        except (AttributeError, TypeError, ValueError):
            return _error_response(
                data_dir, 500, "start_failed",
                "Could not read the started process id.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        if pid <= 0:
            return _error_response(
                data_dir, 500, "start_failed",
                "Could not read the started process id.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        _CHILDREN[pid] = proc
        ident_fn = _identity_fn_or_default(identity_fn, is_windows)
        identity = ident_fn(pid)
        if identity is None:
            _CHILDREN.pop(pid, None)
            exit_code = None
            try:
                exit_code = proc.poll()
            except Exception:  # noqa: BLE001 - best-effort diagnostic only
                exit_code = None
            message = "The runtime process exited immediately"
            if exit_code is not None:
                message += f" (exit code {exit_code})"
            return _error_response(
                data_dir, 500, "start_failed", message + ".",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        iso, label = _stamp(now)
        record = {
            "pid": pid,
            "identity": identity,
            "started_at": iso,
            "started_at_label": label,
            "log_file": LOG_FILE,
        }
        try:
            _save_process_record(data_dir, record)
        except OSError as error:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001 - best-effort cleanup of an untracked child
                pass
            _CHILDREN.pop(pid, None)
            return _error_response(
                data_dir, 500, "storage_error",
                "Could not record the started runtime process: "
                + str(getattr(error, "strerror", None) or "write failed"),
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        payload = runtime_control_payload(
            data_dir, endpoint_check=endpoint_check,
            identity_fn=identity_fn, is_windows=is_windows,
        )
        payload.update({
            "ok": True,
            "started": True,
            "pid": pid,
            "message": "Runtime started (PID " + str(pid) + ").",
        })
        return 200, payload


# --------------------------------------------------------------------------- #
# Stop (only the identity-matched process this console started)
# --------------------------------------------------------------------------- #

def _default_kill(pid: int, mode: str, is_windows: bool | None = None) -> bool:
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if mode == "graceful":
        try:
            if win:
                ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
                if ctrl_break is None:
                    return False
                os.kill(pid, ctrl_break)
                return True
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False
    try:
        if win:
            try:
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.windll.kernel32
                kernel32.OpenProcess.restype = wintypes.HANDLE
                kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
                kernel32.TerminateProcess.restype = wintypes.BOOL
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel32.OpenProcess(0x0001, False, int(pid))  # PROCESS_TERMINATE
                if handle:
                    try:
                        return bool(kernel32.TerminateProcess(handle, 1))
                    finally:
                        kernel32.CloseHandle(handle)
            except Exception:  # noqa: BLE001 - fall through to os.kill
                pass
            os.kill(pid, signal.SIGTERM)
            return True
        os.kill(pid, signal.SIGKILL)
        return True
    except OSError:
        return False


def _child_exited(pid: int) -> bool:
    child = _CHILDREN.get(pid)
    if child is None:
        return False
    try:
        return child.poll() is not None
    except Exception:  # noqa: BLE001 - unknown state, keep checking identity
        return False


def stop_runtime(data_dir: str, *, endpoint_check=None, identity_fn=None,
                 kill_fn=None, is_windows: bool | None = None,
                 clock=time.monotonic, sleep_fn=time.sleep) -> tuple[int, dict]:
    """Stop only the process this console started; never a process it did not."""
    with _LOCK:
        ident_fn = _identity_fn_or_default(identity_fn, is_windows)
        record = load_process_record(data_dir)
        if record is None:
            return _error_response(
                data_dir, 409, "not_tracked",
                "This console did not start the runtime — nothing was stopped.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )
        pid = record["pid"]
        recorded_identity = record["identity"]
        current = ident_fn(pid)
        if current is None or _child_exited(pid):
            _clear_process_record(data_dir)
            _CHILDREN.pop(pid, None)
            payload = runtime_control_payload(
                data_dir, endpoint_check=endpoint_check,
                identity_fn=identity_fn, is_windows=is_windows,
            )
            payload.update({
                "ok": True,
                "stopped": True,
                "forced": False,
                "message": "The tracked runtime process was no longer running; record cleared.",
            })
            return 200, payload
        if current != recorded_identity:
            _clear_process_record(data_dir)
            _CHILDREN.pop(pid, None)
            return _error_response(
                data_dir, 409, "not_tracked",
                "The recorded process is no longer the process this console started "
                "(the PID now belongs to another process); nothing was stopped.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        control = load_control_config(data_dir)
        timeout = (
            control["stop_timeout_s"] if not control["error"]
            else DEFAULT_STOP_TIMEOUT_S
        )
        kill = kill_fn or (lambda p, mode: _default_kill(p, mode, is_windows))

        def still_ours() -> bool:
            return ident_fn(pid) == recorded_identity and not _child_exited(pid)

        graceful_delivered = False
        try:
            graceful_delivered = bool(kill(pid, "graceful"))
        except Exception:  # noqa: BLE001 - no graceful signal available
            graceful_delivered = False

        exited = False
        if graceful_delivered:
            deadline = clock() + timeout
            while True:
                if not still_ours():
                    exited = True
                    break
                if clock() >= deadline:
                    break
                sleep_fn(POLL_INTERVAL_S)

        forced = False
        if not exited:
            forced = True
            if still_ours():
                try:
                    kill(pid, "force")
                except Exception:  # noqa: BLE001 - handled by the wait below
                    pass
                force_deadline = clock() + POST_STOP_EXIT_WAIT_S
                while True:
                    if not still_ours():
                        exited = True
                        break
                    if clock() >= force_deadline:
                        break
                    sleep_fn(POLL_INTERVAL_S)
            else:
                exited = True

        if not exited:
            return _error_response(
                data_dir, 500, "stop_failed",
                "The runtime process did not stop after the forced termination attempt.",
                endpoint_check=endpoint_check, identity_fn=identity_fn,
                is_windows=is_windows,
            )

        _clear_process_record(data_dir)
        child = _CHILDREN.pop(pid, None)
        if child is not None:
            try:
                child.wait(timeout=0.2)
            except Exception:  # noqa: BLE001 - reaping is best-effort
                pass
        payload = runtime_control_payload(
            data_dir, endpoint_check=endpoint_check,
            identity_fn=identity_fn, is_windows=is_windows,
        )
        if forced:
            message = (
                "Stopped after forcing termination (graceful stop timed out after "
                + f"{timeout:g} s)."
            )
        else:
            message = "Stopped gracefully."
        payload.update({
            "ok": True,
            "stopped": True,
            "forced": forced,
            "graceful_delivered": graceful_delivered,
            "pid": pid,
            "message": message,
        })
        return 200, payload
