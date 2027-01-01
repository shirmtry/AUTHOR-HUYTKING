from auto_agent.audit import ROOT, atomic_json
from auto_agent.learning import LearningStore

store = LearningStore(ROOT)
case = store.record_wrong(
    {"screen_state_snapshot": "Foreground title contained Vietnamese text", "cursor_trace": []},
    {"action": "read", "gesture": "unicode_console", "target": "workspace_verification stdout"},
    {"actual_result": "UnicodeEncodeError in encodings/cp1252.py while printing native window title", "exit_code": 1},
    "Windows console used cp1252 and JSON emitted non-ASCII characters.",
    "Set Python UTF-8 mode and emit ASCII-escaped machine status; replay workspace verification.")
atomic_json(ROOT / "artifacts/encoding_case.json", {"path": str(case)})
print(str(case))
