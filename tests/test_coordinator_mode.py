"""Der Coordinator fuehrt den gewuenschten Modus und laesst ihn sich nicht
vom Roboter ueberschreiben."""

import asyncio
import unittest

from _loader import load, stub_homeassistant

stub_homeassistant()
cm = load("clean_mode")
coordinators = load("coordinators")
tuya = load("tuya")


class Msg:
    def __init__(self, dps, command=tuya.Message.GRATUITOUS_UPDATE):
        self.payload = {"dps": dps}
        self.command = command


def make():
    saved = []
    c = coordinators.EufyTuyaDataUpdateCoordinator(
        host="127.0.0.1", device_id="dev1", local_key="0123456789abcdef"
    )

    async def saver(device_id, mode):
        saved.append((device_id, mode))

    c.mode_saver = saver
    return c, saved


POLL = {"9": "strong", "10": "middle"}
MOP = {"154": cm.MODES["mop_middle"]["dps154"], "10": "middle"}
VACUUM = {"154": cm.MODES["vacuum"]["dps154"]}


class WantedMode(unittest.IsolatedAsyncioTestCase):
    async def test_status_poll_leaves_mode_unknown(self):
        c, saved = make()
        await c.handle_tuya_message(Msg(POLL, tuya.Message.GET_COMMAND), None)
        self.assertIsNone(c.cleaning_mode)
        self.assertEqual(saved, [])

    async def test_first_report_seeds_and_saves(self):
        c, saved = make()
        await c.handle_tuya_message(Msg(MOP), None)
        self.assertEqual(c.cleaning_mode, "mop_middle")
        self.assertEqual(saved, [("dev1", "mop_middle")])
        self.assertEqual(c.listener_updates, 1)

    async def test_robot_does_not_overwrite_a_known_mode(self):
        # Beim Start eines Auftrags meldet der Roboter die Werte des Auftrags.
        c, saved = make()
        c.cleaning_mode = "mop_middle"
        await c.handle_tuya_message(Msg(VACUUM), None)
        self.assertEqual(c.cleaning_mode, "mop_middle")
        self.assertEqual(saved, [])
        # Die Meldung selbst bleibt fuer die Diagnose lesbar.
        self.assertEqual(cm.mode_from_dps(c.data), "vacuum")

    async def test_selecting_a_mode_saves_once(self):
        c, saved = make()
        await c.async_set_cleaning_mode("vacuum")
        await c.async_set_cleaning_mode("vacuum")
        await c.async_set_cleaning_mode("gibt es nicht")
        self.assertEqual(c.cleaning_mode, "vacuum")
        self.assertEqual(saved, [("dev1", "vacuum")])

    async def test_mode_is_kept_when_saving_fails(self):
        c, _ = make()

        async def broken(device_id, mode):
            raise OSError("Datentraeger voll")

        c.mode_saver = broken
        with self.assertLogs(coordinators.logger, level="ERROR"):
            await c.async_set_cleaning_mode("mop_high")
        self.assertEqual(c.cleaning_mode, "mop_high")

    async def test_timer_answer_still_reaches_the_waiter(self):
        c, _ = make()
        waiter = asyncio.get_running_loop().create_future()
        c._timer_waiter = waiter
        await c.handle_tuya_message(Msg({"164": "abc", **MOP}), None)
        self.assertEqual(waiter.result(), "abc")


if __name__ == "__main__":
    unittest.main()
