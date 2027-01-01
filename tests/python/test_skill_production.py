"""Cold-start production, source timing and actual graphics/audio output; no paid AI."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from old_films import OldFilmTools

from clipen.domain import EditTimeline, TextClip, TrackKind
from clipen.editing import EditAgentRepository, one_film
from clipen.editing.alignment import validate_alignment
from clipen.media import (
    AssetCandidate,
    AssetKind,
    InventoryRepository,
    InventoryState,
    ItemStatus,
    MediaPreview,
    MediaStream,
    ProbeStatus,
)
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository
from clipen.rendering import FfmpegPreviewRenderer


class SkillProductionTests(unittest.TestCase):
    # Set to True to draw free designs in real Chrome; otherwise a stand-in draws them.
    chrome = False

    def setUp(self):
        if not self.chrome:
            from free_designs import drawn_without_chrome

            self._drawing = drawn_without_chrome()
            self._drawing.__enter__()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.projects = ProjectRepository(self.root / "projects")
        self.project = self.projects.create_project("fresh-project", "全新節目")
        source = self.root / "source"
        source.mkdir()
        info = source.stat()
        self.project = self.projects.set_directory(
            self.project.project_id,
            "grant-source",
            "a" * 64,
            self.project.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(source),
                str(source),
                "原片",
                info.st_dev,
                info.st_ino,
                "2026-10-20T00:00:00+00:00",
            ),
        )
        inventory = InventoryRepository(self.projects)
        run = inventory.create_run(self.project.project_id, "source-inventory", self.project.revision)
        inventory.transition(self.project.project_id, run.run_id, InventoryState.RUNNING, phase="probing")
        inventory.stage_items(
            self.project.project_id,
            run.run_id,
            (
                AssetCandidate(
                    DirectoryRole.SOURCE,
                    "source.mp4",
                    AssetKind.VIDEO,
                    ItemStatus.USABLE,
                    None,
                    1024,
                    12345,
                    "b" * 64,
                    ProbeStatus.READY,
                    {"duration_seconds": "12"},
                    (
                        MediaStream(
                            0,
                            "video",
                            "h264",
                            {
                                "start_pts": "90000",
                                "duration_ts": "1080000",
                                "time_base": "1/90000",
                                "width": 640,
                                "height": 360,
                            },
                        ),
                        MediaStream(
                            1, "audio", "aac", {"start_pts": "48000", "duration_ts": "576000", "time_base": "1/48000"}
                        ),
                    ),
                ),
            ),
        )
        inventory.publish(self.project.project_id, run.run_id)
        self.repository = EditAgentRepository(self.projects)
        self.run, _ = self.repository.create_run(
            self.project.project_id,
            "create-production",
            production={"skill_id": "travel-program", "intent": "用真實對話製作節目，配合字幕、音樂與資訊標註。"},
            max_tool_calls=150,
        )
        self.tools = OldFilmTools(self.repository, self.project.project_id, self.run.run_id)
        self.repository.activate(self.project.project_id, self.run.run_id)
        source = self.call("list_source_media").payload["sources"][0]
        self.candidate = self.call(
            "register_source_range",
            ranges=[
                {
                    "version_id": source["version_id"],
                    "stream_index": 0,
                    "start_offset_seconds": 0,
                    "duration_seconds": 8,
                    "description": "待檢視的事件範圍",
                }
            ],
        ).payload["candidates"][0]["candidate"]["candidate_id"]
        from free_designs import design_captions

        # Captions are always designed by the AI; tests start with a plain design already set.
        design_captions(self.tools)

    def tearDown(self):
        self.tools.close_production()
        self.temp.cleanup()
        if not self.chrome:
            self._drawing.__exit__(None, None, None)

    def call(self, tool, **args):
        current = self.repository.current_revision(self.project.project_id, self.run.run_id).revision_id
        args = {"expected_revision_id": current, "mutation_id": "test-" + str(time.monotonic_ns()), **args}
        return self.tools.call(tool, args)

    def cut(self):
        self.call("set_canvas", width=640, height=360, summary="測試畫布")
        return self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": 0, "duration_seconds": 4},
                {"candidate_id": self.candidate, "start_offset_seconds": 4, "duration_seconds": 4},
            ],
            summary="兩個來源區間",
        )

    def component(self, **overrides):
        """A free-design graphic placed directly, as add_custom_component stores one."""
        from free_designs import place

        args = {
            "element_id": "dish-label",
            "item_id": "agent-video-0001",
            "start_offset_frames": 6,
            "duration_frames": 45,
            "text": "招牌餐點",
            "evidence": "本測試來源資訊標註",
            "summary": "介紹餐點",
        }
        args.update(overrides)
        return place(self.tools, **args)

    def real_media(self):
        source = self.root / "source.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x203040:size=640x360:rate=30:duration=12",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:sample_rate=48000:duration=12",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(source),
            ],
            check=True,
        )
        projects = self.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (1,), (0,))

        self.tools.media = Media()
        self.tools.preview_renderer = FfmpegPreviewRenderer(self.tools.media)
        return source

    def test_a_graphic_gets_its_freeze_frames_back_when_the_still_folder_lost_them(self):

        from clipen.editing.production_media import load_text_styles, restore_missing_stills
        from clipen.rendering import custom_components

        self.real_media()
        self.cut()
        page = "<img src='https://clipen.local/stills/moment.jpg' style='width:50vw'>"
        stills, drawn = self.root / "stills", self.root / "drawn"
        caches = {"CLIPEN_STILL_CACHE": str(stills), "CLIPEN_CUSTOM_COMPONENT_CACHE": str(drawn)}
        with patch.dict(os.environ, caches):
            self.call(
                "add_custom_component",
                element_id="photo",
                item_id="agent-video-0001",
                start_offset_frames=0,
                duration_frames=30,
                name="定格照片",
                html=page,
                summary="定格",
                stills=[{"key": "moment", "item_id": "agent-video-0002", "offset_frames": 15}],
            )
            photo = next(i for t in self.tools._timeline().tracks for i in t.items if i.item_id == "photo")
            profile = load_text_styles(self.projects, self.project.project_id)[photo.style_id]
            kept = Path(custom_components.still_files(profile)["moment"])
            original = kept.read_bytes()
            # Later edits move the shot; the frame still comes from the shot as the graphic first saw it.
            self.call(
                "set_color_grade", item_id="agent-video-0002", contrast=1, saturation=1, brightness=0.3, summary="提亮"
            )
            # A cleanup took Clipen's still folder away, and the frames already drawn with it.
            shutil.rmtree(stills)
            shutil.rmtree(drawn, ignore_errors=True)
            again = lambda: restore_missing_stills(
                self.projects, self.project.project_id, {photo.style_id: profile}, media=self.tools.media
            )  # noqa: E731
            with self.assertNoLogs("clipen.editing.production_media", "WARNING"):
                self.assertEqual(again(), [])
            self.assertEqual(kept.read_bytes(), original)

            # When the footage cannot give it again, the lost picture is named.
            shutil.rmtree(stills)
            shutil.rmtree(drawn, ignore_errors=True)
            with patch(
                "clipen.editing.production_media.still_frames",
                side_effect=ProjectError("media_changed", "素材已變更。", status_code=409),
            ):
                self.assertEqual(again(), [kept.name])

    def test_cutouts_fill_small_holes_and_stay_solid_inside(self):
        """Run with the cutout runtime's numpy: the worker's mask clean-up, apart from the model."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy lives in the separately installed cutout runtime")
        from PIL import Image

        from clipen.editing.cutout_worker import filled, refined

        person = np.zeros((40, 40), dtype=bool)
        person[5:35, 10:30] = True
        person[10:13, 14:20] = False  # sunglasses: a small hole
        person[18:30, 13:27] = False  # between the arms and the body: a large one
        fixed = filled(person)
        self.assertTrue(fixed[11, 16])
        self.assertFalse(fixed[24, 20])
        picture = Image.new("RGB", (80, 80), (90, 120, 160))
        alpha = np.asarray(refined(np.where(fixed, 0.7, 0.0), picture, fixed))
        self.assertEqual(alpha[16, 40], 255)
        self.assertEqual(alpha[2, 2], 0)

    def test_following_stops_when_the_object_jumps_or_changes_size(self):
        from clipen.editing.cutout_worker import same_object

        walking = ((100, 100, 200, 300), 0.10)
        self.assertTrue(same_object(walking, ((110, 100, 210, 300), 0.11)))
        self.assertFalse(same_object(walking, ((400, 100, 500, 300), 0.10)))
        self.assertFalse(same_object(walking, ((100, 100, 200, 300), 0.30)))

    def test_cutouts_wait_for_the_local_model(self):
        from clipen.editing.cutout import run_cutout

        with self.assertRaises(ProjectError) as missing:
            run_cutout(self.root / "no-models", self.root / "frame.jpg", (0, 0, 1, 1), self.root / "out.png", None)
        self.assertEqual(missing.exception.code, "cutout_unavailable")

    def test_cutout_edges_grow_and_shrink_like_square_filters(self):
        """Run with the cutout runtime's numpy: box sums give what PIL's square min and max filters gave."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is only in the cutout runtime")
        from PIL import Image, ImageFilter

        from clipen.editing.cutout_worker import grown, shrunk

        mask = np.zeros((60, 80), dtype=bool)
        mask[10:40, 15:50] = True
        mask[45:50, 60:62] = True
        picture = Image.fromarray(mask.astype(np.uint8) * 255)
        self.assertTrue((grown(mask, 4) == (np.asarray(picture.filter(ImageFilter.MaxFilter(9))) > 0)).all())
        self.assertTrue((shrunk(mask, 4) == (np.asarray(picture.filter(ImageFilter.MinFilter(9))) > 0)).all())

    def test_every_cutout_model_file_is_pinned_by_size_and_digest(self):
        from clipen.local_models.catalog import newest

        self.assertTrue(newest("cutout", "mac").pinned)
        self.assertEqual(len(newest("cutout", "mac").files), 9)

    def test_cutout_worker_exclude_points_and_outside_points(self):
        """Run with the cutout runtime's numpy: exclude drops background blobs and guides mask selection."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy lives in the separately installed cutout runtime")
        from clipen.editing.cutout_worker import choose_first, kept, outside_points

        # Two disconnected pieces: main subject on left, background door blob on right.
        mask = np.zeros((40, 40), dtype=bool)
        mask[5:35, 5:20] = True
        mask[5:25, 28:38] = True
        cleaned, pieces = kept(mask, exclude=[(0.85, 0.35)])
        self.assertEqual(pieces, 1)
        self.assertTrue(cleaned[20, 10])
        self.assertFalse(cleaned[15, 33])

        # Candidate 0 has higher score but hits the excluded door; candidate 1 avoids it and wins.
        cand0 = mask.astype(np.float32) * 2 - 1
        cand1 = np.zeros((40, 40), dtype=np.float32) - 1
        cand1[5:35, 5:20] = 2.0
        masks = np.stack([cand0, cand1])[None, None]
        scores = np.array([[[0.92, 0.88]]], dtype=np.float32)
        self.assertEqual(choose_first(scores, masks, include=[(0.3, 0.5)], exclude=[(0.85, 0.35)]), 1)

        # Auto-negative points stay in background cells safely away from the dilated object.
        neg = outside_points(cleaned, (0.0, 0.0, 1.0, 1.0))
        self.assertTrue(neg)
        for x, y in neg:
            self.assertFalse(cleaned[int(y * 40), int(x * 40)])

    def test_live_page_embeds_webp_cutout_for_png_url(self):
        from clipen.rendering import custom_components

        self.real_media()
        self.cut()
        still_dir = self.root / "stills"
        still_dir.mkdir(parents=True, exist_ok=True)
        (still_dir / "abc.webp").write_bytes(b"RIFFwebp")
        item = next(i for t in self.tools._timeline().tracks for i in t.items)
        profile = {
            "component_id": "custom",
            "html": "<img src='https://clipen.local/stills/hero.png'>",
            "stills": {"hero": {"file": "abc.webp"}},
        }
        with patch.dict(os.environ, {"CLIPEN_STILL_CACHE": str(still_dir)}):
            live = custom_components.live_page(self.tools._timeline(), item, profile)
        self.assertIn("data:image/webp;base64,", live)
        self.assertNotIn("https://clipen.local/stills/hero.png", live)

    def test_quantized_zero_width_alignment_is_grouped_without_invented_character_times(self):
        words = validate_alignment(
            [
                {"text": "點", "start": 2.24, "end": 2.56},
                {"text": "一", "start": 2.56, "end": 2.56},
                {"text": "個", "start": 2.64, "end": 3.04},
            ],
            "點一個",
            4,
        )
        self.assertEqual(
            words[0], {"text": "點一", "char_start": 0, "char_end": 2, "start_seconds": 2.24, "end_seconds": 2.56}
        )
        self.assertEqual(words[1]["start_seconds"], 2.64)
        leading = validate_alignment(
            [{"text": "一", "start": 1, "end": 1}, {"text": "個", "start": 1, "end": 1.3}], "一個", 2
        )
        self.assertEqual(leading[0]["text"], "一個")
        self.assertEqual(leading[0]["start_seconds"], 1)
        with self.assertRaises(ProjectError):
            validate_alignment(
                [{"text": "一", "start": 0, "end": 0}, {"text": "個", "start": 1, "end": 1.3}], "一個", 2
            )

    def test_real_aligner_output_with_grid_step_and_isolated_instants_is_kept_without_invented_time(self):
        # Recorded from the pinned aligner on real footage: 這 sits one 80 ms step before 是.
        hotel = validate_alignment(
            [
                {"text": "這", "start": 7.6, "end": 7.6},
                {"text": "是", "start": 7.68, "end": 7.76},
                {"text": "我", "start": 7.76, "end": 7.76},
                {"text": "們", "start": 7.84, "end": 8.0},
                {"text": "的", "start": 8.0, "end": 8.08},
                {"text": "飯", "start": 8.16, "end": 8.32},
                {"text": "店", "start": 8.48, "end": 8.96},
            ],
            "這是我們的飯店。",
            9.16,
        )
        self.assertEqual((hotel[0]["text"], hotel[0]["start_seconds"], hotel[0]["end_seconds"]), ("這是我", 7.6, 7.76))
        # A character far from its neighbours keeps only its observed instant.
        words = validate_alignment(
            [
                {"text": "衛", "start": 0.72, "end": 0.8},
                {"text": "星", "start": 0.8, "end": 0.96},
                {"text": "在", "start": 0.96, "end": 1.12},
                {"text": "錄", "start": 2.56, "end": 2.64},
                {"text": "了", "start": 3.52, "end": 3.52},
            ],
            "衛星在錄了",
            4,
        )
        self.assertEqual((words[-1]["start_seconds"], words[-1]["end_seconds"]), (3.52, 3.52))
        # When the speech collapses onto one instant the model lost it; keep it for repair.
        with self.assertRaises(ProjectError) as error:
            validate_alignment(
                [{"text": "吃", "start": 8.08, "end": 8.32}]
                + [{"text": c, "start": 8.32 + n, "end": 8.32 + n} for n, c in enumerate("好吃就會說")],
                "吃好吃就會說",
                20,
            )
        self.assertEqual(error.exception.code, "alignment_invalid")
        with self.assertRaises(ProjectError):
            validate_alignment([{"text": c, "start": 8.32, "end": 8.32} for c in "好吃"], "好吃", 10)

    def test_font_selection_freezes_with_request_and_replay(self):
        self.repository.cancel(self.project.project_id, self.run.run_id)
        request = {
            "skill_id": "travel-program",
            "intent": "保留版型，更換字體",
            "visual_style_id": "editorial",
            "font_style_id": "street",
        }
        run, _ = self.repository.create_run(self.project.project_id, "font-request", production=request)
        snapshot = self.repository.production_session(self.project.project_id, run.run_id)
        self.assertEqual(snapshot["skill"]["selected_font_style_id"], "street")
        self.assertEqual(snapshot["intent"]["font_style_id"], "street")
        self.assertIn("font_styles.json", snapshot["skill"]["resources"])
        repeated, created = self.repository.create_run(self.project.project_id, "font-request", production=request)
        self.assertFalse(created)
        self.assertEqual(repeated.run_id, run.run_id)
        with self.assertRaises(ProjectError):
            self.repository.create_run(
                self.project.project_id, "font-request", production={**request, "font_style_id": "travel"}
            )
        with self.assertRaises(ProjectError):
            self.repository.create_run(
                self.project.project_id, "invalid-font", production={**request, "font_style_id": "unknown"}
            )

    def test_authenticated_resume_dispatches_existing_cut_without_resetting_budget(self):
        import asyncio

        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator
        from clipen.providers import ProviderCancelled

        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "timed-out", usage=None, error_code="provider_timed_out"
        )
        started = threading.Event()
        seen = []

        class LocalOnlyAgent:
            def execute(self, project_id, run_id, *, cancel):
                seen.append(repository.activate(project_id, run_id))
                started.set()
                cancel.wait(3)
                raise ProviderCancelled("test stop")

        # A film one conversation made: only that is given back to an AI.
        self.repository.record_run_event(self.project.project_id, self.run.run_id, one_film.EVENT, {"version": 1})
        static = self.root / "resume-dist"
        static.mkdir()
        (static / "index.html").write_text("Clipen")
        coordinator = EditAgentCoordinator(self.repository, self.root, films=lambda provider: LocalOnlyAgent())
        repository = self.repository
        app = create_app(
            ControllerConfig(static),
            ProviderStatus("Codex", ProviderState.READY, "ready"),
            LocalSessionAuthority(),
            edit_agents=coordinator,
        )

        def request(method, path, payload=None, headers=None):
            return asyncio.run(
                request_app(
                    app, method, path, headers=headers, body=b"" if payload is None else json.dumps(payload).encode()
                )
            )

        try:
            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            cookie = headers["set-cookie"].split(";", 1)[0]
            _, _, body = request("GET", "/api/status", headers={"cookie": cookie})
            csrf = json.loads(body)["session"]["csrf_token"]
            mutation = {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "content-type": "application/json",
                "cookie": cookie,
                "x-clipen-csrf": csrf,
            }
            route = f"/api/projects/{self.project.project_id}/production/commands/resume/{self.run.run_id}"
            self.assertEqual(request("POST", route, {"consent": True})[0], 401)
            self.assertEqual(request("POST", route, {"consent": True}, {"cookie": cookie})[0], 403)
            self.assertEqual(request("POST", route, {"consent": False}, mutation)[0], 422)
            code, _, body = request("POST", route, {"consent": True}, mutation)
            self.assertEqual(code, 202, body)
            self.assertTrue(started.wait(2))
            self.assertEqual(seen[0].current_revision_id, before.current_revision_id)
            self.assertEqual(seen[0].tool_calls, before.tool_calls)
            self.assertEqual(request("POST", route, {"consent": True}, mutation)[0], 409)
        finally:
            coordinator.close()

    def test_timeout_resume_keeps_draft_skill_and_consumed_budget(self):
        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        frozen = self.repository.production_session(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "timeout-attempt", usage=None, error_code="provider_timed_out"
        )
        resumed = self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.assertEqual(resumed.state, "queued")
        self.assertIsNone(resumed.error_code)
        self.assertEqual(resumed.current_revision_id, before.current_revision_id)
        self.assertEqual(resumed.tool_calls, before.tool_calls)
        self.assertEqual(self.repository.production_session(self.project.project_id, self.run.run_id), frozen)
        with self.assertRaises(ProjectError):
            self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.repository.activate(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "offline", usage=None, error_code="provider_network_error"
        )
        self.assertEqual(self.repository.resume_stopped(self.project.project_id, self.run.run_id).state, "queued")
        self.repository.activate(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id,
            self.run.run_id,
            "other-failure",
            usage=None,
            error_code="provider_permission_error",
        )
        with self.assertRaises(ProjectError):
            self.repository.resume_stopped(self.project.project_id, self.run.run_id)

    def test_a_run_stopped_by_closing_clipen_resumes_from_its_draft(self):
        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        self.repository.interrupt_incomplete(self.project.project_id)
        stopped = self.repository.get(self.project.project_id, self.run.run_id)
        self.assertEqual((stopped.state, stopped.error_code), ("interrupted", "controller_stopped"))
        resumed = self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.assertEqual(resumed.state, "queued")
        self.assertEqual(resumed.current_revision_id, before.current_revision_id)
        self.assertEqual(resumed.tool_calls, before.tool_calls)

    def test_a_revision_hands_the_draft_to_the_ai_clipen_runs_with_but_resuming_never_does(self):
        from clipen.editing import EditAgentCoordinator

        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        self.assertEqual(before.provider, "codex")
        self.repository.cancel(self.project.project_id, self.run.run_id)
        revision = self.repository.current_revision(self.project.project_id, self.run.run_id)
        switched, _ = self.repository.request_refinement(
            self.project.project_id,
            self.run.run_id,
            "claude-polish",
            revision.revision_id,
            "精修字幕",
            provider="claude",
        )
        self.assertEqual(
            (switched.provider, switched.state, switched.current_revision_id),
            ("claude", "queued", before.current_revision_id),
        )
        progress = EditAgentCoordinator(self.repository, self.root).status(self.project.project_id)["production"][
            "progress"
        ]
        self.assertEqual([e["label"] for e in progress["activity"]], ["收到你的修改要求", "改由 Claude 接手修改"])
        # The same request id with another AI is a different command.
        with self.assertRaises(ProjectError):
            self.repository.request_refinement(
                self.project.project_id,
                self.run.run_id,
                "claude-polish",
                revision.revision_id,
                "精修字幕",
                provider="codex",
            )
        # An interrupted attempt continues with the AI that was running it.
        self.repository.activate(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "quota", usage=None, error_code="provider_usage_limit"
        )
        self.assertEqual(self.repository.resume_stopped(self.project.project_id, self.run.run_id).provider, "claude")

    def test_an_expired_login_can_continue_the_same_draft_after_signing_in(self):
        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "login", usage=None, error_code="provider_authentication_required"
        )
        resumed = self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.assertEqual((resumed.state, resumed.current_revision_id), ("queued", before.current_revision_id))

    def test_sleep_during_a_run_shows_in_the_status(self):
        from clipen.editing import EditAgentCoordinator

        self.cut()
        self.repository.record_machine_sleep(self.project.project_id, self.run.run_id, [(1792800000.0, 1792807200.0)])
        with patch("clipen.places.WINDOWS", False):
            progress = EditAgentCoordinator(self.repository, self.root).status(self.project.project_id)["production"][
                "progress"
            ]
        self.assertEqual(progress["slept_seconds"], 7200)
        self.assertEqual(progress["activity"][-1]["label"], "Mac 睡眠約 2 小時 0 分鐘，製作暫停")
        # Windows names the computer instead.
        with patch("clipen.places.WINDOWS", True):
            progress = EditAgentCoordinator(self.repository, self.root).status(self.project.project_id)["production"][
                "progress"
            ]
        self.assertEqual(progress["activity"][-1]["label"], "電腦睡眠約 2 小時 0 分鐘，製作暫停")

    def test_an_early_stop_can_continue_the_same_draft(self):
        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "early", usage=None, error_code="provider_stopped_early"
        )
        resumed = self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.assertEqual((resumed.state, resumed.current_revision_id), ("queued", before.current_revision_id))

    def test_usage_limit_resume_continues_the_draft_and_keeps_spent_usage(self):
        self.cut()
        before = self.repository.get(self.project.project_id, self.run.run_id)
        spent = {"input_tokens": 14758358, "cached_input_tokens": 14392319, "output_tokens": 125750}
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "quota-attempt", usage=spent, error_code="provider_usage_limit"
        )
        resumed = self.repository.resume_stopped(self.project.project_id, self.run.run_id)
        self.assertEqual((resumed.state, resumed.error_code), ("queued", None))
        self.assertEqual(resumed.current_revision_id, before.current_revision_id)
        self.assertEqual(resumed.tool_calls, before.tool_calls)
        with self.projects.connect(self.project.project_id) as db:
            row = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='run_resumed'",
                (self.run.run_id,),
            ).fetchone()
        event = json.loads(row["payload_json"])
        self.assertEqual((event["previous_error_code"], event["previous_usage"]), ("provider_usage_limit", spent))
        # The account may still be limited; stopping again keeps the draft resumable.
        self.repository.activate(self.project.project_id, self.run.run_id)
        self.repository.record_provider_outcome(
            self.project.project_id, self.run.run_id, "quota-again", usage=None, error_code="provider_usage_limit"
        )
        self.assertEqual(
            self.repository.resume_stopped(self.project.project_id, self.run.run_id).current_revision_id,
            before.current_revision_id,
        )

    def test_every_mcp_tool_schema_is_valid_json_schema_2020_12(self):
        # Claude's API rejects the whole request for one invalid tool schema.
        from jsonschema import Draft202012Validator

        from clipen.onefilm.server import FilmMcpServer

        listed = FilmMcpServer(None).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        self.assertTrue(listed)
        for tool in listed:
            with self.subTest(tool=tool["name"]):
                Draft202012Validator.check_schema(tool["inputSchema"])
                required = tool["inputSchema"].get("required", [])
                self.assertEqual(len(required), len(set(required)))

    def test_v17_migration_preserves_real_legacy_revision_and_foreign_keys(self):
        # Runs made before AI production started from a compiled base timeline; old databases still hold them.
        import hashlib

        from clipen.domain import ClipSource, MediaClip, Rational, SourceSpan, Track
        from clipen.editing.agent_models import encoded, make_id
        from clipen.projects.agent_schema import EDIT_AGENT_SCHEMA

        pid = self.project.project_id
        span = SourceSpan("av_" + "a" * 32, 0, "0", "900000", Rational(1, 90000))
        timeline = EditTimeline(
            "timeline-" + "b" * 32,
            pid,
            "plan-" + "c" * 32,
            1,
            "d" * 64,
            Rational(30, 1),
            1920,
            1080,
            300,
            (Track("video-main", TrackKind.VIDEO, (MediaClip("clip-0001", 0, 300, ClipSource(span)),)),),
        )
        payload = timeline.to_payload()
        digest = hashlib.sha256(encoded(payload).encode("utf-8")).hexdigest()
        with self.projects.connect(pid) as db:
            db.execute(
                "INSERT INTO edit_timelines (timeline_id,project_id,plan_id,plan_revision,plan_content_hash,output_preset,frame_rate,"
                "payload_digest,payload_json,created_at) VALUES(?,?,?,1,?,'landscape_1080p',30,?,?,'2026-01-01')",
                (timeline.timeline_id, pid, timeline.plan_id, timeline.plan_content_hash, digest, encoded(payload)),
            )
        run_id = make_id("editrun_", [pid, "legacy-run"])
        revision_id = make_id("editrev_", [run_id, 0, digest])
        self.tools.close_production()
        with self.projects.connect(pid) as db:
            db.execute(
                "INSERT INTO edit_agent_runs (run_id,project_id,request_id,base_timeline_id,state,phase,max_tool_calls,"
                "max_preview_renders,current_revision_id,provider,created_at) VALUES(?,?,'legacy-run',?,'succeeded','finished',20,2,?,'codex','2026-01-01')",
                (run_id, pid, timeline.timeline_id, revision_id),
            )
            db.execute(
                "INSERT INTO edit_agent_revisions (revision_id,run_id,ordinal,parent_revision_id,payload_digest,payload_json,summary,created_at) "
                "VALUES(?,?,0,NULL,?,?,'原始剪輯版本','2026-01-01')",
                (revision_id, run_id, digest, encoded(payload)),
            )
            db.execute("DELETE FROM edit_agent_events WHERE run_id=?", (self.run.run_id,))
            db.execute("DELETE FROM edit_agent_revisions WHERE run_id=?", (self.run.run_id,))
            db.execute("DELETE FROM edit_agent_command_receipts")
            db.execute("DELETE FROM production_sessions")
            db.execute("DELETE FROM edit_agent_runs WHERE run_id=?", (self.run.run_id,))
        original = self.repository.current_revision(pid, run_id)
        self.assertEqual(original.timeline, timeline)
        db = sqlite3.connect(self.projects.root / pid / "project.sqlite3")
        create = EDIT_AGENT_SCHEMA.split("CREATE TABLE edit_agent_revisions", 1)[0].replace(
            "CREATE TABLE edit_agent_runs", "CREATE TABLE runs_v17", 1
        )
        create = create.replace("base_timeline_id TEXT REFERENCES", "base_timeline_id TEXT NOT NULL REFERENCES")
        db.executescript(
            "PRAGMA foreign_keys=OFF; BEGIN IMMEDIATE;"
            + create
            + "INSERT INTO runs_v17 SELECT * FROM edit_agent_runs; DROP TABLE edit_agent_runs; ALTER TABLE runs_v17 RENAME TO edit_agent_runs;"
            "CREATE INDEX edit_agent_runs_project_created ON edit_agent_runs(project_id,created_at DESC);"
            "DROP TABLE production_tool_receipts; DROP TABLE production_evidence_jobs; DROP TABLE production_sessions; PRAGMA user_version=17; COMMIT;"
        )
        db.close()
        self.assertEqual(self.repository.current_revision(pid, run_id), original)
        with self.projects.connect(pid) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 20)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_authenticated_production_entry_uses_inventory_without_old_plan(self):
        import asyncio

        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator
        from clipen.providers import ProviderCancelled

        self.repository.cancel(self.project.project_id, self.run.run_id)

        class LocalOnlyAgent:
            def execute(self, project_id, run_id, *, cancel):
                repository.activate(project_id, run_id)
                cancel.wait(3)
                raise ProviderCancelled("test stop")

        static = self.root / "dist"
        static.mkdir()
        (static / "index.html").write_text("Clipen")
        coordinator = EditAgentCoordinator(self.repository, self.root, films=lambda provider: LocalOnlyAgent())
        repository = self.repository
        app = create_app(
            ControllerConfig(static),
            ProviderStatus("Codex", ProviderState.READY, "ready"),
            LocalSessionAuthority(),
            edit_agents=coordinator,
        )

        def request(method, path, payload=None, headers=None):
            return asyncio.run(
                request_app(
                    app, method, path, headers=headers, body=b"" if payload is None else json.dumps(payload).encode()
                )
            )

        try:
            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            cookie = headers["set-cookie"].split(";", 1)[0]
            _, _, body = request("GET", "/api/status", headers={"cookie": cookie})
            csrf = json.loads(body)["session"]["csrf_token"]
            mutation = {
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "content-type": "application/json",
                "cookie": cookie,
                "x-clipen-csrf": csrf,
            }
            payload = {
                "request_id": "api-production",
                "consent": False,
                "skill_id": "travel-program",
                "intent": "從來源直接製作節目",
                "visual_style_id": "editorial",
                "font_style_id": "street",
                "aspect_ratio": "9:16",
            }
            route = f"/api/projects/{self.project.project_id}/production/commands/start"
            self.assertEqual(request("POST", route, payload, mutation)[0], 422)
            code, _, body = request("POST", route, {**payload, "consent": True}, mutation)
            self.assertEqual(code, 202, body)
            code, _, body = request(
                "GET", f"/api/projects/{self.project.project_id}/edit-agent", headers={"cookie": cookie}
            )
            self.assertEqual(code, 200, body)
            self.assertEqual(json.loads(body)["production"]["skill"]["skill_id"], "clipen-basic")
            self.assertEqual(json.loads(body)["production"]["skill"]["selected_visual_style_id"], "editorial")
            self.assertEqual(json.loads(body)["production"]["skill"]["selected_font_style_id"], "street")
            self.assertEqual(json.loads(body)["production"]["intent"]["aspect_ratio"], "9:16")
            image_code, image_headers, image_body = request(
                "GET", "/api/production/skills/travel-program/styles/editorial/preview", headers={"cookie": cookie}
            )
            self.assertEqual(image_code, 200)
            self.assertTrue(image_body.startswith(b"\x89PNG"))
            self.assertEqual(
                request(
                    "GET", "/api/production/skills/travel-program/styles/unknown/preview", headers={"cookie": cookie}
                )[0],
                404,
            )
        finally:
            coordinator.close()

    def add_subtitle(self, text, start_frame, duration_frames):
        from dataclasses import replace

        from clipen.domain import Track

        timeline = self.tools._timeline()
        caption = TextClip(f"subtitle-{start_frame}", start_frame, duration_frames, text, "title.caption")
        existing = tuple(i for t in timeline.tracks if t.track_id == "agent-subtitles" for i in t.items)
        tracks = tuple(t for t in timeline.tracks if t.track_id != "agent-subtitles") + (
            Track("agent-subtitles", TrackKind.TITLE, existing + (caption,)),
        )
        self.tools._expected_revision_id = None
        self.tools._save(replace(timeline, tracks=tracks), "測試字幕")

    def test_a_designed_caption_plays_live_with_its_words(self):
        from clipen.editing.production_media import atomic_json, load_text_styles, text_style_path
        from clipen.editing.visual_preview import caption_page
        from clipen.editing.workbench import _captions

        self.cut()
        cue = {
            "cue_id": "c1",
            "item_id": "agent-video-0001",
            "start_frame": 10,
            "duration_frames": 40,
            "text": "今天最期待的是吹冷氣",
            "verification": "reviewed_source",
        }
        with patch("clipen.editing.production_media.transcript_cues", return_value=([cue], [])):
            self.call(
                "replace_subtitles",
                captions=[{"cue_id": "c1", "text": cue["text"], "emphasis": ["吹冷氣"], "delivery": "punchline"}],
                summary="字幕",
            )
        revision = self.repository.current_revision(self.project.project_id, self.run.run_id)
        caption = next(t for t in revision.timeline.tracks if t.track_id == "agent-subtitles").items[0]
        listed = _captions(self.repository, self.project.project_id, revision.timeline)
        self.assertEqual(listed, {caption.item_id: {"delivery": "punchline", "emphasis": ["吹冷氣"], "live": True}})
        page = caption_page(
            self.repository, self.project.project_id, self.run.run_id, revision.revision_id, caption.item_id
        )
        self.assertIn("data-clipen-caption", page)
        # The words sit inside the page's script, so their closing tags are escaped there.
        self.assertIn("<em>吹冷氣<\\/em>", page)
        self.assertIn('"delivery": "punchline"', page)
        for item_id, expected in (("missing", "caption_not_live"),):
            with self.assertRaises(ProjectError) as raised:
                caption_page(self.repository, self.project.project_id, self.run.run_id, revision.revision_id, item_id)
            self.assertEqual(raised.exception.code, expected)
        # A caption from before the AI designed them is not offered live.
        styles = load_text_styles(self.projects, self.project.project_id)
        styles[caption.style_id] = {k: v for k, v in styles[caption.style_id].items() if k != "design"}
        atomic_json(text_style_path(self.projects, self.project.project_id), styles)
        self.assertFalse(
            _captions(self.repository, self.project.project_id, revision.timeline)[caption.item_id]["live"]
        )
        with self.assertRaises(ProjectError) as raised:
            caption_page(
                self.repository, self.project.project_id, self.run.run_id, revision.revision_id, caption.item_id
            )
        self.assertEqual(raised.exception.code, "caption_not_live")

    def test_retired_built_in_graphics_are_not_drawn_and_only_removed(self):
        from free_designs import retired
        from PIL import Image, ImageDraw

        from clipen.editing.production_media import load_text_styles
        from clipen.editing.production_preview import lacking
        from clipen.i18n import speaking
        from clipen.rendering.program_components import not_drawn_told
        from clipen.rendering.titles import TitleCardRenderer

        self.cut()
        retired(
            self.tools, element_id="old-fact", item_id="agent-video-0001", start_offset_frames=0, duration_frames=30
        )
        # It stays in the film's data but draws nothing.
        item = next(i for t in self.tools._timeline().tracks for i in t.items if i.item_id == "old-fact")
        styles = load_text_styles(self.projects, self.project.project_id)
        canvas = Image.new("RGBA", (640, 360))
        TitleCardRenderer(styles)._draw_card(
            ImageDraw.Draw(canvas), None, TitleCardRenderer._font_path(), self.tools._timeline(), item, 10
        )
        self.assertIsNone(canvas.getbbox())
        # Whoever watches a file made now is told what is not in it, in their language; drawn graphics are not named.
        self.tools.call("draw", {"name": "地名", "item_id": "agent-video-0001", "text": "東京", "seconds": 1})
        found = lacking(self.tools)
        self.assertEqual([one["item_id"] for one in found], ["old-fact"])
        self.assertIn("0:00 的圖形是舊版做的，現在畫不出來", not_drawn_told(found)["said"])
        with speaking("en"):
            self.assertIn("The graphic at 0:00 was made with an earlier version", not_drawn_told(found)["said"])
            many = not_drawn_told([{"item_id": str(n), "seconds": n * 61} for n in range(7)])["said"]
            self.assertIn("0:00, 1:01, 2:02, 3:03, 4:04 and 2 more", many)
            two = not_drawn_told([{"item_id": "a", "seconds": 1.3}, {"item_id": "b", "seconds": 4}])["said"]
            self.assertIn("The graphics at 0:01 and 0:04 were", two)
        self.assertIsNone(not_drawn_told([]))
        # It does not keep the film from being made; a person cannot change it, only take it off.
        self.assertEqual(self.tools.render_issues(), [])
        with self.assertRaises(ProjectError) as raised:
            self.tools._component_draft({"element_id": "old-fact", "x": 0.2})
        self.assertEqual(raised.exception.code, "component_retired")
        self.assertNotIn("old-fact", self.tools._component_editing()["components"])
        self.call("remove_program_component", element_id="old-fact", summary="刪掉舊元件")
        self.assertNotIn("old-fact", [i.item_id for t in self.tools._timeline().tracks for i in t.items])

    def test_alignment_rejects_mismatch_missing_words_and_invalid_times(self):
        for words in (
            [{"text": "別", "start": 0, "end": 1}],
            [{"text": "好", "start": 1, "end": 0}],
            [{"text": "好", "start": float("nan"), "end": 1}],
            [],
        ):
            with self.assertRaises(ProjectError):
                validate_alignment(words, "好", 2)


if __name__ == "__main__":
    unittest.main()
