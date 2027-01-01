"""Slow motion from footage with too few frames: the ones between are made, evenly."""

import types
import unittest

import numpy as np

from clipen.rendering import between, pace


def picture(x):
    """A bright square with a texture, x pixels across, as three planes."""
    rng = np.random.default_rng(1)
    base = (rng.random((180, 320)) * 40 + 40).astype(np.float32)
    import cv2

    base = cv2.GaussianBlur(base, (0, 0), 2)
    patch_ = cv2.GaussianBlur((rng.random((60, 60)) * 200 + 40).astype(np.float32), (0, 0), 1.5)
    move = np.float32([[1, 0, x], [0, 1, 60]])
    laid = cv2.warpAffine(patch_, move, (320, 180))
    there = cv2.warpAffine(np.ones((60, 60), np.float32), move, (320, 180))
    y = (base * (1 - there) + laid * there).clip(0, 255).astype(np.uint8)
    return np.stack([y, np.full_like(y, 128), np.full_like(y, 128)])


class BetweenTests(unittest.TestCase):
    def test_only_a_shot_slowed_below_its_own_frames_needs_them(self):
        shot = lambda rate: types.SimpleNamespace(
            effects=(types.SimpleNamespace(effect_id=pace.EFFECT, parameters={"points": [[0, rate], [1, rate]]}),)
        )
        self.assertTrue(between.wanted(shot(0.7), 30, 30))
        self.assertFalse(between.wanted(shot(0.5), 60, 30))
        self.assertFalse(between.wanted(shot(1.5), 30, 30))
        self.assertFalse(between.wanted(types.SimpleNamespace(effects=()), 30, 60))

    def test_the_frame_between_shows_things_half_way(self):
        pair = between.Between(picture(100.0), picture(108.0))
        self.assertTrue(pair.clear)
        middle = pair.at(0.5)[0].astype(np.float32)
        wanted = picture(104.0)[0].astype(np.float32)
        away = lambda other: float(np.abs(middle - other)[70:110, 115:160].mean())
        self.assertLess(away(wanted), 0.4 * away(picture(100.0)[0].astype(np.float32)))
        self.assertIs(pair.at(0.02), pair.before)
        self.assertIs(pair.at(0.98), pair.after)

    def test_pictures_that_have_nothing_to_do_with_each_other_are_not_mixed(self):
        rng = np.random.default_rng(3)
        noise = lambda: rng.integers(0, 255, (3, 180, 320), dtype=np.uint8)
        pair = between.Between(noise(), noise())
        self.assertFalse(pair.clear)
        self.assertIs(pair.at(0.4), pair.before)


if __name__ == "__main__":
    unittest.main()
