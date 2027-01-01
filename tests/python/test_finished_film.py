"""How a shot of an earlier film is lit and framed when it is drawn."""

import unittest
from dataclasses import replace
from types import SimpleNamespace

from clipen.domain import ClipSource, EffectRequest, MediaClip, Rational, SourceSpan
from clipen.rendering.production_effects import grade_filters
from clipen.rendering.renderer import FfmpegPreviewRenderer as Renderer


class OneLightTests(unittest.TestCase):
    def test_white_balance_moves_every_tone_and_leaves_the_light(self):
        flat = {"contrast": 1, "saturation": 1, "brightness": 0}
        shot = lambda **grade: SimpleNamespace(effects=(EffectRequest("video.grade", {**flat, **grade}),))
        self.assertNotIn("colorchannelmixer", grade_filters(shot(temperature=0.5)))
        warm = grade_filters(shot(white_warm=0.5))
        self.assertLess(warm.index("colorchannelmixer"), warm.index("eq="))
        with self.assertRaises(ValueError):
            grade_filters(shot(white_warm=2))


class OtherViewTests(unittest.TestCase):
    def test_a_shot_held_closer_is_cut_from_the_footage_at_its_own_size(self):
        shot = MediaClip("s0", 0, 60, ClipSource(SourceSpan(f"av_{0:032x}", 0, "0", "60", Rational(1, 30))))
        timeline = SimpleNamespace(width=1920, height=1080)
        near = replace(shot, effects=(EffectRequest("video.punch_in", {"scale": 2, "center_x": 1, "center_y": 0}),))
        self.assertEqual(
            Renderer.framed(near, near, timeline),
            "scale=3840:2160:force_original_aspect_ratio=increase,crop=3840:2160:(iw-ow)*0.5000:(ih-oh)*0.5000,setsar=1"
            ",crop=1920:1080:(iw-ow)*1.0000:(ih-oh)*0.0000",
        )
        plain = Renderer.framed(shot, shot, timeline)
        self.assertEqual(plain, Renderer.fill_filter(shot, timeline))


if __name__ == "__main__":
    unittest.main()
