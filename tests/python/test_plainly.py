"""What became different between two versions of a film, read from the documents."""

import unittest

from clipen.onefilm import elements, plainly


def film(*shots, more=""):
    return elements.read(f'<film size="1080x1920" fps="30">{"".join(shots)}{more}</film>')


def shot(name, inner="", **said):
    said = {"clip": "c1", "from": "0", "seconds": "2", **said}
    return f'<shot name="{name}" ' + " ".join(f'{k}="{v}"' for k, v in said.items()) + f">{inner}</shot>"


class PlainlyTests(unittest.TestCase):
    def test_what_a_shot_does_is_told_apart(self):
        one = lambda **said: plainly.shot(film(shot("a", **said)).shots[0])
        self.assertEqual(one(), [])
        self.assertEqual([(f["is"], f["from"], f["to"]) for f in one(camera="zoom: 1 -> 1.15")], [("zoom", 1, 1.15)])
        self.assertEqual(one(camera="zoom: 1.12; steady: .8"), [{"is": "closer", "by": 1.12}, {"is": "steady", "by": 0.8}])
        self.assertEqual([f["is"] for f in one(camera="zoom: 1.2; x: .59 -> .5; turn: 0 -> 2; shake: .3; depth: .1; depth_of: man; hold: sign")], ["slide", "closer", "turn", "shake", "hold", "depth"])
        self.assertEqual(one(speed=".5"), [{"is": "speed", "from": 0.5, "to": 0.5, "least": 0.5, "most": 0.5}])
        self.assertEqual(one(speed="0"), [{"is": "still"}])
        self.assertEqual(one(look="exposure: .2; warmth: .1"), [{"is": "look", "of": ["exposure", "warmth"]}])
        self.assertEqual(one(camera="zoom: nonsense here 3"), [{"is": "camera"}])

    def test_only_what_became_different_is_listed(self):
        word = '<layer name="t" from=".2" seconds="1"><b>{}</b></layer>'
        before = film(shot("a", word.format("早安"), camera="steady: 1; zoom: 1.1"), shot("b", '<layer name="leaf"><i>葉</i></layer>'), shot("c"), shot("gone"))
        after = film(shot("a", word.format("午安"), camera="zoom: 1.1", **{"from": "3"}), shot("b", '<layer name="new"><u>你好</u></layer>'), shot("c"), shot("more"))
        rows = {r["shot"]: r for r in plainly.compared(before, after)}
        self.assertEqual(set(rows), {"a", "b", "more", "gone"})
        self.assertEqual(rows["a"]["n"], 1)
        said = {c["what"]: c for c in rows["a"]["changes"]}
        self.assertEqual(said["steady"], {"what": "steady", "was": {"is": "steady", "by": 1}, "now": None})
        self.assertEqual((said["footage"]["was"], said["footage"]["now"]), (["c1", 0], ["c1", 3]))
        self.assertEqual((said["layer"]["was"], said["layer"]["text"], said["layer"]["of"]), ("早安", "午安", ["words"]))
        self.assertEqual({(c["is"], c["name"]) for c in rows["b"]["changes"]}, {("gone", "leaf"), ("new", "new")})
        self.assertTrue(rows["gone"]["gone"])
        self.assertEqual(plainly.compared(before, before), [])

    def test_the_same_said_in_another_way_is_no_change(self):
        self.assertEqual(plainly.compared(film(shot("a", camera="zoom: 1.0; steady: 0.50")), film(shot("a", camera="steady: .5"))), [])


if __name__ == "__main__":
    unittest.main()
