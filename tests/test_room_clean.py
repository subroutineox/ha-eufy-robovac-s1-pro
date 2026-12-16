"""Zeitplan-Kanal: Startzeit, Aufbau der Aufgabe und Wiedererkennen."""

import unittest
from datetime import datetime

from _loader import load

rc = load("room_clean")


def as_response(*timers: bytes) -> str:
    """Aufgaben so verpacken, wie der Roboter seine Liste meldet (Feld 4)."""
    return rc._wire(b"".join(rc._lf(4, t) for t in timers))


class StartTime(unittest.TestCase):
    def test_rounds_down_to_the_full_minute(self):
        # Wie am 2026-12-16: geplant um 09:08:51 mit 120 s -> Start 09:10.
        _, start = rc.clean_rooms_value([4], delay=120, now=datetime(2026, 12, 16, 9, 8, 51))
        self.assertEqual(start, datetime(2026, 12, 16, 9, 10))

    def test_never_in_the_past(self):
        now = datetime(2026, 12, 16, 9, 8, 59)
        _, start = rc.clean_rooms_value([4], delay=0, now=now)
        self.assertGreater(start, now)

    def test_over_midnight(self):
        _, start = rc.clean_rooms_value([4], delay=120, now=datetime(2026, 12, 16, 23, 59, 10))
        self.assertEqual(start, datetime(2026, 12, 17, 0, 1))


class OwnTasks(unittest.TestCase):
    def test_task_is_found_again_in_the_robots_list(self):
        timer = rc.build_timer([4, 2], 9, 10, fan=2, water=1, mop=True)
        listed = rc.parse_timers(as_response(timer))
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["rooms"], [4, 2])
        self.assertEqual((listed[0]["hour"], listed[0]["minute"]), (9, 10))
        self.assertTrue(rc.matches(listed[0], rc.signature([4, 2], 9, 10)))

    def test_midnight_task_matches_although_zeros_are_omitted(self):
        timer = rc.build_timer([0], 0, 0)
        listed = rc.parse_timers(as_response(timer))
        self.assertTrue(rc.matches(listed[0], rc.signature([0], 0, 0)))

    def test_other_rooms_or_time_do_not_match(self):
        listed = rc.parse_timers(as_response(rc.build_timer([4], 9, 10)))
        self.assertFalse(rc.matches(listed[0], rc.signature([3], 9, 10)))
        self.assertFalse(rc.matches(listed[0], rc.signature([4], 9, 11)))
        self.assertFalse(rc.matches(listed[0], rc.signature([4], 9, 10, cycle=127)))

    def test_only_own_tasks_are_selected(self):
        own = rc.build_timer([4], 9, 10)
        foreign = rc.build_timer([1], 7, 30, cycle=62)
        found = rc.own_timers(as_response(own, foreign), [rc.signature([4], 9, 10)])
        self.assertEqual([t["rooms"] for t in found], [[4]])


class Robustness(unittest.TestCase):
    def test_broken_input_yields_nothing_instead_of_raising(self):
        for value in ("", "###", "AA==", rc._wire(b"\x22\xff")):
            with self.subTest(value=value):
                self.assertEqual(rc.parse_timers(value), [])
                self.assertIsNone(rc._mopping(value))


if __name__ == "__main__":
    unittest.main()
