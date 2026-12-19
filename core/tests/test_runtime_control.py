# Copyright 2026 Tico Internet LLC
# SPDX-License-Identifier: Apache-2.0
"""Console-managed runtime start/stop: config, payload, start, stop and routes.

All test commands are harmless: fake spawn/stop objects for the unit tests and
a short-lived local ``python -c "import time; time.sleep(...)"`` child for the
server integration test. No real runtime is started or stopped.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from tico_console import runtime_control
from tico_console.server import create_server
from licence_testkit import licensed_verifier

SECRET_COMMAND = "SECRET-COMMAND-MARKER-4f3a"
SECRET_ARG = "--secret-arg-marker-9b2c"
SECRET_CWD = "SECRET-CWD-MARKER-7d1e"


def write_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def make_data_dir(tmp_path, *, control=None, runtime=True):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    if runtime:
        write_json(data_dir / "runtime.json", {
            "base_url": "http://127.0.0.1:19998", "model": "demo-7b",
        })
    if control is not None:
        if isinstance(control, str):
            (data_dir / "runtime-control.json").write_text(control, encoding="utf-8")
        else:
            write_json(data_dir / "runtime-control.json", control)
    return data_dir


def control_doc(command="/synthetic/runtime", args=None, cwd=None, **extra):
    doc = {
        "version": 1,
        "start": {"command": command},
        "stop_timeout_s": 5,
    }
    if args is not None:
        doc["start"]["args"] = args
    if cwd is not None:
        doc["start"]["cwd"] = cwd
    doc.update(extra)
    return doc


def unreachable(base_url, timeout_s=1.0):
    return {"reachable": False, "status": None, "detail": "not answering"}


def reachable(base_url, timeout_s=1.0):
    return {"reachable": True, "status": 200, "detail": "endpoint answered HTTP 200"}


class IdentityMap:
    def __init__(self, mapping=None):
        self.mapping = dict(mapping or {})

    def __call__(self, pid):
        return self.mapping.get(pid)


class FakeProc:
    def __init__(self, pid=4321, exit_code=None):
        self.pid = pid
        self.exit_code = exit_code
        self.killed = False

    def poll(self):
        return self.exit_code

    def kill(self):
        self.killed = True


class FakeSpawn:
    def __init__(self, proc=None, error=None):
        self.proc = proc or FakeProc()
        self.error = error
        self.calls = []

    def __call__(self, argv, cwd):
        self.calls.append((list(argv), cwd))
        if self.error is not None:
            raise self.error
        return self.proc


def write_process_record(data_dir, pid=4321, identity="proc:111", **extra):
    doc = {
        "version": 1,
        "pid": pid,
        "identity": identity,
        "started_at": "2026-12-19T12:00:00-05:00",
        "started_at_label": "19 Dec 2026, 12:00:00 (local)",
        "log_file": "runtime-process.log",
    }
    doc.update(extra)
    write_json(data_dir / "runtime-process.json", doc)
    return doc


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

def test_load_control_config_absent_and_valid(tmp_path):
    data_dir = make_data_dir(tmp_path)
    info = runtime_control.load_control_config(str(data_dir))
    assert info["present"] is False
    assert info["configured"] is False
    assert info["error"] is None
    assert info["managed_by"] is None
    assert info["stop_timeout_s"] == runtime_control.DEFAULT_STOP_TIMEOUT_S

    data_dir2 = make_data_dir(
        tmp_path / "valid",
        control=control_doc(
            "/synthetic/runtime", args=["--port", "11434"],
            cwd="/synthetic/work", managed_by="Customer IT",
        ),
    )
    info2 = runtime_control.load_control_config(str(data_dir2))
    assert info2["present"] is True
    assert info2["configured"] is True
    assert info2["error"] is None
    assert info2["command"] == "/synthetic/runtime"
    assert info2["args"] == ["--port", "11434"]
    assert info2["cwd"] == "/synthetic/work"
    assert info2["managed_by"] == "Customer IT"
    assert info2["stop_timeout_s"] == 5


def test_load_control_config_managed_by_only_has_no_start_command(tmp_path):
    data_dir = make_data_dir(tmp_path, control={
        "version": 1,
        "managed_by": "Customer IT system service",
    })
    info = runtime_control.load_control_config(str(data_dir))
    assert info["present"] is True
    assert info["configured"] is False
    assert info["error"] is None
    assert info["managed_by"] == "Customer IT system service"

    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable, identity_fn=IdentityMap(),
    )
    assert payload["configured"] is False
    assert payload["managed_by"] == "Customer IT system service"
    assert payload["manager"] == "Customer IT system service"
    assert "Customer IT system service" in payload["manager_note"]
    assert payload["can_start"] is False and payload["can_stop"] is False
    assert "command" not in json.dumps(payload).lower()


@pytest.mark.parametrize("bad_control", [
    "{not json",
    "[]",
    {"version": 1, "start": "nope"},
    {"version": 1, "start": {"command": ""}},
    {"version": 1, "start": {"command": 7}},
    {"version": 1, "start": {"command": "/bin/x", "args": "not-a-list"}},
    {"version": 1, "start": {"command": "/bin/x", "args": [1]}},
    {"version": 1, "start": {"command": "/bin/x", "cwd": ""}},
    {"version": 1, "stop_timeout_s": 0, "start": {"command": "/bin/x"}},
    {"version": 1, "stop_timeout_s": 999, "start": {"command": "/bin/x"}},
    {"version": 1, "stop_timeout_s": True, "start": {"command": "/bin/x"}},
    {"version": 1, "managed_by": 5, "start": {"command": "/bin/x"}},
])
def test_invalid_control_config_is_plain_error_without_controls(tmp_path, bad_control):
    data_dir = make_data_dir(tmp_path, control=bad_control)
    info = runtime_control.load_control_config(str(data_dir))
    assert info["present"] is True
    assert info["configured"] is False
    assert info["error"]
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable, identity_fn=IdentityMap(),
    )
    assert payload["configured"] is False
    assert payload["config_error"] == info["error"]
    assert payload["can_start"] is False and payload["can_stop"] is False
    assert "invalid" in payload["manager_note"].lower()


def test_invalid_control_config_error_never_echoes_command_or_args(tmp_path):
    data_dir = make_data_dir(tmp_path, control={
        "version": 1,
        "managed_by": "managed",
        "stop_timeout_s": 999,
        "start": {
            "command": SECRET_COMMAND,
            "args": [SECRET_ARG],
            "cwd": SECRET_CWD,
        },
    })
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable, identity_fn=IdentityMap(),
    )
    blob = json.dumps(payload)
    assert payload["configured"] is False
    assert SECRET_COMMAND not in blob
    assert SECRET_ARG not in blob
    assert SECRET_CWD not in blob


# --------------------------------------------------------------------------- #
# Payload: state, managed-by note and no command leak
# --------------------------------------------------------------------------- #

def test_payload_without_control_file_shows_state_and_managed_message(tmp_path):
    data_dir = make_data_dir(tmp_path)
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable, identity_fn=IdentityMap(),
    )
    assert payload["ok"] is True
    assert payload["configured"] is False
    assert payload["control_file"] == "runtime-control.json"
    assert payload["control_file_present"] is False
    assert payload["state"] == "stopped"
    assert payload["running"] is False
    assert payload["endpoint_reachable"] is False
    assert payload["process"] is None
    assert payload["can_start"] is False
    assert payload["can_stop"] is False
    assert "managed outside this console" in payload["manager_note"]
    assert "No start or stop controls are offered" in payload["manager_note"]
    blob = json.dumps(payload)
    assert SECRET_COMMAND not in blob and "start_command" not in blob


def test_payload_configured_true_never_exposes_command_args_or_cwd(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc(
        SECRET_COMMAND, args=[SECRET_ARG], cwd=SECRET_CWD,
    ))
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable, identity_fn=IdentityMap(),
    )
    blob = json.dumps(payload)
    assert payload["configured"] is True
    assert payload["can_start"] is True
    assert payload["can_stop"] is False
    assert payload["state"] == "stopped"
    assert SECRET_COMMAND not in blob
    assert SECRET_ARG not in blob
    assert SECRET_CWD not in blob
    for key in ("command", "args", "cwd", "start"):
        assert key not in payload


def test_payload_external_runtime_reachable_is_running_but_not_stoppable(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=reachable, identity_fn=IdentityMap(),
    )
    assert payload["state"] == "running"
    assert payload["running"] is True
    assert payload["endpoint_reachable"] is True
    assert payload["process"] is None
    assert payload["can_start"] is False
    assert payload["can_stop"] is False
    assert payload["manager"] == "outside this console"


def test_payload_without_runtime_json_cannot_start(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"), runtime=False)
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=reachable, identity_fn=IdentityMap(),
    )
    assert payload["runtime_configured"] is False
    assert payload["can_start"] is False
    assert "No runtime configured" in payload["runtime_notice"]


def test_payload_tracked_process_is_running_and_stoppable(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:111")
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:111"}),
    )
    assert payload["state"] == "running"
    assert payload["running"] is True
    assert payload["process"]["started_by_console"] is True
    assert payload["process"]["pid"] == 4321
    assert payload["process"]["alive"] is True
    assert payload["process"]["identity_matches"] is True
    assert payload["can_stop"] is True
    assert payload["can_start"] is False
    assert payload["manager"] == "this console"


def test_payload_ignores_stale_process_record_when_pid_reused(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:old")
    payload = runtime_control.runtime_control_payload(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:different"}),
    )
    assert payload["state"] == "stopped"
    assert payload["process"] is None
    assert payload["can_stop"] is False
    assert payload["can_start"] is True


# --------------------------------------------------------------------------- #
# Start
# --------------------------------------------------------------------------- #

def test_start_refuses_without_control_file(tmp_path):
    data_dir = make_data_dir(tmp_path)
    spawn = FakeSpawn()
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap(), now="2026-12-19T12:00:00-05:00",
    )
    assert status == 409
    assert payload["ok"] is False
    assert payload["error_code"] == "not_configured"
    assert spawn.calls == []
    assert not (data_dir / "runtime-process.json").exists()


def test_start_refuses_without_runtime_json(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"), runtime=False)
    spawn = FakeSpawn()
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap(),
    )
    assert status == 409
    assert payload["error_code"] == "runtime_not_configured"
    assert spawn.calls == []


def test_start_refuses_when_tracked_process_alive(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:111")
    spawn = FakeSpawn()
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:111"}),
    )
    assert status == 409
    assert payload["error_code"] == "already_running"
    assert "started by this console" in payload["error"]
    assert spawn.calls == []


def test_start_refuses_when_endpoint_answers_but_console_did_not_start_it(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    spawn = FakeSpawn()
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=reachable,
        identity_fn=IdentityMap(),
    )
    assert status == 409
    assert payload["error_code"] == "already_running"
    assert "did not start it" in payload["error"]
    assert spawn.calls == []


def test_start_spawns_configured_argv_records_pid_and_identity(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc(
        "/synthetic/runtime", args=["--port", "11434"], cwd="/synthetic/work",
    ))
    proc = FakeProc(pid=4321)
    spawn = FakeSpawn(proc)
    identities = IdentityMap({4321: "proc:111"})
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=identities, now="2026-12-19T12:00:00-05:00",
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["started"] is True
    assert payload["pid"] == 4321
    assert payload["state"] == "running"
    assert payload["running"] is True
    assert payload["process"]["pid"] == 4321
    assert payload["process"]["started_at"] == "2026-12-19T12:00:00-05:00"
    assert payload["can_stop"] is True
    assert spawn.calls == [(["/synthetic/runtime", "--port", "11434"], "/synthetic/work")]
    stored = json.loads((data_dir / "runtime-process.json").read_text(encoding="utf-8"))
    assert stored["pid"] == 4321
    assert stored["identity"] == "proc:111"
    assert stored["started_at"] == "2026-12-19T12:00:00-05:00"
    assert stored["started_at_label"]
    assert stored["log_file"] == "runtime-process.log"
    assert "/synthetic/runtime" not in json.dumps(payload)


def test_start_spawn_failure_is_plain_and_does_not_leak_command(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc(SECRET_COMMAND))
    spawn = FakeSpawn(error=FileNotFoundError("missing"))
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap(),
    )
    assert status == 500
    assert payload["ok"] is False
    assert payload["error_code"] == "start_failed"
    assert "Could not start the runtime" in payload["error"]
    assert SECRET_COMMAND not in json.dumps(payload)
    assert not (data_dir / "runtime-process.json").exists()


def test_start_process_that_exits_immediately_is_not_recorded(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    proc = FakeProc(pid=4321, exit_code=3)
    spawn = FakeSpawn(proc)
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap(),
    )
    assert status == 500
    assert payload["error_code"] == "start_failed"
    assert "exited immediately" in payload["error"]
    assert not (data_dir / "runtime-process.json").exists()


def test_start_storage_error_kills_untracked_child(tmp_path, monkeypatch):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    proc = FakeProc(pid=4321)
    spawn = FakeSpawn(proc)

    def boom(data_dir_arg, record):
        raise OSError("disk full")

    monkeypatch.setattr(runtime_control, "_save_process_record", boom)
    status, payload = runtime_control.start_runtime(
        str(data_dir), spawn=spawn, endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:111"}),
    )
    assert status == 500
    assert payload["error_code"] == "storage_error"
    assert proc.killed is True
    assert not (data_dir / "runtime-process.json").exists()


# --------------------------------------------------------------------------- #
# Stop: never a process this console did not start
# --------------------------------------------------------------------------- #

def test_stop_without_record_refuses_and_never_kills(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    kills = []
    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=reachable,
        identity_fn=IdentityMap({4321: "proc:111"}),
        kill_fn=lambda pid, mode: kills.append((pid, mode)) or True,
    )
    assert status == 409
    assert payload["ok"] is False
    assert payload["error_code"] == "not_tracked"
    assert "did not start" in payload["error"]
    assert kills == []


def test_stop_refuses_when_pid_now_belongs_to_another_process(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:old")
    kills = []
    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:new"}),
        kill_fn=lambda pid, mode: kills.append((pid, mode)) or True,
    )
    assert status == 409
    assert payload["error_code"] == "not_tracked"
    assert "no longer the process this console started" in payload["error"]
    assert kills == []
    assert not (data_dir / "runtime-process.json").exists()


def test_stop_clears_stale_record_when_process_already_gone(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:111")
    kills = []
    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=IdentityMap(),
        kill_fn=lambda pid, mode: kills.append((pid, mode)) or True,
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["stopped"] is True
    assert "no longer running" in payload["message"]
    assert kills == []
    assert not (data_dir / "runtime-process.json").exists()


def test_stop_graceful_success_clears_record(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc("/synthetic/runtime"))
    write_process_record(data_dir, pid=4321, identity="proc:111")
    identities = {"4321": "proc:111"}
    kills = []

    def kill_fn(pid, mode):
        kills.append((pid, mode))
        if mode == "graceful":
            identities.clear()
        return True

    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=lambda pid: identities.get(str(pid)),
        kill_fn=kill_fn,
    )
    assert status == 200
    assert payload["ok"] is True
    assert payload["stopped"] is True
    assert payload["forced"] is False
    assert payload["message"] == "Stopped gracefully."
    assert kills == [(4321, "graceful")]
    assert not (data_dir / "runtime-process.json").exists()


def test_stop_waits_for_timeout_then_forces(tmp_path):
    data_dir = make_data_dir(
        tmp_path,
        control=control_doc("/synthetic/runtime", stop_timeout_s=1),
    )
    write_process_record(data_dir, pid=4321, identity="proc:111")
    identities = {"4321": "proc:111"}
    kills = []
    now = {"value": 0.0}

    def clock():
        return now["value"]

    def sleep_fn(seconds):
        now["value"] += seconds

    def kill_fn(pid, mode):
        kills.append((pid, mode))
        if mode == "force":
            identities.clear()
        return True

    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=lambda pid: identities.get(str(pid)),
        kill_fn=kill_fn, clock=clock, sleep_fn=sleep_fn,
    )
    assert status == 200
    assert payload["forced"] is True
    assert payload["stopped"] is True
    assert kills == [(4321, "graceful"), (4321, "force")]
    assert "forcing termination" in payload["message"]
    assert "1 s" in payload["message"]
    assert now["value"] >= 1.0
    assert not (data_dir / "runtime-process.json").exists()


def test_stop_force_failure_keeps_record_and_reports_plainly(tmp_path):
    data_dir = make_data_dir(
        tmp_path,
        control=control_doc("/synthetic/runtime", stop_timeout_s=1),
    )
    write_process_record(data_dir, pid=4321, identity="proc:111")
    kills = []
    now = {"value": 0.0}

    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=IdentityMap({4321: "proc:111"}),
        kill_fn=lambda pid, mode: kills.append((pid, mode)) or True,
        clock=lambda: now["value"],
        sleep_fn=lambda seconds: now.__setitem__("value", now["value"] + seconds),
    )
    assert status == 500
    assert payload["error_code"] == "stop_failed"
    assert "did not stop" in payload["error"]
    assert kills == [(4321, "graceful"), (4321, "force")]
    assert (data_dir / "runtime-process.json").exists()


def test_stop_when_graceful_signal_cannot_be_delivered_forces_immediately(tmp_path):
    data_dir = make_data_dir(
        tmp_path,
        control=control_doc("/synthetic/runtime", stop_timeout_s=30),
    )
    write_process_record(data_dir, pid=4321, identity="proc:111")
    identities = {"4321": "proc:111"}
    kills = []

    def kill_fn(pid, mode):
        kills.append((pid, mode))
        if mode == "force":
            identities.clear()
        return mode == "force"

    status, payload = runtime_control.stop_runtime(
        str(data_dir), endpoint_check=unreachable,
        identity_fn=lambda pid: identities.get(str(pid)),
        kill_fn=kill_fn,
    )
    assert status == 200
    assert payload["forced"] is True
    assert payload["graceful_delivered"] is False
    assert kills == [(4321, "graceful"), (4321, "force")]
    assert not (data_dir / "runtime-process.json").exists()


# --------------------------------------------------------------------------- #
# Server routes (local + fixture + unlicensed)
# --------------------------------------------------------------------------- #

def request_json(url, *, method="GET", payload=None, timeout=10):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


class _ServerThread:
    def __init__(self, httpd):
        self.httpd = httpd
        self.thread = threading.Thread(target=httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        host, port = self.httpd.server_address[0], self.httpd.server_address[1]
        return f"http://{host}:{port}", self.httpd

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def make_catalogue(data_dir):
    write_json(data_dir / "catalogue.json", {
        "version": 1,
        "models": [{
            "id": "demo-7b", "name": "Demo Local 7B", "quant": "Q4_K_M",
            "size_gb": 2.0, "params_b": 7.0, "file": "models/demo-7b.gguf",
        }],
    })


def test_local_server_runtime_control_routes_ignore_body_and_run_config(tmp_path):
    data_dir = make_data_dir(tmp_path, control=control_doc(
        sys.executable,
        args=["-c", "import time; time.sleep(30)"],
        cwd=str(tmp_path),
        stop_timeout_s=1,
    ))
    make_catalogue(data_dir)
    machine = {"hostname": "TEST-BOX", "os_updates": None}
    httpd = create_server(
        port=0, probe_fn=lambda: machine, data_dir=str(data_dir),
        licence_verifier=licensed_verifier(),
    )
    with _ServerThread(httpd) as (base, _httpd):
        status, before = request_json(base + "/api/runtime/control")
        assert status == 200
        assert before["configured"] is True
        assert before["state"] == "stopped"
        assert before["can_start"] is True
        assert before["can_stop"] is False
        assert "command" not in before

        # A body naming another command/path/argument is ignored completely.
        status, started = request_json(
            base + "/api/runtime/start", method="POST",
            payload={"command": "/tmp/evil", "args": ["--evil"], "cwd": "/tmp"},
        )
        assert status == 200, started
        assert started["ok"] is True
        assert started["state"] == "running"
        assert started["process"]["pid"] > 0
        assert "/tmp/evil" not in json.dumps(started)
        assert "--evil" not in json.dumps(started)
        pid = started["process"]["pid"]
        try:
            status, during = request_json(base + "/api/runtime/control")
            assert status == 200
            assert during["state"] == "running"
            assert during["can_stop"] is True
            assert during["process"]["pid"] == pid
            assert (data_dir / "runtime-process.json").is_file()

            status, stopped = request_json(
                base + "/api/runtime/stop", method="POST",
                payload={"pid": 1, "command": "/tmp/other"},
            )
            assert status == 200, stopped
            assert stopped["ok"] is True
            assert stopped["stopped"] is True
            assert "pid" in stopped
            assert not (data_dir / "runtime-process.json").exists()
            assert runtime_control.process_identity(pid) is None
        finally:
            if runtime_control.process_identity(pid) is not None:
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass


def test_local_server_start_without_control_file_refuses_without_leaking(tmp_path):
    data_dir = make_data_dir(tmp_path)
    make_catalogue(data_dir)
    httpd = create_server(
        port=0, probe_fn=lambda: {"hostname": "TEST-BOX"},
        data_dir=str(data_dir), licence_verifier=licensed_verifier(),
    )
    with _ServerThread(httpd) as (base, _httpd):
        status, payload = request_json(
            base + "/api/runtime/start", method="POST",
            payload={"command": "/tmp/evil", "args": ["--evil"]},
        )
        assert status == 409
        assert payload["error_code"] == "not_configured"
        assert "/tmp/evil" not in json.dumps(payload)
        assert "--evil" not in json.dumps(payload)
        status, stop_payload = request_json(
            base + "/api/runtime/stop", method="POST", payload={},
        )
        assert status == 409
        assert stop_payload["error_code"] == "not_tracked"


def test_fixture_server_runtime_control_has_no_buttons_and_refuses_post(tmp_path):
    data_dir = tmp_path / "empty-data"
    data_dir.mkdir()
    httpd = create_server(
        port=0, probe_fn=lambda: {"hostname": "TEST-BOX"},
        data_dir=str(data_dir), licence_verifier=licensed_verifier(),
    )
    with _ServerThread(httpd) as (base, _httpd):
        status, payload = request_json(base + "/api/runtime/control")
        assert status == 200
        assert payload["sample"] is True
        assert payload["error_code"] == "fixture_mode"
        assert payload["configured"] is False
        assert payload["can_start"] is False and payload["can_stop"] is False
        status, start_payload = request_json(
            base + "/api/runtime/start", method="POST", payload={},
        )
        assert status == 409
        assert start_payload["error_code"] == "fixture_mode"


def test_unlicensed_server_refuses_runtime_control_routes(tmp_path):
    data_dir = make_data_dir(tmp_path)
    make_catalogue(data_dir)

    def unlicensed(force=False):
        return {
            "licensed": False,
            "reason": "test licence missing for this machine.",
        }

    httpd = create_server(
        port=0, probe_fn=lambda: {"hostname": "TEST-BOX"},
        data_dir=str(data_dir), licence_verifier=unlicensed,
    )
    with _ServerThread(httpd) as (base, _httpd):
        status, payload = request_json(base + "/api/runtime/control")
        assert status == 403
        assert payload["error_code"] == "unlicensed"
        status, payload = request_json(
            base + "/api/runtime/start", method="POST", payload={},
        )
        assert status == 403
        assert payload["error_code"] == "unlicensed"
