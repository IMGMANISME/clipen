"""graphics_timing only measures: when graphics show and where the film runs without one."""

import unittest
from types import SimpleNamespace

from clipen.editing.component_review import graphics_timing


def film(seconds, fps=30, cuts=()):
    edges = [0, *(int(c * fps) for c in cuts), seconds * fps]
    shots = [SimpleNamespace(start_frame=a, duration_frames=b - a) for a, b in zip(edges, edges[1:])]
    return SimpleNamespace(
        frame_rate=SimpleNamespace(numerator=fps, denominator=1),
        duration_frames=seconds * fps,
        tracks=[SimpleNamespace(track_id="video-main", items=shots)],
    )


def graphic(item_id, start, length, fps=30, text="效果"):
    return SimpleNamespace(item_id=item_id, start_frame=int(start * fps), duration_frames=int(length * fps), text=text)


class GraphicsTimingTest(unittest.TestCase):
    def test_lists_the_longest_stretches_without_a_graphic(self):
        timing = graphics_timing(
            film(34),
            [graphic("arch", 0, 1.6), graphic("train", 10, 1), graphic("wave", 21.5, 1), graphic("night", 28.6, 1.5)],
        )
        self.assertEqual(timing["count"], 4)
        self.assertEqual(
            [(g["start_seconds"], g["end_seconds"]) for g in timing["longest_gaps"]],
            [(11.0, 21.5), (1.6, 10.0), (22.5, 28.6)],
        )
        self.assertEqual(timing["items"][0]["name"], "效果")
        self.assertEqual(timing["too_short_item_ids"], [])

    def test_overlapping_graphics_cover_one_stretch_and_the_end_counts(self):
        timing = graphics_timing(film(10), [graphic("a", 1, 4), graphic("b", 2, 1), graphic("c", 4, 2)])
        self.assertEqual(
            [(g["start_seconds"], g["seconds"]) for g in timing["longest_gaps"]], [(6.0, 4.0), (0.0, 1.0)]
        )

    def test_counts_the_shots_each_stretch_runs_through(self):
        timing = graphics_timing(film(12, cuts=(2, 4, 6, 8)), [graphic("open", 0, 1), graphic("close", 9, 3)])
        self.assertEqual(timing["longest_gaps"], [{"start_seconds": 1.0, "end_seconds": 9.0, "seconds": 8.0, "shots": 5}])

    def test_flags_graphics_too_short_to_see(self):
        timing = graphics_timing(film(5), [graphic("blink", 1, 0.1), graphic("ok", 2, 1)])
        self.assertEqual(timing["too_short_item_ids"], ["blink"])


if __name__ == "__main__":
    unittest.main()
