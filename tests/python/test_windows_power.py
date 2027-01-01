"""Windows: whether the computer is on battery, and keeping it awake while Clipen works."""

import ctypes
import unittest
from unittest.mock import patch

from clipen import power


class FakeKernel:
    def __init__(self, line=1, flag=8, percent=80, ok=True):
        self.states = []
        self.values = (line, flag, percent)
        self.ok = ok

    def GetSystemPowerStatus(self, pointer):
        status = pointer._obj
        status.ACLineStatus, status.BatteryFlag, status.BatteryLifePercent = self.values
        return self.ok

    def SetThreadExecutionState(self, flags):
        self.states.append(flags.value)
        return 1


def windows(kernel):
    return patch.object(ctypes, "WinDLL", lambda name: kernel, create=True)


class WindowsPowerStatusTests(unittest.TestCase):
    def status(self, **values):
        with windows(FakeKernel(**values)):
            return power._windows_power_status()

    def test_a_laptop_on_battery_says_so_with_its_charge(self) -> None:
        self.assertEqual(self.status(line=0, flag=0, percent=42), {"on_battery": True, "percent": 42})

    def test_a_laptop_plugged_in(self) -> None:
        self.assertEqual(self.status(line=1, flag=8, percent=97), {"on_battery": False, "percent": 97})

    def test_a_desktop_without_a_battery_is_on_mains_with_no_charge(self) -> None:
        self.assertEqual(self.status(line=1, flag=-128, percent=-1), {"on_battery": False, "percent": None})

    def test_unknown_power_is_not_guessed(self) -> None:
        self.assertEqual(self.status(line=-1, flag=-1, percent=-1), {"on_battery": None, "percent": None})
        self.assertEqual(self.status(ok=False), {"on_battery": None, "percent": None})


class WindowsAwakeTests(unittest.TestCase):
    def test_jobs_keep_windows_awake_and_the_screen_on_as_chosen_then_let_go(self) -> None:
        kernel = FakeKernel()
        continuous, system, display = 0x80000000, 0x1, 0x2
        with windows(kernel), patch.object(power.os, "name", "nt"):
            awake = power.Awake(
                launch=power._execution_state,
                status=lambda: {"on_battery": False},
                screen=lambda: "plugged_in",
                interval=0.01,
            )
            with awake.held():
                for _ in range(200):
                    if awake.screen_kept_on():
                        break
                    threading_wait(0.01)
                self.assertTrue(awake.screen_kept_on())
            for _ in range(200):
                if awake._thread is None:
                    break
                threading_wait(0.01)
        self.assertIn(continuous | system, kernel.states)
        self.assertIn(continuous | system | display, kernel.states)
        # Once nothing holds it, Windows is told it may sleep again.
        self.assertEqual(kernel.states[-1], continuous)
        self.assertEqual(power._requested, [])

    def test_on_battery_the_screen_is_left_to_windows(self) -> None:
        kernel = FakeKernel()
        with windows(kernel), patch.object(power.os, "name", "nt"):
            awake = power.Awake(
                launch=power._execution_state,
                status=lambda: {"on_battery": True},
                screen=lambda: "plugged_in",
                interval=0.01,
            )
            with awake.held():
                for _ in range(100):
                    if kernel.states:
                        break
                    threading_wait(0.01)
                threading_wait(0.05)
                self.assertFalse(awake.screen_kept_on())
        self.assertNotIn(0x80000003, kernel.states)

    def test_away_from_windows_nothing_is_asked(self) -> None:
        with patch.object(power.os, "name", "posix"):
            self.assertIsNone(power._execution_state(["-i", "-s"]))


def threading_wait(seconds):
    import time

    time.sleep(seconds)


if __name__ == "__main__":
    unittest.main()
