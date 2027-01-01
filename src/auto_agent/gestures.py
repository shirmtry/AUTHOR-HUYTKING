"""Deterministic gesture recognition from timestamped Windows pointer events."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import time
from typing import Iterable


@dataclass(frozen=True)
class Event:
    x: float
    y: float
    t: float
    kind: str = "move"
    button: str = ""
    pressed: bool | None = None
    delta: float = 0
    key: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class GestureClassifier:
    """Recognize deliberate shapes before directional motion or dwell.

    Times use a common seconds clock, normally ``time.monotonic``. Recognition
    is stateless: the caller suppresses duplicate predictions after execution.
    Physical clicks describe already completed user intent, so callers must
    avoid injecting a duplicate click merely because one was observed.
    """

    def __init__(self, window_seconds: float = 2.0):
        self.window_seconds = window_seconds

    def classify(self, events: Iterable[Event | dict], now: float | None = None) -> dict | None:
        normalized = [event if isinstance(event, Event) else Event(**event) for event in events]
        if not normalized:
            return None
        normalized.sort(key=lambda event: event.t)
        current = time.monotonic() if now is None else now
        recent = [event for event in normalized if current - self.window_seconds <= event.t <= current + 0.02]
        if not recent:
            return None
        last = recent[-1]

        def prediction(gesture: str, action: str, confidence: float, reason: str, **extra) -> dict:
            return {
                "gesture": gesture, "action": action, "confidence": confidence,
                "reason": reason, "target": [round(last.x), round(last.y)],
                "event_time": last.t, **extra,
            }

        # A drag retains its press origin, even when a release is present.
        presses = [event for event in recent if event.kind in ("click", "button") and event.pressed is True]
        for press in reversed(presses):
            following = [event for event in recent if event.t >= press.t]
            release = next((event for event in following if event.t > press.t and event.kind in ("click", "button") and event.pressed is False and event.button == press.button), None)
            if release is not None:
                following = [event for event in following if event.t <= release.t]
            travel = max(math.hypot(event.x - press.x, event.y - press.y) for event in following)
            button = press.button.replace("Button.", "").lower()
            if button == "left" and travel >= 24:
                return prediction("drag", "drag", 0.97, "Left button moved while held.", start=[round(press.x), round(press.y)], observed=True)
            duration = (release.t if release else current) - press.t
            if button == "right" and duration > 1.0 and travel <= 12:
                return prediction("right_hold", "click", 0.96, "Right button held longer than one second.", button="right", observed=True)

        releases = [event for event in recent if event.kind in ("click", "button") and event.pressed is not True and event.button.replace("Button.", "").lower() in ("left", "")]
        if releases and last.t - releases[-1].t <= 0.05:
            if len(releases) >= 2:
                first, second = releases[-2:]
                if 0 < second.t - first.t <= 0.45 and math.hypot(second.x-first.x, second.y-first.y) <= 8:
                    return prediction("double_click", "open", 0.99, "Two left clicks at one target within 450 milliseconds.", observed=True)
            return prediction("single_click", "click", 0.98, "One completed left click selected a target.", observed=True)

        moves = [event for event in recent if event.kind in ("move", "hover")]
        if len(moves) >= 5:
            shape = self._shape(moves)
            if shape:
                gesture, action, confidence, reason = shape
                return prediction(gesture, action, confidence, reason)

        if len(moves) >= 2:
            first, end = moves[0], moves[-1]
            dx, dy, duration = end.x-first.x, end.y-first.y, end.t-first.t
            path = sum(math.hypot(b.x-a.x, b.y-a.y) for a, b in zip(moves, moves[1:]))
            displacement = math.hypot(dx, dy)
            straight = path > 0 and displacement / path > 0.92
            if straight and dx >= 110 and abs(dy) <= max(18, dx * 0.16) and 0 < duration <= 0.55:
                return prediction("swipe_right", "switch_tab", 0.87, "Fast straight rightward motion.")
            if straight and dy >= 65 and abs(dx) <= max(15, dy * 0.18) and duration >= 0.65:
                return prediction("slow_down", "scroll", 0.84, "Slow straight downward motion.", delta=-3)

        # A dwell begins at the latest movement outside the final small region.
        dwell_start = last.t
        for event in reversed(recent):
            if event.kind not in ("move", "hover") or math.hypot(event.x-last.x, event.y-last.y) > 5:
                break
            dwell_start = event.t
        if last.kind in ("move", "hover") and current-dwell_start > 0.8:
            return prediction("hover_click", "click", 0.75, "Pointer remained within five pixels for more than 800 milliseconds.")
        return None

    @staticmethod
    def _shape(points: list[Event]) -> tuple | None:
        first, last = points[0], points[-1]
        width = max(point.x for point in points)-min(point.x for point in points)
        height = max(point.y for point in points)-min(point.y for point in points)
        if max(width, height) < 65:
            return None
        path = sum(math.hypot(b.x-a.x, b.y-a.y) for a, b in zip(points, points[1:]))
        closure = math.hypot(last.x-first.x, last.y-first.y)
        if width >= 60 and height >= 60 and 0.55 <= width/height <= 1.8 and closure <= 0.28*max(width, height):
            center_x = (max(p.x for p in points)+min(p.x for p in points))/2
            center_y = (max(p.y for p in points)+min(p.y for p in points))/2
            angles = [math.atan2(p.y-center_y, p.x-center_x) for p in points]
            turns = [math.atan2(math.sin(b-a), math.cos(b-a)) for a, b in zip(angles, angles[1:])]
            winding = sum(turns)
            if abs(winding) >= 5.0 and sum(abs(turn) for turn in turns) <= abs(winding)*1.35 and path >= 2.2*max(width, height):
                return ("circle", "type", 0.91, "Closed pointer path completed one consistent turn; open command palette.")
        peak_index = max(range(len(points)), key=lambda index: points[index].y)
        if 1 < peak_index < len(points)-2 and width >= 70 and height >= 65:
            peak = points[peak_index]
            left_leg, right_leg = points[:peak_index+1], points[peak_index:]
            increasing = sum(b.y >= a.y-4 for a, b in zip(left_leg, left_leg[1:])) / (len(left_leg)-1)
            decreasing = sum(b.y <= a.y+4 for a, b in zip(right_leg, right_leg[1:])) / (len(right_leg)-1)
            x_forward = sum(b.x >= a.x-4 for a, b in zip(points, points[1:])) / (len(points)-1)
            if last.x-first.x >= 70 and peak.y-first.y >= 65 and peak.y-last.y >= 65 and increasing >= 0.85 and decreasing >= 0.85 and x_forward >= 0.85:
                return ("v_shape", "open", 0.90, "Two downward and upward legs formed a V; open the managed terminal.")
        dx, dy = last.x-first.x, last.y-first.y
        displacement = math.hypot(dx, dy)
        if abs(dx) >= 65 and abs(dy) >= 65 and 0.45 <= abs(dx/dy) <= 2.2 and path > 0 and displacement/path >= 0.96:
            return ("slash", "close", 0.85, "Straight diagonal pointer stroke requested closing the focused window.")
        return None
