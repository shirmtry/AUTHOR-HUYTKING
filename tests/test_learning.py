from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from auto_agent.learning import LearningStore


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path("D:/AUTHOR-HUYTKING/.tmp"), prefix="learning-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.store = LearningStore(self.root)

    def records(self):
        return json.loads((self.root / "learned_patterns.json").read_text(encoding="utf-8"))

    def test_recording_appends_and_increments_weight(self):
        self.store.record_correct("circle", "type", {"source": "synthetic", "run": 1})
        self.store.record_correct("circle", "type", {"source": "synthetic", "run": 2})
        records = self.records()
        self.assertEqual([entry["weight"] for entry in records], [1, 2])
        self.assertEqual(records[0]["context"]["run"], 1)

    def test_synthetic_evidence_is_never_mixed_with_observed_weight(self):
        self.store.record_correct("circle", "type", {"source": "synthetic"})
        self.store.record_correct("circle", "type", {"source": "observed"})
        self.assertEqual([entry["weight"] for entry in self.records()], [1, 1])

    def test_provenance_is_required(self):
        with self.assertRaises(ValueError):
            self.store.record_correct("circle", "type", {})

    def test_wrong_cases_are_never_overwritten(self):
        first = self.store.record_wrong({"sample": 1}, {"gesture": "circle"}, {}, "wrong", "check")
        before = first.read_bytes()
        second = self.store.record_wrong({"sample": 2}, {"gesture": "circle"}, {}, "wrong", "check")
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), before)

    def test_resolving_only_changes_status(self):
        path = self.store.record_wrong({"sample": 1}, {}, {}, "wrong", "check")
        initial = json.loads(path.read_text(encoding="utf-8"))
        self.store.resolve_case(path, {"passed": True, "check": "regression-command"})
        actual = json.loads(path.read_text(encoding="utf-8"))
        initial["status"] = "pass"
        self.assertEqual(actual, initial)
        evidence = json.loads((self.root / "test_cases/resolutions.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(evidence["evidence"]["check"], "regression-command")

    def test_resolving_requires_passing_evidence(self):
        path = self.store.record_wrong({}, {}, {}, "wrong", "check")
        with self.assertRaises(ValueError):
            self.store.resolve_case(path, {"passed": False, "check": "failed"})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "open")

    def test_parent_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.resolve_case("../TC_escape.json", {"passed": True, "check": "test"})

    def test_other_drive_is_rejected_before_metadata_access(self):
        with mock.patch("auto_agent.learning.os.lstat", side_effect=AssertionError("Forbidden metadata probe")):
            with self.assertRaises(ValueError):
                self.store._path("C:/forbidden.json")
            with self.assertRaises(ValueError):
                LearningStore("C:/forbidden")

    def test_outside_project_root_is_rejected_before_metadata_access(self):
        with mock.patch("auto_agent.learning.os.lstat", side_effect=AssertionError("Forbidden metadata probe")):
            with self.assertRaises(ValueError):
                LearningStore("D:/outside-project")

    def test_threaded_writers_keep_every_record(self):
        def record(index):
            self.store.record_correct("hover_click", "click", {"source": "synthetic", "index": index})
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(record, range(24)))
        records = self.records()
        self.assertEqual(len(records), 24)
        self.assertEqual(sorted(entry["weight"] for entry in records), list(range(1, 25)))


if __name__ == "__main__":
    unittest.main()
