import math
import unittest

from auto_agent.gestures import Event, GestureClassifier


def line(x0, y0, x1, y1, seconds=0.3, count=9):
    return [Event(x0+(x1-x0)*index/(count-1), y0+(y1-y0)*index/(count-1), index*seconds/(count-1)) for index in range(count)]


def gesture_examples():
    circle = [Event(100+75*math.cos(index*2*math.pi/32), 100+75*math.sin(index*2*math.pi/32), index*0.035) for index in range(33)]
    v_shape = line(20, 20, 100, 130, 0.4)
    v_shape += [Event(point.x, point.y, point.t+0.4) for point in line(100, 130, 180, 20, 0.4)[1:]]
    return {
        "swipe_right": (line(0, 0, 180, 3), 0.3),
        "slow_down": (line(0, 0, 3, 100, 1.0), 1.0),
        "hover_click": ([Event(40, 40, 0)], 0.81),
        "single_click": ([Event(40, 40, 0, kind="click", button="left", pressed=False)], 0),
        "double_click": ([Event(40, 40, 0, kind="click", button="left", pressed=False), Event(42, 42, 0.2, kind="click", button="left", pressed=False)], 0.2),
        "drag": ([Event(10, 10, 0, kind="click", button="left", pressed=True), Event(70, 70, 0.4), Event(70, 70, 0.5, kind="click", button="left", pressed=False)], 0.5),
        "circle": (circle, circle[-1].t),
        "v_shape": (v_shape, v_shape[-1].t),
        "slash": (line(150, 20, 20, 150, 0.4), 0.4),
        "right_hold": ([Event(50, 50, 0, kind="click", button="right", pressed=True)], 1.1),
    }


class GestureTests(unittest.TestCase):
    def setUp(self):
        self.classifier = GestureClassifier()

    def test_all_named_gestures(self):
        for gesture, (events, now) in gesture_examples().items():
            with self.subTest(gesture=gesture):
                result = self.classifier.classify(events, now=now)
                self.assertIsNotNone(result)
                self.assertEqual(result["gesture"], gesture)
                self.assertGreater(result["confidence"], 0.7)

    def test_small_motion_does_not_trigger_action(self):
        self.assertIsNone(self.classifier.classify(line(0, 0, 12, 7), now=0.3))

    def test_old_trace_is_not_replayed(self):
        self.assertIsNone(self.classifier.classify(line(0, 0, 180, 0), now=10))

    def test_horizontal_wander_does_not_look_like_swipe(self):
        events = [Event(0, 0, 0), Event(100, 80, 0.1), Event(0, -50, 0.2), Event(190, 0, 0.3)]
        self.assertIsNone(self.classifier.classify(events, now=0.3))

    def test_dwell_requires_full_threshold(self):
        self.assertIsNone(self.classifier.classify([Event(20, 20, 0)], now=0.8))

    def test_recent_motion_resets_dwell(self):
        self.assertIsNone(self.classifier.classify([Event(0, 0, 0), Event(100, 0, 0.7)], now=0.9))

    def test_right_button_movement_prevents_context_hold(self):
        trace = [Event(20, 20, 0, "click", "right", True), Event(40, 30, 1.1)]
        self.assertIsNone(self.classifier.classify(trace, now=1.1))

    def test_distant_two_clicks_are_not_double_click(self):
        trace = [Event(0, 0, 0, "click", "left", False), Event(50, 0, 0.1, "click", "left", False)]
        self.assertEqual(self.classifier.classify(trace, now=0.1)["gesture"], "single_click")

    def test_motion_after_button_release_is_not_a_drag(self):
        trace = [Event(20, 20, 0, "click", "left", True),
                 Event(20, 20, 0.1, "click", "left", False), Event(100, 100, 0.2)]
        result = self.classifier.classify(trace, now=0.2)
        self.assertTrue(result is None or result["gesture"] != "drag")

    def test_open_arc_is_not_circle(self):
        points = [Event(100+75*math.cos(index*math.pi/16), 100+75*math.sin(index*math.pi/16), index*0.04) for index in range(17)]
        result = self.classifier.classify(points, now=points[-1].t)
        self.assertTrue(result is None or result["gesture"] != "circle")

    def test_explicit_click_wins_over_old_shape(self):
        trace = line(0, 0, 180, 0) + [Event(180, 0, 0.4, "click", "left", False)]
        self.assertEqual(self.classifier.classify(trace, now=0.4)["gesture"], "single_click")

    def test_dictionary_event_input(self):
        result = self.classifier.classify([Event(20, 20, 0).to_dict()], now=0.9)
        self.assertEqual(result["gesture"], "hover_click")


if __name__ == "__main__":
    unittest.main()
