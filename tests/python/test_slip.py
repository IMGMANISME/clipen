"""Slipping a shot shows another stretch of its footage without moving anything else in the film."""

import unittest
from dataclasses import replace
from fractions import Fraction

import test_skill_production as fixtures

from clipen.domain import TextClip, Track, TrackKind
from clipen.editing.workbench import edit, state
from clipen.projects import ProjectError


class SlipTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.cut()
        self.repository, self.project, self.run = self.f.repository, self.f.project.project_id, self.f.run.run_id
        # Two captions: one over each 4-second shot (frames 0-119 and 120-239 at 30 fps).
        timeline = self.f.tools._timeline()
        captions = Track(
            "agent-subtitles",
            TrackKind.TITLE,
            (TextClip("caption-one", 30, 30, "第一句", "plain"), TextClip("caption-two", 150, 30, "第二句", "plain")),
        )
        self.f.tools._expected_revision_id = self.f.repository.current_revision(
            self.f.project.project_id, self.f.run.run_id
        ).revision_id
        self.f.tools._save(replace(timeline, tracks=timeline.tracks + (captions,)), "兩句字幕")
        self.repository.cancel(self.project, self.run)  # a person edits once the AI has stopped

    def timeline(self):
        return self.repository.current_revision(self.project, self.run).timeline

    def shot(self, item_id):
        return next(
            i for t in self.timeline().tracks if t.kind is TrackKind.VIDEO for i in t.items if i.item_id == item_id
        )

    def captions(self):
        return {
            i.item_id: i.start_frame for t in self.timeline().tracks if t.track_id == "agent-subtitles" for i in t.items
        }

    def slip(self, item_id, frames, mutation):
        return edit(
            self.repository,
            self.project,
            self.run,
            "slip_clip",
            {"item_id": item_id, "frames": frames},
            self.repository.current_revision(self.project, self.run).revision_id,
            mutation,
        )

    def test_a_slip_keeps_the_shot_in_place_and_its_captions_follow_the_speech(self):
        before, other = self.shot("agent-video-0002"), self.shot("agent-video-0001")
        result = self.slip("agent-video-0002", 30, "slip-later")
        after = self.shot("agent-video-0002")

        self.assertEqual((after.start_frame, after.duration_frames), (before.start_frame, before.duration_frames))
        unit = Fraction(after.source.span.time_base.numerator, after.source.span.time_base.denominator)
        self.assertEqual((int(after.source.span.start_pts) - int(before.source.span.start_pts)) * unit, 1)
        self.assertEqual(self.shot("agent-video-0001"), other)
        self.assertEqual(self.captions(), {"caption-one": 30, "caption-two": 120})
        self.assertEqual(result["moved_captions"], ["caption-two"])

    def test_a_caption_whose_speech_leaves_the_shot_goes_with_it(self):
        self.slip("agent-video-0002", 60, "slip-past-caption")
        self.assertEqual(self.captions(), {"caption-one": 30})

    def test_a_slip_cannot_run_off_the_footage_and_says_how_far_it_can_go(self):
        room = state(self.repository, self.project, self.run)["shots"]["agent-video-0001"]
        self.assertEqual(room["earlier"], 0)
        with self.assertRaises(ProjectError) as raised:
            self.slip("agent-video-0001", -1, "slip-before-start")
        self.assertIn("往前 0.0 秒", str(raised.exception))
        with self.assertRaises(ProjectError):
            self.slip("agent-video-0001", room["later"] + 1, "slip-past-end")
        self.slip("agent-video-0001", room["later"], "slip-to-end")

    def test_the_version_history_names_the_slip(self):
        self.slip("agent-video-0002", 15, "slip-history")
        latest = state(self.repository, self.project, self.run)["history"][0]
        self.assertIn("微調鏡頭片段", latest["summary"] if "summary" in latest else str(latest))


if __name__ == "__main__":
    unittest.main()
