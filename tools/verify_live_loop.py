"""One bounded integration run through the real global mouse listener."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import time
import uuid

from auto_agent.audit import ROOT, atomic_json, install_boundary
from auto_agent.completion import read_json
from auto_agent.desktop import INPUT, MOUSEINPUT, _send, win32

install_boundary(ROOT)
stdout_path = ROOT / "artifacts/live_loop_stdout.log"
stderr_path = ROOT / "artifacts/live_loop_stderr.log"
with stdout_path.open("w", encoding="utf-8") as output, stderr_path.open("w", encoding="utf-8") as errors:
    session_id = uuid.uuid4().hex
    session_env = os.environ.copy()
    session_env["AUTHOR_AGENT_SESSION_ID"] = session_id
    process = subprocess.Popen([str(ROOT / "venv/Scripts/python.exe"), "-m", "auto_agent", "--sandbox", "--cycles", "1"],
                               cwd=ROOT, env=session_env, stdout=output, stderr=errors, creationflags=0x08000000)
    report = {"success": False, "scope": "owned_window_global_hook_integration", "pid": process.pid}
    try:
        started = time.monotonic()
        while time.monotonic() - started < 12:
            health = read_json(ROOT / "artifacts/agent_health.json", {})
            if health.get("session_id") == session_id and health.get("mode") == "listening":
                report["listener_pid"] = health.get("pid")
                break
            if process.poll() is not None:
                raise RuntimeError("Listener process exited during startup")
            time.sleep(0.1)
        else:
            raise RuntimeError("Listener did not become ready")
        api = win32()
        # All coordinates lie in the owned verification window's client area.
        for x in range(230, 461, 23):
            left, top = api.GetSystemMetrics(76), api.GetSystemMetrics(77)
            width, height = api.GetSystemMetrics(78), api.GetSystemMetrics(79)
            dx, dy = int((x-left)*65535/(width-1)), int((260-top)*65535/(height-1))
            _send(api, [INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, 0xC001, 0, 0))])
            time.sleep(0.022)
        exit_code = process.wait(timeout=10)
        lines = stdout_path.read_text(encoding="utf-8").splitlines()
        cycle = next((json.loads(line) for line in reversed(lines) if line.startswith('{"prediction"')), {})
        report.update(exit_code=exit_code, cycle=cycle.get("cycle"),
                      gesture=cycle.get("prediction", {}).get("gesture"),
                      verdict=cycle.get("verification", {}).get("verdict"),
                      source=cycle.get("source"))
        report["success"] = exit_code == 0 and report["gesture"] == "swipe_right" and report["verdict"] == "CORRECT" and report["source"] == "sandbox_observed"
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        report["error"] = str(error)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
atomic_json(ROOT / "artifacts/live_loop_verification.json", report)
print(json.dumps(report))
raise SystemExit(0 if report["success"] else 1)
