"""Application file boundary; this does not monitor Windows kernel I/O."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
from datetime import datetime, timezone

ROOT = Path(r"D:\AUTHOR-HUYTKING")


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def checked(root: Path, path) -> Path:
    boundary = Path(os.path.abspath(os.fspath(root)))
    if boundary.drive.casefold() != "d:":
        raise PermissionError("Application boundary must be on D:.")
    if not boundary.is_relative_to(ROOT):
        raise PermissionError("Application boundary must remain inside the project.")
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = boundary / candidate
    candidate = Path(os.path.abspath(os.fspath(candidate)))
    # Reject lexical escapes before performing even a metadata operation.
    if not candidate.is_relative_to(boundary):
        raise PermissionError(f"Path is outside project boundary: {candidate}")
    for ancestor in [*reversed(candidate.parents), candidate]:
        try:
            attributes = os.lstat(ancestor)
        except FileNotFoundError:
            break
        if getattr(attributes, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise PermissionError(f"Application paths cannot cross reparse points: {ancestor}")
    return candidate


def atomic_json(path: Path, value):
    path = checked(ROOT, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def install_boundary(root=ROOT):
    """Deny Python-managed file access outside root, including junction escapes."""
    boundary = checked(Path(root), Path(root))
    local = threading.local()

    def hook(event, args):
        if getattr(local, "busy", False):
            return
        indexes = {"open": (0,), "os.listdir": (0,), "os.scandir": (0,),
                   "os.remove": (0,), "os.rmdir": (0,), "os.mkdir": (0,),
                   "os.rename": (0, 1), "os.link": (0, 1),
                   "os.symlink": (0, 1), "os.chdir": (0,)}.get(event)
        process_event = event in ("subprocess.Popen", "os.system", "os.startfile", "os.startfile/2")
        if indexes is None and not process_event:
            return
        local.busy = True
        try:
            try:
                if process_event:
                    if event != "subprocess.Popen":
                        raise PermissionError("Implicit OS shells and file associations are disabled.")
                    executable, _arguments, working_directory, _environment = args
                    if executable is None:
                        if isinstance(_arguments, (list, tuple)) and _arguments:
                            executable = _arguments[0]
                        elif isinstance(_arguments, str):
                            first_argument = re.match(r'^\s*(?:"([^"]+)"|([^\s"]+))', _arguments)
                            if first_argument:
                                executable = first_argument.group(1) or first_argument.group(2)
                        if executable is None:
                            raise PermissionError("Cannot identify the subprocess executable.")
                    value = os.fsdecode(executable)
                    executable_path = Path(value)
                    if not executable_path.is_absolute():
                        raise PermissionError("Executable must have an absolute project path.")
                    checked(boundary, executable_path)
                    if executable_path.name.casefold() not in ("python.exe", "pythonw.exe", "git.exe", "gh.exe"):
                        raise PermissionError("Only project Python, Git, and GitHub CLI executables are permitted.")
                    checked(boundary, working_directory or os.getcwd())
                else:
                    for index in indexes:
                        raw = args[index]
                        if raw is None or isinstance(raw, int):
                            continue
                        value = os.fsdecode(raw)
                        checked(boundary, value)
            except PermissionError:
                event_record = {"timestamp": timestamp(), "severity": "CRITICAL",
                                "operation": event, "blocked_path": locals().get("value", str(args[0])),
                                "blocked_before_operation": True,
                                "touched_c_drive": False, "used_linux": False}
                with (boundary / "logs/c_drive_violations.log").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event_record) + "\n")
                raise
        finally:
            local.busy = False

    sys.addaudithook(hook)
