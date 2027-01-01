"""What a round came to in numbers: what counts as wrong, as got through later, as broken; what a film is made of; what was done by hand."""

import unittest

from clipen.editing import film_elements
from clipen.onefilm import reckoning
from clipen.onefilm.elements import read


def call(tool, *faults, seconds=1, **more):
    return {"tool": tool, "seconds": seconds, **({"wrong": "x", "faults": [list(f) for f in faults]} if faults else {}), **more}


class TallyTests(unittest.TestCase):
    def test_refused_got_through_later_and_broken_are_told_apart(self):
        told = reckoning.tally(
            [
                call("see_footage", seconds=2.25),
                call("write_film", ("not_known", "layer"), ("wrong_place", "mark")),
                call("write_film", ("not_known", "layer")),
                call("change_film", pictures=2),  # It got through: writing and changing are one thing to do.
                call("listen", wrong="x", broke={"error": "ValueError"}),
                call("look_closer", ("no_such_clip", "request")),
                call("hand_over", ("songs_came", None)),
                call("hand_over", warned=3),
            ]
        )
        self.assertEqual(told["tools"]["write_film"], {"times": 2, "seconds": 2, "refused": 2, "recovered": 2, "broke": 0})
        self.assertEqual(told["tools"]["look_closer"]["recovered"], 0)
        self.assertEqual((told["tools"]["listen"]["broke"], told["tools"]["listen"]["refused"]), (1, 0))
        self.assertEqual(told["tools"]["see_footage"]["seconds"], 2.2)
        self.assertEqual(told["refused_for"], {"not_known": 2, "wrong_place": 1, "no_such_clip": 1, "songs_came": 1})
        self.assertIn(["write_film", "layer", "not_known", 2], told["mistakes"])
        # A song that came meanwhile is nobody's mistake, and neither is a tool that broke.
        self.assertEqual(told["use"], {"tried": 6, "right": 3, "kinds": 3, "again": 1, "looked": True, "warned": 3})

    def test_changed_and_not_looked_at_again_is_said(self):
        self.assertFalse(reckoning.tally([call("write_film", pictures=1), call("change_film", pictures=0)])["use"]["looked"])
        self.assertTrue(reckoning.tally([call("write_film", pictures=0), call("change_film", pictures=0, only_shown=True), call("change_film", pictures=3)])["use"]["looked"])
        self.assertNotIn("looked", reckoning.tally([call("see_footage")])["use"])

    def test_what_was_changed_more_than_once_and_what_was_thrown_away(self):
        at = lambda *changes: {"is": "at", "edits": [{"shot": "a", "changes": [dict(zip(("what", "name", "is"), c)) for c in changes]}]}
        rows = [at(("layer", "word", "new"), ("layer", "line", "new")), at(("layer", "word", "changed")), at(("layer", "word", "changed"), ("layer", "line", "gone")), at(("layer", "old", "gone")), {"is": "at"}, {"is": "wrote"}]
        self.assertEqual(reckoning.changes(rows), {"changes": 4, "changed_again": 1, "thrown_away": 1})

    def test_what_a_film_is_made_of_and_how_long_there_is_only_footage(self):
        told = reckoning.made_of(
            read(
                '<film size="640x360" fps="30"><style>.t{color:#fff}</style>'
                '<shot name="a" clip="c1" from="0" seconds="4"><layer name="w" from="1" seconds="1"><div class="t">字</div></layer></shot>'
                '<join seconds=".3" open="fade"/><shot name="b" clip="c2" from="0" seconds="2"/><shot name="c" clip="c1" from="0" seconds="1" camera="zoom: 1 -> 1.2"/></film>'
            )
        )
        self.assertEqual((told["kit"], told["joins"]), ({"layer": 1, "join": 1, "camera": 1}, {"fade": 1}))
        self.assertEqual((told["seconds_bare"], told["longest_bare"]), (5.0, 4.0))

    def test_what_was_done_by_hand_is_counted_by_its_kind(self):
        done = [
            {"from": [0, 0], "to": [5, 0]},
            {"from": [0, 0], "to": [0, 0], "style": {"words": {"a": "b"}, "type": {}}},
            {"sound": True},
            {"caption": True},
            {"caption": True, "language": "ja"},
            {"again": True},
        ]
        self.assertEqual(film_elements.kinds(done), {"place": 1, "words": 1, "type": 1, "sound": 1, "caption": 1, "caption_language": 1, "shots_again": 1})


if __name__ == "__main__":
    unittest.main()
