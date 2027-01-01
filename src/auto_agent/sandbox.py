"""Owned native Windows window used to verify delivered desktop actions."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import math
from pathlib import Path
import threading
import time

from .desktop import DesktopAdapter, TITLE, project_path, win32

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL),
                ("rcPaint", wintypes.RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class VerificationWindow:
    def __init__(self):
        self.handle = 0
        self.ready = threading.Event()
        self.error = None
        self.events = {}
        self._right_down = 0.0
        self._thread = threading.Thread(target=self._run, name="verification-window", daemon=True)
        self._callback = None

    def start(self):
        self._thread.start()
        if not self.ready.wait(6):
            raise RuntimeError("Verification window did not initialize")
        if self.error:
            raise RuntimeError(self.error)
        self.focus()
        return self

    def focus(self):
        api = win32()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentThreadId.argtypes = []
        kernel.GetCurrentThreadId.restype = wintypes.DWORD
        api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        api.GetWindowThreadProcessId.restype = wintypes.DWORD
        api.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        api.AttachThreadInput.restype = wintypes.BOOL
        api.BringWindowToTop.argtypes = [wintypes.HWND]
        api.BringWindowToTop.restype = wintypes.BOOL
        api.SetActiveWindow.argtypes = [wintypes.HWND]
        api.SetActiveWindow.restype = wintypes.HWND
        api.SetFocus.argtypes = [wintypes.HWND]
        api.SetFocus.restype = wintypes.HWND
        api.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        api.PeekMessageW.restype = wintypes.BOOL
        current_thread = kernel.GetCurrentThreadId()
        foreground = api.GetForegroundWindow()
        foreground_thread = api.GetWindowThreadProcessId(foreground, None) if foreground else 0
        target_thread = api.GetWindowThreadProcessId(self.handle, None)
        message = wintypes.MSG()
        api.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        attached = []
        self.focus_diagnostics = {"current_thread": current_thread, "foreground_thread": foreground_thread,
                                  "target_thread": target_thread, "attached": []}
        try:
            for other_thread in dict.fromkeys([target_thread, foreground_thread]):
                if other_thread and other_thread != current_thread:
                    success = bool(api.AttachThreadInput(current_thread, other_thread, True))
                    self.focus_diagnostics["attached"].append({"thread": other_thread, "success": success})
                    if success:
                        attached.append(other_thread)
            api.ShowWindow(self.handle, 9)
            api.BringWindowToTop(self.handle)
            self.focus_diagnostics["set_foreground_return"] = bool(api.SetForegroundWindow(self.handle))
            api.SetActiveWindow(self.handle)
            api.SetFocus(self.handle)
        finally:
            for other_thread in reversed(attached):
                api.AttachThreadInput(current_thread, other_thread, False)
        time.sleep(0.15)
        self.focus_diagnostics["actual_foreground"] = int(api.GetForegroundWindow() or 0)
        self.focus_diagnostics["expected_foreground"] = int(self.handle)
        return api.GetForegroundWindow() == self.handle

    def stop(self):
        if self.handle:
            api = win32()
            api.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            api.PostMessageW(self.handle, 0x8001, 0, 0)
            self._thread.join(4)

    def _run(self):
        try:
            self._message_loop()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self.ready.set()

    def _message_loop(self):
        api = win32()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetModuleHandleW.restype = wintypes.HMODULE
        instance = kernel.GetModuleHandleW(None)
        api.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        api.DefWindowProcW.restype = LRESULT
        api.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                       wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        api.CreateWindowExW.restype = wintypes.HWND
        api.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        api.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
        api.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL]
        api.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
        api.BeginPaint.restype = wintypes.HDC
        api.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
        api.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
        api.DestroyWindow.argtypes = [wintypes.HWND]
        api.GetKeyState.argtypes = [ctypes.c_int]
        api.GetKeyState.restype = ctypes.c_short
        api.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        api.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        api.DispatchMessageW.restype = LRESULT

        def mark(handle, event):
            self.events[event] = self.events.get(event, 0) + 1
            api.SetPropW(handle, "AUTHOR_AGENT_" + event, self.events[event])
            api.InvalidateRect(handle, None, True)

        @WNDPROC
        def callback(handle, message, wparam, lparam):
            if message == 0x000F:  # WM_PAINT
                paint = PAINTSTRUCT()
                dc = api.BeginPaint(handle, ctypes.byref(paint))
                rect = wintypes.RECT(24, 20, 720, 430)
                content = ("AUTHOR-HUYTKING: controlled Windows input verification\n\n"
                           "Native SendInput actions are measured by window message callbacks.\n"
                           "Command palette and terminal are safe panels inside this window.\n"
                           "No external terminal or shell is launched.\n\n"
                           + "\n".join(f"{key}: {value}" for key, value in sorted(self.events.items())))
                api.DrawTextW(dc, content, -1, ctypes.byref(rect), 0x10)
                api.EndPaint(handle, ctypes.byref(paint))
                return 0
            if message == 0x0202:  # WM_LBUTTONUP
                mark(handle, "click")
                return 0
            if message == 0x0203:  # WM_LBUTTONDBLCLK
                mark(handle, "open")
                return 0
            if message == 0x0200 and wparam & 1:
                mark(handle, "drag")
                return 0
            if message == 0x020A:
                mark(handle, "scroll")
                return 0
            if message == 0x0204:
                self._right_down = time.monotonic()
                return 0
            if message == 0x0205:
                if time.monotonic() - self._right_down >= 1.0:
                    mark(handle, "context")
                return 0
            if message == 0x0100:
                control = api.GetKeyState(0x11) < 0
                shift = api.GetKeyState(0x10) < 0
                if control and wparam == 0x09:
                    mark(handle, "switch_tab")
                    return 0
                if control and shift and wparam == 0x50:
                    mark(handle, "palette")
                    return 0
                if control and wparam == 0xC0:
                    mark(handle, "terminal")
                    return 0
            if message == 0x0102:
                mark(handle, "type")
                return 0
            if message == 0x0010:
                mark(handle, "close")
                api.ShowWindow(handle, 0)
                return 0
            if message == 0x8001:
                api.DestroyWindow(handle)
                return 0
            if message == 0x0002:
                api.PostQuitMessage(0)
                return 0
            return api.DefWindowProcW(handle, message, wparam, lparam)

        self._callback = callback
        class_name = f"AuthorVerification_{os.getpid()}_{id(self)}"
        window_class = WNDCLASSW()
        window_class.style = 0x0008  # CS_DBLCLKS
        window_class.lpfnWndProc = callback
        window_class.hInstance = instance
        window_class.hbrBackground = 6
        window_class.lpszClassName = class_name
        if not api.RegisterClassW(ctypes.byref(window_class)):
            raise OSError(ctypes.get_last_error(), "RegisterClassW failed")
        self.handle = api.CreateWindowExW(0, class_name, TITLE, 0x00CF0000,
                                           100, 100, 800, 520, None, None, instance, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateWindowExW failed")
        api.ShowWindow(self.handle, 5)
        self.ready.set()
        message = wintypes.MSG()
        while api.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            api.TranslateMessage(ctypes.byref(message))
            api.DispatchMessageW(ctypes.byref(message))


def verification_traces() -> dict:
    """Canonical input fixtures, explicitly separate from observed user data."""
    from .gestures import Event
    def line(start, end, count=9, t0=0.3, t1=1.4):
        return [Event(start[0] + (end[0]-start[0])*index/(count-1),
                      start[1] + (end[1]-start[1])*index/(count-1),
                      t0+(t1-t0)*index/(count-1)) for index in range(count)]
    return {
        "swipe_right": line((220, 230), (380, 230), t0=1.1),
        "slow_down": line((320, 220), (322, 320)),
        "hover_click": [Event(320, 230, 0.3), Event(321, 231, 1.4)],
        "single_click": [Event(320, 230, 1.3, "click", "left", True), Event(320, 230, 1.4, "click", "left", False)],
        "double_click": [Event(320, 230, t, "click", "left", pressed) for t, pressed in [(1.0, True), (1.1, False), (1.3, True), (1.4, False)]],
        "drag": [Event(240, 230, 0.4, "click", "left", True), Event(300, 270, 0.9), Event(360, 300, 1.4, "click", "left", False)],
        "circle": [Event(350+70*math.cos(index*2*math.pi/24), 300+70*math.sin(index*2*math.pi/24), 0.3+1.1*index/24) for index in range(25)],
        "v_shape": line((250, 230), (330, 350), count=7, t0=0.3, t1=0.8) + line((330, 350), (410, 230), count=7, t0=0.8, t1=1.4)[1:],
        "right_hold": [Event(320, 230, 0.1, "click", "right", True), Event(320, 230, 1.4, "click", "right", False)],
        "slash": line((220, 220), (360, 360)),
    }


def run_verification(root: Path | str) -> dict:
    """Exercise actual input dispatch and report callback evidence for each mapping."""
    root = Path(root)
    adapter = DesktopAdapter(root)
    from .gestures import GestureClassifier
    classifier = GestureClassifier()
    traces = verification_traces()
    cases = []
    window = VerificationWindow().start()
    try:
        scenarios = [("swipe_right", "switch_tab"), ("slow_down", "scroll"),
                     ("hover_click", "click"), ("single_click", "click"),
                     ("double_click", "open"), ("drag", "drag"),
                     ("circle", "open"), ("v_shape", "open"),
                     ("right_hold", "click"), ("slash", "close")]
        for gesture, action in scenarios:
            focused = window.focus()
            trace = traces[gesture]
            classified = classifier.classify(trace, now=1.4)
            recognized = classified is not None and classified["gesture"] == gesture
            prediction = dict(classified or {"gesture": gesture, "action": action, "target": TITLE,
                                            "confidence": 0, "reason": "Gesture fixture was not recognized"})
            # Fixture clicks have not been physically injected yet. This replay is
            # intentional and must never be confused with a live observed click.
            prediction["observed"] = False
            prediction["controlled_replay"] = True
            execution = adapter.execute(prediction, sandbox_only=True) if recognized else {
                "success": False, "expected_result": gesture,
                "actual_result": "Classifier did not recognize the fixture"}
            cases.append({"gesture": gesture, "prediction": prediction,
                          "execution": execution, "focused": focused,
                          "cursor_trace": [event.to_dict() for event in trace],
                          "classified_prediction": classified, "recognized": recognized,
                          "expected_result": execution["expected_result"],
                          "actual_result": execution["actual_result"],
                          "success": focused and recognized and execution["success"],
                          "source": "controlled_gui_integration"})
            # Keep adjacent single clicks outside the native double-click interval.
            time.sleep(0.55)
        return {"success": all(case["success"] for case in cases), "cases": cases,
                "window_title": TITLE, "native_events": dict(window.events),
                "limitations": ["Controlled window outcomes do not prove another application's behavior",
                                  "Terminal and command palette are verification UI panels",
                                  "Filesystem boundaries cover application-directed I/O, not Windows internals"]}
    finally:
        window.stop()


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="D:\\AUTHOR-HUYTKING")
    arguments = parser.parse_args()
    result = run_verification(arguments.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
