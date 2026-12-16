"""Arbeitsstatus aus DPS 153 und Fehlercodes aus DPS 177."""

import base64
import unittest

from _loader import load

ws = load("work_status")
S = ws.RobovacState


def msg(hex_body: str) -> bytes:
    """Nachricht mit Laengenbyte davor, wie der Roboter sie sendet."""
    body = bytes.fromhex(hex_body.replace(" ", ""))
    return bytes([len(body)]) + body


class Fault(unittest.TestCase):
    # Beide am 2026-12-16 mitgeschnitten: Moppwaesche an der Station brach ab,
    # Reinigung und Waesche standen auf pausiert.
    SEEN = (
        "0e 0a 00 10 02 32 02 08 01 3a 04 08 01 10 01",
        "10 0a 00 10 02 1a 00 32 02 08 01 3a 04 08 01 10 01",
    )

    def test_recorded_patterns_are_a_fault(self):
        for hex_str in self.SEEN:
            with self.subTest(pattern=hex_str):
                raw = bytes.fromhex(hex_str.replace(" ", ""))
                with self.assertNoLogs(ws.logger, level="WARNING"):
                    self.assertEqual(ws.decode_dps153_to_state(raw), (S.ERROR, "fault"))

    def test_recorded_base64_value(self):
        self.assertEqual(
            ws.decode_dps153_to_state("EAoAEAIaADICCAE6BAgBEAE="), (S.ERROR, "fault")
        )

    def test_fault_during_a_room_task(self):
        self.assertEqual(
            ws.decode_dps153_to_state(msg("0a 02 08 01 10 02")), (S.ERROR, "fault")
        )

    def test_fault_without_mode_field(self):
        self.assertEqual(ws.decode_dps153_to_state(msg("10 02")), (S.ERROR, "fault"))

    def test_has_a_readable_description(self):
        self.assertEqual(ws.SUBSTATUS_DESCRIPTIONS["fault"], "Fault")


class AutomaticMode(unittest.TestCase):
    """Die bisherigen Muster muessen unveraendert erkannt werden."""

    CASES = (
        ("0a 00 10 05 32 00", S.CLEANING, "cleaning"),
        ("0a 00 10 05 32 02 08 01", S.PAUSED, "paused"),
        ("10 07 42 00", S.RETURNING, "returning"),
        ("10 03 1a 00", S.DOCKED, "charging"),
        ("10 03 1a 02 08 01", S.DOCKED, "fully_charged"),
        ("10 09 1a 00", S.DOCKED, "mop_drying"),
        ("10 09 3a 00", S.DOCKED, "mop_washing"),
        ("10 09 fa 01 00", S.DOCKED, "dust_collecting"),
        ("10 09", S.DOCKED, "mop_operations"),
        ("0a 00 10 09 32 00", S.DOCKED, "water_refilling"),
    )

    def test_known_patterns(self):
        for hex_body, state, substatus in self.CASES:
            with self.subTest(pattern=hex_body):
                self.assertEqual(ws.decode_dps153_to_state(msg(hex_body)), (state, substatus))


class RoomMode(unittest.TestCase):
    CASES = (
        ("0a 02 08 01 10 05", S.CLEANING, "cleaning"),
        ("0a 02 08 01 10 05 32 02 08 01", S.PAUSED, "paused"),
        ("0a 02 08 01 10 07", S.RETURNING, "returning"),
        ("0a 02 08 01 10 09 fa 01 00", S.DOCKED, "dust_collecting"),
        ("0a 02 08 01 10 09 3a 00", S.DOCKED, "mop_washing"),
        ("0a 02 08 01 10 09 32 00", S.DOCKED, "water_refilling"),
        ("0a 02 08 01 10 09 1a 00", S.DOCKED, "mop_drying"),
        ("0a 02 08 01 10 09", S.DOCKED, "mop_operations"),
    )

    def test_known_patterns(self):
        for hex_body, state, substatus in self.CASES:
            with self.subTest(pattern=hex_body):
                self.assertEqual(ws.decode_dps153_to_state(msg(hex_body)), (state, substatus))


class Odd(unittest.TestCase):
    def test_empty_message_is_unknown_without_a_warning(self):
        # Kommt beim Andocken kurz vor und fuellte bisher das Log.
        with self.assertNoLogs(ws.logger, level="WARNING"):
            self.assertEqual(ws.decode_dps153_to_state(b"\x00"), (S.UNKNOWN, "unknown"))

    def test_truly_unknown_pattern_still_warns(self):
        with self.assertLogs(ws.logger, level="WARNING"):
            self.assertEqual(
                ws.decode_dps153_to_state(msg("0a 00 10 06")), (S.DOCKED, "idle")
            )

    def test_garbage_does_not_raise(self):
        self.assertEqual(ws.decode_dps153_to_state("%%%")[0], S.UNKNOWN)


class ErrorCodes(unittest.TestCase):
    RECORDED = "KAjV9YrZBhIEhILECSIKCgiAlsAIgZbACFIGCgSEgsQJsgEF1fWK2QY="

    def test_recorded_fault(self):
        self.assertEqual(ws.decode_error_codes(self.RECORDED), ([19988740], []))

    def test_unpacked_and_several(self):
        raw = msg("10 07 10 09 18 03")
        self.assertEqual(ws.decode_error_codes(raw), ([7, 9], [3]))
        packed = base64.b64encode(msg("12 02 07 09")).decode()
        self.assertEqual(ws.decode_error_codes(packed), ([7, 9], []))

    def test_nothing_reported(self):
        for value in ("", None, b"", b"\x00", "%%%", msg("08 01")):
            with self.subTest(value=value):
                self.assertEqual(ws.decode_error_codes(value), ([], []))


if __name__ == "__main__":
    unittest.main()
