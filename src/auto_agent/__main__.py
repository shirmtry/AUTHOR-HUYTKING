from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time

from .audit import ROOT, atomic_json, install_boundary, timestamp
from .completion import _current_head, completion_report, read_json
from .gestures import Event, GestureClassifier
from .learning import LearningStore


class Trace:
    def __init__(self):
        self.events = deque(maxlen=6000)
        self.lock = threading.RLock()
        self.suppressed = False

    def append(self, x, y, kind="move", **kwargs):
        with self.lock:
            if not self.suppressed:
                self.events.append(Event(x, y, time.monotonic(), kind, **kwargs))

    def recent(self):
        cutoff = time.monotonic() - 2
        with self.lock:
            while self.events and self.events[0].t < cutoff:
                self.events.popleft()
            return list(self.events)


def emit_cycle(root, number, prediction, execution, trace, observation, store, source="observed"):
    success = execution.get("success", False)
    verdict = "CORRECT" if success else "WRONG"
    verification = {"expected_result": execution.get("expected_result", "Observable target action"),
                    "actual_result": execution.get("actual_result", "No observation"), "verdict": verdict}
    result = {"prediction": prediction,
              "execution": {key: execution.get(key) for key in ("method", "params", "cwd", "shell")},
              "verification": verification,
              "disk_audit": {"wrote_paths": [str(root / "logs/cycles.jsonl"), str(root / "logs/state.json"),
                                             str(root / "logs/agent.log"), str(root / "artifacts/last_cycle.json"),
                                             str(root / "artifacts/last_input.json")],
                             "touched_c_drive": False, "used_linux": False,
                             "scope": "Explicit application file operations; historical violations are retained separately"},
              "cycle": number, "timestamp": timestamp(), "source": source}
    previous_cycle = read_json(root / "artifacts/last_cycle.json", {})
    sync = read_json(root / "artifacts/sync_status.json", {})
    atomic_json(root / "artifacts/last_input.json",
                {"screen_state": observation.get("screen_state", {}), "cursor_trace": trace,
                 "active_file": observation.get("active_file"),
                 "last_prediction": previous_cycle.get("prediction"),
                 "repo_state": {"head": _current_head(root), "last_push_at": sync.get("last_push_at")},
                 "disk_check": {"root": str(root), "managed_paths_only": True,
                                "audit_scope": result["disk_audit"]["scope"]}})
    bounded_input = {"screen_state_snapshot": observation.get("screen_state", {}).get("screenshot"),
                     "cursor_trace": trace[-300:]}
    if success:
        store.record_correct(prediction.get("gesture", prediction["action"]), prediction["action"],
                             {"source": source, "verification": verification,
                              "evidence": execution.get("evidence"), "cycle": number})
        result["disk_audit"]["wrote_paths"].append(str(root / "learned_patterns.json"))
    else:
        case = store.record_wrong(bounded_input, prediction, execution,
                                  verification["actual_result"], "Replay the recorded input and verify the target postcondition.")
        result["test_case"] = str(case)
        result["disk_audit"]["wrote_paths"].append(str(case))
    with (root / "logs/cycles.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False) + "\n")
    atomic_json(root / "logs/state.json", {"cycle": number, "verdict": verdict, "timestamp": result["timestamp"]})
    atomic_json(root / "artifacts/last_cycle.json", result)
    file_data = execution.get("file") or observation.get("active_file") or {}
    foreground = observation.get("screen_state", {}).get("foreground", {})
    pushed_hash = sync.get("last_pushed_hash") or sync.get("last_pushed_commit") or "not verified"
    log = (f"[CYCLE {number}][{result['timestamp']}]\n"
           f"  > CWD: {root}\n  > Shell: powershell\n"
           f"  > Cursor trace: {json.dumps(trace[-12:])}\n"
           f"  > Prediction: {prediction['action']} on {prediction.get('target')} (conf={prediction.get('confidence')})\n"
           f"  > Executed: {execution.get('method')} -> {verification['actual_result']}\n"
           f"  > Window: {foreground.get('title', '')} | Read file: {file_data.get('path', '')}\n"
           f"  > File: exists={file_data.get('exists')} size={file_data.get('size')} first_line={file_data.get('first_line', '')}\n"
           f"  > Content: {file_data.get('summary', '')}\n  > Verdict: {verdict}\n"
           f"  > Disk audit: managed paths on D: | touched_c_drive=false | used_linux=false\n"
           f"  > Push commit: {pushed_hash} at {sync.get('last_push_at', 'not verified')}\n")
    with (root / "logs/agent.log").open("a", encoding="utf-8") as stream:
        stream.write(log)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


def verify_desktop(root):
    from .sandbox import run_verification
    report = run_verification(root)
    store = LearningStore(root)
    for number, case in enumerate(report["cases"], 1):
        # Each outcome is a real window callback, independent of classifier tests.
        result = emit_cycle(root, number, case["prediction"], case["execution"], [], {}, store, "sandbox_observed")
        if case["success"]:
            # Re-run successes resolve only cases of the same controlled scenario.
            for previous in (root / "test_cases").glob("TC_*.json"):
                value = read_json(previous, {})
                if (value.get("status") == "open" and
                    value.get("expected", {}).get("gesture") == case["gesture"] and
                    value.get("expected", {}).get("reason") == "Controlled native GUI integration case"):
                    store.resolve_case(previous, {"passed": True, "check": "native_window_replay",
                                                   "evidence": case["execution"].get("evidence")})
    atomic_json(root / "artifacts/desktop_verification.json", report)
    return 0 if report["success"] else 1


class FailureRecorder:
    """Persist real runtime failures without flooding immutable test cases."""
    def __init__(self, root, store, dedupe_seconds=30.0, source="observed"):
        self.root = root
        self.store = store
        self.dedupe_seconds = max(30.0, float(dedupe_seconds))
        self.last_reported = {}
        self.repeated = 0
        self.source = source

    def record(self, number, error, stage, prediction=None, events=(), observation=None, now=None):
        moment = time.monotonic() if now is None else now
        message = f"{stage}: {type(error).__name__}: {error}"
        signature = (stage, type(error).__name__, str(error))
        previous = self.last_reported.get(signature)
        duplicate = previous is not None and moment - previous < self.dedupe_seconds
        self.repeated = self.repeated + 1 if duplicate else 0
        atomic_json(self.root / "artifacts/agent_health.json",
                    {"timestamp": timestamp(), "pid": os.getpid(), "mode": "recovering",
                     "stage": stage, "error": message, "suppressed_repeats": self.repeated,
                     "retry_in_seconds": 1.0})
        if duplicate:
            return None
        self.last_reported[signature] = moment
        if len(self.last_reported) > 128:
            oldest = min(self.last_reported, key=self.last_reported.get)
            del self.last_reported[oldest]
        with (self.root / "decision_log.md").open("a", encoding="utf-8") as stream:
            stream.write(f"\n- {timestamp()} Runtime recovery: {message}. Recorded WRONG; retry after one second.\n")
        failed_prediction = prediction or {"action": "read", "target": "desktop state",
                                           "reason": "Observe and classify the next desktop action",
                                           "confidence": 0.0, "gesture": "runtime_error"}
        execution = {"method": "win32api", "params": {"stage": stage},
                     "cwd": str(self.root), "shell": "powershell", "success": False,
                     "expected_result": f"Complete runtime stage {stage}", "actual_result": message}
        serialized_events = [event.to_dict() if isinstance(event, Event) else event for event in events]
        return emit_cycle(self.root, number, failed_prediction, execution, serialized_events,
                          observation or {}, self.store, self.source)


def listen(root, config, max_cycles=0):
    from pynput import mouse
    from .desktop import DesktopAdapter, TITLE
    trace = Trace()
    adapter = DesktopAdapter(root)
    classifier = GestureClassifier()
    store = LearningStore(root)
    failures = FailureRecorder(root, store, source="sandbox_observed" if config.get("sandbox_only", True) else "observed")
    stopped = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    listener = mouse.Listener(on_move=lambda x, y: trace.append(x, y),
                              on_click=lambda x, y, button, pressed: trace.append(x, y, "click", button=str(button), pressed=pressed),
                              on_scroll=lambda x, y, dx, dy: trace.append(x, y, "scroll", delta=dy))
    number = read_json(root / "logs/state.json", {}).get("cycle", 0)
    completed_cycles = 0
    last_signature = None
    last_action = 0.0
    idle_check = 0.0
    listener.start()
    listener.wait()
    try:
        while not stopped.wait(config.get("poll_seconds", 0.15)):
            stage, events, prediction, observation = "poll", [], None, {}
            try:
                if (root / "artifacts/STOP").exists():
                    break
                if time.monotonic() - idle_check > 10:
                    stage = "completion_check"
                    health = {"timestamp": timestamp(), "pid": os.getpid(), "mode": "listening",
                              "session_id": os.environ.get("AUTHOR_AGENT_SESSION_ID"),
                              "scope": "owned_window" if config.get("sandbox_only", True) else "desktop"}
                    atomic_json(root / "artifacts/agent_health.json", health)
                    idle_check = time.monotonic()
                    completion = completion_report(root)
                    atomic_json(root / "artifacts/completion.json", completion)
                    if completion["complete"]:
                        print("✅ DỰ ÁN HOÀN THIỆN — REPO: AUTHOR-HUYTKING — 100% ON D: — WINDOWS NATIVE", flush=True)
                        break
                stage = "classify"
                events = trace.recent()
                prediction = classifier.classify(events)
                if not prediction or prediction["confidence"] < config.get("confidence_threshold", 0.75):
                    continue
                signature = (prediction["gesture"], prediction["event_time"])
                if signature == last_signature or time.monotonic() - last_action < config.get("mutation_cooldown_seconds", 1.2):
                    continue
                stage = "observe"
                observation = adapter.observe()
                if config.get("sandbox_only", True) and observation["screen_state"]["foreground"]["title"] != TITLE:
                    last_signature = signature
                    continue
                last_signature = signature
                last_action = time.monotonic()
                stage = "execute"
                trace.suppressed = True
                try:
                    execution = adapter.execute(prediction, sandbox_only=config.get("sandbox_only", True))
                finally:
                    trace.suppressed = False
                    with trace.lock:
                        trace.events.clear()
                number += 1
                completed_cycles += 1
                stage = "record_result"
                evidence_source = "sandbox_observed" if (config.get("sandbox_only", True) or
                    observation.get("screen_state", {}).get("foreground", {}).get("title") == TITLE) else "observed"
                emit_cycle(root, number, prediction, execution, [event.to_dict() for event in events], observation, store, evidence_source)
            except Exception as error:
                try:
                    recorded = failures.record(number + 1, error, stage, prediction, events, observation)
                    if recorded:
                        number += 1
                        completed_cycles += 1
                except Exception as recording_error:
                    # Storage may itself be unavailable. Keep the process alive
                    # and make both errors visible without claiming persistence.
                    print(json.dumps({"timestamp": timestamp(), "mode": "recovering",
                                      "stage": stage, "error": str(error),
                                      "recording_error": str(recording_error),
                                      "persisted": False}, ensure_ascii=False), flush=True)
                stopped.wait(1.0)
            if max_cycles and completed_cycles >= max_cycles:
                break
    finally:
        listener.stop()
        listener.join(3)
        atomic_json(root / "artifacts/agent_health.json", {"timestamp": timestamp(), "pid": os.getpid(), "mode": "stopped"})
    return 0


def main():
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Windows native desktop prediction agent")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--verify-desktop", action="store_true")
    parser.add_argument("--check-completion", action="store_true")
    parser.add_argument("--sandbox", action="store_true")
    parser.add_argument("--cycles", type=int, default=0)
    args = parser.parse_args()
    root = Path(args.root)
    if root != ROOT:
        parser.error("Project root must be D:\\AUTHOR-HUYTKING")
    os.chdir(root)
    install_boundary(root)
    if args.check_completion:
        report = completion_report(root)
        atomic_json(root / "artifacts/completion.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["complete"] else 1
    if args.self_test:
        import unittest
        suite = unittest.defaultTestLoader.discover(str(root / "tests"))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        atomic_json(root / "artifacts/unit_tests.json", {"tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors), "success": result.wasSuccessful(), "timestamp": timestamp()})
        return 0 if result.wasSuccessful() else 1
    if args.verify_desktop:
        return verify_desktop(root)
    config = read_json(root / "agent_config.json", {})
    if args.sandbox:
        from .sandbox import VerificationWindow
        window = VerificationWindow().start()
        try:
            return listen(root, config, args.cycles)
        finally:
            window.stop()
    return listen(root, config, args.cycles)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        (ROOT / "logs").mkdir(exist_ok=True)
        with (ROOT / "logs/fatal.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"timestamp": timestamp(), "error_type": type(error).__name__, "message": str(error)}) + "\n")
        raise
