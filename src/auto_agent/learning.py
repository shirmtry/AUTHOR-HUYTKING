"""Append-only evidence storage with explicit provenance and path checks."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import uuid

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class LearningStore:
    def __init__(self, root: Path | str):
        lexical_root = Path(os.path.abspath(os.fspath(root)))
        if lexical_root.drive.upper() != "D:":
            raise ValueError("Learning storage must be located on D:.")
        project_root = Path("D:/AUTHOR-HUYTKING")
        if lexical_root != project_root and project_root not in lexical_root.parents:
            raise ValueError("Learning storage must remain inside D:/AUTHOR-HUYTKING.")
        self._reject_reparse_paths(lexical_root)
        self.root = lexical_root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._path("test_cases").mkdir(exist_ok=True)
        self._path(".tmp").mkdir(exist_ok=True)
        with _LOCKS_GUARD:
            self.lock = _LOCKS.setdefault(str(self.root).casefold(), threading.RLock())
        with self.lock:
            if not self._path("learned_patterns.json").exists():
                self._atomic_json(self._path("learned_patterns.json"), [])

    def _path(self, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            path = self.root / path
        lexical_path = Path(os.path.abspath(os.fspath(path)))
        # Reject a different drive or parent traversal before filesystem calls.
        if lexical_path.drive.upper() != "D:" or (lexical_path != self.root and self.root not in lexical_path.parents):
            raise ValueError("Path escapes the project root.")
        self._reject_reparse_paths(lexical_path)
        resolved = lexical_path.resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ValueError("Path escapes the project root.")
        return resolved

    @staticmethod
    def _reject_reparse_paths(path: Path) -> None:
        # Check one ancestor at a time, preventing traversal into an existing
        # junction or symbolic link that could redirect a D: name elsewhere.
        for ancestor in [*reversed(path.parents), path]:
            try:
                attributes = os.lstat(ancestor)
            except FileNotFoundError:
                break
            if getattr(attributes, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Learning paths cannot cross a reparse point.")

    @staticmethod
    def _stamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _atomic_json(self, path: Path, data) -> None:
        checked_path = self._path(path)
        handle, temporary_name = tempfile.mkstemp(prefix="learning-", suffix=".json", dir=self._path(".tmp"))
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, checked_path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    def record_correct(self, pattern, action, context: dict) -> dict:
        source = context.get("source")
        if source not in ("observed", "synthetic", "sandbox_observed"):
            raise ValueError("Correct evidence requires context.source: observed, sandbox_observed, or synthetic.")
        with self.lock:
            path = self._path("learned_patterns.json")
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("learned_patterns.json must contain a JSON array.")
            matching = [record for record in records if record.get("pattern") == pattern and record.get("action") == action and record.get("source") == source]
            weight = max((record.get("weight", 0) for record in matching), default=0) + 1
            record = {"pattern": pattern, "action": action, "context": context, "source": source, "weight": weight, "recorded_at": self._stamp()}
            records.append(record)
            self._atomic_json(path, records)
            return record

    def record_wrong(self, input_data, expected, actual, why_wrong: str, fix_attempt: str) -> Path:
        label = expected.get("gesture", expected.get("action", "prediction")) if isinstance(expected, dict) else "prediction"
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label)).strip("-")[:48] or "prediction"
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self._path(f"test_cases/TC_{timestamp}_{slug}_{uuid.uuid4().hex[:8]}.json")
        case = {"input": input_data, "expected": expected, "actual": actual, "why_wrong": why_wrong, "fix_attempt": fix_attempt, "status": "open"}
        with self.lock:
            # Exclusive creation ensures an existing case can never be overwritten.
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(case, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
        return path

    def resolve_case(self, path: Path | str, evidence: dict) -> None:
        checked_path = self._path(path)
        if checked_path.parent != self._path("test_cases") or not checked_path.name.startswith("TC_") or checked_path.suffix.lower() != ".json":
            raise ValueError("Only a project test case may be resolved.")
        if not isinstance(evidence, dict) or evidence.get("passed") is not True or not evidence.get("check"):
            raise ValueError("Resolution requires passed=True and a named check.")
        with self.lock:
            case = json.loads(checked_path.read_text(encoding="utf-8"))
            if case.get("status") == "pass":
                return
            if case.get("status") != "open":
                raise ValueError("Only an open case may transition to pass.")
            # Keep evidence in a separate append-only journal: the only changed
            # field in the original test case is its status.
            journal = self._path("test_cases/resolutions.jsonl")
            with journal.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps({"case": checked_path.name, "evidence": evidence, "timestamp": self._stamp()}, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            case["status"] = "pass"
            self._atomic_json(checked_path, case)
