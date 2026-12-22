"""Windows shows files in File Explorer the way a Mac shows them in Finder."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen import places


class RevealTests(unittest.TestCase):
    def test_an_open_explorer_window_is_reused_instead_of_opening_another(self) -> None:
        with (
            patch.object(places, "WINDOWS", True),
            patch.object(sys, "platform", "win32"),
            patch.object(places, "_select_in_open_window", return_value=True) as shell,
            patch("subprocess.run") as run,
        ):
            places.reveal(Path("C:/影片/Clipen 匯出/film.mp4"))
        shell.assert_called_once()
        run.assert_not_called()

    def test_without_the_shell_explorer_selects_the_file(self) -> None:
        with (
            patch.object(places, "WINDOWS", True),
            patch.object(sys, "platform", "win32"),
            patch.object(places, "_select_in_open_window", return_value=False),
            patch("subprocess.run") as run,
        ):
            places.reveal(Path("C:/film.mp4"))
        self.assertEqual(run.call_args.args[0][0], "explorer")
        self.assertTrue(run.call_args.args[0][1].startswith("/select,"))

    def test_the_shell_call_gives_up_quietly_where_there_is_no_windows_shell(self) -> None:
        if places.WINDOWS:
            self.skipTest("this checks the fallback away from Windows")
        self.assertFalse(places._select_in_open_window(Path("film.mp4")))


if __name__ == "__main__":
    unittest.main()
