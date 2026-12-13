"""An effect's check sheet steps through the whole effect, so a wipe is seen mid-move."""

import unittest

from clipen.editing.skill_tools import SHEET_STEPS, sheet_offsets


class EffectSheetTest(unittest.TestCase):
    def test_a_transition_is_sampled_through_its_move(self):
        offsets = sheet_offsets(27, cut=9)
        self.assertEqual(offsets[0], -1)
        self.assertEqual(offsets[-1], 27)
        self.assertIn(8, offsets)
        self.assertIn(9, offsets)
        inside = [o for o in offsets if 0 <= o <= 26]
        self.assertGreaterEqual(len(inside), SHEET_STEPS)
        self.assertLessEqual(max(b - a for a, b in zip(inside, inside[1:])), 3)

    def test_a_short_effect_shows_every_frame(self):
        self.assertEqual(sheet_offsets(6), [-1, 0, 1, 2, 3, 4, 5, 6])

    def test_a_single_frame(self):
        self.assertEqual(sheet_offsets(1), [-1, 0, 1])


if __name__ == "__main__":
    unittest.main()
