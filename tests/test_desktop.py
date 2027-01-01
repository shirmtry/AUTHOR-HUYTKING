import ctypes
import os
from pathlib import Path
import unittest
import uuid
from unittest.mock import patch

from auto_agent.desktop import BoundaryError, DesktopAdapter, INPUT, TITLE, project_path

ROOT = Path("D:/AUTHOR-HUYTKING")


class DesktopBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.folder = ROOT / ".tmp" / ("desktop_test_" + uuid.uuid4().hex)
        self.folder.mkdir(parents=True)
        self.adapter = DesktopAdapter(ROOT)

    def test_rejects_other_drive_before_filesystem_access(self):
        with patch("auto_agent.desktop.os.lstat", side_effect=AssertionError("must not inspect C")):
            with self.assertRaises(BoundaryError):
                project_path(ROOT, "C:/Windows/example.txt")

    def test_rejects_parent_traversal_and_sibling_prefix(self):
        for candidate in ["D:/AUTHOR-HUYTKING/../outside.txt", "D:/AUTHOR-HUYTKING-other/file"]:
            with self.subTest(candidate=candidate), self.assertRaises(BoundaryError):
                project_path(ROOT, candidate)

    def test_rejects_reparse_without_following_it(self):
        class Reparse:
            st_file_attributes = 0x400
        with patch("auto_agent.desktop.os.lstat", return_value=Reparse()):
            with self.assertRaisesRegex(BoundaryError, "reparse"):
                project_path(ROOT, ROOT / "junction" / "file.txt")

    def test_read_file_evidence_and_mismatch_preserve_content(self):
        target = self.folder / "document.txt"
        original = "Expected first line\nsecond line\n"
        target.write_text(original, encoding="utf-8")
        result = self.adapter.read_file(target, "Expected first line")
        self.assertTrue(result["exists"])
        self.assertTrue(result["matches"])
        self.assertEqual(result["size"], len(original.encode()) + 2 if os.name == "nt" else len(original.encode()))
        self.assertEqual(result["first_line"], "Expected first line")
        mismatch = self.adapter.read_file(target, "Another document")
        self.assertFalse(mismatch["matches"])
        self.assertEqual(target.read_text(encoding="utf-8"), original)

    def test_missing_file_is_wrong(self):
        result = self.adapter.read_file(self.folder / "absent.txt")
        self.assertFalse(result["exists"])
        self.assertFalse(result["matches"])

    def test_read_execution_requires_an_explicit_content_expectation(self):
        target = self.folder / "content.txt"
        target.write_text("Expected document", encoding="utf-8")
        unverified = self.adapter.execute({"action": "read", "target": str(target)})
        verified = self.adapter.execute({"action": "read", "target": str(target),
                                         "params": {"expected_first_line": "Expected document"}})
        self.assertFalse(unverified["success"])
        self.assertTrue(verified["success"])

    def test_all_controlled_gui_traces_are_recognized_before_dispatch(self):
        from auto_agent.gestures import GestureClassifier
        from auto_agent.sandbox import verification_traces
        classifier = GestureClassifier()
        for gesture, trace in verification_traces().items():
            with self.subTest(gesture=gesture):
                prediction = classifier.classify(trace, now=1.4)
                self.assertIsNotNone(prediction)
                self.assertEqual(prediction["gesture"], gesture)

    def test_windows_input_structure_matches_architecture(self):
        self.assertEqual(ctypes.sizeof(INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_foreground_scope_blocks_input(self):
        class FakeApi:
            def GetForegroundWindow(self):
                return 1
        with patch("auto_agent.desktop.win32", return_value=FakeApi()), patch("auto_agent.desktop.window_text", return_value="Unrelated document"):
            result = self.adapter.execute({"action": "close", "target": TITLE})
        self.assertFalse(result["success"])
        self.assertTrue(result["blocked"])
        self.assertIn("outside", result["actual_result"])

    def test_title_spoof_is_blocked_by_window_class(self):
        class FakeApi:
            def GetForegroundWindow(self):
                return 1
            def GetClassNameW(self, handle, buffer, length):
                buffer.value = "UnrelatedWindowClass"
        with patch("auto_agent.desktop.win32", return_value=FakeApi()), patch("auto_agent.desktop.window_text", return_value=TITLE):
            result = self.adapter.execute({"action": "click", "target": TITLE})
        self.assertFalse(result["success"])
        self.assertTrue(result["blocked"])
        self.assertIn("class", result["actual_result"])

    def test_observed_physical_input_is_not_replayed(self):
        class FakeApi:
            def GetForegroundWindow(self):
                return 1
            def GetClassNameW(self, handle, buffer, length):
                buffer.value = "AuthorVerification_test"
        with patch("auto_agent.desktop.win32", return_value=FakeApi()), patch("auto_agent.desktop.window_text", return_value=TITLE):
            result = self.adapter.execute({"action": "click", "target": TITLE, "observed": True})
        self.assertFalse(result["success"])
        self.assertTrue(result["unverifiable"])
        self.assertIn("not repeated", result["actual_result"])


if __name__ == "__main__":
    unittest.main()
