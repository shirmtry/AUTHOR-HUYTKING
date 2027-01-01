"""Windows desktop I/O with an explicit project-only filesystem boundary."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import time

TITLE = "AUTHOR-HUYTKING Verification"
IS_WINDOWS = os.name == "nt"
ULONG_PTR = ctypes.c_size_t
_DPI_ATTEMPTED = False


class BoundaryError(ValueError):
    pass


def project_path(root: Path | str, candidate: Path | str) -> Path:
    """Reject other drives before resolving; resolve junctions before access."""
    base = Path(root)
    permitted = Path("D:/AUTHOR-HUYTKING")
    if ".." in base.parts:
        raise BoundaryError("File access denied: parent traversal in root")
    try:
        base.relative_to(permitted)
    except ValueError as exc:
        raise BoundaryError("File access denied: root is outside AUTHOR-HUYTKING") from exc
    item = Path(candidate)
    if not item.is_absolute():
        item = base / item
    if item.drive.casefold() != base.drive.casefold():
        raise BoundaryError("File access denied: different drive")
    if ".." in item.parts:
        raise BoundaryError("File access denied: parent traversal")
    # The lexical test prevents resolving paths outside the allowed directory.
    try:
        item.relative_to(base)
    except ValueError as exc:
        raise BoundaryError("File access denied: outside project") from exc
    if base.drive.casefold() != "d:":
        raise BoundaryError("File access denied: project must be on D:")
    # Check every component with lstat before any operation that follows junctions.
    current = permitted
    components = [current]
    for component in item.relative_to(permitted).parts:
        current = current / component
        components.append(current)
    for component in components:
        try:
            attributes = os.lstat(component).st_file_attributes
        except FileNotFoundError:
            break
        if attributes & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
            raise BoundaryError("File access denied: reparse points are not followed")
    return item


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]


def win32():
    global _DPI_ATTEMPTED
    if not IS_WINDOWS:
        raise OSError("Windows native desktop required")
    api = ctypes.WinDLL("user32", use_last_error=True)
    # Low-level mouse hooks report physical pixels. Match all our coordinates to
    # them before creating a window or obtaining virtual desktop dimensions.
    try:
        api.SetProcessDpiAwarenessContext.argtypes = [wintypes.HANDLE]
        api.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        api.SetThreadDpiAwarenessContext.argtypes = [wintypes.HANDLE]
        api.SetThreadDpiAwarenessContext.restype = wintypes.HANDLE
        context = ctypes.c_void_p(-4)  # PER_MONITOR_AWARE_V2
        if not _DPI_ATTEMPTED:
            api.SetProcessDpiAwarenessContext(context)
            _DPI_ATTEMPTED = True
        # A library may already have set process awareness. The thread override
        # keeps our Win32 coordinates physical even in that supported case.
        api.SetThreadDpiAwarenessContext(context)
    except AttributeError:
        if not _DPI_ATTEMPTED:
            api.SetProcessDPIAware()
            _DPI_ATTEMPTED = True
    api.GetForegroundWindow.restype = wintypes.HWND
    api.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    api.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    api.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    api.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    api.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    api.GetPropW.restype = wintypes.HANDLE
    api.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    api.SendInput.restype = wintypes.UINT
    api.SetForegroundWindow.argtypes = [wintypes.HWND]
    api.IsWindowVisible.argtypes = [wintypes.HWND]
    api.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    return api


def window_text(api, handle: int) -> str:
    buffer = ctypes.create_unicode_buffer(api.GetWindowTextLengthW(handle) + 1)
    api.GetWindowTextW(handle, buffer, len(buffer))
    return buffer.value


def window_info(api, handle: int) -> dict:
    rect = wintypes.RECT()
    api.GetWindowRect(handle, ctypes.byref(rect))
    app = ctypes.create_unicode_buffer(256)
    api.GetClassNameW(handle, app, len(app))
    return {"handle": int(handle or 0), "title": window_text(api, handle),
            "app": app.value, "bounds": [rect.left, rect.top, rect.right, rect.bottom]}


def _send(api, entries: list[INPUT]) -> None:
    data = (INPUT * len(entries))(*entries)
    if api.SendInput(len(entries), data, ctypes.sizeof(INPUT)) != len(entries):
        raise OSError(ctypes.get_last_error(), "SendInput did not deliver every event")


def _mouse(api, flags: int, data: int = 0) -> None:
    _send(api, [INPUT(type=0, mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0))])


def move_pointer(x: int, y: int, api=None) -> None:
    """Inject absolute movement, visible to low-level hooks, on virtual desktop."""
    api = api or win32()
    api.GetSystemMetrics.argtypes = [ctypes.c_int]
    api.GetSystemMetrics.restype = ctypes.c_int
    left, top = api.GetSystemMetrics(76), api.GetSystemMetrics(77)
    width, height = api.GetSystemMetrics(78), api.GetSystemMetrics(79)
    if width < 2 or height < 2:
        raise OSError("Virtual desktop dimensions are unavailable")
    normalized_x = round(max(0, min(width - 1, int(x) - left)) * 65535 / (width - 1))
    normalized_y = round(max(0, min(height - 1, int(y) - top)) * 65535 / (height - 1))
    # MOVE | ABSOLUTE | VIRTUALDESK | MOVE_NOCOALESCE
    _send(api, [INPUT(type=0, mi=MOUSEINPUT(normalized_x, normalized_y, 0, 0xE001, 0, 0))])


def _key(api, virtual_key: int, up: bool = False) -> None:
    _send(api, [INPUT(type=1, ki=KEYBDINPUT(virtual_key, 0, 2 if up else 0, 0, 0))])


def _chord(api, *keys: int) -> None:
    for key in keys:
        _key(api, key)
    for key in reversed(keys):
        _key(api, key, True)


class DesktopAdapter:
    def __init__(self, root: Path | str):
        self.root = project_path(Path(root), Path(root))
        self._last_mutation = 0.0

    def read_file(self, path: str | Path, expected_first_line: str | None = None) -> dict:
        target = project_path(self.root, path)
        result = {"path": str(target), "size": 0, "first_line": "",
                  "summary": "File does not exist", "exists": target.is_file(),
                  "matches": False, "expectation_checked": expected_first_line is not None}
        if not result["exists"]:
            return result
        result["size"] = target.stat().st_size
        with target.open("rb") as stream:
            data = stream.read(65536)
        text = data.decode("utf-8-sig", errors="replace")
        result["first_line"] = text.splitlines()[0] if text.splitlines() else ""
        result["summary"] = " ".join(text.split())[:180]
        result["matches"] = expected_first_line is None or result["first_line"] == expected_first_line
        result["expectation_checked"] = expected_first_line is not None
        return result

    def observe(self, capture: bool = True) -> dict:
        api = win32()
        windows = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def callback(handle, _):
            if api.IsWindowVisible(handle) and api.GetWindowTextLengthW(handle):
                item = window_info(api, handle)
                children = []

                @callback_type
                def child_callback(child, _extra):
                    if len(children) < 80:
                        children.append(window_info(api, child))
                    return True

                api.EnumChildWindows(handle, child_callback, 0)
                item["children"] = children
                windows.append(item)
            return True

        api.EnumWindows(callback, 0)
        foreground = window_info(api, api.GetForegroundWindow())
        point = wintypes.POINT()
        api.GetCursorPos(ctypes.byref(point))
        snapshot = None
        screenshot_error = None
        try:
            if not capture:
                raise StopIteration
            import mss
            import mss.tools
            folder = project_path(self.root, self.root / "artifacts" / "screens")
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / (time.strftime("screen_%Y%m%dT%H%M%S") + f"_{time.time_ns()}.png")
            with mss.mss() as capture:
                shot = capture.grab(capture.monitors[0])
                mss.tools.to_png(shot.rgb, shot.size, output=str(target))
            snapshot = str(target)
        except StopIteration:
            pass
        except Exception as exc:
            screenshot_error = f"{type(exc).__name__}: {exc}"
        active_file = None
        title = foreground["title"]
        # A filename inferred from a title is only read if it is a full project path.
        prefix = str(self.root) + "\\"
        if title.casefold().startswith(prefix.casefold()):
            for candidate in [title, title.split(" - ")[0]]:
                try:
                    checked = project_path(self.root, candidate)
                    if checked.is_file():
                        active_file = self.read_file(checked)
                        break
                except (ValueError, OSError):
                    continue
        return {"screen_state": {"windows": windows, "foreground": foreground,
                                 "screenshot": snapshot, "screenshot_error": screenshot_error},
                "cursor": [point.x, point.y], "active_file": active_file}

    def execute(self, prediction: dict, sandbox_only: bool = True) -> dict:
        api = win32()
        action = prediction.get("action", "read")
        gesture = prediction.get("gesture", "")
        params = dict(prediction.get("params") or {})
        target = prediction.get("target")
        result = {"method": "win32api", "params": params, "cwd": str(self.root),
                  "shell": "powershell", "success": False,
                  "expected_result": prediction.get("expected_result", f"Execute {action}"),
                  "actual_result": "Not executed"}
        if action == "read":
            try:
                result["file"] = self.read_file(target, params.get("expected_first_line"))
                result["success"] = bool(result["file"]["exists"] and
                                          result["file"]["expectation_checked"] and
                                          result["file"]["matches"])
                result["actual_result"] = result["file"]["summary"]
            except (ValueError, OSError, TypeError) as exc:
                result["actual_result"] = str(exc)
            return result
        handle = api.GetForegroundWindow()
        title = window_text(api, handle)
        if sandbox_only and title != TITLE:
            result["actual_result"] = "Blocked: foreground is outside the verification window"
            result["blocked"] = True
            return result
        class_buffer = ctypes.create_unicode_buffer(256)
        api.GetClassNameW(handle, class_buffer, len(class_buffer))
        owned = title == TITLE and class_buffer.value.startswith("AuthorVerification_")
        if sandbox_only and not owned:
            result["actual_result"] = "Blocked: window class is outside the owned verification UI"
            result["blocked"] = True
            return result
        if prediction.get("observed"):
            # Hooks already observed the user's physical input. Repeating it would
            # double-click, reopen, or drag a second time without a fresh intention.
            result["actual_result"] = "Physical input observed and not repeated; no prior outcome baseline available"
            result["unverifiable"] = True
            result["params"]["observed"] = True
            return result
        if time.monotonic() - self._last_mutation < 0.08:
            time.sleep(0.08)
        rect = wintypes.RECT()
        api.GetWindowRect(handle, ctypes.byref(rect))
        default_x, default_y = rect.left + 180, rect.top + 150
        if isinstance(target, (list, tuple)) and len(target) == 2:
            x, y = int(target[0]), int(target[1])
        elif isinstance(target, dict) and "x" in target:
            x, y = int(target["x"]), int(target["y"])
        else:
            x, y = int(params.get("x", default_x)), int(params.get("y", default_y))
        if sandbox_only and not (rect.left + 8 <= x < rect.right - 8 and rect.top + 40 <= y < rect.bottom - 8):
            result["actual_result"] = "Blocked: target is outside the owned window client area"
            result["blocked"] = True
            return result
        evidence_key = {"hover_click": "click", "single_click": "click",
                        "double_click": "open", "slow_down": "scroll",
                        "swipe_right": "switch_tab", "circle": "palette",
                        "v_shape": "terminal", "slash": "close",
                        "right_hold": "context"}.get(gesture, action)
        before = int(api.GetPropW(handle, "AUTHOR_AGENT_" + evidence_key) or 0)
        try:
            api.SetCursorPos(x, y)
            if gesture == "circle":
                _chord(api, 0x11, 0x10, 0x50)
            elif gesture == "v_shape":
                # The verification terminal is an owned UI panel; no OS shell starts.
                _chord(api, 0x11, 0xC0)
            elif gesture == "right_hold":
                _mouse(api, 0x0008)
                time.sleep(1.02)
                _mouse(api, 0x0010)
            elif action == "click":
                _mouse(api, 0x0002)
                _mouse(api, 0x0004)
            elif action == "open":
                for _ in range(2):
                    _mouse(api, 0x0002)
                    _mouse(api, 0x0004)
                    time.sleep(0.045)
            elif action == "scroll":
                _mouse(api, 0x0800, int(params.get("delta", -120)))
            elif action == "drag":
                _mouse(api, 0x0002)
                end_x = min(rect.right - 20, x + 100)
                end_y = min(rect.bottom - 20, y + 40)
                for step in range(1, 11):
                    api.SetCursorPos(x + (end_x - x) * step // 10, y + (end_y - y) * step // 10)
                    time.sleep(0.015)
                _mouse(api, 0x0004)
            elif action == "switch_tab":
                _chord(api, 0x11, 0x09)
            elif action == "close":
                _chord(api, 0x12, 0x73)
            elif action == "type":
                text = str(params.get("text", ""))
                if not owned or len(text) > 256 or any(ord(char) < 32 for char in text):
                    raise ValueError("Typing requires the owned window and plain text up to 256 characters")
                for char in text:
                    code = ord(char)
                    _send(api, [INPUT(type=1, ki=KEYBDINPUT(0, code, 4, 0, 0)),
                                INPUT(type=1, ki=KEYBDINPUT(0, code, 6, 0, 0))])
            else:
                raise ValueError("Unsupported action")
            self._last_mutation = time.monotonic()
            time.sleep(0.13)
            after = int(api.GetPropW(handle, "AUTHOR_AGENT_" + evidence_key) or 0)
            if owned:
                success = after > before
                result["evidence"] = {"event": evidence_key, "before": before, "after": after}
                result["actual_result"] = f"Native window received {evidence_key}: {before} -> {after}"
            else:
                success = False
                result["actual_result"] = "Input delivered; application outcome needs an explicit verifier"
            result["success"] = success
            result["params"].update({"x": x, "y": y, "gesture": gesture, "action": action})
        except (ValueError, OSError) as exc:
            result["actual_result"] = f"{type(exc).__name__}: {exc}"
        return result
