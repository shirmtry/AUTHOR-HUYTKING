"""Capture a real desktop snapshot and verify project documentation content."""
from pathlib import Path
import json
import struct

from auto_agent.audit import ROOT, atomic_json, install_boundary
from auto_agent.desktop import DesktopAdapter
from auto_agent.learning import LearningStore
from auto_agent.completion import read_json
from auto_agent.__main__ import emit_cycle

install_boundary(ROOT)
adapter = DesktopAdapter(ROOT)
observation = adapter.observe()
target = ROOT / "README.md"
prediction = {"action": "read", "target": str(target),
              "reason": "Verify Windows PowerShell setup documentation on the required project drive",
              "confidence": 1.0, "params": {"expected_first_line": "# AUTHOR-HUYTKING"}}
execution = adapter.execute(prediction)
content = target.read_text(encoding="utf-8")
required = ("PowerShell", "start.ps1", "stop.ps1", "--verify-desktop", "D:\\AUTHOR-HUYTKING")
execution["success"] = execution["success"] and all(item in content for item in required)
execution["expected_result"] = "README exists, first line is # AUTHOR-HUYTKING, documents Windows PowerShell setup, run, stop, tests and D drive"
execution["actual_result"] = f"exists={execution['file']['exists']} size={execution['file']['size']} first_line={execution['file']['first_line']}; required sections verified={execution['success']}"
cycle = read_json(ROOT / "logs/state.json", {}).get("cycle", 0) + 1
result = emit_cycle(ROOT, cycle, prediction, execution, [], observation, LearningStore(ROOT))
screen = observation["screen_state"]
screenshot = screen["screenshot"]
details = {"window_count": len(screen["windows"]), "foreground": screen["foreground"],
           "screenshot": screenshot, "screenshot_error": screen["screenshot_error"],
           "file_check": execution["file"], "verdict": result["verification"]["verdict"]}
if screenshot:
    header = Path(screenshot).read_bytes()[:24]
    details["png_valid"] = header[:8] == b"\x89PNG\r\n\x1a\n"
    details["image_size"] = list(struct.unpack(">II", header[16:24]))
atomic_json(ROOT / "artifacts/workspace_verification.json", details)
print(json.dumps(details, ensure_ascii=False))
