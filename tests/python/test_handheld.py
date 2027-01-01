"""A camera that stood still is left alone, whoever walks before it; a hand is calmed, and never made worse."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from clipen.onefilm import footage, moving
from clipen.onefilm.job import Job
from clipen.onefilm.making import steadied_as
from clipen.post import handheld
from clipen.post.engine import Film

W, H, N = 360, 640, 60


def ground(kind, rng):
    if kind == "wall":
        rough = cv2.resize(
            rng.integers(40, 216, (H // 8 + 9, W // 8 + 9, 3), np.uint8),
            (W + 60, H + 60),
            interpolation=cv2.INTER_CUBIC,
        )
        return cv2.GaussianBlur(rough, (0, 0), 1)
    sky = np.zeros((H + 60, W + 60, 3), np.uint8)
    sky[:] = np.linspace(225, 120, H + 60)[:, None, None]
    sky[(H * 6) // 10 :, :, 2] -= 60
    return sky


def pictures(kind, wide, shaky):
    """Somebody so wide walks slowly before it, comes nearer and leans; the camera stands, or is held in a hand."""
    rng = np.random.default_rng(4)
    back, body = (
        ground(kind, rng),
        cv2.resize(rng.integers(0, 256, (40, 20, 3), np.uint8), (W, H), interpolation=cv2.INTER_NEAREST),
    )
    out = []
    for n in range(N):
        t = n / 30
        whole = back.copy()
        if wide:
            big = wide * (1 + 0.05 * t)
            m = cv2.getRotationMatrix2D((W / 2, H / 2), 3 * math.sin(t), big)
            m[:, 2] += [30 + 25 * math.sin(1.7 * t), 30 + H * (1 - big) / 2 * 0.6]
            over = cv2.warpAffine(body, m, (W + 60, H + 60))
            stands = np.full((H, W), 255, np.uint8)
            stands[: H // 4] = 0  # above their head is the place
            mask = cv2.warpAffine(stands, m, (W + 60, H + 60)) > 127
            whole[mask] = over[mask]
        x, y = (7 * math.sin(6 * t) + 4 * math.sin(13 * t), 6 * math.sin(7 * t + 2)) if shaky else (0, 0)
        shift = np.float64([[1, 0, x - 30], [0, 1, y - 30]])
        seen = cv2.warpAffine(whole, shift, (W, H)).astype(int) + rng.integers(-2, 3, (H, W, 3))
        out.append(np.clip(seen, 0, 255).astype(np.uint8))
    return out, np.array(
        [[7 * math.sin(6 * n / 30) + 4 * math.sin(13 * n / 30), 6 * math.sin(7 * n / 30 + 2)] for n in range(N)]
    ) * bool(shaky) / W


class HandTests(unittest.TestCase):
    def left(self, kind, wide, shaky):
        """(how far the place goes in the footage, how far once it is steadied), in shares of the width"""
        seen, true = pictures(kind, wide, shaky)
        steps = np.array(handheld.steps(seen))
        way = np.vstack([np.zeros(4), np.cumsum(steps[:, :4], 0)])
        off = (handheld.calmed(way, 30) - way) * handheld.sure(float(np.median(steps[:, 4])))
        reach = lambda v: float(np.ptp(v, axis=0).max())
        return reach(true), reach(true + off[:, :2]), reach(off[:, 2:])

    def test_a_camera_that_stood_still_is_left_alone(self):
        for kind in ("wall", "sky"):
            for wide in (0, 0.5, 0.75, 0.95):
                with self.subTest(kind=kind, wide=wide):
                    _, after, other = self.left(kind, wide, False)
                    self.assertLess(after, 0.0005)
                    self.assertLess(other, 0.0005)

    def test_a_hand_is_calmed_and_never_made_worse(self):
        for kind, wide, share in (
            ("wall", 0, 0.15),
            ("wall", 0.5, 0.15),
            ("wall", 0.75, 0.9),
            ("sky", 0.75, 1.02),
            ("sky", 0.95, 1.05),
        ):
            with self.subTest(kind=kind, wide=wide):
                before, after, _ = self.left(kind, wide, True)
                self.assertLessEqual(after, before * share)

    def test_a_way_somewhere_is_kept_without_its_trembling(self):
        n = np.arange(90)
        way = np.stack([n * 0.003 + 0.004 * np.sin(n * 1.3), 0 * n, 0 * n, 0 * n], 1)
        calm = handheld.calmed(way, 30)
        self.assertGreater(calm[-1, 0] - calm[0, 0], 0.25)
        self.assertLess(np.abs(np.diff(calm[:, 0], 2)).max(), 0.0002)


def walked(shaky, sways=0.0, wide=0.0, plain=False):
    """Somebody walks on with the camera: what is near passes quicker than what is far, and no one movement lays a picture on the
    next. Perhaps with a person before it all the way, so wide, who sways by themselves. (pictures, how the hand shook)"""
    rng = np.random.default_rng(7)
    back = ground("sky" if plain else "wall", rng)
    body = cv2.resize(rng.integers(0, 256, (40, 20, 3), np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    quick = np.interp(y, [0, 0.35 * H, 0.65 * H, H], [0.01, 0.02, 0.2, 0.5]).astype(np.float32)
    out, hand = [], []
    for n in range(N):
        t = n / 30
        sx, sy = (6 * math.sin(11 * t) + 3 * math.sin(23 * t), 5 * math.sin(13 * t + 1)) if shaky else (0, 0)
        near = np.exp(-quick * t) if not plain else 1
        seen = cv2.remap(back, (x - sx - W / 2) * near + W / 2 + 30, (y - sy - 0.4 * H) * near + 0.4 * H + 30, cv2.INTER_LINEAR)
        if wide:
            at = np.float64([[wide, 0, W * (1 - wide) / 2 + sx + sways * W * math.sin(12 * t)], [0, 1, H * 0.2 + sy + sways * W * math.sin(24 * t)]])
            mask = cv2.warpAffine(np.full((H, W), 255, np.uint8), at, (W, H)) > 127
            seen[mask] = cv2.warpAffine(body, at, (W, H))[mask]
        out.append(np.clip(seen.astype(int) + rng.integers(-2, 3, (H, W, 3)), 0, 255).astype(np.uint8))
        hand.append((sx / W, sy / W))
    return out, np.array(hand)


class GoesAlongTests(unittest.TestCase):
    def test_the_trembling_of_a_hand_that_walks_along_is_taken_out_and_the_walking_stays(self):
        for wide, sways in ((0, 0), (0.3, 0.01)):
            with self.subTest(wide=wide):
                seen, hand = walked(True, sways, wide)
                self.assertLess(handheld.sure(float(np.median(np.array(handheld.steps(seen))[:, 4]))), 0.5)
                found = handheld.trembling(seen, 30)
                self.assertIsNone(found["why"])
                self.assertLess(found["left"][-1], 0.5)
                self.assertEqual(sorted(found["left"], reverse=True), found["left"])
                shook = np.diff(hand, axis=0)
                left = shook - np.array(found["steps"])[:, :2]
                self.assertLess(float((left.std(0) / shook.std(0)).max()), 0.5)

    def test_whoever_moves_before_a_calm_camera_is_not_taken_for_the_hand(self):
        for wide, plain, why in ((0, False, ("still",)), (0.3, False, ("still", "mixed")), (0.95, True, ("mixed",)), (0.8, True, ("mixed",))):
            with self.subTest(wide=wide, plain=plain):
                self.assertIn(handheld.trembling(walked(False, 0.012, wide, plain)[0], 30)["why"], why)

    def test_a_few_pictures_or_nothing_to_hold_on_to_tell_nothing(self):
        grey = [np.full((H, W, 3), 128, np.uint8)] * 20
        self.assertEqual(handheld.trembling(grey, 30)["why"], "mixed")
        self.assertEqual(handheld.trembling(grey[:3], 30)["why"], "mixed")


class FilmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = TemporaryDirectory()
        cls.addClassCleanup(home.cleanup)
        cls.root = Path(home.name)
        (cls.root / "clips").mkdir()
        for name, shaky in (("a", False), ("b", True)):
            out = cv2.VideoWriter(str(cls.root / f"clips/{name}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
            for p in pictures("wall", 0.5, shaky)[0]:
                out.write(p)
            out.release()
        cls.job = Job.begin(cls.root / "job", footage.sources(cls.root / "clips"), {}, "x", size=(W, H), fps=30)

    def film(self, *cameras, clip="c1"):
        shots = "".join(
            f'<shot name="s{n}" clip="{clip}" from="0" seconds="1.8" camera="{c}"></shot>'
            for n, c in enumerate(cameras)
        )
        return f'<film size="{W}x{H}" fps="30">{shots}</film>'

    def made(self, text, **over):
        maker = self.job.maker()
        for k, v in over.items():
            setattr(maker, k, v)
        return maker, maker.prepare(maker.read(text), True)

    def test_steady_does_nothing_to_a_camera_that_stood_and_that_is_told(self):
        maker, made = self.made(self.film("", "steady: 1", "steady: .5"))
        still = [np.round(Film(said, made.scale).shots[0].camera(1.0), 4).tolist() for said in made.said]
        self.assertEqual(still[0], still[1])
        self.assertEqual(still[0], still[2])
        self.assertTrue(any("s1: the camera stood still here" in n for n in made.notes))
        found = moving.measured(maker, made)
        self.assertTrue(all(v["still"] for v in found.values()))
        self.assertIn("s1: the footage's camera stood still; the film adds nothing", moving.told(found))

    def test_what_the_film_adds_is_told_apart_from_what_the_hand_did(self):
        maker, made = self.made(self.film("", "steady: 1", "zoom: 1.2; x: .6 -> .4", clip="c2"))
        found = moving.measured(maker, made)
        self.assertGreater(found["s0"]["film"]["across"], 3)
        self.assertEqual(max(found["s0"]["added"].values()), 0)
        self.assertLess(found["s1"]["film"]["across"], 0.35 * found["s0"]["film"]["across"])
        self.assertGreater(found["s2"]["added"]["across"], 15)
        self.assertEqual(set(moving.measured(maker, made, {"s1"})), {"s1"})

    def test_a_shot_nobody_changed_keeps_the_steadying_it_was_made_with(self):
        text = self.film("steady: 1", "steady: 1; zoom: 1.1", clip="c2")
        maker = self.job.maker()
        shots = maker.read(text).shots
        _, all_old = self.made(text, steadied_before=None)
        _, one_old = self.made(text, steadied_before={steadied_as(shots[0])})
        self.assertFalse(any("hand" in s["shots"][0] for s in all_old.said))
        self.assertNotIn("hand", one_old.said[0]["shots"][0])
        self.assertIn("hand", one_old.said[1]["shots"][0])

    def test_a_steadying_that_does_nothing_is_told_once_with_why_and_marked(self):
        _, made = self.made(self.film("", "steady: .6"))
        self.assertEqual((made.idle, made.steadied), (["s1"], {}))
        self.assertEqual(sum("s1" in n for n in made.notes), 1)

    def test_a_hand_that_walks_along_is_steadied_by_as_much_as_is_asked_and_that_is_told(self):
        folder = self.root / "walk"
        folder.mkdir()
        out = cv2.VideoWriter(str(folder / "w.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
        for p in walked(True, 0.01, 0.3)[0]:
            out.write(p)
        out.release()
        job = Job.begin(self.root / "walking", footage.sources(folder), {}, "x", size=(W, H), fps=30)
        maker, text = job.maker(), self.film("", "steady: .4", "steady: 1", clip="c1")
        made = maker.prepare(maker.read(text), True)
        self.assertEqual((made.idle, list(made.steadied)), ([], ["s1", "s2"]))
        self.assertLess(made.steadied["s1"], made.steadied["s2"])
        self.assertGreater(made.steadied["s2"], 0.5)
        self.assertIn("of its trembling", moving.told(moving.measured(maker, made, {"s2"})))
        # A film made before that stays as it was, for as long as nobody changes the shot.
        for kept in (None, {steadied_as(maker.read(text).shots[2])}):
            maker.untrembled = kept
            self.assertIn("s2", maker.prepare(maker.read(text), True).idle)

    def test_what_stays_in_its_place_is_not_carried_along_by_who_walks(self):
        maker, made = self.made(self.film("hold: scene"))
        kept = json.loads((Path(made.said[0]["shots"][0]["marks"]["scene"]["folder"]) / "meta.json").read_text())
        ways = np.array(kept["way"]).reshape(-1, 3, 3)
        self.assertLess(float(np.abs(ways - np.eye(3)).max()), 0.02)


class WordsTests(unittest.TestCase):
    def test_only_a_wish_about_movement_has_it_measured(self):
        for said in (
            "看了很暈",
            "運鏡拿掉",
            "鏡頭不要一直動",
            "手持晃動太多",
            "it is too shaky",
            "less camera movement",
        ):
            self.assertTrue(moving.asked_of({"instruction": said}), said)
        for said in ("字改大一點", "換一首歌", "make the title red", None):
            self.assertFalse(moving.asked_of({"instruction": said}), said)
        self.assertFalse(moving.asked_of(None))


if __name__ == "__main__":
    unittest.main()
