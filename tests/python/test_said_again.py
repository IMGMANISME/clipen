"""The list of versions speaks the language the page is in, whichever it was written in."""

import random
import unittest

from clipen.editing import one_film
from clipen.editing.by_hand import _FACTS, _went, said_of
from clipen.editing.said_again import _LINES, again, report_again
from clipen.i18n import speaking, tr

NAMES = ("山上的一天", "Kyoto, day one", "開店了、慢慢逛", "a; b", "3")


def told(pick):
    """What a person may have done at once, as by_hand tells it."""
    rows = []
    for _ in range(pick.randint(1, 6)):
        name = pick.choice(NAMES)
        rows.append(
            pick.choice(
                (
                    {"name": name, "text": "", "gone": True},
                    {"name": name, "text": "", "what": "join"},
                    {
                        "name": name,
                        "text": "",
                        "what": pick.choice([key for key in _FACTS if key != "closer"]),
                        "gone": True,
                    },
                    {"name": "order", "text": "", "order": []},
                    {
                        "name": name,
                        "text": "",
                        "what": "clip",
                        "shot": pick.randint(1, 30),
                        "gone": True,
                        "along": pick.sample(
                            (("music", "m", ""), ("sound", "s", "風聲"), ("layer", name, "")), pick.randint(0, 3)
                        ),
                    },
                    {
                        "name": name,
                        "text": "",
                        **pick.choice(
                            ({"when": 1}, {"from": 1, "to": 2}, {"gain": 1}, {"from": 1, "to": 2, "gain": 1})
                        ),
                        "style": {key: 1 for key in ("scale", "colours", "words") if pick.random() < 0.5},
                    },
                )
            )
        )
    return rows


def in_words(rows):
    shot = lambda one: {
        **one,
        **({"text": tr(f"鏡頭 {one['shot']}", f"shot {one['shot']}")} if one.get("what") == "clip" else {}),
        **({"along": [_went(*o) for o in one["along"]]} if one.get("along") else {}),
    }
    return said_of([shot(one) for one in rows])


class SaidAgainTests(unittest.TestCase):
    def test_whatever_was_done_by_hand_is_said_in_the_other_language_as_it_would_have_been(self):
        for seed in range(3000):
            rows = told(random.Random(seed))
            with speaking("zh-TW"):
                zh = in_words(rows)
            with speaking("en"):
                en = in_words(rows)
                self.assertEqual(again(zh), en, seed)
                self.assertEqual(again(en), en, seed)
            with speaking("zh-TW"):
                self.assertEqual(again(en), zh, seed)
                self.assertEqual(again(zh), zh, seed)

    def test_the_line_he_saw(self):
        with speaking("en"):
            self.assertEqual(again("調整「山上的一天」的位置、字"), "Changed “山上的一天”: place, words")

    def test_what_clipen_added_to_an_account(self):
        lines = {zh.format("3"): en.format("3") for zh, en in _LINES}
        for zh, en in lines.items():
            with speaking("en"):
                self.assertEqual(again(zh), en)
            with speaking("zh-TW"):
                self.assertEqual(again(en), zh)
        with speaking("en"):
            said = report_again(
                {
                    "summary": "把開頭剪快了",
                    "changes": [{"what": "剪快", "why": "照你的要求"}],
                    "notices": one_film.guarded(None, True),
                    "lacking": ["第 2、5 顆鏡頭的效果沒做出來，先放原本的畫面。在時間軸點它，可以再做一次。"],
                }
            )
        self.assertEqual(said["summary"], "把開頭剪快了")
        self.assertEqual(said["changes"], [{"what": "剪快", "why": "As you asked"}])
        self.assertIn("in shot 2, 5 could not be made", said["lacking"][0])

    def test_what_others_wrote_stays(self):
        with speaking("en"):
            for text in ("調整了節奏", "刪除", "「山上的一天」換成黃色", "", None):
                self.assertEqual(again(text), text)

    def test_every_line_known_here_is_still_one_that_is_written(self):
        """A line that is worded anew where it is written has to be known by its new words too."""
        import re
        from pathlib import Path

        folder = Path(one_film.__file__).parent
        written = "".join(
            (folder / name).read_text(encoding="utf-8") for name in ("one_film.py", "film_elements.py", "music_pick.py")
        )
        for zh, _ in _LINES:
            for part in re.split(r"\{0\}", zh):
                self.assertTrue(part in written or all(piece in written for piece in re.split(r"(?<=。)", part)), zh)


if __name__ == "__main__":
    unittest.main()
