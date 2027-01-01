"""Read-only completion checks that fail closed on absent evidence."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

from .audit import ROOT, checked


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError):
        return default


def _current_head(root: Path) -> str | None:
    try:
        head = checked(root, root / ".git/HEAD").read_text(encoding="ascii").strip()
        if head.startswith("ref: "):
            reference = head[5:]
            if not reference.startswith("refs/") or ".." in Path(reference).parts:
                return None
            ref_path = checked(root, root / ".git" / reference)
            if ref_path.is_file():
                head = ref_path.read_text(encoding="ascii").strip()
            else:
                packed = root / ".git/packed-refs"
                head = ""
                if packed.is_file():
                    for line in packed.read_text(encoding="ascii").splitlines():
                        fields = line.split()
                        if len(fields) == 2 and fields[1] == reference:
                            head = fields[0]
                            break
        return head if re.fullmatch(r"[0-9a-f]{40,64}", head) else None
    except (OSError, UnicodeError):
        return None


def _working_tree_clean(root: Path) -> bool:
    for candidate in (root / "tools/git/cmd/git.exe", root / "tools/git/git.exe"):
        executable = checked(root, candidate)
        if executable.is_file():
            try:
                result = subprocess.run([str(executable), "status", "--porcelain=v1", "--untracked-files=normal"],
                                        cwd=root, capture_output=True, text=True, timeout=15,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return result.returncode == 0 and not result.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                return False
    return False


def _audit_issues(root: Path) -> list[str]:
    issues = []
    expression = re.compile(r'''["']?\b(touched_c_drive|used_linux)\b["']?\s*[:=]\s*true\b''', re.IGNORECASE)
    paths = [path for path in (root / "logs").rglob("*") if path.is_file() and path.suffix.lower() in (".json", ".jsonl", ".log")]
    if (root / "push_errors.log").is_file():
        paths.append(root / "push_errors.log")
    for path in paths:
        try:
            if expression.search(path.read_text(encoding="utf-8-sig")):
                issues.append(str(path))
        except (OSError, UnicodeError):
            issues.append(str(path))
    return sorted(set(issues))


def _gesture_names(mapping) -> set[str]:
    if not isinstance(mapping, dict):
        return set()
    gestures = mapping.get("gestures", mapping)
    if isinstance(gestures, dict):
        return {name for name, entry in gestures.items() if isinstance(entry, dict) and "action" in entry}
    if isinstance(gestures, list):
        return {entry["name"] if isinstance(entry, dict) else entry for entry in gestures
                if isinstance(entry, str) or (isinstance(entry, dict) and isinstance(entry.get("name"), str))}
    return set()


def completion_report(root: Path):
    root = checked(Path(root), Path(root))
    cases = [read_json(path, {}) for path in (root / "test_cases").glob("*.json")]
    gesture_names = _gesture_names(read_json(root / "gestures_map.json", {}))
    learned = read_json(root / "learned_patterns.json", [])
    if isinstance(learned, dict):
        learned = learned.get("patterns", [])
    covered = set()
    for item in learned if isinstance(learned, list) else []:
        if not isinstance(item, dict):
            continue
        pattern = item.get("pattern")
        if isinstance(pattern, dict):
            pattern = pattern.get("gesture")
        context = item.get("context", {})
        if not isinstance(context, dict):
            continue
        source = context.get("source")
        if isinstance(pattern, str) and source in ("observed", "sandbox_observed") and item.get("source", source) == source:
            covered.add(pattern)
    markers = ("TO" + "DO", "FIX" + "ME")
    unresolved = []
    for source in (root / "src").rglob("*.py"):
        try:
            if any(marker in source.read_text(encoding="utf-8") for marker in markers):
                unresolved.append(str(source))
        except (OSError, UnicodeError):
            unresolved.append(str(source))
    readme = root / "README.md"
    try:
        readme_ok = all(word in readme.read_text(encoding="utf-8") for word in ("PowerShell", str(ROOT), "start.ps1"))
    except (OSError, UnicodeError):
        readme_ok = False
    sync = read_json(root / "artifacts/sync_status.json", {})
    sync = sync if isinstance(sync, dict) else {}
    successful = sync.get("last_pushed_hash") or sync.get("last_pushed_commit") or sync.get("last_success_hash")
    head = _current_head(root)
    tree_clean = _working_tree_clean(root)
    issues = _audit_issues(root)
    all_cases_pass = all(isinstance(case, dict) and case.get("status") == "pass" for case in cases)
    requirements = {"all_test_cases_pass": all_cases_pass,
                    "observed_gesture_coverage": bool(gesture_names) and gesture_names <= covered,
                    "source_has_no_unresolved_markers": not unresolved,
                    "readme_documents_windows_run": readme_ok,
                    "final_commit_pushed": bool(head and head == successful and tree_clean and sync.get("state") == "pushed"),
                    "all_historical_audits_clean": not issues}
    return {"complete": all(requirements.values()), "requirements": requirements,
            "missing_gestures": sorted(gesture_names - covered),
            "open_cases": sum(not isinstance(case, dict) or case.get("status") != "pass" for case in cases),
            "source_markers": unresolved, "audit_issues": issues,
            "current_head": head, "working_tree_clean": tree_clean,
            "audit_scope": "Python-managed I/O only; no system-wide zero-C guarantee"}
