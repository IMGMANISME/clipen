"""A film's shape is chosen when it is set up, suggested by its template and kept by the AI."""

import unittest

import test_skill_production as fixtures

from clipen.domain import EffectRequest, MediaClip
from clipen.editing import EditAgentTools
from clipen.editing.aspect import canvas
from clipen.projects import ProjectError
from clipen.rendering import FfmpegPreviewRenderer


class AspectRatioTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.repository, self.project = self.f.repository, self.f.project.project_id
        self.repository.cancel(self.project, self.f.run.run_id)  # one film runs at a time

    def start(self, name, **production):
        run, _ = self.repository.create_run(
            self.project,
            f"aspect-request-{name.replace(':', '-')}",
            production={"skill_id": "travel-program", "intent": "剪一支影片", **production},
        )
        return run, self.repository.current_revision(self.project, run.run_id).timeline

    def test_the_chosen_shape_sets_the_canvas_and_is_kept_in_the_intent(self):
        for aspect, size in (("16:9", (1280, 720)), ("9:16", (720, 1280)), ("1:1", (720, 720)), ("4:5", (720, 900))):
            run, timeline = self.start(f"shape-{aspect}", aspect_ratio=aspect)
            self.assertEqual((timeline.width, timeline.height), size)
            self.assertEqual(
                self.repository.production_session(self.project, run.run_id)["intent"]["aspect_ratio"], aspect
            )
            self.repository.cancel(self.project, run.run_id)

        with self.assertRaises(ProjectError):
            self.start("shape-wrong", aspect_ratio="21:9")

    def test_a_template_suggests_its_shape_and_the_person_can_override_it(self):
        run, timeline = self.start("shorts", template_id="shorts-highlight")
        self.assertEqual((timeline.width, timeline.height), (720, 1280))
        self.repository.cancel(self.project, run.run_id)
        run, timeline = self.start("shorts-landscape", template_id="shorts-highlight", aspect_ratio="16:9")
        self.assertEqual((timeline.width, timeline.height), (1280, 720))
        self.repository.cancel(self.project, run.run_id)
        run, timeline = self.start("travel", template_id="travel-vlog")
        self.assertEqual((timeline.width, timeline.height), (1280, 720))

    def test_the_ai_can_resize_the_canvas_but_not_reshape_it(self):
        run, _ = self.start("vertical", aspect_ratio="9:16")
        tools = EditAgentTools(self.repository, self.project, run.run_id)
        tools.activate()

        def set_canvas(width, height, mutation):
            return tools.call(
                "set_canvas",
                {
                    "width": width,
                    "height": height,
                    "summary": "畫布",
                    "expected_revision_id": self.repository.current_revision(self.project, run.run_id).revision_id,
                    "mutation_id": mutation,
                },
            )

        set_canvas(1080, 1920, "full-size")
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        self.assertEqual((timeline.width, timeline.height), (1080, 1920))
        with self.assertRaises(ProjectError):
            set_canvas(1920, 1080, "landscape")

    def test_footage_fills_the_frame_cropped_where_the_shot_points(self):
        timeline = self.repository.current_revision(self.project, self.f.run.run_id).timeline
        from dataclasses import replace

        timeline = replace(timeline, width=720, height=1280)
        clip = MediaClip.__new__(MediaClip)
        object.__setattr__(clip, "effects", ())
        middle = FfmpegPreviewRenderer.fill_filter(clip, timeline)
        self.assertIn("force_original_aspect_ratio=increase", middle)
        self.assertIn("crop=720:1280:(iw-ow)*0.5000:(ih-oh)*0.5000", middle)
        object.__setattr__(clip, "effects", (EffectRequest("video.reframe", {"x": 0.2, "y": 0.5}),))
        self.assertIn("(iw-ow)*0.2000", FfmpegPreviewRenderer.fill_filter(clip, timeline))

    def test_every_shape_has_even_sides(self):
        for aspect in ("16:9", "9:16", "1:1", "4:5"):
            for side in (360, 720, 1080):
                width, height = canvas(aspect, side)
                self.assertEqual((width % 2, height % 2), (0, 0))
                self.assertEqual(min(width, height), side)


if __name__ == "__main__":
    unittest.main()
