"""Reinigungsmodus: lesen, was der Roboter meldet, und Auftraege daraus bauen."""

import unittest

from _loader import load

cm = load("clean_mode")
rc = load("room_clean")

# Antwort des Roboters auf die regelmaessige Statusabfrage, mitgeschnitten am
# 2026-12-16. DPS 154 (Modus) ist nicht dabei - der kommt nur bei Aenderungen.
STATUS_POLL = {
    "6": 9, "7": 10, "8": 100, "9": "strong", "10": "middle", "40": "installed",
    "156": True, "158": "Turbo", "159": True, "161": 18, "163": 100,
}


def task_params(wire_value: str) -> dict:
    """Reinigungsparameter aus einem fertigen DPS-164-Wert herauslesen."""
    def sub(buf, field):
        return next(v for f, w, v in rc._fields(buf) if f == field and w == 2)

    request = rc._unwire(wire_value)
    params = sub(sub(sub(sub(request, 3), 5), 4), 2)
    out = {"fan": 0, "water": 0, "mop": False, "rooms": [], "repeats": None}
    for f, w, v in rc._fields(params):
        if f == 2:
            out["fan"] = next((b for a, _, b in rc._fields(v) if a == 1), 0)
        elif f == 3:
            out["water"] = next((b for a, _, b in rc._fields(v) if a == 1), 0)
        elif f == 4:
            out["mop"] = any(a == 1 and b == 2 for a, _, b in rc._fields(v))
        elif f == 6:
            out["rooms"].append(next((b for a, _, b in rc._fields(v) if a == 1), 0))
        elif f == 17:
            out["repeats"] = v
    return out


class ReportedMode(unittest.TestCase):
    def test_each_known_value_is_recognised(self):
        for key, cfg in cm.MODES.items():
            with self.subTest(mode=key):
                data = {"154": cfg["dps154"], "10": cfg["dps10"]}
                self.assertEqual(cm.mode_from_dps(data), key)

    def test_status_poll_alone_does_not_tell_the_mode(self):
        # Die Lage nach einem Neustart: unbekannt, nicht "nur saugen".
        self.assertIsNone(cm.mode_from_dps(STATUS_POLL))

    def test_nothing_or_garbage_is_unknown(self):
        for data in (None, {}, {"154": ""}, {"154": "!!kein base64!!"}, {"154": None}):
            with self.subTest(data=data):
                self.assertIsNone(cm.mode_from_dps(data))

    def test_mopping_without_water_level_falls_back_to_high(self):
        data = {"154": cm.MODES["mop_low"]["dps154"]}
        self.assertEqual(cm.mode_from_dps(data), "mop_high")


class Names(unittest.TestCase):
    def test_names_and_keys_round_trip(self):
        for key in cm.MODES:
            self.assertEqual(cm.key_of(cm.name_of(key)), key)
            self.assertEqual(cm.key_of(key), key)
        self.assertEqual(len(set(cm.names())), len(cm.MODES))

    def test_unknown_values(self):
        for value in (None, "", "unknown", "unavailable", "Wischen"):
            self.assertIsNone(cm.key_of(value))
        self.assertIsNone(cm.name_of(None))
        self.assertIsNone(cm.name_of("gibt es nicht"))


class FanSpeed(unittest.TestCase):
    def test_from_status_poll(self):
        self.assertEqual(cm.fan_from_dps(STATUS_POLL), 2)

    def test_all_levels(self):
        for raw, level in (("gentle", 0), ("normal", 1), ("strong", 2), ("max", 3)):
            self.assertEqual(cm.fan_from_dps({"9": raw}), level)

    def test_falls_back_to_plain_name(self):
        self.assertEqual(cm.fan_from_dps({"158": "Turbo"}), 2)
        self.assertEqual(cm.fan_from_dps({"9": "seltsam", "158": "Max"}), 3)

    def test_unknown_when_robot_never_answered(self):
        self.assertIsNone(cm.fan_from_dps(None))
        self.assertIsNone(cm.fan_from_dps({}))


class TaskFromMode(unittest.TestCase):
    def test_params_per_mode(self):
        self.assertEqual(cm.timer_params("vacuum", 2), {"fan": 2, "water": 0, "mop": False})
        self.assertEqual(cm.timer_params("mop_low", 0), {"fan": 0, "water": 0, "mop": True})
        self.assertEqual(cm.timer_params("mop_middle", 1), {"fan": 1, "water": 1, "mop": True})
        self.assertEqual(cm.timer_params("mop_high", 3), {"fan": 3, "water": 2, "mop": True})

    def test_first_task_after_restart_still_mops(self):
        """Der Fehler vom 2026-12-16: gespeichert ist Wischen mittel, der
        Roboter hat seit dem Neustart nur die Statusabfrage beantwortet."""
        stored = "mop_middle"
        params = cm.timer_params(stored, cm.fan_from_dps(STATUS_POLL))
        value, _ = rc.clean_rooms_value([4], delay=120, **params)
        self.assertEqual(
            task_params(value),
            {"fan": 2, "water": 1, "mop": True, "rooms": [4], "repeats": 1},
        )

    def test_vacuum_only_task_has_no_mop_field(self):
        params = cm.timer_params("vacuum", 1)
        value, _ = rc.clean_rooms_value([0, 2], **params)
        got = task_params(value)
        self.assertFalse(got["mop"])
        self.assertEqual(got["water"], 0)
        self.assertEqual(got["rooms"], [0, 2])


if __name__ == "__main__":
    unittest.main()
