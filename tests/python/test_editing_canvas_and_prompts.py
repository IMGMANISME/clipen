"""Durable prompts and visual manual editing without a paid agent or timeline writes."""

import asyncio
import base64
import json
import subprocess
import threading
import unittest
from dataclasses import replace
from io import BytesIO
from unittest.mock import patch

import test_skill_production as fixtures
from PIL import Image

from clipen.editing import EditAgentCoordinator, EditAgentRepository, visual_preview
from clipen.editing.prompt_history import history, save
from clipen.editing.visual_preview import frame, kept_cut, prepare_cut
from clipen.projects import ProjectError
from clipen.rendering.renderer import FfmpegPreviewRenderer


class CanvasAndPromptTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.f.cut()
        self.repository = self.f.repository
        self.project = self.f.project.project_id
        self.run = self.f.run.run_id

    def tearDown(self):
        self.f.tearDown()

    def test_prompt_save_is_durable_idempotent_and_isolated_from_ai(self):
        before = self.repository.get(self.project, self.run)
        first = save(self.repository, self.project, "save-one", "refinement", "保留剪輯，只修字幕。")
        self.assertEqual(save(self.repository, self.project, "save-one", "refinement", "保留剪輯，只修字幕。"), first)
        with self.assertRaises(ProjectError) as error:
            save(self.repository, self.project, "save-one", "refinement", "另一份需求")
        self.assertEqual(error.exception.status_code, 409)
        loaded = history(EditAgentRepository(self.f.projects), self.project)
        self.assertEqual(loaded["total"], 2)
        self.assertEqual(loaded["prompts"][0]["text"], "保留剪輯，只修字幕。")
        self.assertEqual(loaded["prompts"][0]["project_name"], "全新節目")
        self.assertEqual(self.repository.get(self.project, self.run), before)

    def test_recovers_old_initial_and_all_refinement_prompts_after_failure(self):
        initial = history(self.repository, self.project)["prompts"][0]
        self.assertEqual(initial["text"], "用真實對話製作節目，配合字幕、音樂與資訊標註。")
        before = self.repository.current_revision(self.project, self.run)
        for number in range(2):
            self.repository.cancel(self.project, self.run)
            self.repository.request_refinement(
                self.project, self.run, f"refine-{number}", before.revision_id, f"修改要求 {number}"
            )
        rows = history(self.repository, self.project)["prompts"]
        self.assertEqual([r["text"] for r in rows if r["kind"] == "refinement"], ["修改要求 1", "修改要求 0"])
        self.assertEqual(self.repository.current_revision(self.project, self.run), before)

    def test_refinement_history_keeps_distinct_entries_across_production_runs(self):
        before = self.repository.current_revision(self.project, self.run)
        self.repository.cancel(self.project, self.run)
        self.repository.request_refinement(
            self.project, self.run, "first-film-revision", before.revision_id, "修改第一版"
        )
        self.repository.cancel(self.project, self.run)
        second, _ = self.repository.create_run(
            self.project, "second-film", production={"skill_id": "travel-program", "intent": "第二個故事"}
        )
        self.repository.cancel(self.project, second.run_id)
        current = self.repository.current_revision(self.project, second.run_id)
        self.repository.request_refinement(
            self.project, second.run_id, "second-film-revision", current.revision_id, "修改第二版"
        )
        rows = history(self.repository, self.project)["prompts"]
        self.assertEqual(len({row["prompt_id"] for row in rows}), 4)
        self.assertEqual({row["text"] for row in rows if row["kind"] == "refinement"}, {"修改第一版", "修改第二版"})

    def test_project_and_workspace_scopes_and_pagination(self):
        other = self.f.projects.create_project("other-project", "另一支影片")
        save(self.repository, other.project_id, "save-before-production", "production", "第二部影片的需求")
        self.assertEqual(history(self.repository, other.project_id)["total"], 1)
        workspace = history(self.repository)
        self.assertEqual(workspace["total"], 2)
        self.assertEqual({r["project_id"] for r in workspace["prompts"]}, {self.project, other.project_id})
        self.assertEqual(history(self.repository, offset=1, limit=1)["prompts"], workspace["prompts"][1:2])
        self.assertNotIn("canonical_path", json.dumps(workspace))
        for invalid in ("", " ", "a" * 8001):
            with self.assertRaises(ProjectError):
                save(self.repository, other.project_id, "invalid", "production", invalid)

    def test_actual_frame_never_mutates_revision_or_budget(self):
        self.f.component(element_id="live-label", start_offset_frames=0, duration_frames=60, text="原標註")
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        budget = self.repository.get(self.project, self.run)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            still = frame(self.repository, self.project, self.run, before.revision_id, 30)
        with Image.open(BytesIO(base64.b64decode(still["image_data_url"].split(",", 1)[1]))) as image:
            self.assertEqual(image.size, (640, 360))
            self.assertEqual(image.format, "JPEG")
        self.assertEqual(still["source_item_id"], "agent-video-0001")
        self.assertEqual(self.repository.current_revision(self.project, self.run), before)
        self.assertEqual(self.repository.get(self.project, self.run), budget)

    def test_local_effect_preview_checks_both_sides_of_a_cut_without_a_film_render(self):
        self.f.real_media()
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            result = self.f.call(
                "add_custom_component",
                element_id="across-cut",
                item_id="agent-video-0001",
                start_offset_frames=115,
                duration_frames=15,
                name="跨剪點測試",
                html="<div style='color:white' data-clipen-text='title'>跨剪點</div>",
                summary="預覽跨剪點畫面",
            )
        local = result.payload["local_preview"]
        self.assertEqual(local["crossed_cut_frame"], 120)
        self.assertEqual([sample["frame"] for sample in local["samples"]], [114, 115, 117, 118, 119, 120, 121, 123, 124, 126, 127, 129, 130])
        self.assertTrue(all(sample["has_footage"] for sample in local["samples"]))
        self.assertEqual(self.repository.get(self.project, self.run).preview_renders, 0)

    def test_a_still_can_preview_unsaved_component_settings(self):
        self.f.component(element_id="live-label", start_offset_frames=0, duration_frames=60, text="原標註")
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            moved = frame(
                self.repository,
                self.project,
                self.run,
                before.revision_id,
                30,
                {"element_id": "live-label", "texts": {"title": "新標註"}, "x": 0.3, "y": 0.3},
            )
            still = frame(self.repository, self.project, self.run, before.revision_id, 30, {"element_id": "live-label"})
            for invalid in (
                {"element_id": "live-label", "texts": {"title": " "}},
                {"element_id": "live-label", "x": 2},
                {"element_id": "missing"},
                "text",
            ):
                with self.assertRaises(ProjectError):
                    frame(self.repository, self.project, self.run, before.revision_id, 30, invalid)
            # Past the graphic's end there is nothing to drag.
            self.assertIsNone(
                frame(
                    self.repository,
                    self.project,
                    self.run,
                    before.revision_id,
                    30,
                    {"element_id": "live-label", "duration_frames": 20},
                )["component_box"]
            )
        self.assertAlmostEqual(moved["component_box"]["x"] - still["component_box"]["x"], 0.3, places=2)
        self.assertAlmostEqual(moved["component_box"]["y"] - still["component_box"]["y"], 0.3, places=2)
        # Previewing never saves anything.
        self.assertEqual(self.repository.current_revision(self.project, self.run), before)

    def test_an_earlier_step_of_the_run_can_be_looked_at_but_not_edited(self):
        # Following the AI shows the step it just saved while it is already saving the next.
        self.f.real_media()
        earlier = self.repository.current_revision(self.project, self.run)
        self.f.component(element_id="later-label", start_offset_frames=0, duration_frames=60, text="之後")
        self.assertNotEqual(self.repository.current_revision(self.project, self.run), earlier)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            self.assertEqual(
                frame(self.repository, self.project, self.run, earlier.revision_id, 30)["source_item_id"],
                "agent-video-0001",
            )
            for component, slip in (
                ({"element_id": "later-label"}, None),
                (None, {"item_id": "agent-video-0001", "frames": 1}),
            ):
                with self.assertRaises(ProjectError) as raised:
                    frame(self.repository, self.project, self.run, earlier.revision_id, 30, component, slip)
                self.assertEqual(raised.exception.code, "revision_conflict")
            with self.assertRaises(ProjectError) as raised:
                frame(self.repository, self.project, self.run, "editrev_" + "0" * 32, 30)
            self.assertEqual(raised.exception.code, "revision_conflict")

    def test_the_live_player_plays_over_the_cut_kept_from_the_last_render(self):
        self.f.component(element_id="live-label", start_offset_frames=30, duration_frames=60)
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            with self.assertRaises(ProjectError) as raised:
                kept_cut(self.repository, self.project, self.run, before.revision_id)
            self.assertEqual(raised.exception.code, "clip_needs_render")
            self._kept_cut()
            self.assertTrue(kept_cut(self.repository, self.project, self.run, before.revision_id).is_file())
            with self.assertRaises(ProjectError) as raised:
                kept_cut(self.repository, self.project, self.run, "stale")
            self.assertEqual(raised.exception.code, "revision_conflict")

    def test_the_live_player_finds_the_cut_of_a_preview_rendered_sharper_than_the_edit(self):
        self.f.component(element_id="live-label", start_offset_frames=30, duration_frames=60)
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        timeline = before.timeline
        self.assertLess(min(timeline.width, timeline.height), 1080)
        from clipen.editing.aspect import aspect_of, canvas

        width, height = canvas(aspect_of(timeline.width, timeline.height), 1080)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            self._kept_cut(replace(timeline, width=width, height=height))
            path = kept_cut(self.repository, self.project, self.run, before.revision_id)
        self.assertTrue(path.is_file())
        self.assertNotEqual(path, FfmpegPreviewRenderer(self.f.tools.media).media_cache_path(self.project, timeline))

    def test_the_live_player_plays_over_the_cut_an_export_kept(self):
        self.f.component(element_id="live-label", start_offset_frames=30, duration_frames=60)
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        timeline = before.timeline
        from clipen.editing.aspect import aspect_of, canvas

        width, height = canvas(aspect_of(timeline.width, timeline.height), 1080)
        film = replace(timeline, width=width, height=height)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            self._kept_cut(film, quality="standard")
            path = kept_cut(self.repository, self.project, self.run, before.revision_id)
            exported = FfmpegPreviewRenderer(self.f.tools.media, quality="standard").media_cache_path(
                self.project, film
            )
            self.assertEqual(path, exported)
            # A preview's own cut is preferred once there is one.
            self._kept_cut()
            preview = FfmpegPreviewRenderer(self.f.tools.media).media_cache_path(self.project, timeline)
            self.assertEqual(kept_cut(self.repository, self.project, self.run, before.revision_id), preview)

    def test_without_a_kept_cut_one_is_made_in_the_background(self):
        self.f.component(element_id="live-label", start_offset_frames=30, duration_frames=60)
        self.f.real_media()
        before = self.repository.current_revision(self.project, self.run)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media):
            with self.assertRaises(ProjectError) as raised:
                prepare_cut(self.repository, self.project, self.run, "stale")
            self.assertEqual(raised.exception.code, "revision_conflict")
            ask = lambda: prepare_cut(self.repository, self.project, self.run, before.revision_id)  # noqa: E731
            self.assertEqual(ask()["state"], "rendering")
            # Asking again while it is made starts nothing new.
            self.assertEqual(ask()["state"], "rendering")
            job = visual_preview._cut_jobs[self.project]
            job["thread"].join(120)
            self.assertEqual(job["state"], "ready")
            self.assertEqual(ask(), {"state": "ready"})
            self.assertTrue(kept_cut(self.repository, self.project, self.run, before.revision_id).is_file())

    def _kept_cut(self, film=None, quality=None):
        """The cut without text that the last render leaves behind, which the live player plays."""
        revision = self.repository.current_revision(self.project, self.run)
        path = FfmpegPreviewRenderer(self.f.tools.media, quality=quality).media_cache_path(
            self.project, film or revision.timeline
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        seconds = revision.timeline.duration_frames / 30
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=0x203040:size=640x360:rate=30:duration={seconds}",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(path),
            ],
            check=True,
        )
        return revision

    def test_a_newer_save_stops_the_render_still_under_way(self):
        from types import SimpleNamespace

        from clipen.rendering import PreviewRenderRepository

        cancel, release = threading.Event(), threading.Event()
        running = threading.Thread(target=lambda: cancel.wait(5) and release.set())
        running.start()
        finished = threading.Thread(target=lambda: None)
        finished.start()
        finished.join()
        tools = SimpleNamespace(
            _preview_jobs={"render-a": (cancel, running), "render-b": (threading.Event(), finished)}
        )
        coordinator = SimpleNamespace(repository=self.repository)
        with patch.object(PreviewRenderRepository, "request_cancel") as stop:
            EditAgentCoordinator._stop_user_renders(coordinator, self.project, tools)
        stop.assert_called_once_with(self.project, "render-a")
        self.assertTrue(cancel.is_set())
        self.assertTrue(release.is_set())
        self.assertFalse(running.is_alive())

    def test_canvas_seeks_into_the_selected_clip_using_source_pts(self):
        current = self.repository.current_revision(self.project, self.run)
        self.f.real_media()
        commands = []

        def source_image(command, *_args, **_kwargs):
            commands.append(command)
            Image.new("RGB", (640, 360), (20, 40, 60)).save(command[-1])

        with (
            patch("clipen.editing.visual_preview.MediaPreviewRepository", return_value=self.f.tools.media),
            patch("clipen.editing.visual_preview.run_process", side_effect=source_image),
        ):
            result = frame(self.repository, self.project, self.run, current.revision_id, 150)
        self.assertEqual(result["source_item_id"], "agent-video-0002")
        command = commands[0]
        # Second shot starts at source 5 s (1 s PTS origin + 4 s trim), plus 1 s into the shot.
        self.assertAlmostEqual(float(command[command.index("-ss") + 1]), 6)

    def test_invalid_or_stale_frame_is_rejected_before_opening_source(self):
        self.f.component(element_id="live-label")
        current = self.repository.current_revision(self.project, self.run)
        with patch("clipen.editing.visual_preview.MediaPreviewRepository") as media:
            with self.assertRaises(ProjectError) as error:
                frame(self.repository, self.project, self.run, "old-revision", 20)
            self.assertEqual(error.exception.status_code, 409)
            for number in (-1, True, 1.5, current.timeline.duration_frames):
                with self.assertRaises(ProjectError):
                    frame(self.repository, self.project, self.run, current.revision_id, number)
            media.assert_not_called()

    def test_prompt_and_frame_api_require_session_and_csrf(self):
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app

        static = self.f.root / "static"
        static.mkdir()
        (static / "index.html").write_text("Clipen")
        coordinator = EditAgentCoordinator(self.repository, self.f.root)
        app = create_app(
            ControllerConfig(static),
            ProviderStatus("Codex", ProviderState.READY, "ready"),
            LocalSessionAuthority(),
            edit_agents=coordinator,
        )

        def request(method, path, payload=None, headers=None):
            return asyncio.run(
                request_app(
                    app,
                    method,
                    path,
                    headers=headers,
                    body=json.dumps(payload).encode() if payload is not None else b"",
                )
            )

        try:
            path = f"/api/projects/{self.project}/production/prompts"
            frame_path = f"/api/projects/{self.project}/production/{self.run}/workbench/frame"
            self.assertEqual(request("GET", "/api/production/prompts")[0], 401)
            self.assertEqual(request("POST", frame_path, {})[0], 401)
            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            auth = {"cookie": headers["set-cookie"].split(";", 1)[0]}
            _, _, body = request("GET", "/api/status", headers=auth)
            mutation = {
                **auth,
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "content-type": "application/json",
                "x-clipen-csrf": json.loads(body)["session"]["csrf_token"],
            }
            payload = {"request_id": "http-save", "kind": "production", "text": "儲存但不啟動 AI"}
            self.assertEqual(request("POST", path, payload, auth)[0], 403)
            self.assertEqual(request("POST", path, payload, mutation)[0], 201)
            code, _, body = request("GET", f"/api/production/prompts?project_id={self.project}", headers=auth)
            self.assertEqual(code, 200, body)
            self.assertEqual(json.loads(body)["total"], 2)
            self.assertEqual(request("GET", "/api/production/prompts?offset=-1", headers=auth)[0], 422)
            self.assertEqual(request("POST", frame_path, {}, auth)[0], 403)
            current = self.repository.current_revision(self.project, self.run)
            with patch("clipen.editing.visual_preview.frame", return_value={"frame": 30}) as render:
                code, _, body = request(
                    "POST", frame_path, {"expected_revision_id": current.revision_id, "frame": 30}, mutation
                )
                self.assertEqual(code, 200, body)
                self.assertEqual(render.call_args.args[3:6], (current.revision_id, 30, None))
        finally:
            coordinator.close()
