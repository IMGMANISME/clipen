"""What stands in front of drawn words: found one body at a time, measured where the words are, put right in one place,
and the film looked at again only where it was changed."""

import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np
import test_post_tools as post_fixture

from clipen import film_story
from clipen.onefilm import footage
from clipen.onefilm.making import Maker
from clipen.painting import lead, silhouette
from clipen.projects import ProjectError


class BodiesTests(unittest.TestCase):
    def test_somebody_none_of_the_neighbours_knows_is_gone_and_a_missing_one_is_there(self):
        own, others = np.zeros((90, 160), np.float32), np.zeros((90, 160), np.float32)
        own[20:70, 20:35] = own[30:60, 120:130] = 1  # a person, and a post nobody else saw
        others[20:70, 20:35] = others[20:70, 70:85] = 1  # the same person, and another whom this frame missed
        kept = silhouette._whole_bodies(own, others, others)
        self.assertEqual([round(float(kept[45, x]), 1) for x in (27, 125, 77)], [1.0, 0.0, 1.0])

    def test_a_leg_the_neighbours_lost_is_kept(self):
        own, others = np.zeros((90, 160), np.float32), np.zeros((90, 160), np.float32)
        own[20:80, 20:35], others[20:55, 20:35] = 1, 1
        self.assertEqual(silhouette._whole_bodies(own, others, others)[75, 27], 1)


class MendingTests(unittest.TestCase):
    """The walking block of the other tests; one place of its outline was wrong."""

    setUp, put = post_fixture.CutoutTests.setUp, post_fixture.CutoutTests.put

    def test_one_place_is_put_right_and_goes_along_with_what_moves_there(self):
        true = [(one / 255).astype(np.float32) for one in self.shapes]
        lame = [one.copy() for one in true]
        for n, x in enumerate(self.at):
            lame[n][140:170, x : x + 60] = 0
        spot = lambda n, x0, x1: [
            [(self.at[n] + x) / 420, y / 240] for x, y in ((x0, 138), (x1, 138), (x1, 172), (x0, 172))
        ]  # noqa: E731
        made = silhouette.mended(self.pictures, lame, spot(12, -2, 62), 12, True, 8, 18)
        self.assertGreater(float(made[17][145:165, self.at[17] + 6 : self.at[17] + 54].mean()), 0.9)
        self.assertEqual(float(made[25][145:165].max()), 0.0)
        # And away again: what was too much, for those seconds only.
        less = silhouette.mended(self.pictures, true, spot(12, -2, 62), 12, False, 8, 18)
        self.assertLess(float(less[10][145:165, self.at[10] + 6 : self.at[10] + 54].mean()), 0.1)
        self.assertEqual(float(less[12][100, self.at[12] + 30]), 1.0)
        self.assertTrue(np.array_equal(less[25], true[25]))


class InFrontTests(unittest.TestCase):
    """Words behind a dark block that walks to the right."""

    FILM = """<shot name="a" clip="c1" seconds=".6"><mark name="block" kind="subject" at=".3" points=".32 .245 .466 .245 .466 .839 .32 .839"/>
<layer name="big" behind="block"><b style="font-size:300px;color:#ff2a1a">東京</b></layer></shot>"""

    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        root = Path(home.name)
        (root / "clips").mkdir()
        ground = cv2.GaussianBlur(np.random.default_rng(5).integers(90, 160, (360, 640, 3), np.uint8), (0, 0), 2)
        clip = cv2.VideoWriter(str(root / "clips/block.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
        for n in range(10):
            picture = ground.copy()
            picture[90:300, (x := 200 + round(1.2 * n)) : x + 90] = (60, 40, 30)
            clip.write(picture)
        clip.release()
        self.maker = Maker(root / "job", footage.sources(root / "clips"), book={})
        # Nobody is in this film. The small model, made for people, takes the ground beside a block for one.
        alone = patch.object(lead, "beside", lambda picture, shape: np.zeros(shape.shape, bool))
        alone.start()
        self.addCleanup(alone.stop)

    def nothing(self, files, outline):
        raise ProjectError("cutout_empty", "沒有找到", status_code=422)

    def answers(self, asked):
        """What a cutout model would say of the dark block."""
        made = []
        for one in asked:
            a, b, c, d = one["crop"]
            dark = cv2.imread(one["picture"])[b:d, a:c].mean(2) < 70
            odds = cv2.resize(dark.astype(np.float32), (256, 256), interpolation=cv2.INTER_AREA) * 8 - 4
            made.append({"crop": one["crop"], "scores": np.float32([0.9]), "odds": odds[None]})
        return made

    def told(self, cutter):
        self.maker.cutter = cutter
        return "\n".join(self.maker.prepare(self.maker.read(self.FILM), True).notes)

    def test_a_cutout_model_is_wanted_when_words_stand_behind_somebody_and_asked_again_after_it_failed(self):
        def fails(_asked):
            raise ProjectError("finishing_render_failed", "本機製作失敗", status_code=409)

        self.assertIn("is not on this computer yet", self.told(None))
        self.assertTrue((self.maker.folder / "wants-cutout").is_file())
        self.assertIn("gave no answer", self.told(("fake", self.nothing, fails)))
        self.assertNotIn("cannot be cut out", self.told(("fake", self.nothing, self.answers)))

    def test_a_shot_whose_lead_is_small_is_not_one_to_cut_out(self):
        small = np.zeros((360, 640), np.float32)
        small[150:200, 300:330] = 1
        large = np.zeros((360, 640), np.float32)
        large[60:360, 200:400] = 1
        self.assertEqual(lead.unfit([np.zeros((360, 640, 3), np.uint8)] * 9, [small] * 9), ["small"])
        self.assertEqual(lead.unfit([np.zeros((360, 640, 3), np.uint8)] * 9, [large] * 9), [])
        against = lambda picture, shape: np.pad(shape[:, 200:] > 0.5, ((0, 0), (0, 200)))  # noqa: E731
        with patch.object(lead, "beside", against):
            self.assertEqual(lead.unfit([np.zeros((360, 640, 3), np.uint8)] * 9, [large] * 9), ["crowded"])


class WrittenDownTests(unittest.TestCase):
    def test_a_report_says_what_was_planned_changed_answered_and_said(self):
        now = datetime(2026, 1, 1, tzinfo=UTC)
        at = lambda s: now + timedelta(seconds=s)  # noqa: E731
        done = lambda s, tool, **sent: ("tool_completed", {"tool": tool, "arguments": sent}, at(s))  # noqa: E731
        seen = {
            "story": "一趟旅行", "feels": "普通", "made": "plain", "made_why": "只是排好",
            "dull": [{"from_seconds": 2.0, "to_seconds": 8.6, "why": "沒有重點"}],
            "cards": [{"says": "雙蛋上桌", "wrong": ["any_film"], "why": "哪支片都能用", "at_seconds": 3.5}],
        }  # fmt: skip
        events = [
            done(5, "record_story_plan", about={"says": "吃到第一口"}, expected_revision_id="r0"),
            done(9, "read_production_skill", resource="components/post.md"),
            done(90, "mark", name="她", kind="people", item_id="#2", from_seconds=0, mutation_id="m1"),
            done(95, "draw", name="片名", text="生日快樂", item_id="shot-b", behind=["她"], size=0.4),
            ("film_shown", {
                "goes_back": ["not_passed"], "seen": seen, "asked": "一支過癮的片", "checked": [{"tool": "check_film", "what": ["footage"]}],
                "evidence": [{"from_seconds": 2.0, "to_seconds": 8.6, "holds": "no", "evidence": "六秒都是毛片", "their_words": "要過癮"}],
                "points": [{"number": 1, "from_seconds": 2.0, "to_seconds": 8.6, "said": "只有毛片", "their_words": "要過癮"}],
            }, at(120)),
            done(150, "draw", name="片名", text="生日", item_id="shot-b"),
            (
                "film_shown",
                {
                    "again": True,
                    "goes_back": ["not_passed"],
                    "places": [[2, 4]],
                    "points": [{"number": 1, "from_seconds": 2.0, "said": "只有毛片", "why": "還是沒有重點"}],
                    "settled": [{"said": "太長", "why": "他說這裡要安靜", "kept_because": "你要安靜"}],
                },
                at(160),
            ),
            (
                "tool_failed",
                {"tool": "finish_edit", "arguments": {}, "error_code": "front_torn", "message": "破了"},
                at(170),
            ),
            done(180, "finish_edit", summary="做完了", not_done=[{"detail": "結尾太短"}]),
        ]
        answers = [
            ("mark", {"edge_jumps": "31 times"}),
            ("draw", {"torn": "At 9.8 s of the film"}),
            ("draw", {"hardly_any_difference": "Go further"}),
        ]
        cut = {"frame_rate": {"num": 30, "den": 1}, "tracks": [{"kind": "video", "items": [
            {"item_id": "shot-a", "start_frame": 0, "duration_frames": 60}, {"item_id": "shot-b", "start_frame": 60, "duration_frames": 90},
        ]}]}  # fmt: skip
        text = "\n".join(film_story.told([("new film", now, at(200), events)], answers, [(at(1), cut)]))
        for part in (
            "吃到第一口", "components÷post.md", "01:30 mark #2 2.0–5.0 s", '"kind": "people"', "31 times", "01:35 draw #2 2.0–5.0 s",
            "At 9.8 s", "dull: 2–8.6 s 沒有重點", "3.5 s 雙蛋上桌: any_film", "hardly_any_difference", "check_film", "without tools of its own",
            "no: 2–8.6 s 六秒都是毛片 | asked: 要過癮", "lacking: 2–8.6 s 只有毛片 | asked: 要過癮", "now: 還是沒有重點", "left: 你要安靜",
            "sent back: 破了", "結尾太短",
        ):  # fmt: skip
            self.assertIn(part, text)
        self.assertNotIn("mutation_id", text)


if __name__ == "__main__":
    unittest.main()
