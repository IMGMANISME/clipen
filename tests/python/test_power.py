import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen import power


class FakeProcess:
    def __init__(self, flags):
        self.flags = flags
        self.ended = False

    def poll(self):
        return 0 if self.ended else None

    def terminate(self):
        self.ended = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.ended = True


class AwakeTests(unittest.TestCase):
    def setUp(self):
        self.launched = []
        self.on_battery = False
        self.screen = "plugged_in"

    def awake(self):
        def launch(flags):
            process = FakeProcess(flags)
            self.launched.append(process)
            return process

        return power.Awake(
            launch=launch,
            status=lambda: {"on_battery": self.on_battery, "percent": 80},
            screen=lambda: self.screen,
            interval=0.02,
        )

    def running(self):
        return sorted(tuple(p.flags) for p in self.launched if not p.ended)

    def settle(self, awake, expected):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            awake.recheck()
            if self.running() == expected:
                return
            time.sleep(0.01)
        self.assertEqual(self.running(), expected)

    def test_plugged_in_the_mac_and_its_screen_stay_awake_until_the_work_ends(self):
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-d",), ("-i", "-s")])
            self.assertTrue(awake.screen_kept_on())
        self.settle(awake, [])
        self.assertFalse(awake.screen_kept_on())

    def test_on_battery_only_the_mac_stays_awake(self):
        self.on_battery = True
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-i", "-s")])

    def test_the_screen_can_be_left_to_the_system_settings(self):
        self.screen = "system"
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-i", "-s")])

    def test_the_screen_can_stay_on_even_on_battery(self):
        self.screen = "always"
        self.on_battery = True
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-d",), ("-i", "-s")])
            self.on_battery = None
            awake.recheck()
            self.settle(awake, [("-d",), ("-i", "-s")])
        self.settle(awake, [])

    def test_changing_the_choice_during_the_work_takes_effect(self):
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-d",), ("-i", "-s")])
            self.screen = "system"
            self.settle(awake, [("-i", "-s")])
            self.screen = "plugged_in"
            self.settle(awake, [("-d",), ("-i", "-s")])

    def test_pulling_the_cable_lets_the_screen_sleep_and_plugging_it_back_keeps_it_on(self):
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-d",), ("-i", "-s")])
            self.on_battery = True
            self.settle(awake, [("-i", "-s")])
            self.on_battery = False
            self.settle(awake, [("-d",), ("-i", "-s")])
        self.settle(awake, [])

    def test_overlapping_jobs_share_one_hold(self):
        awake = self.awake()
        first_done = threading.Event()
        with awake.held():
            self.settle(awake, [("-d",), ("-i", "-s")])

            def other():
                with awake.held():
                    first_done.wait(2)

            worker = threading.Thread(target=other)
            worker.start()
        # The first job ended; the second still holds the Mac awake.
        self.settle(awake, [("-d",), ("-i", "-s")])
        first_done.set()
        worker.join(2)
        self.settle(awake, [])
        self.assertEqual(len([p for p in self.launched if p.flags == ["-i", "-s"]]), 1)

    def test_an_unknown_power_source_does_not_keep_the_screen_on(self):
        self.on_battery = None
        awake = self.awake()
        with awake.held():
            self.settle(awake, [("-i", "-s")])

    def test_caffeinate_is_only_used_on_a_mac(self):
        with patch.object(power.sys, "platform", "linux"):
            self.assertIsNone(power._caffeinate(["-i", "-s"]))
        with (
            patch.object(power.sys, "platform", "darwin"),
            patch.object(power.os, "access", return_value=True),
            patch.object(power.os, "getpid", return_value=4321),
            patch.object(power.subprocess, "Popen") as popen,
        ):
            power._caffeinate(["-d"])
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/caffeinate", "-d", "-w", "4321"])


class ScreenSettingTests(unittest.TestCase):
    def test_the_screen_stays_on_while_plugged_in_unless_chosen_otherwise(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(power.screen_choice(root), "plugged_in")
            for choice in ("always", "system", "plugged_in"):
                power.save_screen_choice(choice, root)
                self.assertEqual(power.screen_choice(root), choice)
            with self.assertRaises(ValueError):
                power.save_screen_choice("never", root)
            self.assertEqual(power.screen_choice(root), "plugged_in")

    def test_the_setting_keeps_the_saved_language(self):
        from clipen import i18n

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            i18n.save_language("en", root)
            power.save_screen_choice("system", root)
            self.assertEqual(i18n.saved_language(root), "en")
            (root / "settings.json").write_text('{"screen_awake": "yes"}', encoding="utf-8")
            self.assertEqual(power.screen_choice(root), "plugged_in")


if __name__ == "__main__":
    unittest.main()
