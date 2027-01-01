"""What a person does by hand to the document of a film (onefilm/hand.py): what goes with what, and what stays."""

import unittest
from types import SimpleNamespace

from clipen.editing.by_hand import ByHand, said_at_once, said_of, together
from clipen.editing.one_film import RATE
from clipen.onefilm import captions, elements, hand, paper
from clipen.projects import ProjectError

CLIPS = {"c1": 20.0, "c2": 20.0, "c3": 3.0}
LONG = {"bell": 2.0, "voice": 9.0, "song": 60.0}


def parse(text):
    return paper.parse(text, CLIPS)


def body(name, more="", inner="", seconds=2):
    return f'<shot name="{name}" clip="c1" seconds="{seconds}"{more}>{inner}</shot>'


def film(*parts):
    return "<film>\n" + "\n".join(parts) + "\n</film>"


class Hand(unittest.TestCase):
    def of(self, text, speech=()):
        """Who does it, and how to: (do(changes), what is listed)."""
        maker = SimpleNamespace(read=parse, clips={k: SimpleNamespace(seconds=s, still=False) for k, s in CLIPS.items()})
        job = SimpleNamespace(maker=lambda: maker, book={"clips": {"c1": {"speech": list(speech)}, "c2": {"speech": []}, "c3": {"speech": []}}, "sounds": {k: {"seconds": s, "speech": []} for k, s in LONG.items()}})

        def there(text):
            now = parse(text)
            frames = [round(s.at * RATE) for s in now.shots] + [round(now.seconds * RATE)]
            spoken = [(l.start, l.start + l.seconds, l.html) for l in captions.lines(now, job.book)[0]]
            return now, frames, elements.listed(text, frames, RATE, spoken, LONG)

        def do(*changes, text=text):
            now, frames, found = there(text)
            known = {"shots": [{"item_id": f"i{n}", "name": s.name} for n, s in enumerate(now.shots)], "sounds": LONG}
            by = ByHand(text, known, {one["id"]: one for one in found}, frames[-1], job)
            by.do(list(changes))
            return by.text, by.told

        self.listed = lambda text: [(e["kind"], e["name"], e.get("shot"), e["start_frame"], e["duration_frames"]) for e in there(text)[2]]
        self.ids = {(e["name"] or e["kind"]) + (f"/{e['shot']}" if not e["name"] and e.get("shot") else ""): e["id"] for e in there(text)[2]}
        return do

    def test_every_kind_of_thing_can_be_taken_out_and_nothing_else_becomes_different(self):
        layers = '<layer name="card"><b>卡</b></layer><mark name="wall" kind="surface" points="0 0 1 0 1 1 0 1"/><layer name="sign" on="wall"><i>店</i></layer><sound file="bell" at=".5"/>'
        text = film(body("a", ' camera="zoom: 1 -> 1.2; x: .4; steady: .8" look="warmth: .2"', layers), '<join seconds=".4" zoom="2"/>', body("b"), '<over name="line" from="1" seconds="2"><u>一</u></over>', '<music song="song"/>')
        do = self.of(text)
        gone = lambda name, what=True: do({"id": self.ids[name], "gone": what})[0]
        self.assertEqual(gone("card"), text.replace('<layer name="card"><b>卡</b></layer>', ""))
        self.assertEqual(gone("sign"), text.replace('<layer name="sign" on="wall"><i>店</i></layer>', ""))
        self.assertEqual(gone("line"), text.replace('<over name="line" from="1" seconds="2"><u>一</u></over>\n', ""))
        self.assertEqual(gone("bell"), text.replace('<sound file="bell" at=".5"/>', ""))
        self.assertEqual(gone("song"), text.replace('<music song="song"/>\n', ""))
        self.assertEqual(parse(gone("join/b")).shots[1].join, None)
        self.assertEqual(parse(gone("join/b")).seconds, parse(text).seconds)
        self.assertEqual(parse(gone("shot/a", "steady")).shots[0].said["camera"], "zoom: 1 -> 1.2; x: .4")
        self.assertEqual(parse(gone("shot/a", "zoom")).shots[0].said["camera"], "steady: .8")
        self.assertNotIn("look", parse(gone("shot/a", "look")).shots[0].said)
        self.assertEqual(set(parse(gone("shot/a")).shots[0].said), {"name", "clip", "seconds"})
        for wrong in ({"id": self.ids["card"], "gone": "steady"}, {"id": self.ids["shot/a"], "gone": "shake"}, {"id": self.ids["join/b"], "start_frame": 3}, {"id": "nothing", "gone": True}, {"shot": "i9", "gone": True}, {"id": self.ids["sign"], "by": [3, 4], "from": [0, 0]}):
            with self.assertRaises(ProjectError, msg=wrong):
                do(wrong)

    def test_a_join_that_was_made_of_what_is_gone_goes_with_it(self):
        text = film(body("a", inner='<layer name="ring"><b>o</b></layer>'), '<join seconds=".4" open="inside" of="ring"/>', body("b"))
        do = self.of(text)
        self.assertIsNone(parse(do({"id": self.ids["ring"], "gone": True})[0]).shots[1].join)

    def test_a_shot_without_its_speed_is_as_long_as_there_is_footage(self):
        do = self.of(film(body("a", ' speed="3" from="17"'), '<shot name="b" clip="c3" from="1" seconds="4" speed=".5"/>', '<over name="o" from="5" seconds="1"><b>o</b></over>', '<music song="song" to="6"/>'))
        a = parse(do({"id": self.ids["shot/a"], "gone": "speed"})[0]).shots[0]
        self.assertEqual((a.seconds, a.said["from"], "speed" in a.said), (2, "17", False))
        text, _ = do({"id": self.ids["shot/b"], "gone": "speed"})
        now = parse(text)
        self.assertEqual((now.shots[1].seconds, now.shots[1].said["from"], now.seconds), (3, "0", 5))
        self.assertEqual(now.music[0]["to"], "5")

    def test_what_stands_in_a_shot_goes_where_the_shot_goes_and_the_song_stays(self):
        speech = [(0.2, 1.4, "第一句"), (5.2, 6.4, "第二句")]
        text = film(
            body("a", ' from="0" sound="1"', '<layer name="card" from=".5" seconds="1"><b>卡</b></layer>'), '<join seconds=".4" zoom="2"/>', body("b", ' from="5" sound="1"', '<sound name="ding" file="bell" at=".5"/>'), '<join seconds=".4" x="1"/>', body("c", ' from="10"'), body("d", ' from="12"'),
            '<over name="on-c" from="4.5" seconds="1"><b>c</b></over>', '<over name="a-b" from="1.5" seconds="1"><b>ab</b></over>', '<over name="all"><b>all</b></over>',
            '<sound name="tick" file="bell" at="6.5" seconds=".3"/>', '<music song="song" at="1" to="8"/>', "<captions><p>{words}</p></captions>",
        )  # fmt: skip
        do = self.of(text, speech)
        now, told = do({"order": ["i2", "i0", "i1", "i3"]})
        found = parse(now)
        self.assertEqual([s.name for s in found.shots], ["c", "a", "b", "d"])
        # Only the join whose two shots still follow each other is left.
        self.assertEqual([s.join is not None for s in found.shots], [False, False, True, False])
        self.assertEqual(told[0]["joins"], 1)
        seen = {(kind, name): (start, long) for kind, name, _, start, long in self.listed(now)}
        self.assertEqual(seen["words", "card"], (75, 30))
        self.assertEqual(seen["effect", "ding"], (135, 60))
        self.assertEqual((seen["words", "on-c"], seen["words", "a-b"], seen["words", "all"]), ((15, 30), (105, 30), (0, 240)))
        self.assertEqual((seen["effect", "tick"], seen["music", "song"]), ((195, 9), (30, 210)))
        said = [(start, long) for kind, *_, start, long in self.listed(now) if kind == "caption"]
        self.assertEqual(said, [(66, 36), (126, 36)])
        # Back where they were, all of it is.
        back, _ = do({"order": ["i1", "i2", "i0", "i3"]}, text=now)
        strip = lambda rows: [row for row in rows if row[0] != "join"]
        self.assertEqual(strip(self.listed(back)), strip(self.listed(text)))

    def test_a_shot_that_goes_takes_what_is_on_it_and_what_goes_on_past_it_stays(self):
        text = film(
            body("a"), '<join seconds=".4" zoom="2"/>', body("b", inner='<layer name="in"><b>i</b></layer>'), '<join seconds=".4" x="1"/>', body("c"),
            '<over name="on-b" from="2.5" seconds="1"><b>b</b></over>', '<over name="b-c" from="3" seconds="2"><b>bc</b></over>', '<over name="a-b" from="1" seconds="2"><b>ab</b></over>',
            '<sound name="tick" file="bell" at="2.1" seconds=".3"/>', '<sound name="v1" file="voice" at="1" seconds="1.8" speech="1"/>', '<sound name="v2" file="voice" at="4" from="3" seconds="1" speech="1"/>', '<music song="song" out="2"/>',
        )  # fmt: skip
        do = self.of(text)
        now, told = do({"shot": "i1", "gone": True})
        found = parse(now)
        self.assertEqual(([s.name for s in found.shots], found.seconds, [s.join for s in found.shots]), (["a", "c"], 4, [None, None]))
        over = {o.name: (o.start, o.seconds, o.said.get("designed")) for o in found.over}
        self.assertEqual(over, {"b-c": (2, 1, 2), "a-b": (1, 1, 2)})
        # Nobody speaks over themselves: the second waits until the first is through.
        self.assertEqual([(s.name, round(s.at, 2)) for s in found.sounds], [("v1", 1), ("v2", 2.8)])
        self.assertEqual((told[0]["what"], sorted(told[0]["went"]), told[0]["joins"]), ("clip", ["on-b", "tick"], 2))
        self.assertEqual(said_of(told), "刪除鏡頭 2 和「b」、聲音「tick」")
        self.assertEqual(said_at_once(told), "已刪除鏡頭 2 和「b」、聲音「tick」，可復原。")
        order = [{"name": "order", "text": "", "order": [], "along": ["配樂"]}]
        self.assertEqual((said_of(order), said_at_once(order)), ("換了片段順序並移除配樂", "已調整順序並移除配樂，可復原。"))
        self.assertIsNone(said_at_once([{"name": "card", "text": "", "gone": True}]))
        moved = {"text": "", "name": "太陽", "from": [0, 0], "to": [1, 0], "style": {"scale": [2, 1, 1]}}
        later = {"text": "", "name": "太陽", "from": [0, 0], "to": [0, 0], "when": [[0, 9], [3, 9]]}
        self.assertEqual(said_of([moved, later, {"text": "", "name": "card", "gone": True}]), "調整「太陽」的位置、大小、時間；刪除「card」")
        with self.assertRaises(ProjectError):
            do({"shot": "i0", "gone": True}, {"shot": "i1", "gone": True}, {"shot": "i2", "gone": True})

    def test_a_layer_is_there_when_a_person_wants_it_and_keeps_how_long_it_was_designed(self):
        text = film(body("a", inner='<layer name="card"><b>卡</b></layer><mark name="lead" at="0" box="0 0 1 1"/><layer name="hat" follow="lead" from="1" seconds=".5"><b>帽</b></layer>'), body("b"), '<over name="o" from="1" seconds="2"><b>o</b></over>')
        do = self.of(text)
        when = lambda name, start, long, text=text: do({"id": self.ids[name], "start_frame": start, "duration_frames": long}, text=text)
        now = parse(when("card", 15, 30)[0]).shots[0].layers[0]
        self.assertEqual((now.start, now.seconds, now.said["designed"]), (0.5, 1, 2))
        # Past the end of its shot it lies over the film; what goes along with something in the shot stays with it.
        moved, told = when("card", 45, 60)
        now = parse(moved)
        self.assertEqual(([(o.name, o.start, o.seconds) for o in now.over], [l.name for l in now.shots[0].layers]), ([("o", 1, 2), ("card", 1.5, 2)], ["hat"]))
        self.assertEqual((told[0]["shot"], told[0]["was_in"], told[0]["when"]), (None, "a", [[0, 60], [45, 60]]))
        now = parse(when("hat", 58, 30)[0]).shots[0].layers[1]
        self.assertEqual((now.start, now.seconds), (1, 1))
        self.assertEqual([(o.start, o.seconds, o.said["designed"]) for o in parse(when("o", 90, 90)[0]).over], [(1, 3, 2)])
        # As long as it was again, it is as it was designed.
        once = when("o", 30, 30)[0]
        self.assertEqual([(o.start, o.seconds, o.said["designed"]) for o in parse(when("o", 30, 60, once)[0]).over], [(1, 2, 2)])

    def test_what_is_heard_is_pulled_at_both_ends_as_far_as_its_file_goes(self):
        text = film(body("a"), body("b", inner='<sound name="ding" file="bell" at=".5" from=".5" seconds="1"/>'), '<music song="song" at="1" from="4"/>')
        do = self.of(text)
        when = lambda name, start, long: do({"id": self.ids[name], "start_frame": start, "duration_frames": long})[0]
        one = lambda text: (round(parse(text).sounds[0].at, 3), parse(text).sounds[0].start, parse(text).sounds[0].seconds)
        self.assertEqual(one(when("ding", 75, 45)), (2.5, 0.5, 1.5))
        self.assertEqual(one(when("ding", 75, 42 + 15)), (2.5, 0.5, 1.5))  # There is no more of it.
        self.assertEqual(one(when("ding", 90, 15)), (3, 1, 0.5))
        self.assertEqual(one(when("ding", 30, 75)), (2, 0, 1.5))
        away = when("ding", 0, 30)
        self.assertEqual((one(away), parse(away).sounds[0].shot), ((0, 0.5, 1), None))
        song = lambda text: {k: float(v) for k, v in parse(text).music[0].items() if k != "song"}
        self.assertEqual(song(when("song", 60, 60)), {"at": 2, "from": 5, "to": 4})
        self.assertEqual(song(when("song", 30, 60)), {"at": 1, "from": 4, "to": 3})

    def test_a_caption_of_what_is_said_is_taken_up_where_it_stands(self):
        speech = [(0.2, 1.0, "第一句"), (1.1, 1.9, "第二句")]
        text = film(body("a", ' sound="1"'), body("b", ' from="0" sound="1"'), "<captions><p>{words}</p></captions>")
        do = self.of(text, speech)
        first = "in-caption/over/"
        whole = self.listed(text)
        now, told = do({"id": first, "gone": True})
        # Of the line that is said twice only the one that was pressed is gone.
        self.assertEqual([(k, start, long) for k, *_, start, long in self.listed(now) if k in ("words", "caption")], [("words", 66, 24), ("caption", 33, 24), ("caption", 93, 24)])
        now, told = do({"id": first, "start_frame": 9, "duration_frames": 20, "words": "改過"})
        self.assertEqual([(l.name, l.start, l.seconds, l.html) for l in parse(now).shots[0].layers], [("caption-by-hand-1", 0.3, 0.667, "<p>改過</p>")])
        self.assertEqual(len(self.listed(now)), len(whole))
        self.assertEqual(told[0]["style"], {"words": {"第一句": "改過"}})
        with self.assertRaises(ProjectError):
            do({"id": first, "words": " "})

    def test_many_at_once_and_two_of_one_name(self):
        text = film(body("a", inner='<layer name="x"><b>1</b></layer>'), body("b"), *(f'<over name="s" from="{n}" seconds=".5"><b>{n}</b></over>' for n in range(3)))
        do = self.of(text)
        ids = ["in-layer/over/s", "in-layer/over/s#2", "in-layer/over/s#3"]
        now, told = do({"id": ids[0], "gone": True}, {"id": ids[2], "start_frame": 75, "duration_frames": 15}, {"id": self.ids["x"], "start_frame": 45, "duration_frames": 60}, {"id": ids[1], "by": [3, 4], "from": [0, 0], "style": {"scale": [1.5, 10, 20], "colours": {"#FF0000": "#00ff00"}}}, {"order": ["i1", "i0"]})  # fmt: skip
        found = parse(now)
        self.assertEqual([s.name for s in found.shots], ["b", "a"])
        self.assertEqual({(o.name, o.html): (o.start, o.said.get("move"), o.said.get("scale"), o.said.get("colours")) for o in found.over}, {("s", "<b>1</b>"): (3, [3, 4], [1.5, 10, 20], {"#ff0000": "#00ff00"}), ("s", "<b>2</b>"): (0.5, None, None, None), ("x", "<b>1</b>"): (1.5, None, None, None)})
        self.assertEqual(len(told), 5)

    def test_what_was_done_adds_up(self):
        one = lambda **more: {"id": "x", "name": "x", "text": "", "shot": "a", "start_frame": 0, "duration_frames": 30, **more}
        rows = together([], [one(**{"from": [0, 0]}, to=[9, 9])])
        rows = together(rows, [one(when=[[0, 30], [10, 30]])])
        rows = together(rows, [one(when=[[10, 30], [20, 30]], was_in="a", shot=None)])
        self.assertEqual([(r["shot"], r["from"], r["when"]) for r in rows], [(None, [0, 0], [[0, 30], [20, 30]])])
        rows = together(rows, [one(shot=None, gone=True, what="layer")])
        self.assertEqual([(r["name"], r["gone"]) for r in rows], [("x", True)])
        self.assertEqual(hand.SHORTEST, 0.2)


if __name__ == "__main__":
    unittest.main()
