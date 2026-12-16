"""Restoring and refinement retain the exact native film and explicit music."""

import json
import subprocess
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import test_skill_production as fixtures
from free_designs import place

from clipen.editing.workbench import edit, import_music, replay, state
from clipen.projects import ProjectError


class ProductionWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.f.cut()
        self.repository = self.f.repository
        self.project = self.f.project.project_id
        self.run = self.f.run.run_id

    def tearDown(self):
        self.f.tearDown()

    def stop(self):
        self.repository.cancel(self.project, self.run)

    def test_replay_reads_every_saved_step_in_order_with_its_cut(self):
        first = replay(self.repository, self.project, self.run, -1)
        ordinals = [step["ordinal"] for step in first["steps"]]
        self.assertEqual(ordinals, sorted(ordinals))
        self.assertEqual(ordinals[-1], first["latest"])
        self.assertTrue(all(step["timeline"]["tracks"] is not None and step["summary"] for step in first["steps"]))
        # Asking after the last one returns nothing new, which is how a live view waits.
        self.assertEqual(replay(self.repository, self.project, self.run, first["latest"])["steps"], [])
        for bad in ("1", True, -2):
            with self.assertRaises(ProjectError):
                replay(self.repository, self.project, self.run, bad)

    def test_graphics_renderer_changes_invalidate_preview_recipe(self):
        import tempfile

        from clipen.editing.production_preview import render_recipe_id
        from clipen.rendering import program_components

        before = render_recipe_id()
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "program_components.py"
            changed.write_bytes(
                Path(program_components.__file__).read_bytes() + b"\n# new graphics renderer revision\n"
            )
            with patch.object(program_components, "__file__", str(changed)):
                self.assertNotEqual(render_recipe_id(), before)
        self.assertEqual(render_recipe_id(), before)

    def test_status_keeps_successful_preview_when_new_output_is_pending_or_fails(self):
        from clipen.editing.coordinator import EditAgentCoordinator
        from clipen.editing.production_preview import _event, render_recipe_id
        from clipen.rendering import PreviewRenderRepository

        renders = PreviewRenderRepository(self.f.projects)
        revision = self.repository.current_revision(self.project, self.run)
        recipe = render_recipe_id()
        old = renders.create(self.project, "previous-good-output", revision.revision_id)
        renders.mark_running(self.project, old["render_id"])
        # Exercise durable render states; encoding is covered by native render tests.
        path = renders.output_path(self.project, old["render_id"])
        path.write_bytes(b"isolated-output")
        renders.complete(self.project, old["render_id"], path.name, path.stat().st_size)
        _event(
            self.f.tools,
            "production_preview",
            {"render_id": old["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe},
        )
        self.repository.finish(self.project, self.run, "完成舊版")
        coordinator = EditAgentCoordinator(self.repository, self.f.root)
        try:
            for ending in ("failed", "cancelled"):
                pending = renders.create(self.project, "next-output-" + ending, revision.revision_id)
                _event(
                    self.f.tools,
                    "production_preview",
                    {"render_id": pending["render_id"], "revision_id": revision.revision_id, "recipe_id": recipe},
                )
                for state in ("queued", "running", ending):
                    if state == "running":
                        renders.mark_running(self.project, pending["render_id"])
                    elif state == ending:
                        renders.finish_unsuccessful(
                            self.project, pending["render_id"], ending, error_code="ffmpeg_render_failed"
                        )
                    production = coordinator.status(self.project)["production"]
                    self.assertEqual(production["preview"]["state"], state)
                    self.assertEqual(production["last_successful_preview"]["render_id"], old["render_id"])
                    self.assertEqual(production["last_successful_preview"]["state"], "succeeded")
                with patch("clipen.editing.production_preview.render_recipe_id", return_value="changed-recipe"):
                    self.assertTrue(coordinator.status(self.project)["production"]["last_successful_preview"]["stale"])
        finally:
            coordinator.close()

    def test_history_preview_uses_latest_successful_output_without_restoring(self):
        from clipen.rendering import PreviewRenderRepository

        self.stop()
        before = self.repository.get(self.project, self.run)
        revision = self.repository.current_revision(self.project, self.run)
        renders = PreviewRenderRepository(self.f.projects)
        without_output = state(self.repository, self.project, self.run)["history"][0]
        self.assertIsNone(without_output["preview_url"])
        expected_duration = (
            revision.timeline.duration_frames
            * revision.timeline.frame_rate.denominator
            / revision.timeline.frame_rate.numerator
        )
        self.assertEqual(without_output["duration_seconds"], expected_duration)
        good = renders.create(self.project, "history-success", revision.revision_id)
        renders.mark_running(self.project, good["render_id"])
        path = renders.output_path(self.project, good["render_id"])
        path.write_bytes(b"isolated-output")
        renders.complete(self.project, good["render_id"], path.name, path.stat().st_size)
        failed = renders.create(self.project, "history-failed", revision.revision_id)
        renders.finish_unsuccessful(self.project, failed["render_id"], "failed", error_code="test_failure")
        version = state(self.repository, self.project, self.run)["history"][0]
        self.assertEqual(version["preview_url"], f"/api/projects/{self.project}/preview/{good['render_id']}/media")
        self.assertEqual(self.repository.get(self.project, self.run), before)
        self.assertEqual(self.repository.current_revision(self.project, self.run), revision)

    def test_user_can_only_restore_versions_without_ai_budget_and_export(self):
        place(
            self.f.tools,
            element_id="header",
            item_id="agent-video-0001",
            component_id="headline",
            start_offset_frames=0,
            duration_frames=60,
            text="原來的標題",
            x=0.08,
            y=0.25,
            evidence="測試畫面標註",
            summary="畫面效果",
        )
        before = self.repository.current_revision(self.project, self.run)
        self.f.call("remove_item", item_id="header", summary="AI 拿掉標題")
        changed = self.repository.current_revision(self.project, self.run)
        budget = self.repository.get(self.project, self.run).tool_calls
        restore = {"revision_id": before.revision_id, "summary": "還原標題"}
        with self.assertRaises(ProjectError):
            edit(self.repository, self.project, self.run, "restore_revision", restore, changed.revision_id, "busy")
        self.stop()
        # Other changes go through review notes; the workbench only rewords graphics directly.
        with self.assertRaises(ProjectError) as rejected:
            edit(
                self.repository,
                self.project,
                self.run,
                "edit_text",
                {
                    "item_id": "header",
                    "start_frame": 0,
                    "duration_frames": 60,
                    "text": "我修好的標題",
                    "style_id": "title.caption",
                    "summary": "修改標題",
                },
                changed.revision_id,
                "user-text",
            )
        self.assertEqual(rejected.exception.code, "tool_not_allowed")
        edit(self.repository, self.project, self.run, "restore_revision", restore, changed.revision_id, "user-restore")
        current = self.repository.current_revision(self.project, self.run)
        # Revisions are content-addressed, so restoring selects the earlier version again.
        self.assertEqual(current.revision_id, before.revision_id)
        self.assertEqual(self.repository.get(self.project, self.run).tool_calls, budget)
        # Going back is the newest step in the history, and says it went back.
        top = state(self.repository, self.project, self.run)["history"][0]
        self.assertEqual((top["kind"], top["revision_id"]), ("restore", before.revision_id))
        self.assertTrue(
            edit(
                self.repository,
                self.project,
                self.run,
                "restore_revision",
                restore,
                changed.revision_id,
                "user-restore",
            ).get("replayed")
        )
        with self.assertRaises(ProjectError):
            edit(self.repository, self.project, self.run, "restore_revision", restore, changed.revision_id, "stale")
        info = state(self.repository, self.project, self.run)
        self.assertFalse({"tools", "styles", "visual_styles"} & set(info))
        from clipen.editing.workbench import tools_for

        exported = tools_for(self.repository, self.project, self.run).production_call("export_edit", {}).payload
        path = (
            self.f.root
            / "projects"
            / self.project
            / "agent-production"
            / self.run
            / "exports"
            / (exported["revision_id"] + ".json")
        )
        self.assertEqual(json.loads(path.read_text())["timeline"], current.timeline.to_payload())

    def test_user_rewords_moves_retimes_and_removes_a_graphic(self):
        from clipen.editing.production_media import load_text_styles

        for element_id, start in (("header", 0), ("later", 70)):
            place(
                self.f.tools,
                element_id=element_id,
                item_id="agent-video-0001",
                start_offset_frames=start,
                duration_frames=60 if start == 0 else 30,
                text="原來的標題",
                x=0.08,
                y=0.25,
            )
        before = self.repository.current_revision(self.project, self.run)
        budget = self.repository.get(self.project, self.run).tool_calls
        self.stop()
        current = lambda: self.repository.current_revision(self.project, self.run)
        item = lambda key: next(i for t in current().timeline.tracks for i in t.items if i.item_id == key)
        profile = lambda: load_text_styles(self.f.projects, self.project)[item("header").style_id]

        def change(arguments, mutation, expected=None):
            return edit(
                self.repository,
                self.project,
                self.run,
                "edit_component",
                {"element_id": "header", **arguments},
                expected or current().revision_id,
                mutation,
            )

        editing = state(self.repository, self.project, self.run)["component_editing"]
        self.assertEqual((editing["components"]["header"]["x"], editing["components"]["header"]["y"]), (0.08, 0.25))
        self.assertEqual(editing["components"]["header"]["fields"]["texts"][0]["value"], "原來的標題")
        change({"texts": {"title": "我改好的標題"}}, "reword")
        self.assertEqual(profile()["edits"], {"texts": {"title": "我改好的標題"}})
        self.assertEqual((item("header").start_frame, item("header").duration_frames), (0, 60))
        self.assertEqual(self.repository.get(self.project, self.run).tool_calls, budget)
        self.assertEqual(state(self.repository, self.project, self.run)["history"][0]["label"], "手動修改：修改畫面效果")
        # Changing it back gives the same picture as before, yet it is a new step at the top of the history.
        change({"texts": {"title": "原來的標題"}}, "reword-back")
        history = state(self.repository, self.project, self.run)["history"]
        self.assertEqual(current().revision_id, before.revision_id)
        self.assertEqual(history[0]["number"], history[1]["number"] + 1)
        change({"x": 0.3, "y": -0.1}, "move")
        self.assertEqual((profile()["x"], profile()["y"]), (0.3, -0.1))
        # Moving it later so it overlaps the next graphic puts them on separate lanes.
        change({"start_offset_frames": 50, "duration_frames": 40}, "retime")
        self.assertEqual((item("header").start_frame, item("header").duration_frames), (50, 40))
        lanes = [t for t in current().timeline.tracks if t.track_id.startswith("program-components")]
        self.assertEqual(len(lanes), 2)
        for arguments, code in (
            ({"x": 1.2}, "component_unsafe_position"),
            ({"texts": {"title": "  "}}, "component_field_invalid"),
            ({"texts": {"subtitle": "沒有這欄"}}, "component_field_invalid"),
            ({"start_offset_frames": 0, "duration_frames": 10**6}, "component_time_out_of_bounds"),
            ({"duration_frames": 2}, "component_time_out_of_bounds"),
            ({}, "component_unchanged"),
        ):
            with self.assertRaises(ProjectError) as rejected:
                change(arguments, "bad-" + code + str(arguments))
            self.assertEqual(rejected.exception.code, code)
        # A stale version is refused rather than overwriting what changed since.
        with self.assertRaises(ProjectError):
            change({"x": 0.5}, "stale", before.revision_id)
        # The AI never sees this tool; it revises graphics through its own component tools.
        with self.assertRaises(ProjectError) as hidden:
            self.f.call("edit_component", element_id="header", x=0.5)
        self.assertEqual(hidden.exception.code, "tool_not_allowed")
        edit(
            self.repository,
            self.project,
            self.run,
            "remove_program_component",
            {"element_id": "header", "summary": "使用者刪除畫面效果"},
            current().revision_id,
            "remove",
        )
        self.assertFalse(any(i.item_id == "header" for t in current().timeline.tracks for i in t.items))
        self.assertEqual(
            state(self.repository, self.project, self.run)["history"][0]["label"], "手動修改：移除畫面效果"
        )

    def test_a_person_corrects_a_caption_and_sees_it_live_first(self):
        from clipen.editing.production_media import load_text_styles
        from clipen.editing.visual_preview import caption_page
        from clipen.editing.workbench import _captions

        cue = {
            "cue_id": "c1",
            "item_id": "agent-video-0001",
            "start_frame": 10,
            "duration_frames": 40,
            "text": "今天最期待的是吹冷汽",
            "verification": "asr_draft",
        }
        with patch("clipen.editing.production_media.transcript_cues", return_value=([cue], [])):
            self.f.call(
                "replace_subtitles",
                captions=[{"cue_id": "c1", "text": cue["text"]}],
                allow_asr_draft=True,
                summary="字幕",
            )
        self.stop()
        current = lambda: self.repository.current_revision(self.project, self.run)
        caption = next(t for t in current().timeline.tracks if t.track_id == "agent-subtitles").items[0]
        before = current()
        self.assertTrue(_captions(self.repository, self.project, before.timeline)[caption.item_id]["live"])
        # The live page shows the unsaved words before anything is saved.
        page = caption_page(
            self.repository,
            self.project,
            self.run,
            before.revision_id,
            caption.item_id,
            {"text": "今天最期待的是吹冷氣", "emphasis": ["吹冷氣"], "delivery": "punchline"},
        )
        self.assertIn("<em>吹冷氣<\\/em>", page)
        self.assertEqual(current(), before)

        def correct(arguments, mutation):
            return edit(
                self.repository,
                self.project,
                self.run,
                "edit_caption",
                {"element_id": caption.item_id, **arguments},
                current().revision_id,
                mutation,
            )

        for bad, code in (
            ({"text": " "}, "caption_text_invalid"),
            ({"text": "兩\n行"}, "caption_text_invalid"),
            ({"delivery": "shout"}, "caption_delivery_invalid"),
            ({}, "caption_unchanged"),
        ):
            with self.assertRaises(ProjectError) as refused:
                correct(bad, "bad-" + code + str(bad))
            self.assertEqual(refused.exception.code, code)
        correct({"text": "今天最期待的是吹冷氣", "emphasis": ["吹冷氣", "不在句裡"], "delivery": "punchline"}, "fix")
        edited = next(t for t in current().timeline.tracks if t.track_id == "agent-subtitles").items[0]
        styles = load_text_styles(self.f.projects, self.project)
        profile = styles[edited.style_id]
        self.assertEqual((edited.text, edited.start_frame), ("今天最期待的是吹冷氣", caption.start_frame))
        self.assertEqual(
            (profile["emphasis"], profile["delivery"], profile["wording_authority"]), (["吹冷氣"], "punchline", "user")
        )
        self.assertEqual(profile["design"], styles[caption.style_id]["design"])
        self.assertEqual(state(self.repository, self.project, self.run)["history"][0]["label"], "手動修改：修改字幕")
        # The AI never sees this tool.
        with self.assertRaises(ProjectError) as hidden:
            self.f.call("edit_caption", element_id=caption.item_id, text="AI 改的")
        self.assertEqual(hidden.exception.code, "tool_not_allowed")

    def test_refine_keeps_timeline_and_frozen_style_and_is_idempotent(self):
        before = self.repository.current_revision(self.project, self.run)
        frozen = self.repository.production_session(self.project, self.run)["skill"]
        self.stop()
        run, created = self.repository.request_refinement(
            self.project, self.run, "refine-one", before.revision_id, "保留鏡頭，只修改字幕。"
        )
        self.assertTrue(created)
        self.assertEqual(run.current_revision_id, before.revision_id)
        self.assertEqual(run.tool_calls, 0)
        self.assertEqual(self.repository.current_revision(self.project, self.run).timeline, before.timeline)
        session = self.repository.production_session(self.project, self.run)
        self.assertEqual(session["skill"], frozen)
        self.assertEqual(session["intent"]["latest_revision_request"]["instruction"], "保留鏡頭，只修改字幕。")
        from clipen.editing import EditAgentTools

        fresh = EditAgentTools(self.repository, self.project, self.run)
        fresh.activate()
        try:
            with self.assertRaises(ProjectError) as rejected:
                fresh.call(
                    "replace_sequence",
                    {
                        "clips": [],
                        "summary": "不應重新生成",
                        "expected_revision_id": before.revision_id,
                        "mutation_id": "blocked-rebuild",
                    },
                )
            self.assertEqual(rejected.exception.code, "incremental_revision_required")
        finally:
            fresh.close_production()

        same, created = self.repository.request_refinement(
            self.project, self.run, "refine-one", before.revision_id, "保留鏡頭，只修改字幕。"
        )
        self.assertFalse(created)
        self.assertEqual(same.run_id, run.run_id)
        with self.assertRaises(ProjectError):
            self.repository.request_refinement(self.project, self.run, "refine-two", before.revision_id, "不同修改")

    def test_a_revision_renders_the_film_twice_at_most_then_can_only_deliver(self):
        from clipen.editing import EditAgentTools

        before = self.repository.current_revision(self.project, self.run)
        self.stop()
        run, _ = self.repository.request_refinement(self.project, self.run, "refine-renders", before.revision_id, "字小一點")
        self.assertEqual(run.max_preview_renders, 2)
        with self.repository.projects.connect(self.project) as db:
            db.execute("UPDATE edit_agent_runs SET preview_renders=2 WHERE run_id=?", (self.run,))
            db.commit()
        tools = EditAgentTools(self.repository, self.project, self.run)
        tools.activate()
        try:
            with self.assertRaises(ProjectError) as refused:
                tools.call(
                    "set_fade",
                    {
                        "item_id": "agent-video-0001",
                        "fade_in_frames": 6,
                        "fade_out_frames": 0,
                        "summary": "再微調",
                        "expected_revision_id": before.revision_id,
                        "mutation_id": "one-more-touch",
                    },
                )
            self.assertEqual(refused.exception.code, "revision_renders_spent")
            # Reading and delivering stay open: the film is handed over as last rendered.
            tools.call("inspect_sequence", {})
            tools._guard_budget("finish_edit")
        finally:
            tools.close_production()

    def test_the_next_ai_round_is_told_which_graphics_the_person_moved_by_hand(self):
        place(
            self.f.tools,
            element_id="header",
            item_id="agent-video-0001",
            start_offset_frames=0,
            duration_frames=60,
            text="原來的標題",
            x=0.08,
            y=0.25,
        )
        self.stop()
        current = lambda: self.repository.current_revision(self.project, self.run)
        edit(
            self.repository,
            self.project,
            self.run,
            "edit_component",
            {"element_id": "header", "x": 0.3, "y": -0.1},
            current().revision_id,
            "drag",
        )
        run, _ = self.repository.request_refinement(
            self.project, self.run, "refine-hand", current().revision_id, "再精緻一點"
        )
        hand = self.repository.production_session(self.project, self.run)["intent"]["latest_revision_request"][
            "hand_edits"
        ]
        self.assertEqual([entry["element_id"] for entry in hand], ["header"])
        self.assertEqual(hand[0]["changed"], ["position"])
        self.assertEqual((hand[0]["before"]["x"], hand[0]["after"]["x"], hand[0]["after"]["y"]), (0.08, 0.3, -0.1))
        self.assertEqual(hand[0]["moved"], "right up")

    def test_local_music_is_frozen_as_user_choice_not_claimed_public_license(self):
        self.stop()
        from clipen.editing.production_media import AgentAudioStore

        directory = AgentAudioStore(self.f.projects, self.project).directory / "upload-test"
        directory.mkdir()
        path = directory / "music.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-y", str(path)],
            check=True,
            capture_output=True,
        )
        asset = import_music(self.repository, self.project, path, "我的配樂.wav")
        self.assertEqual(asset["provenance"]["source"], "user_upload")
        self.assertFalse(asset["provenance"]["rights_verified"])
        before = self.repository.current_revision(self.project, self.run)
        run, _ = self.repository.request_refinement(
            self.project, self.run, "use-my-music", before.revision_id, "換成我選的音樂", asset["asset_id"]
        )
        self.assertEqual(
            self.repository.production_session(self.project, self.run)["intent"]["music_choice"]["asset_id"],
            asset["asset_id"],
        )
        self.repository.cancel(self.project, self.run)
        with self.assertRaises(ProjectError):
            self.repository.request_refinement(
                self.project, self.run, "bad-music", before.revision_id, "換音樂", "not-this-project"
            )
        initial, created = self.repository.create_run(
            self.project,
            "initial-user-music",
            production={
                "skill_id": "travel-program",
                "intent": "使用我提供的配樂製作影片",
                "target_duration_seconds": 300,
                "music_asset_id": asset["asset_id"],
            },
        )
        self.assertTrue(created)
        self.assertEqual(
            self.repository.production_session(self.project, initial.run_id)["intent"]["music_choice"]["asset_id"],
            asset["asset_id"],
        )

    def test_music_survives_the_project_being_copied_but_not_being_changed(self):
        import os
        import shutil

        from clipen.editing.production_media import AgentAudioStore
        from clipen.finishing.audio import open_asset

        store = AgentAudioStore(self.f.projects, self.project)
        directory = store.directory / "upload-copy"
        directory.mkdir()
        path = directory / "music.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-y", str(path)],
            check=True,
            capture_output=True,
        )
        asset = import_music(self.repository, self.project, path, "我的配樂.wav")
        # A restore or a move to another Mac: new folder inode, new file mtimes, same bytes.
        moved = directory.with_name("moved")
        shutil.copytree(directory, moved, copy_function=shutil.copyfile)
        shutil.rmtree(directory)
        moved.rename(directory)
        fd, _ = open_asset(store.context(asset["asset_id"]), asset["asset_id"])
        os.close(fd)

        path.write_bytes(path.read_bytes()[:-1] + b"\x01")
        with self.assertRaises(ProjectError) as raised:
            open_asset(store.context(asset["asset_id"]), asset["asset_id"])
        self.assertEqual(raised.exception.code, "media_changed")

    def test_a_render_that_cannot_start_tells_the_person_what_to_do(self):
        self.stop()
        from clipen.editing.workbench import tools_for

        cases = (
            ([{"code": "finishing_library_offline"}], "sequence_audio_missing", "重新選一首配樂"),
            ([{"code": "audio_out_of_bounds"}], "sequence_invalid", "交給 AI 修改"),
        )
        for issues, code, advice in cases:
            tools = tools_for(self.repository, self.project, self.run)
            with (
                patch.object(
                    tools,
                    "_production_validate_sequence",
                    return_value=type("Result", (), {"payload": {"render_issues": issues}})(),
                ),
                self.assertRaises(ProjectError) as raised,
            ):
                tools.production_call("render_preview", {})
            self.assertEqual(raised.exception.code, code)
            self.assertIn(advice, str(raised.exception))
            self.assertNotIn("validate_sequence", str(raised.exception))

    def test_authenticated_upload_edit_export_and_refinement_api(self):
        import asyncio

        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator
        from clipen.providers import ProviderCancelled

        original = self.repository.current_revision(self.project, self.run)
        place(
            self.f.tools,
            element_id="editable-header",
            item_id="agent-video-0001",
            component_id="headline",
            start_offset_frames=0,
            duration_frames=60,
            text="原標題",
            x=0.08,
            y=0.25,
            evidence="測試標題",
            summary="標題",
        )
        self.stop()
        before = self.repository.current_revision(self.project, self.run)
        started = threading.Event()

        class LocalAgent:
            def __init__(self, projects_root, attempt_root, repository):
                self.repository = repository

            def execute(self, project_id, run_id, *, cancel):
                self.repository.activate(project_id, run_id)
                started.set()
                cancel.wait(3)
                raise ProviderCancelled("test")

        static = self.f.root / "api-dist"
        static.mkdir()
        (static / "index.html").write_text("Clipen")
        coordinator = EditAgentCoordinator(self.repository, self.f.root, adapter_factory=LocalAgent)
        app = create_app(
            ControllerConfig(static),
            ProviderStatus("Codex", ProviderState.READY, "ready"),
            LocalSessionAuthority(),
            edit_agents=coordinator,
        )

        def request(method, path, payload=None, headers=None, raw=None):
            return asyncio.run(
                request_app(
                    app,
                    method,
                    path,
                    headers=headers,
                    body=raw if raw is not None else b"" if payload is None else json.dumps(payload).encode(),
                )
            )

        try:
            base = f"/api/projects/{self.project}/production"
            work = f"{base}/{self.run}/workbench"
            self.assertEqual(request("GET", work)[0], 401)
            _, headers, _ = request(
                "POST",
                "/api/session/connect",
                headers={"origin": "http://localhost:4200", "sec-fetch-site": "same-origin"},
            )
            cookie = headers["set-cookie"].split(";", 1)[0]
            _, _, body = request("GET", "/api/status", headers={"cookie": cookie})
            csrf = json.loads(body)["session"]["csrf_token"]
            auth = {"cookie": cookie}
            mutation = {
                **auth,
                "origin": "http://localhost:4200",
                "sec-fetch-site": "same-origin",
                "content-type": "application/json",
                "x-clipen-csrf": csrf,
            }
            code, _, body = request("GET", work, headers=auth)
            self.assertEqual(code, 200, body)
            self.assertEqual(json.loads(body)["revision"]["revision_id"], before.revision_id)
            manual = {
                "tool": "edit_text",
                "arguments": {
                    "item_id": "editable-header",
                    "text": "人工修改",
                    "style_id": "title.caption",
                    "start_frame": 0,
                    "duration_frames": 60,
                    "summary": "人工修改",
                },
                "expected_revision_id": before.revision_id,
                "mutation_id": "api-user-edit",
            }
            self.assertEqual(request("POST", work + "/edit", manual, mutation)[0], 422)
            args = {
                "tool": "restore_revision",
                "arguments": {"revision_id": original.revision_id, "summary": "還原"},
                "expected_revision_id": before.revision_id,
                "mutation_id": "api-user-restore",
            }
            self.assertEqual(request("POST", work + "/edit", args, auth)[0], 403)
            code, _, body = request("POST", work + "/edit", args, mutation)
            self.assertEqual(code, 200, body)
            current = self.repository.current_revision(self.project, self.run)
            self.assertNotEqual(current.revision_id, before.revision_id)
            code, _, body = request("POST", work + "/export", {}, mutation)
            self.assertEqual(code, 200, body)
            self.assertIn("download_url", json.loads(body))
            source = self.f.root / "upload.wav"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=2", "-y", str(source)],
                check=True,
                capture_output=True,
            )
            upload_headers = {**mutation, "content-type": "application/octet-stream"}
            code, _, body = request(
                "POST", base + "/music?filename=my-song.wav", headers=upload_headers, raw=source.read_bytes()
            )
            self.assertEqual(code, 201, body)
            asset = json.loads(body)["asset"]
            self.assertEqual(asset["provenance"]["source"], "user_upload")
            self.assertEqual(
                request("POST", base + "/music?filename=bad.exe", headers=upload_headers, raw=b"bad")[0], 422
            )
            refine = {
                "request_id": "api-refine-film",
                "instruction": "保留畫面，使用我的音樂",
                "consent": True,
                "expected_revision_id": current.revision_id,
                "music_asset_id": asset["asset_id"],
            }
            code, _, body = request("POST", work + "/refine", refine, mutation)
            self.assertEqual(code, 200, body)
            self.assertTrue(started.wait(2))
            self.assertEqual(self.repository.current_revision(self.project, self.run).revision_id, current.revision_id)
            from clipen.editing import EditAgentTools

            tools = EditAgentTools(self.repository, self.project, self.run)
            with self.assertRaises(ProjectError):
                tools.production_call("search_music", {"tags": ["calm"]})
            tools.close_production()
        finally:
            coordinator.close()

    def test_rendering_a_version_again_plays_the_film_it_already_has(self):
        from clipen.editing.production_preview import _event
        from clipen.rendering import PreviewRenderRepository

        class Renderer:
            def render(self, project, timeline, output, cancel, progress):
                output.write_bytes(b"preview")
                progress(1)

        self.f.tools.preview_renderer = Renderer()
        renders = PreviewRenderRepository(self.f.projects)
        with (
            patch("clipen.editing.production_preview.verify_output"),
            patch.object(
                self.f.tools,
                "_production_validate_sequence",
                return_value=type("Result", (), {"payload": {"render_issues": []}})(),
            ),
        ):
            first = self.f.tools.production_call("render_preview", {}).payload["render"]["render_id"]
            for cancel, thread in self.f.tools._preview_jobs.values():
                thread.join(3)
            # A later version's film is the latest, then the person comes back to this version.
            later = renders.create(self.project, "request_" + "9" * 32, "a-later-version")
            _event(
                self.f.tools, "production_preview", {"render_id": later["render_id"], "revision_id": "a-later-version"}
            )
            again = self.f.tools.production_call("render_preview", {}).payload

        self.assertTrue(again["reused"])
        with self.f.projects.connect(self.project) as db:
            latest = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' "
                "ORDER BY sequence DESC LIMIT 1",
                (self.run,),
            ).fetchone()
        self.assertEqual(json.loads(latest["payload_json"])["render_id"], first)

    def test_the_film_exports_at_the_chosen_size_and_quality_beside_the_footage(self):
        from clipen.editing import film_export

        seen = {}

        class Renderer:
            def __init__(self, media, **options):
                seen["options"] = options

            def render(self, project, timeline, output, cancel, progress):
                seen["size"] = (timeline.width, timeline.height)
                output.write_bytes(b"film")
                progress(1)

        offered = film_export.options(self.repository, self.project, self.run)
        # The footage is 640x360: 4K would only enlarge it, so it is not offered.
        self.assertEqual([r["label"] for r in offered["resolutions"]], ["720p", "1080p"])
        # 1080p is offered and chosen first even for smaller footage: it is what most platforms show.
        self.assertEqual(offered["default_resolution"], 1080)
        # Each choice says about how large the file comes out, larger with size and quality.
        sizes = offered["estimated_bytes"]
        self.assertLess(sizes["720"]["high"], sizes["1080"]["high"])
        self.assertLess(sizes["1080"]["standard"], sizes["1080"]["high"])
        self.assertLess(sizes["1080"]["high"], sizes["1080"]["best"])
        with self.assertRaises(ProjectError):
            film_export.start(self.repository, self.project, self.run, 2160, "high")
        with (
            patch("clipen.rendering.FfmpegPreviewRenderer", Renderer),
            patch("clipen.editing.production_preview.check_renderable"),
            patch("clipen.finishing.renderer.verify_output"),
            patch("clipen.editing.resolve_export.reveal") as reveal,
        ):
            film_export.start(self.repository, self.project, self.run, 1080, "best")
            for _ in range(100):
                job = film_export.status(self.project, self.run)
                if job["state"] != "running":
                    break
                threading.Event().wait(0.05)
        self.assertEqual(job["state"], "succeeded", job)
        self.assertEqual(seen["size"], (1920, 1080))
        self.assertEqual(seen["options"]["quality"], "best")
        path = Path(job["path"])
        self.assertEqual(path.parent.name, "Clipen 匯出")
        self.assertTrue(path.name.endswith("1080p.mp4"))
        self.assertEqual(path.read_bytes(), b"film")
        reveal.assert_called_once_with(path)
        self.assertEqual(list((self.f.projects.root / self.project / "exports").iterdir()), [])

    def test_each_finished_version_writes_the_films_style_as_a_template(self):
        import tempfile

        from clipen.editing import style_skill
        from clipen.skills import configure_library
        from clipen.skills.catalog import builtin_skills, design_library, reserved_skill_ids
        from clipen.skills.package import load_package

        plan = self.f.projects.root / self.project / "agent-production" / self.run / "analysis" / "story-plan.json"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(
            json.dumps(
                {
                    "intent": "跟著店主備料",
                    "genre": "人物體驗節目：期待、體驗、反應三段",
                    "style": "深青底板與暖杏線條，安靜淡入",
                    "sections": [{"purpose": "開場的期待", "candidate_ids": [], "treatment": "保留原話"}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.stop()
        summary = state(self.repository, self.project, self.run)["style_skill"]
        self.assertTrue(summary["ready"])
        self.assertFalse(summary["in_library"])
        folder = style_skill.folder(self.repository, self.project)
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## 節奏與畫面", text)
        self.assertIn("用真實對話製作節目", text)
        self.assertIn("## 影片類型\n\n人物體驗節目：期待、體驗、反應三段", text)
        self.assertIn("## 整體風格\n\n深青底板與暖杏線條，安靜淡入", text)
        self.assertIn("1. 開場的期待\n   - 處理方式：保留原話", text)
        _, skills = builtin_skills()
        package = load_package(folder, {**design_library(), "extends": tuple(skills)}, reserved_skill_ids(skills))
        self.assertEqual(package.binding["extends"], "clipen-basic")
        self.assertTrue(package.skill_id.startswith("style-"))
        # Reading the page again for the same version leaves the files as they are.
        written = (folder / "SKILL.md").stat().st_mtime_ns
        state(self.repository, self.project, self.run)
        self.assertEqual((folder / "SKILL.md").stat().st_mtime_ns, written)

        with tempfile.TemporaryDirectory() as temporary:
            library = configure_library(Path(temporary) / "skills")
            try:
                added = style_skill.add_to_library(self.repository, self.project, self.run)
                self.assertEqual(library.load(added["skill_id"]).name, package.name)
                self.assertTrue(state(self.repository, self.project, self.run)["style_skill"]["in_library"])
                beside = style_skill.export_beside(self.repository, self.project, self.run, Path(temporary), "片名")
                self.assertEqual(beside.name, "片名 剪輯風格")
                self.assertFalse((beside / ".revision").exists())
                self.assertEqual(
                    load_package(beside, {**design_library(), "extends": tuple(skills)}).skill_id, package.skill_id
                )
            finally:
                configure_library(Path(tempfile.mkdtemp()))

    def test_an_exported_design_lists_what_a_new_film_fills_in(self):
        from clipen.editing import style_skill

        html = (
            "<style>:root{--clipen-主色:#ff6a3d;--clipen-字色: #fff}</style>"
            '<h1 data-clipen-text="title" data-clipen-label="主標">東京</h1><p data-clipen-text="sub">第一天</p>'
        )
        _, text = style_skill._design_file(1, "片頭", html, None, 2.5)
        self.assertIn("- 原片中出現約 2.5 秒。", text)
        self.assertIn("- 要換的文字：`title`（主標）、`sub`。", text)
        self.assertIn("`--clipen-主色: #ff6a3d`", text)
        self.assertIn("add_custom_component", text)

    def test_a_film_made_in_english_writes_its_style_in_english(self):
        from unittest import mock

        from clipen.editing import style_skill
        from clipen.i18n import current

        session = self.repository.production_session

        def english(project_id, run_id):
            found = session(project_id, run_id)
            found["intent"]["language"] = "en"
            return found

        self.stop()
        with mock.patch.object(self.repository, "production_session", english):
            _, files = style_skill.build(self.repository, self.project, self.run)
        text = files["SKILL.md"]
        self.assertIn("## Pacing and picture", text)
        self.assertIn("editing style", text)
        self.assertNotIn("節奏與畫面", text)
        # The film's language is used only while writing; the caller's language is left as it was.
        self.assertEqual(current(), "zh-TW")
        _, chinese = style_skill.build(self.repository, self.project, self.run)
        self.assertIn("## 節奏與畫面", chinese["SKILL.md"])

    def test_second_ai_round_can_render_after_preview_budget_is_renewed(self):
        from clipen.rendering import PreviewRenderRepository

        class Renderer:
            def render(self, project, timeline, output, cancel, progress):
                output.write_bytes(b"preview")
                progress(1)

        self.f.tools.preview_renderer = Renderer()

        def render():
            result = self.f.tools.production_call("render_preview", {}).payload
            for cancel, thread in self.f.tools._preview_jobs.values():
                thread.join(3)
            self.assertEqual(
                PreviewRenderRepository(self.f.projects).get(self.project, result["render"]["render_id"])["state"],
                "succeeded",
            )
            return result["render"]["render_id"]

        with (
            patch("clipen.editing.production_preview.verify_output"),
            patch.object(
                self.f.tools,
                "_production_validate_sequence",
                return_value=type("Result", (), {"payload": {"render_issues": []}})(),
            ),
        ):
            first = render()
            self.stop()
            revision = self.repository.current_revision(self.project, self.run)
            self.repository.request_refinement(
                self.project, self.run, "second-render-round", revision.revision_id, "只降低原音"
            )
            self.repository.activate(self.project, self.run)
            self.f.call("set_source_audio", item_id="agent-video-0001", mode="mute", gain_db=0, summary="第二輪修改")
            second = render()
            self.assertNotEqual(first, second)
            self.assertEqual(self.repository.get(self.project, self.run).preview_renders, 1)

    def test_the_first_cut_is_rendered_for_the_person_without_using_the_ais_previews(self):
        from clipen.editing.agent_tools import EditAgentTools
        from clipen.editing.coordinator import EditAgentCoordinator
        from clipen.editing.production_preview import first_cut_preview
        from clipen.rendering import PreviewRenderRepository

        class Renderer:
            def __init__(self, *args, **kwargs):
                pass

            def render(self, project, timeline, output, cancel, progress):
                output.write_bytes(b"preview")
                progress(1)

        clean = type("Result", (), {"payload": {"render_issues": []}})()
        before = self.repository.get(self.project, self.run)
        with (
            patch("clipen.editing.production_preview.verify_output"),
            patch("clipen.editing.production_preview.FfmpegPreviewRenderer", Renderer),
            patch.object(EditAgentTools, "_production_validate_sequence", return_value=clean),
        ):
            result = first_cut_preview(self.repository, self.project, self.run)
            render_id = result.payload["render"]["render_id"]
            deadline = threading.Event()
            store = PreviewRenderRepository(self.f.projects)
            for _ in range(60):
                if store.get(self.project, render_id)["state"] == "succeeded":
                    break
                deadline.wait(0.05)
            self.assertEqual(store.get(self.project, render_id)["state"], "succeeded")
        # The AI keeps every one of its own previews, and the run carries on.
        after = self.repository.get(self.project, self.run)
        self.assertEqual(after.preview_renders, before.preview_renders)
        self.assertEqual(after.state, "running")
        draft = EditAgentCoordinator(self.repository, self.f.root).status(self.project)["production"]["draft_preview"]
        self.assertEqual(draft["render_id"], render_id)
        self.assertTrue(draft["first_cut"])

    def test_films_the_person_watches_are_rendered_sharp_and_the_ais_working_previews_are_not(self):
        from dataclasses import replace

        from clipen.editing.production_preview import person_size
        from clipen.editing.workbench import tools_for

        portrait = replace(self.repository.current_revision(self.project, self.run).timeline, width=720, height=1280)
        person = tools_for(self.repository, self.project, self.run)
        with patch("clipen.editing.film_export._footage_short_side", return_value=2160):
            self.assertEqual(person_size(person, portrait), [1080, 1920])
            # The AI checks its own work at the edit's size, which is quicker to render.
            self.assertIsNone(person_size(self.f.tools, portrait))
            # Already that sharp: nothing to change.
            self.assertIsNone(person_size(person, replace(portrait, width=1080, height=1920)))
        # Footage smaller than 1080 gains nothing from it.
        with patch("clipen.editing.film_export._footage_short_side", return_value=720):
            self.assertIsNone(person_size(person, portrait))

    def test_a_first_cut_that_cannot_render_is_left_to_the_ai(self):
        from clipen.editing.agent_tools import EditAgentTools
        from clipen.editing.production_preview import first_cut_preview

        broken = type("Result", (), {"payload": {"render_issues": [{"code": "gap"}]}})()
        with patch.object(EditAgentTools, "_production_validate_sequence", return_value=broken):
            self.assertIsNone(first_cut_preview(self.repository, self.project, self.run))

    def test_manual_preview_does_not_consume_ai_budget_or_cancel_terminal_run(self):
        self.stop()
        from clipen.editing.coordinator import EditAgentCoordinator

        before = self.repository.get(self.project, self.run)

        class Renderer:
            def render(self, project, timeline, output, cancel, progress):
                progress(0.5)
                self.cancelled = cancel.is_set()
                output.write_bytes(b"preview")
                progress(1)

        renderer = Renderer()
        coordinator = EditAgentCoordinator(self.repository, self.f.root)
        from clipen.editing.workbench import tools_for

        tools = tools_for(self.repository, self.project, self.run)
        tools.preview_renderer = renderer
        coordinator._user_previews[(self.project, self.run)] = tools
        try:
            with (
                patch("clipen.editing.production_preview.verify_output"),
                patch.object(
                    tools,
                    "_production_validate_sequence",
                    return_value=type("Result", (), {"payload": {"render_issues": []}})(),
                ),
            ):
                result = coordinator.workbench_render(self.project, self.run, before.current_revision_id)
                for cancel, thread in tools._preview_jobs.values():
                    thread.join(3)
            from clipen.rendering import PreviewRenderRepository

            self.assertEqual(
                PreviewRenderRepository(self.f.projects).get(self.project, result["render"]["render_id"])["state"],
                "succeeded",
            )
            after = self.repository.get(self.project, self.run)
            self.assertEqual(after.preview_renders, before.preview_renders)
            self.assertEqual(after.state, before.state)
            self.assertFalse(renderer.cancelled)
        finally:
            coordinator.close()
