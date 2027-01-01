"""What a problem report says of what was done beside the films: states, seconds and counts, and nobody's words."""

import tempfile
import unittest
from pathlib import Path

from clipen import beside, film_times
from clipen.i18n import speaking


class BesideTests(unittest.TestCase):
    def test_the_last_few_of_each_kind_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "logs" / "beside-films.log"
            beside.keep_in(log)
            try:
                beside.note("editing style", "kept in the library")
                for n in range(20):
                    beside.note("quota of claude", f"{n} s, read, 2 windows")
                    beside.note("quota of codex", f"{n} s, not read")
            finally:
                beside.keep_in(None)
            said = [line.partition("  ")[2] for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(said.count("editing style: kept in the library"), 1)
        for name in ("claude", "codex"):
            mine = [s for s in said if s.startswith(f"quota of {name}: ")]
            self.assertEqual([len(mine), mine[-1].split()[3]], [8, "19"])

    def test_nothing_is_written_before_it_is_told_where(self):
        beside.note("quota of claude", "1 s")

    def test_the_language_of_the_captions_is_told_with_counts_alone(self):
        told = {"shown": 12, "left": [[1, 2, "unsure"]], "language": {"shown": "said", "request": "zh", "said": 11, "not_yet": 1}}
        with speaking("zh-TW"):
            self.assertIn("翻譯（zh）；翻好 11 句，沒翻 1 句", film_times._captions_left(told)[0])
            self.assertIn("原文", film_times._captions_left({**told, "language": {**told["language"], "shown": "spoken"}})[0])
            self.assertIn("同一種語言", film_times._captions_left({**told, "language": None})[0])
        with speaking("en"):
            self.assertIn("translated (zh); 11 lines translated, 1 not", film_times._captions_left(told)[0])


if __name__ == "__main__":
    unittest.main()
