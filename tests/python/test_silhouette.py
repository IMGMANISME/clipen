"""Cutting one thing out of a shot: its edge stays with it, and an edge that comes and goes is noticed."""

import types
import unittest

import cv2
import numpy as np

from clipen.painting import materials, silhouette

HIGH, WIDE = 360, 640


def frame(n, leaf=False):
    """A round thing going right over a mottled wall, n frames in, and its true shape; leaf: with a piece of wall."""
    rng = np.random.default_rng(4)
    noise = lambda low, more: cv2.GaussianBlur((rng.random((HIGH, WIDE, 3)) * 255).astype(np.float32), (0, 0), 3) * more + low  # noqa: E731
    wall, skin = noise(60, 0.5), noise(150, 0.5)
    shape = np.zeros((HIGH, WIDE), np.uint8)
    move = np.float32([[1, 0, 2 * n], [0, 1, 0]])
    cv2.circle(shape, (260 + 2 * n, 190), 80, 255, -1, cv2.LINE_AA)
    there = shape.astype(np.float32)[..., None] / 255
    laid = cv2.warpAffine(skin, move, (WIDE, HIGH), borderMode=cv2.BORDER_REFLECT)
    picture = (laid * there + wall * (1 - there)).clip(0, 255).astype(np.uint8)
    if leaf:
        cv2.ellipse(shape, (260 + 2 * n, 108), (26, 14), 0, 0, 360, 255, -1)
    return picture, shape.astype(np.float32) / 255


class SilhouetteTests(unittest.TestCase):
    def setUp(self):
        self.frames = [frame(n) for n in range(12)]
        self.pictures, self.true = map(list, zip(*self.frames))
        # Every other frame takes a piece of the wall along, as when dark leaves pass for dark hair.
        self.torn = [frame(n, leaf=n % 2 == 0)[1] for n in range(12)]

    def test_an_edge_that_comes_and_goes_is_noticed_and_one_that_moves_is_not(self):
        self.assertEqual(silhouette.bitten(silhouette.bites(self.pictures, self.true)), [])
        self.assertGreater(len(silhouette.bitten(silhouette.bites(self.pictures, self.torn))), 6)
        # Only where the words are does it matter.
        below = np.zeros((HIGH, WIDE), bool)
        below[230:] = True
        self.assertEqual(silhouette.bitten(silhouette.bites(self.pictures, self.torn, [below] * 12)), [])

    def test_the_colours_beside_the_edge_take_off_what_belongs_to_the_wall(self):
        unsure = cv2.GaussianBlur(cv2.dilate(self.true[0], np.ones((13, 13))), (0, 0), 5)
        kept = silhouette._apart(self.pictures[0], unsure)
        wrong = lambda one: float(np.abs(one - self.true[0]).sum())  # noqa: E731
        self.assertLess(wrong(kept), 0.6 * wrong(unsure))

    def test_a_finished_shape_is_as_large_as_asked_and_stays_on_the_thing(self):
        soft = [cv2.GaussianBlur(one, (0, 0), 3) for one in self.true]
        larger = lambda n: cv2.resize(self.pictures[n], (960, 540), interpolation=cv2.INTER_CUBIC)  # noqa: E731
        made = silhouette.finished(self.pictures, soft, larger)
        self.assertEqual(made[3].shape, (540, 960))
        true = cv2.resize(self.true[3], (960, 540)) > 0.5
        self.assertGreater(((made[3] > 0.5) & true).sum() / ((made[3] > 0.5) | true).sum(), 0.97)

    def test_the_model_that_knows_people_is_there_and_sees_none_in_a_wall(self):
        outline = (self.true[0] * 255).astype(np.uint8)
        self.assertEqual(silhouette.likely(self.pictures[0], outline).shape, (HIGH, WIDE))
        self.assertLess(silhouette.person_in(self.pictures[0], outline), 0.7)

    def test_a_thing_is_found_by_itself_and_what_passes_in_front_of_it_is_not_it(self):
        outline = (self.true[0] * 255).astype(np.uint8)
        self.assertTrue(silhouette.is_one_thing(self.pictures[0], outline))
        # Marked too large, it is not what the model finds there.
        self.assertFalse(silhouette.is_one_thing(self.pictures[0], cv2.dilate(outline, np.ones((121, 121)))))
        crossed = self.pictures[0].copy()
        crossed[:, 300:330] = (40, 60, 220)
        found = silhouette.the_thing(crossed, outline)
        self.assertLess(float(found[150:230, 308:322].mean()), float(found[150:230, 220:280].mean()))

    def test_the_cutout_model_is_used_when_it_finds_what_was_marked(self):
        solids = [(one * 255).astype(np.uint8) for one in self.true]
        clip, asked = types.SimpleNamespace(path=lambda n: n), []

        def follow(files, outline):
            asked.append(files)
            return [None if n == 11 else self.true[n] for n in files]

        found = materials._followed(follow, clip, (0, 11, 5), solids)
        self.assertEqual([files[0] for files in asked], [5, 5])
        self.assertEqual(len(found), 12)
        self.assertTrue(np.allclose(found[11], solids[11] / 255.0))
        elsewhere = lambda files, outline: [np.roll(self.true[n], 200, axis=1) for n in files]  # noqa: E731
        self.assertIsNone(materials._followed(elsewhere, clip, (0, 11, 5), solids))

    def test_a_doubt_in_the_middle_of_somebody_is_no_hole_and_the_gap_under_an_arm_is_one(self):
        shape = np.zeros((270, 480), np.float32)
        shape[60:, 180:300] = 1.0
        shape[120:200, 200:260] = 0.5
        shape[150:210, 280:290] = 0.02
        made = silhouette.whole(shape)
        self.assertGreater(made[130:190, 205:255].min(), 0.9)
        self.assertLess(made[160:200, 283:287].max(), 0.1)
        self.assertLess(made[:50].max(), 0.1)

    def test_a_mark_that_slides_off_leaves_no_hole_in_somebody(self):
        rng = np.random.default_rng(3)
        ground = cv2.GaussianBlur(rng.integers(0, 255, (270, 480, 3), np.uint8), (0, 0), 3)
        pictures, outlines = [], []
        for n in range(9):
            picture = ground.copy()
            cv2.rectangle(picture, (180 + 4 * n, 60), (300 + 4 * n, 270), (20, 20, 20), -1)
            pictures.append(picture)
            outline = np.zeros((270, 480), np.uint8)
            cv2.rectangle(outline, (190 + 2 * n, 70), (290 + 2 * n, 270), 255, -1)
            outlines.append(outline)

        def seen(picture, outline):
            body = (picture.max(2) < 40).astype(np.float32)
            n = int(np.argmax(body[200])) - 180
            # Now and then unsure of the back.
            if n in (8, 16):
                body[120:200, 210 + n : 260 + n] *= 0.5
            return body

        for n, shape in enumerate(silhouette.followed(seen, pictures, outlines, 0)):
            self.assertGreater(float(shape[125:195, 215 + 4 * n : 255 + 4 * n].min()), 0.8, n)


if __name__ == "__main__":
    unittest.main()
