from __future__ import annotations

import json
from pathlib import Path


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return default


def completion_report(root: Path):
    cases = [read_json(path, {}) for path in (root / "test_cases").glob("*.json")]
    mapping = read_json(root / "gestures_map.json", {})
    gesture_names = set(mapping.get("gestures", mapping))
    if isinstance(mapping.get("gestures"), list):
        gesture_names = {g["name"] if isinstance(g, dict) else g for g in mapping["gestures"]}
    learned = read_json(root / "learned_patterns.json", [])
    if isinstance(learned, dict):
        learned = learned.get("patterns", [])
    covered = set()
    for item in learned:
        pattern = item.get("pattern")
        if isinstance(pattern, dict):
            pattern = pattern.get("gesture")
        if isinstance(pattern, str) and item.get("context", {}).get("source") in ("observed", "sandbox_observed"):
            covered.add(pattern)
    markers = ("TO" + "DO", "FIX" + "ME")
    unresolved = []
    for source in (root / "src").rglob("*.py"):
        if any(marker in source.read_text(encoding="utf-8") for marker in markers):
            unresolved.append(str(source))
    readme = root / "README.md"
    readme_ok = readme.exists() and all(word in readme.read_text(encoding="utf-8") for word in ("PowerShell", "D:\\AUTHOR-HUYTKING", "start.ps1"))
    sync = read_json(root / "artifacts/sync_status.json", {})
    successful = sync.get("last_pushed_commit") or sync.get("last_success_hash")
    head = read_json(root / "logs/repo_state.json", {}).get("head")
    violations = (root / "logs/c_drive_violations.log")
    audit_clean = not violations.exists() or not any("true" in line.lower() and '"touched_c_drive"' in line for line in violations.read_text(encoding="utf-8-sig").splitlines())
    requirements = {"all_test_cases_pass": all(case.get("status") == "pass" for case in cases),
                    "observed_gesture_coverage": bool(gesture_names) and gesture_names <= covered,
                    "source_has_no_unresolved_markers": not unresolved,
                    "readme_documents_windows_run": readme_ok,
                    "final_commit_pushed": bool(head and head == successful),
                    "all_historical_audits_clean": audit_clean}
    return {"complete": all(requirements.values()), "requirements": requirements,
            "missing_gestures": sorted(gesture_names - covered),
            "open_cases": sum(case.get("status") != "pass" for case in cases),
            "source_markers": unresolved, "audit_scope": "Python-managed I/O only; no system-wide zero-C guarantee"}
