"""A yes has to be given: ended input is a no, and Windows' NUL device is not a person at a terminal."""

import ctypes
import io
import os
import tempfile
import types
import unittest
from unittest import mock

from clipen import terminal
from clipen.terminal import Terminal, interactive


class Typed(io.StringIO):
    def isatty(self) -> bool:
        return True


class ConfirmTests(unittest.TestCase):
    def answer(self, typed: str, *, default: bool = True) -> bool:
        return Terminal(io.StringIO()).confirm("Start the install?", Typed(typed), default=default)

    def test_ended_input_is_never_a_yes(self) -> None:
        self.assertFalse(self.answer(""))
        self.assertFalse(self.answer("", default=False))

    def test_enter_takes_the_default_and_a_typed_answer_counts(self) -> None:
        self.assertTrue(self.answer("\n"))
        self.assertFalse(self.answer("\n", default=False))
        self.assertTrue(self.answer("y\n", default=False))
        self.assertTrue(self.answer("yes"))
        self.assertFalse(self.answer("n\n"))


class WindowsLineInputTests(unittest.TestCase):
    def test_a_console_left_in_raw_mode_is_put_back_in_line_input_before_asking(self) -> None:
        # Raw mode as the npx launcher's spinner left it: no line input, echo or Ctrl+C, key sequences on.
        modes = {"now": 0x0200 | 0x0080, "set": []}

        def get_mode(handle, reference):
            reference._obj.value = modes["now"]
            return 1

        def set_mode(handle, value):
            modes["set"].append(value)
            return 1

        kernel = types.SimpleNamespace(GetConsoleMode=get_mode, SetConsoleMode=set_mode)

        class Console(Typed):
            def fileno(self) -> int:
                return 0

        with (
            mock.patch.object(terminal.os, "name", "nt"),
            mock.patch.dict("sys.modules", {"msvcrt": types.SimpleNamespace(get_osfhandle=lambda fd: 7)}),
            mock.patch.object(ctypes, "windll", types.SimpleNamespace(kernel32=kernel), create=True),
        ):
            answered = Terminal(io.StringIO()).confirm("Start the install?", Console("y\n"))
        self.assertTrue(answered)
        self.assertEqual(modes["set"], [0x0080 | 0x0001 | 0x0002 | 0x0004])


class InteractiveTests(unittest.TestCase):
    def test_a_pipe_or_file_is_not_interactive(self) -> None:
        self.assertFalse(interactive(io.StringIO()))
        with tempfile.TemporaryFile("w+") as stream:
            self.assertFalse(interactive(stream))
        # On Windows NUL says it is a terminal; Clipen must still not wait on it for a yes.
        with open(os.devnull) as stream:
            self.assertFalse(interactive(stream))

    def test_a_terminal_is_interactive(self) -> None:
        self.assertTrue(interactive(Typed()))

    @unittest.skipIf(os.name == "nt", "checks the Windows path from another system")
    def test_windows_needs_a_console_not_just_a_character_device(self) -> None:
        class CharacterDevice(Typed):
            def fileno(self) -> int:
                return 0

        with mock.patch.object(terminal.os, "name", "nt"):
            # No console API here, as on a Windows NUL device: not interactive.
            self.assertFalse(interactive(CharacterDevice()))
            # A stream without a file behind it is not NUL either.
            self.assertTrue(interactive(Typed()))


if __name__ == "__main__":
    unittest.main()
