"""The size an export is said to come to, against what the export really makes."""

import shutil
import subprocess
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

import test_skill_production as fixtures

from clipen.domain import EffectRequest, TrackKind
from clipen.editing import export_size, film_export
from clipen.projects import ProjectError
from clipen.rendering import FfmpegPreviewRenderer


class ExportSizeTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.addCleanup(film_export.stop_beside)
        export_size._films.clear()  # Another test file measures a film of the same name.
        self.addCleanup(export_size._films.clear)
        self.f.cut()
        self.repository = self.f.repository
        self.project, self.run_id = self.f.project.project_id, self.f.run.run_id
        self.revision = self.repository.current_revision(self.project, self.run_id)
        self.film = (self.repository, self.project, self.run_id, self.revision)

    def found(self, likely=10_000_000):
        return {q: (likely // 2, likely, likely * 2) for q in (*export_size.QUALITIES, export_size.CUT)}

    def settle(self, sides):
        for _ in range(200):
            if not export_size.watch(*self.film, sides):
                return
            time.sleep(0.02)
        self.fail("still measuring")

    def test_what_is_measured_is_close_to_what_the_export_makes(self):
        source = self.f.real_media()
        media = self.f.tools.media
        for grain in (0, 24):
            with self.subTest(grain=grain):
                look = f"testsrc2=s=640x360:r=30:d=12,noise=c0s={grain}:allf=t"
                command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", look, "-f", "lavfi"]
                command += ["-i", "anoisesrc=r=48000:d=12:a=0.3", "-c:v", "libx264", "-preset", "ultrafast"]
                command += ["-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)]
                subprocess.run(command, check=True)
                with patch("clipen.media.MediaPreviewRepository", lambda projects: media):
                    said = export_size._measure(*self.film, 360, threading.Event())
                output = self.f.root / f"film-{grain}.mp4"
                FfmpegPreviewRenderer(media, quality="high").render(
                    self.project, self.revision.timeline, output, threading.Event(), lambda value: None
                )
                self.assertAlmostEqual(said["high"][1] / output.stat().st_size, 1, delta=0.25)

    def test_moments_stay_within_their_shots_and_spread_over_the_film(self):
        timeline = self.revision.timeline
        shots = next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO).items
        moments = export_size._moments(shots, timeline, 1080)
        self.assertEqual({m.shot for m in moments}, {0, 1})
        for moment in moments:
            self.assertGreaterEqual(moment.offset, 0)
            self.assertLessEqual(moment.offset + moment.frames, shots[moment.shot].duration_frames)
            self.assertIsNone(moment.quarter)
        self.assertTrue(any(m.qualities == export_size.QUALITIES for m in moments))
        # At 4K only a quarter of the picture is encoded, and every quarter gets its turn.
        self.assertEqual({m.quarter for m in export_size._moments(shots, timeline, 2160)}, {0, 1, 2, 3})
        # A film of a few frames has one moment, at every quality.
        short = replace(timeline, duration_frames=6, tracks=(replace(timeline.tracks[0], items=()),))
        one = export_size._moments((replace(shots[0], duration_frames=6),), short, 720)
        self.assertEqual([(m.frames, m.qualities) for m in one], [(6, export_size.QUALITIES)])

    def test_a_steady_shot_is_opened_at_its_moment_and_a_moving_one_from_its_start(self):
        rate = self.revision.timeline.frame_rate
        shot = next(t for t in self.revision.timeline.tracks if t.kind is TrackKind.VIDEO).items[0]
        moment = export_size._Moment(0, 60, 18, ("high",), None, True)
        part, before = export_size._part(shot, moment, rate)
        base, span = shot.source.span.time_base, part.source.span
        self.assertEqual((part.duration_frames, before), (18, 0))
        self.assertAlmostEqual(
            (int(span.start_pts) - int(shot.source.span.start_pts)) * base.numerator / base.denominator, 2, places=2
        )
        pushed = replace(shot, effects=(EffectRequest("video.slow_push", {"scale_from": 1.0, "scale_to": 1.2}),))
        part, before = export_size._part(pushed, moment, rate)
        self.assertEqual((part.duration_frames, before, part.source), (shot.duration_frames, 60, shot.source))

    def test_a_graphic_adds_its_own_size_or_saves_what_it_hides(self):
        self.assertEqual(export_size._with_graphics((900, 90), (120, 30), (100, 10)), (920, 110))
        self.assertEqual(export_size._with_graphics((900, 90), (10, 1), (100, 10)), (90, 9))
        self.assertEqual(export_size._with_graphics((900, 90), (950, 10), None), (950, 90))

    def test_the_dialog_starts_rough_and_is_told_the_measured_sizes(self):
        go = threading.Event()

        def measure(*args):
            go.wait(5)
            return self.found()

        with patch.object(export_size, "_measure", measure):
            first = film_export.options(self.repository, self.project, self.run_id)
            self.assertTrue(first["measuring"])
            self.assertFalse(first["estimated_sizes"]["1080"]["measured"])
            go.set()
            self.settle([720, 1080])
            after = film_export.options(self.repository, self.project, self.run_id)
        self.assertFalse(after["measuring"])
        self.assertEqual(
            after["estimated_sizes"]["1080"]["high"], {"least": 5_000_000, "likely": 10_000_000, "most": 20_000_000}
        )

    def test_a_film_that_cannot_be_measured_stays_rough_and_is_not_tried_over_and_over(self):
        tries = []

        def measure(*args):
            tries.append(args)
            raise ProjectError("finishing_render_failed", "x")

        with patch.object(export_size, "_measure", measure), patch("clipen.errorlog.note"):
            self.settle([720])
            self.assertFalse(export_size.watch(*self.film, [720]))
        self.assertEqual(len(tries), 1)
        self.assertFalse(export_size.estimate(self.project, self.revision, 720)["measured"])

    def test_measuring_ends_when_the_dialog_is_closed_or_an_export_starts(self):
        begun, ended = threading.Event(), threading.Event()

        def measure(*args):
            begun.set()
            args[-1].wait(10)
            ended.set()
            raise ProjectError("user_cancelled", "x")

        for how in ("closed", "stopped"):
            begun.clear(), ended.clear()
            with patch.object(export_size, "_measure", measure), patch.object(export_size, "_UNWATCHED_SECONDS", 0.1):
                self.assertTrue(export_size.watch(*self.film, [720]))
                job = export_size._job
                self.assertTrue(begun.wait(5))
                if how == "stopped":
                    export_size.stop()
                self.assertTrue(ended.wait(5), how)
                job.thread.join(5)
            # What was cut short is measured the next time the dialog opens.
            self.assertNotIn(720, export_size._films.get((self.project, self.revision.revision_id), {}))

    def test_closing_clipen_and_deleting_the_project_wait_until_the_measuring_is_over(self):
        for how in ("closed", "deleted"):
            begun, folder = threading.Event(), self.repository.projects.root / self.project / "added-footage"

            def measure(*args):
                begun.set()
                args[-1].wait(10)
                time.sleep(0.3)  # It is told to end in the middle of a step, and the step still opens the project's files.
                folder.mkdir(exist_ok=True)
                raise ProjectError("user_cancelled", "x")

            with self.subTest(how), patch.object(export_size, "_measure", measure):
                self.assertTrue(export_size.watch(*self.film, [720]))
                thread = export_size._job.thread
                self.assertTrue(begun.wait(5))
                if how == "closed":
                    self.addCleanup(setattr, film_export, "_closing", False)
                    film_export.close()
                else:
                    projects = self.repository.projects
                    project = projects.get_project(self.project)
                    request = (self.project, "request-delete-measured", project.revision, project.name)
                    with self.assertRaises(ProjectError) as busy:  # Its AI is still at work.
                        projects.delete_project(*request)
                    self.assertEqual(busy.exception.code, "project_busy")
                    with projects.connect(self.project) as db:
                        db.execute("UPDATE edit_agent_runs SET state='succeeded'")
                    projects.delete_project(*request)
                    self.assertFalse(folder.parent.exists())
                self.assertFalse(thread.is_alive())

    def test_the_disk_needs_room_for_what_the_export_keeps_while_it_runs(self):
        root = self.f.projects.root
        usage = shutil.disk_usage(root)
        film = (self.repository, self.project, self.run_id, self.revision, 1080, "high", root, root)

        def free(count):
            return patch("clipen.editing.film_export.shutil.disk_usage", return_value=usage._replace(free=count))

        measured = []

        def measure(*args):
            measured.append(args)
            return self.found(20_000_000)

        # Plenty of room: started at once, without looking closer.
        with patch.object(export_size, "_measure", measure):
            with free(100_000_000_000):
                film_export._check_room(*film)
            self.assertEqual(measured, [])
            # The film may come to 40 MB, but the cut and the shots beside it bring that to 160 MB while it is made.
            with free(300_000_000), self.assertRaises(ProjectError) as raised:
                film_export._check_room(*film)
            self.assertEqual(raised.exception.code, "export_no_space")
            self.assertEqual(len(measured), 1)
            with free(400_000_000):
                film_export._check_room(*film)


if __name__ == "__main__":
    unittest.main()
