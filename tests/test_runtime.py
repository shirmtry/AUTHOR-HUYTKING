import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from auto_agent.audit import ROOT, checked
from auto_agent.completion import _audit_issues, _current_head, completion_report
from auto_agent.gestures import Event
from auto_agent.learning import LearningStore
from auto_agent.__main__ import FailureRecorder, Trace, listen


class RuntimeBoundaryTests(unittest.TestCase):
    def test_checked_rejects_other_drive_before_metadata(self):
        with mock.patch("auto_agent.audit.os.lstat", side_effect=AssertionError("Forbidden metadata probe")):
            with self.assertRaises(PermissionError):
                checked(ROOT, "C:/forbidden.txt")
            with self.assertRaises(PermissionError):
                checked(ROOT, "D:/AUTHOR-HUYTKING-other/forbidden.txt")

    def test_checked_rejects_reparse_ancestors(self):
        class Reparse:
            st_file_attributes = 0x400
        with mock.patch("auto_agent.audit.os.lstat", return_value=Reparse()):
            with self.assertRaisesRegex(PermissionError, "reparse"):
                checked(ROOT, ROOT / "junction/file.txt")

    def test_subprocess_and_file_guards_in_disposable_interpreter(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="audit-child-") as directory:
            folder = Path(directory)
            (folder / "logs").mkdir()
            program = r'''
import json
from pathlib import Path
import sys
from auto_agent.audit import install_boundary
root = Path(sys.argv[1])
install_boundary(root)
blocked = []
checks = [
    lambda: open("C:/forbidden-agent-test.txt", "w"),
    lambda: sys.audit("subprocess.Popen", "C:/forbidden.exe", [], str(root), None),
    lambda: sys.audit("subprocess.Popen", None, '"C:/forbidden.exe" --test', str(root), None),
    lambda: sys.audit("subprocess.Popen", "git.exe", [], str(root), None),
    lambda: sys.audit("subprocess.Popen", str(root / "bash.exe"), [], str(root), None),
    lambda: sys.audit("subprocess.Popen", str(root / "git.exe"), [], "D:/outside", None),
    lambda: sys.audit("os.system", b"echo forbidden implicit shell"),
]
for check in checks:
    try:
        check()
    except PermissionError:
        blocked.append(True)
    else:
        blocked.append(False)
sys.audit("subprocess.Popen", str(root / "git.exe"), [], str(root), None)
sys.audit("subprocess.Popen", None, '"' + str(root / "git.exe") + '" status', str(root), None)
(root / "allowed.txt").write_text("allowed", encoding="utf-8")
print(json.dumps(blocked))
'''
            result = subprocess.run([sys.executable, "-c", program, str(folder)], cwd=folder,
                                    capture_output=True, text=True, timeout=20,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [True] * 7)
            self.assertEqual((folder / "allowed.txt").read_text(encoding="utf-8"), "allowed")
            entries = [json.loads(line) for line in (folder / "logs/c_drive_violations.log").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(entries), 7)
            self.assertTrue(all(entry["blocked_before_operation"] for entry in entries))
            self.assertTrue(all(entry["touched_c_drive"] is False for entry in entries))


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="completion-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for relative in ("logs", "artifacts", "test_cases", "src", ".git/refs/heads"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        self.hash = "a" * 40
        (self.root / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="ascii")
        (self.root / ".git/refs/heads/main").write_text(self.hash + "\n", encoding="ascii")
        (self.root / "README.md").write_text("PowerShell " + str(ROOT) + " start.ps1", encoding="utf-8")
        self.write("gestures_map.json", {"circle": {"action": "type"}})
        self.write("learned_patterns.json", [{"pattern": "circle", "source": "sandbox_observed", "context": {"source": "sandbox_observed"}}])
        self.write("artifacts/sync_status.json", {"state": "pushed", "last_pushed_hash": self.hash})

    def write(self, relative, value):
        (self.root / relative).write_text(json.dumps(value), encoding="utf-8")

    def report(self, clean=True):
        with mock.patch("auto_agent.completion._working_tree_clean", return_value=clean):
            return completion_report(self.root)

    def test_complete_requires_current_head_and_canonical_pushed_hash(self):
        self.assertTrue(self.report()["complete"])
        (self.root / ".git/refs/heads/main").write_text("b" * 40, encoding="ascii")
        self.write("logs/repo_state.json", {"head": self.hash})
        self.assertFalse(self.report()["requirements"]["final_commit_pushed"])

    def test_uncommitted_changes_prevent_completion(self):
        self.assertFalse(self.report(clean=False)["requirements"]["final_commit_pushed"])

    def test_synthetic_coverage_cannot_complete(self):
        self.write("learned_patterns.json", [{"pattern": "circle", "context": {"source": "synthetic"}}])
        report = self.report()
        self.assertFalse(report["requirements"]["observed_gesture_coverage"])
        self.assertEqual(report["missing_gestures"], ["circle"])

    def test_metadata_keys_do_not_count_as_gestures(self):
        self.write("gestures_map.json", {"schema_version": 1, "circle": {"action": "type"}})
        self.assertTrue(self.report()["requirements"]["observed_gesture_coverage"])

    def test_invalid_and_open_cases_fail_closed(self):
        self.write("test_cases/TC_open.json", {"status": "open"})
        self.write("test_cases/TC_invalid.json", ["invalid case"])
        report = self.report()
        self.assertFalse(report["requirements"]["all_test_cases_pass"])
        self.assertEqual(report["open_cases"], 2)

    def test_historical_flags_are_checked_in_every_runtime_log(self):
        self.write("logs/c_drive_violations.log", {"blocked_before_operation": True, "touched_c_drive": False, "used_linux": False})
        self.assertEqual(_audit_issues(self.root), [])
        self.write("logs/cycles.jsonl", {"disk_audit": {"touched_c_drive": False, "used_linux": True}})
        report = self.report()
        self.assertFalse(report["requirements"]["all_historical_audits_clean"])
        self.assertEqual(report["audit_issues"], [str(self.root / "logs/cycles.jsonl")])

    def test_packed_and_detached_head(self):
        (self.root / ".git/refs/heads/main").unlink()
        (self.root / ".git/packed-refs").write_text(self.hash + " refs/heads/main\n", encoding="ascii")
        self.assertEqual(_current_head(self.root), self.hash)
        (self.root / ".git/HEAD").write_text(self.hash, encoding="ascii")
        self.assertEqual(_current_head(self.root), self.hash)

    def test_missing_sync_cannot_complete(self):
        (self.root / "artifacts/sync_status.json").unlink()
        self.assertFalse(self.report()["requirements"]["final_commit_pushed"])


class RuntimeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="recovery-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for relative in ("logs", "artifacts"):
            (self.root / relative).mkdir()

    def test_repeated_error_records_once_per_thirty_seconds(self):
        store = LearningStore(self.root)
        recorder = FailureRecorder(self.root, store)
        with mock.patch("builtins.print"):
            self.assertIsNotNone(recorder.record(1, RuntimeError("capture failed"), "observe", now=0))
            self.assertIsNone(recorder.record(2, RuntimeError("capture failed"), "observe", now=1))
            health = json.loads((self.root / "artifacts/agent_health.json").read_text(encoding="utf-8"))
            self.assertEqual(health["mode"], "recovering")
            self.assertEqual(health["suppressed_repeats"], 1)
            self.assertIsNotNone(recorder.record(2, RuntimeError("capture failed"), "observe", now=30))
        self.assertEqual(len(list((self.root / "test_cases").glob("TC_*.json"))), 2)
        self.assertEqual(json.loads((self.root / "learned_patterns.json").read_text(encoding="utf-8")), [])
        self.assertEqual((self.root / "decision_log.md").read_text(encoding="utf-8").count("Runtime recovery"), 2)

    def check_loop_recovery(self, failing_stage):
        from auto_agent.desktop import TITLE
        class StopEvent:
            def __init__(self):
                self.waits = []
            def wait(self, seconds):
                self.waits.append(seconds)
                return len(self.waits) > 10
            def set(self):
                pass
        stopped = StopEvent()
        listener = mock.Mock()
        adapter = mock.Mock()
        observation = {"screen_state": {"foreground": {"title": TITLE}}}
        execution = {"method": "win32api", "params": {}, "cwd": str(self.root),
                     "shell": "powershell", "success": True, "actual_result": "Verified callback"}
        adapter.observe.side_effect = [RuntimeError("capture unavailable"), observation] if failing_stage == "observe" else [observation, observation]
        adapter.execute.side_effect = [RuntimeError("input unavailable"), execution] if failing_stage == "execute" else [execution]
        classifier = mock.Mock()
        classifier.classify.side_effect = [
            {"gesture": "hover_click", "action": "click", "target": [50, 50], "confidence": 0.9, "reason": "test", "event_time": index}
            for index in (1, 2)]
        trace = Trace()
        with mock.patch.dict(sys.modules, {"pynput": SimpleNamespace(mouse=SimpleNamespace(Listener=mock.Mock(return_value=listener)))}), \
             mock.patch("auto_agent.desktop.DesktopAdapter", return_value=adapter), \
             mock.patch("auto_agent.__main__.GestureClassifier", return_value=classifier), \
             mock.patch("auto_agent.__main__.Trace", return_value=trace), \
             mock.patch.object(trace, "recent", return_value=[Event(50, 50, 0)]), \
             mock.patch("auto_agent.__main__.threading.Event", return_value=stopped), \
             mock.patch("auto_agent.__main__.signal.signal"), \
             mock.patch("auto_agent.__main__.completion_report", return_value={"complete": False}), \
             mock.patch("builtins.print"):
            self.assertEqual(listen(self.root, {"poll_seconds": 0.01, "mutation_cooldown_seconds": 0}, max_cycles=2), 0)
        self.assertFalse(trace.suppressed)
        self.assertIn(1.0, stopped.waits)
        self.assertTrue(all(seconds <= 5 for seconds in stopped.waits))
        records = [json.loads(line) for line in (self.root / "logs/cycles.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([entry["verification"]["verdict"] for entry in records], ["WRONG", "CORRECT"])
        self.assertTrue(all(entry["source"] == "sandbox_observed" for entry in records))
        last_input = json.loads((self.root / "artifacts/last_input.json").read_text(encoding="utf-8"))
        self.assertEqual(set(last_input), {"screen_state", "cursor_trace", "active_file", "last_prediction", "repo_state", "disk_check"})
        self.assertEqual(last_input["last_prediction"]["event_time"], 1)
        listener.stop.assert_called_once()

    def test_observation_exception_is_recorded_and_next_action_runs(self):
        self.check_loop_recovery("observe")

    def test_execution_exception_resets_hook_suppression_and_next_action_runs(self):
        self.check_loop_recovery("execute")


if __name__ == "__main__":
    unittest.main()
