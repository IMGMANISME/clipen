"""Production tools exercised through real dispatch and real local renders; no AI calls."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
import unittest
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import test_finishing as evidence_fixtures
from production_fixture import ProductionFixture

from clipen.domain import EffectRequest, TextClip, Track, TrackKind
from clipen.editing import EditAgentTools
from clipen.editing.agent_models import ToolResult
from clipen.editing.production_catalog import EXTRA_TOOLS
from clipen.editing.production_media import transcript_cues
from clipen.mcp_editing.server import _TOOLS, EditingMcpServer
from clipen.media import MediaPreview
from clipen.projects import ProjectError
from clipen.providers.codex_editing import _MCP_TOOLS
from clipen.rendering import FfmpegPreviewRenderer


class ProductionToolsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.projects = self.fixture.projects
        self.project = self.fixture.project
        self.run, self.tools = self.fixture.create_tools(calls=120)
        from free_designs import design_captions

        design_captions(self.tools)
        self.candidate = self.fixture.candidate
        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": o, "duration_seconds": 4}
                for o in (0, 0.5, 1, 1.5, 2, 2.5, 3, 4)
            ],
            summary="先建立可看的粗剪",
        )
        timeline = self.tools._timeline()
        self.fixture.repository.save_revision(
            self.project.project_id, self.run.run_id, replace(timeline, width=320, height=180), "使用小尺寸測試畫布"
        )

    def tearDown(self):
        self.tools.close_production()
        self.fixture.tearDown()

    def call(self, name, **args):
        return self.fixture.call(self.tools, name, args)

    @contextmanager
    def without_delivery_issues(self):
        # Production delivery checks (graphics, subtitles, mix) and a new film's measured film checks are covered
        # elsewhere; these tests reach the shot-by-shot review gate behind them, which revisions still use.
        with (
            patch.object(EditAgentTools, "_production_validate_sequence", return_value=ToolResult({"issues": []})),
            patch("clipen.editing.film_checks.film_check_summary", return_value=None),
        ):
            yield

    def test_catalog_capabilities_and_every_tool_is_registered_with_provider(self):
        names = {t["name"] for t in _TOOLS}
        self.assertEqual(names, set(_MCP_TOOLS))
        for tool in EXTRA_TOOLS:
            self.assertTrue(callable(getattr(self.tools, "_production_" + tool["name"])))
        result = self.call("list_editing_tools")
        self.assertEqual(result.payload["decision_owner"], "LLM")
        self.assertIn("automatic_object_tracking", result.payload["unsupported"])
        self.assertNotIn("tools", result.payload)
        self.assertNotIn(str(self.projects.root), json.dumps(result.payload))
        paged = self.call("search_media", query="", limit=1, offset=1)
        self.assertEqual(paged.payload["returned"], 0)
        # A page size above the bound reads the bound instead of failing the call.
        self.assertEqual(self.call("search_media", query="", limit=500).payload["returned"], 1)

    def test_agent_can_revisit_the_full_source_beyond_its_registered_ranges(self):
        listed = self.call("list_source_media", limit=1).payload["sources"]
        self.assertEqual(len(listed), 1)
        wide = self.call("list_source_media", limit=200).payload
        self.assertEqual(wide["trimmed_to_bounds"], {"limit": {"asked": 200, "used": 50}})
        self.assertEqual(len(wide["sources"]), wide["total"])
        self.assertNotIn(self.fixture.temporary.name, json.dumps(listed))
        version = listed[0]["version_id"]
        registered = self.call(
            "register_source_range",
            ranges=[
                {
                    "version_id": version,
                    "stream_index": 0,
                    "start_offset_seconds": 0.25,
                    "duration_seconds": 8,
                    "description": "LLM 重新檢視的原片範圍",
                },
                {
                    "version_id": version,
                    "stream_index": 0,
                    "start_offset_seconds": 1,
                    "duration_seconds": 2,
                    "description": "同一次篩選的另一段",
                },
            ],
        ).payload
        candidate = registered["candidates"][0]
        identifier = candidate["candidate"]["candidate_id"]
        self.assertEqual(candidate["source"]["start_pts"], "22500")
        self.assertEqual(len(registered["candidates"]), 2)
        self.assertEqual(registered["authority"], "model_authored_observation")
        with self.assertRaisesRegex(ProjectError, "第 2 個範圍"):
            self.call(
                "register_source_range",
                ranges=[
                    {
                        "version_id": version,
                        "stream_index": 0,
                        "start_offset_seconds": 2,
                        "duration_seconds": 1,
                        "description": "可用",
                    },
                    {
                        "version_id": version,
                        "stream_index": 0,
                        "start_offset_seconds": 9,
                        "duration_seconds": 8,
                        "description": "超出來源",
                    },
                ],
            )
        self.call(
            "record_story_plan",
            intent="讓事件順序更清楚",
            sections=[
                {
                    "purpose": "從抵達到探索",
                    "candidate_ids": [identifier],
                    "treatment": "使用原音帶出現場感",
                    "seconds": 60,
                    "visual_moment": "推門時門框變成轉場",
                }
            ],
            ending="回頭看門口的定格",
            uncertainties=["尚未檢視完整動作"],
            moments=[{"moment": "抵達時推門進場", "idea": "門框變成轉場", "reason": "讓觀眾感覺跟著走進去"}],
        )
        planned = self.call("read_story_plan").payload
        self.assertEqual(planned["story_plan"]["authority"], "model_authored")
        # The cut turn reads what screening wrote about each planned shot instead of looking again.
        self.assertEqual([c["candidate_id"] for c in planned["candidates"]], [identifier])
        self.assertIn("LLM 重新檢視的原片範圍", planned["candidates"][0]["evidence_summary"])
        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": identifier, "start_offset_seconds": n * 0.25, "duration_seconds": 4} for n in range(8)
            ],
            summary="使用新登記的範圍重剪",
        )
        self.assertTrue(all(i.source.span.version_id == listed[0]["version_id"] for i in self.tools._video().items))
        source = {
            "version_id": listed[0]["version_id"],
            "stream_index": 0,
            "start_pts": "0",
            "end_pts": "900000",
            "time_base": {"num": 1, "den": 90000},
        }
        self.call("replace_clip_source", item_id="agent-video-0001", source=source, summary="擴回十秒完整來源")
        self.assertEqual(self.tools._video().items[0].source.span.start_pts, "0")
        self.assertEqual(self.tools._video().items[0].duration_frames, 300)
        with self.assertRaises(ProjectError):
            self.call(
                "replace_clip_source",
                item_id="agent-video-0001",
                source={**source, "end_pts": "999999999"},
                summary="不能越出原片",
            )
        reloaded = EditAgentTools(self.fixture.repository, self.project.project_id, self.run.run_id)
        self.assertEqual(reloaded._candidate(identifier).source.start_pts, "22500")

    def test_mutations_are_real_undoable_and_recut_explicitly_invalidates_timing(self):
        original = self.tools.repository.current_revision(self.project.project_id, self.run.run_id)
        self.call(
            "set_color_grade",
            item_id="agent-video-0001",
            contrast=1.2,
            saturation=0.9,
            brightness=0.02,
            summary="調整開場曝光",
        )
        self.call("set_source_audio", item_id="agent-video-0001", mode="dialogue", gain_db=-3, summary="讓人聲清楚")
        self.call(
            "set_mosaic",
            item_id="agent-video-0001",
            regions=[
                {
                    "start_frame": 0,
                    "duration_frames": 30,
                    "x": 0.1,
                    "y": 0.1,
                    "width": 0.2,
                    "height": 0.2,
                    "block_size": 12,
                }
            ],
            summary="遮住指定區域",
        )
        self.call(
            "set_transition", item_id="agent-video-0002", kind="dip_black", duration_frames=12, summary="切換場景"
        )
        effects = self.tools._video().items[0].effects
        self.assertEqual({e.effect_id for e in effects}, {"video.grade", "audio.source", "video.mosaic"})
        with self.assertRaises(ProjectError):
            self.call(
                "set_mosaic",
                item_id="agent-video-0001",
                regions=[
                    {
                        "start_frame": 0,
                        "duration_frames": 300,
                        "x": 0.9,
                        "y": 0.1,
                        "width": 0.2,
                        "height": 0.2,
                        "block_size": 12,
                    }
                ],
                summary="超界",
            )
        self.call("remove_clip_effect", item_id="agent-video-0001", effect_id="video.mosaic", summary="取消遮罩")
        self.assertNotIn("video.mosaic", {e.effect_id for e in self.tools._video().items[0].effects})
        changed = self.call(
            "trim_clip", item_id="agent-video-0001", start_offset_frames=15, duration_frames=90, summary="移除晃動畫面"
        )
        self.assertEqual(changed.payload["invalidated"], [])
        self.assertEqual({e.effect_id for e in self.tools._video().items[0].effects}, {"video.grade", "audio.source"})
        self.assertEqual(self.tools._timeline().duration_frames, 930)
        self.assertEqual(self.tools._video().items[0].source.span.start_pts, "45000")
        self.call("split_clip", item_id="agent-video-0001", offset_frames=45, summary="拆開兩個動作")
        self.assertEqual(len(self.tools._video().items), 9)
        ids = [i.item_id for i in self.tools._video().items]
        self.call("reorder_clips", item_ids=ids[::-1], summary="重排敘事")
        self.assertEqual(self.tools._video().items[0].item_id, ids[-1])
        self.call(
            "insert_clip",
            candidate_id=self.candidate,
            start_offset_seconds=5,
            duration_seconds=2,
            before_item_id=None,
            summary="補入環境鏡頭",
        )
        self.assertEqual(len(self.tools._video().items), 10)
        self.call("remove_item", item_id=self.tools._video().items[-1].item_id, summary="移除補拍鏡頭")
        self.call("restore_revision", revision_id=original.revision_id, summary="還原粗剪")
        self.assertEqual(self.tools._timeline(), original.timeline)
        history = self.call("get_edit_history").payload
        self.assertTrue(any(e["event_type"] == "tool_failed" for e in history["events"]))
        self.assertEqual(self.call("validate_sequence").payload["render_issues"], [])
        exported = self.call("export_edit").payload
        self.assertEqual(exported["format"], "clipen.native.v1")
        path = (
            self.projects.root
            / self.project.project_id
            / "agent-production"
            / self.run.run_id
            / "exports"
            / (original.revision_id + ".json")
        )
        self.assertEqual(json.loads(path.read_text())["timeline"], original.timeline.to_payload())

    def test_final_fade_has_precise_semantics(self):
        first = self.tools._video().items[0]
        last = self.tools._video().items[-1]
        self.call("set_fade", item_id=last.item_id, fade_in_frames=0, fade_out_frames=24, summary="最後一鏡真正淡出")
        from clipen.rendering.production_effects import transition_filters

        chain = transition_filters(self.tools._video().items[-1], None, self.tools._timeline())
        self.assertIn("fade=t=out:st=3.200000000:d=0.800000000", chain)
        self.assertNotIn("fade=t=in", chain)
        with self.assertRaises(ProjectError):
            self.call(
                "set_fade", item_id=first.item_id, fade_in_frames=100, fade_out_frames=100, summary="不能超出鏡頭"
            )

    def test_review_cannot_clear_known_problems_by_rewording_the_same_revision(self):
        shots = [
            {"item_id": i.item_id, "observation": "需要移除未完成的動作", "decision": "keep"}
            for i in self.tools._video().items
        ]
        status = {"render_coverage_complete": True, "unresolved": [shots[0]["item_id"]]}
        with patch("clipen.editing.production_preview.finish_review_status", return_value=status):
            with self.assertRaises(ProjectError) as error:
                self.call(
                    "review_cut",
                    shots=shots,
                    text_checks=[],
                    story_assessment="只是改評語沒有改影片",
                    audio_limitations="未聆聽",
                    moments=[],
                    memorable="沒有特別的畫面",
                )
        self.assertEqual(error.exception.code, "agent_revision_required")

    def test_review_answers_every_planned_moment_in_order(self):
        identifier = self.candidate
        self.call(
            "record_story_plan",
            intent="讓幾個時刻被記得",
            sections=[
                {"purpose": "抵達", "candidate_ids": [identifier], "treatment": "原音", "seconds": 60, "visual_moment": "塔外接塔內"}
            ],
            ending="她轉頭的定格",
            uncertainties=[],
            cut_comparison={"constraint": "這個測試只提供一段抵達素材和指定起點"},
            moments=[
                {"moment": "塔外接塔內", "idea": "外景的塔縮小飛進窗外", "reason": "從外面走進了塔裡"},
                {"moment": "她轉頭的那一拍", "idea": "吐槽字打在轉頭那格", "reason": "讓反應更好笑"},
            ],
        )
        shots = [{"item_id": i.item_id, "observation": "看過", "decision": "keep"} for i in self.tools._video().items]
        review = {
            "shots": shots,
            "text_checks": [],
            "story_assessment": "測試",
            "audio_limitations": "未聆聽",
            "whole_cut": {
                "opening": "由入口建立地點",
                "development": "保留進門動作",
                "ending": "在反應鏡頭收尾",
                "effects": "有一段換景動畫，位於入口；另有一處文字未與反應對齊",
                "gaps": "進門前沒有畫面效果，留給入口建立地點",
            },
        }
        status = {"render_coverage_complete": True, "unresolved": []}
        with (
            patch("clipen.editing.production_preview.finish_review_status", return_value=status),
            patch("clipen.editing.source_survey.missing_sources", return_value=[]),
        ):
            with self.assertRaises(ProjectError) as error:
                self.call(
                    "review_cut",
                    **review,
                    moments=[{"plan_index": 0, "delivered": True, "observation": "塔飛進窗外"}],
                    memorable="塔飛進窗外",
                )
            self.assertEqual(error.exception.code, "agent_review_incomplete")
            result = self.call(
                "review_cut",
                **review,
                moments=[
                    {"plan_index": 0, "delivered": True, "observation": "塔飛進窗外"},
                    {"plan_index": 1, "delivered": False, "observation": "字比轉頭晚了半秒"},
                ],
                memorable="塔飛進窗外",
            )
        self.assertEqual(
            result.payload["moments_not_delivered"],
            [
                {
                    "moment": "她轉頭的那一拍",
                    "idea": "吐槽字打在轉頭那格",
                    "reason": "讓反應更好笑",
                    "observation": "字比轉頭晚了半秒",
                }
            ],
        )

    def test_only_changed_shots_need_new_stills_after_an_accepted_review(self):
        from clipen.editing.editorial_review import carried_reviews, coverage_targets
        from clipen.editing.production_preview import _event, finish_review_status, render_recipe_id

        recipe = render_recipe_id()
        first = self.fixture.repository.current_revision(self.project.project_id, self.run.run_id)
        clips = list(self.tools._video().items)
        _event(
            self.tools,
            "editorial_review",
            {
                "revision_id": first.revision_id,
                "recipe_id": recipe,
                "authority": "model_authored",
                "shots": [
                    {"item_id": c.item_id, "observation": "ok", "decision": "revise" if c is clips[-1] else "keep"}
                    for c in clips
                ],
                "text_checks": [],
            },
        )
        # Shorten the second shot: every later shot moves, but only the trimmed one changed on screen.
        self.call(
            "trim_clip",
            item_id=clips[1].item_id,
            start_offset_frames=0,
            duration_frames=clips[1].duration_frames - 6,
            summary="縮短第二鏡",
        )
        second = self.fixture.repository.current_revision(self.project.project_id, self.run.run_id)
        carried, _ = carried_reviews(self.tools, second, recipe)
        self.assertNotIn(clips[1].item_id, carried)
        # A shot left as "revise" is never carried, even when unchanged.
        self.assertNotIn(clips[-1].item_id, carried)
        self.assertEqual(set(carried), {c.item_id for c in clips} - {clips[1].item_id, clips[-1].item_id})
        status = finish_review_status(self.tools)
        self.assertEqual(set(status["missing_shots"]), {clips[1].item_id, clips[-1].item_id})
        self.assertEqual(
            set(status["carried_shots"]) | set(status["missing_shots"]), set(coverage_targets(second.timeline))
        )

    def test_a_revision_looks_again_only_at_what_changed_since_the_version_the_person_watched(self):
        from clipen.editing.editorial_review import carried_reviews
        from clipen.editing.production_preview import _event, render_recipe_id

        watched = self.fixture.repository.current_revision(self.project.project_id, self.run.run_id)
        clips = list(self.tools._video().items)
        # The person watched this version, delivered on measured checks with no shot-by-shot review, and asked for a change.
        _event(self.tools, "refinement_requested", {"base_revision_id": watched.revision_id, "instruction": "改第二鏡"})
        self.call(
            "trim_clip",
            item_id=clips[1].item_id,
            start_offset_frames=0,
            duration_frames=clips[1].duration_frames - 6,
            summary="縮短第二鏡",
        )
        revised = self.fixture.repository.current_revision(self.project.project_id, self.run.run_id)
        carried, _ = carried_reviews(self.tools, revised, render_recipe_id())
        self.assertEqual(set(carried), {c.item_id for c in clips} - {clips[1].item_id})

    def test_previews_left_running_by_an_ended_attempt_are_cleared(self):
        from clipen.rendering import PreviewRenderRepository

        store = PreviewRenderRepository(self.projects)
        revision = self.fixture.repository.current_revision(self.project.project_id, self.run.run_id)
        stuck = store.create(
            self.project.project_id,
            "agent-preview-" + self.run.run_id + "-" + revision.revision_id + "-1",
            revision.revision_id,
        )
        store.mark_running(self.project.project_id, stuck["render_id"])
        with self.assertRaises(ProjectError) as busy:
            self.call("render_preview")
        # The busy error names the render so the AI can wait for it or cancel it.
        self.assertIn(stuck["render_id"], busy.exception.message)
        other = store.create(
            self.project.project_id, "agent-preview-editrun_" + "f" * 32 + "-x-1", revision.revision_id
        )
        self.assertEqual(store.interrupt_attempt_renders(self.project.project_id, self.run.run_id), 1)
        self.assertEqual(store.get(self.project.project_id, stuck["render_id"])["state"], "interrupted")
        self.assertEqual(store.get(self.project.project_id, other["render_id"])["state"], "queued")

    def test_the_timeline_reads_as_rows_with_shared_grades_written_once(self):
        from clipen.editing.agent_tools import _as_table

        grade = {"contrast": 1.03, "saturation": 1.02}
        shot = {
            "kind": "media",
            "item_id": "a",
            "start_frame": 0,
            "duration_frames": 30,
            "source": {"version_id": "av_1", "stream_index": 0, "start_seconds": 1.0, "end_seconds": 2.0},
            "effects": {"video.grade": grade, "video.reframe": {"x": 0.2, "y": 0.5}},
        }
        other = {**shot, "item_id": "b", "start_frame": 30, "effects": {"video.grade": dict(grade)}}
        title = {"kind": "text", "item_id": "t", "start_frame": 5, "duration_frames": 20, "text": "片名"}
        table = _as_table(
            {
                "duration_frames": 60,
                "tracks": [
                    {"track_id": "v", "kind": "video", "items": [shot, other]},
                    {"track_id": "x", "kind": "title", "items": [title]},
                ],
            }
        )
        video, titles = table["tracks"]
        rows = [dict(zip(video["columns"], row)) for row in video["rows"]]
        self.assertEqual(table["grades"], {"g1": grade})
        self.assertEqual([row["effects"]["video.grade"] for row in rows], ["g1", "g1"])
        self.assertEqual(rows[0]["effects"]["video.reframe"], {"x": 0.2, "y": 0.5})
        self.assertEqual((rows[1]["version_id"], rows[1]["start_seconds"], rows[1]["end_seconds"]), ("av_1", 1.0, 2.0))
        self.assertEqual(video["item_kind"], "media")
        self.assertEqual(dict(zip(titles["columns"], titles["rows"][0]))["text"], "片名")
        self.assertEqual(table["duration_frames"], 60)

    def test_long_timelines_and_history_are_read_in_parts(self):
        full = self.call("inspect_sequence").payload
        self.assertIn("tracks", full["timeline"])
        # Read in brief, one row per item: the source range in seconds and effects by id.
        track = full["timeline"]["tracks"][0]
        shot = dict(zip(track["columns"], track["rows"][0]))
        self.assertLessEqual({"item_id", "version_id", "start_seconds", "end_seconds", "effects"}, set(shot))
        self.assertNotIn("time_base", track["columns"])
        self.assertIsInstance(shot["effects"], dict)
        video = self.call("inspect_sequence", track="video", from_seconds=0, to_seconds=1).payload
        self.assertEqual([t["kind"] for t in video["timeline"]["tracks"]], ["video"])
        start = video["timeline"]["tracks"][0]["columns"].index("start_frame")
        self.assertTrue(all(row[start] < 30 for row in video["timeline"]["tracks"][0]["rows"]))
        with patch.object(type(self.tools), "_SEQUENCE_CHARACTERS", 500):
            outline = self.call("inspect_sequence").payload
        self.assertNotIn("tracks", outline["timeline"])
        self.assertIn("read_in_parts", outline)
        self.assertEqual(
            sum(t["item_count"] for t in outline["outline"]), sum(len(t["rows"]) for t in full["timeline"]["tracks"])
        )
        for _ in range(5):
            self.call("list_editing_tools")
        first = self.call("get_edit_history", limit=3).payload
        self.assertEqual(len(first["events"]), 3)
        self.assertIsNotNone(first["next_before_sequence"])
        older = self.call("get_edit_history", limit=3, before_sequence=first["next_before_sequence"]).payload
        self.assertLess(older["events"][0]["sequence"], first["events"][-1]["sequence"])

    def test_background_and_foreground_events_cannot_allocate_the_same_sequence(self):
        from concurrent.futures import ThreadPoolExecutor

        from clipen.projects.storage import utc_now

        barrier = threading.Barrier(4)

        def writer(n):
            with self.projects.connect(self.project.project_id) as db:
                barrier.wait()
                for value in range(15):
                    self.fixture.repository._append_event(
                        db, self.run.run_id, "concurrent-test", {"writer": n, "value": value}, utc_now()
                    )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(writer, range(4)))
        with self.projects.connect(self.project.project_id) as db:
            rows = db.execute(
                "SELECT sequence FROM edit_agent_events WHERE run_id=? AND event_type='concurrent-test' ORDER BY sequence",
                (self.run.run_id,),
            ).fetchall()
        self.assertEqual(len(rows), 60)
        self.assertEqual([r["sequence"] for r in rows], list(range(rows[0]["sequence"], rows[0]["sequence"] + 60)))

    def test_subtitles_are_grounded_in_source_speech(self):
        cue = {"cue_id": "real-cue", "start_frame": 30, "duration_frames": 45, "text": "我們抵達臺北了"}
        with patch("clipen.editing.production_media.transcript_cues", return_value=([cue], [])):
            with self.assertRaises(ProjectError):
                self.call(
                    "replace_subtitles", captions=[{"cue_id": "invented", "text": "假的口語"}], summary="不應通過"
                )
            self.call(
                "replace_subtitles",
                captions=[{"cue_id": "real-cue", "text": "我們抵達臺北了"}],
                summary="加入真實口語字幕",
            )
        subtitle = next(t for t in self.tools._timeline().tracks if t.track_id == "agent-subtitles")
        self.assertEqual("".join(item.text for item in subtitle.items), "我們抵達臺北了")

    def test_malformed_arguments_and_foreign_previews_do_not_mutate_timeline(self):
        original = self.tools._timeline()
        server = EditingMcpServer(self.tools)
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "set_mosaic",
                    "arguments": {"item_id": "agent-video-0001", "regions": "shell", "summary": "錯誤"},
                },
            }
        )
        self.assertTrue(response["result"]["isError"])
        self.assertEqual(self.tools._timeline(), original)
        with self.assertRaises(ProjectError):
            self.call("inspect_preview", render_id="../../outside", offsets_seconds=[0])
        with self.assertRaises(ProjectError):
            self.call("restore_revision", revision_id="foreign", summary="錯誤")
        with self.without_delivery_issues(), self.assertRaises(ProjectError) as error:
            self.call("finish_edit", summary="沒有觀看不能宣稱完成")
        self.assertEqual(error.exception.code, "agent_preview_review_required")

    def test_failed_renders_spend_only_local_preview_budget_and_can_be_retried(self):
        class Failure:
            def render(self, *args):
                raise ProjectError("disk_unavailable", "local failure")

        self.tools.preview_renderer = Failure()
        for count in (1, 2):
            started = self.call("render_preview").payload
            result = self.call("inspect_preview", render_id=started["render"]["render_id"], offsets_seconds=[])
            self.assertEqual(result.payload["render"]["state"], "failed")
            self.assertEqual(result.payload["budget"]["preview_renders"], count)
        with self.assertRaises(ProjectError) as error:
            self.call("render_preview")
        self.assertEqual(error.exception.code, "preview_budget_exhausted")
        self.assertEqual(self.tools.repository.get(self.project.project_id, self.run.run_id).state, "running")

    def test_an_edit_ffmpeg_rejected_is_not_rendered_again_until_it_changes(self):
        from clipen.rendering import PreviewRenderError

        class Rejects:
            def render(self, *args):
                raise PreviewRenderError("ffmpeg_render_failed")

        self.tools.preview_renderer = Rejects()
        started = self.call("render_preview").payload
        self.call("inspect_preview", render_id=started["render"]["render_id"], offsets_seconds=[])
        with self.assertRaises(ProjectError) as error:
            self.call("render_preview")
        self.assertEqual(error.exception.code, "preview_failed_before")
        # Only the first try spent the budget; a changed edit renders again.
        self.assertEqual(self.tools.repository.get(self.project.project_id, self.run.run_id).preview_renders, 1)
        self.call("set_source_audio", item_id="agent-video-0001", mode="mute", gain_db=0, summary="換一個版本")
        self.assertFalse(self.call("render_preview").payload["reused"])

    def test_source_audio_for_many_clips_is_one_revision(self):
        video = [item.item_id for item in self.tools._video().items]
        before = self.tools.repository.current_revision(self.project.project_id, self.run.run_id).revision_id
        self.call("set_source_audio", item_ids=video, mode="mute", gain_db=0, summary="快剪蒙太奇靜音")
        after = self.tools.repository.current_revision(self.project.project_id, self.run.run_id)
        self.assertNotEqual(after.revision_id, before)
        self.assertTrue(
            all(
                any(e.effect_id == "audio.source" and e.parameters["mode"] == "mute" for e in item.effects)
                for item in self.tools._video().items
            )
        )
        for args in ({}, {"item_id": video[0], "item_ids": video}, {"item_ids": ["not-a-clip"]}):
            with self.assertRaises(ProjectError):
                self.call("set_source_audio", mode="mute", gain_db=0, summary="錯誤", **args)

    def test_cancel_preview_does_not_cancel_or_mutate_the_edit(self):
        started_event = threading.Event()

        class Blocking:
            def render(self, project_id, timeline, output, cancel, progress):
                started_event.set()
                cancel.wait(5)
                if cancel.is_set():
                    raise ProjectError("user_cancelled", "cancelled")

        self.tools.preview_renderer = Blocking()
        original = self.tools._timeline()
        started = self.call("render_preview").payload
        self.assertTrue(started_event.wait(1))
        self.call("cancel_preview", render_id=started["render"]["render_id"])
        result = self.call("inspect_preview", render_id=started["render"]["render_id"], offsets_seconds=[])
        self.assertEqual(result.payload["render"]["state"], "cancelled")
        self.assertEqual(self.tools._timeline(), original)

    def test_music_search_sends_only_generic_tags_and_retains_source_license(self):
        candidate = evidence_fixtures.fixture()[1]["assets"][0]
        self.tools._asset_store().add(
            [{**candidate, "asset_id": "older-track", "name": "先前搜尋的舊歌"}],
            {"canonical_path": str(self.projects.root)},
        )

        def prepare(brief, directory, cancel, progress):
            self.assertEqual(brief, {"music_tags": ["ambient", "piano"]})
            directory.mkdir()
            return [candidate], {"canonical_path": str(directory)}

        with patch("clipen.finishing.catalog.PublicMusicCatalog.search_and_prepare", side_effect=prepare):
            result = self.call("search_music", tags=["ambient", "piano"])
        self.assertEqual(result.payload["assets"][0]["provenance"]["license"], "cc0")
        self.assertEqual(len(result.payload["assets"]), 1)
        self.assertEqual(result.payload["other_available_asset_ids"], ["older-track"])
        self.assertNotIn(str(self.projects.root), json.dumps(result.payload))

    def test_native_export_download_requires_session_and_run_owned_revision(self):
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator

        result = self.call("export_edit").payload
        root = Path(self.fixture.temporary.name)
        attempts = root / "attempts"
        attempts.mkdir()
        static = root / "static"
        static.mkdir()
        (static / "index.html").write_text("test")
        coordinator = EditAgentCoordinator(self.fixture.repository, attempts)
        path = coordinator.export_path(self.project.project_id, self.run.run_id, result["export_id"])
        self.assertEqual(json.loads(path.read_text())["format"], "clipen.native.v1")
        with self.assertRaises(ProjectError):
            coordinator.export_path(self.project.project_id, self.run.run_id, "../outside")
        authority = LocalSessionAuthority()
        credentials = authority.connect_local_browser()
        app = create_app(
            ControllerConfig(static),
            provider=ProviderStatus("Codex", ProviderState.READY, "ready"),
            authority=authority,
            edit_agents=coordinator,
        )
        code, _, _ = asyncio.run(request_app(app, "GET", result["download_url"]))
        self.assertEqual(code, 401)
        headers = {"cookie": f"clipen_session_4200={credentials.session_token}"}
        code, _, body = asyncio.run(request_app(app, "GET", result["download_url"], headers=headers))
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["format"], "clipen.native.v1")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_fractional_source_ranges_keep_exact_frames_across_batches(self):
        root = Path(self.fixture.temporary.name)
        source = root / "fractional.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=30000/1001:duration=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=10",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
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

        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": n * 0.13, "duration_seconds": 4.017}
                for n in range(9)
            ],
            summary="29.97fps來源精剪到30fps時間軸，不能逐鏡累積四捨五入誤差",
        )
        timeline = self.tools._timeline()
        output = root / "fractional-output.mp4"
        FfmpegPreviewRenderer(Media()).render(
            self.project.project_id, timeline, output, threading.Event(), lambda _: None
        )
        info = json.loads(
            subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)])
        )
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        self.assertEqual(video["avg_frame_rate"], "30/1", video)
        self.assertEqual(int(video["nb_frames"]), timeline.duration_frames, video)
        from clipen.finishing.renderer import verify_output

        verify_output(output, timeline, threading.Event())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed")
    def test_preview_frame_seek_lands_on_the_requested_frame_through_the_last(self):
        from PIL import Image, ImageStat

        from clipen.editing.production_preview import frame_seek_seconds

        root = Path(self.fixture.temporary.name)
        source = root / "numbered.mp4"
        # Frame n is a flat grey 20n steps above video black, so each decoded frame names itself.
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=64x64:rate=30:duration=0.4,format=yuv444p,geq=lum='16+20*N':cb=128:cr=128",
                "-c:v",
                "libx264",
                "-qp",
                "0",
                str(source),
            ],
            check=True,
        )
        for frame in range(12):
            image = root / f"frame-{frame}.png"
            for offset in (frame / 30, (frame + 0.99) / 30):
                image.unlink(missing_ok=True)
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-ss",
                        str(frame_seek_seconds(offset, 30)),
                        "-i",
                        str(source),
                        "-frames:v",
                        "1",
                        str(image),
                    ],
                    check=True,
                )
                self.assertTrue(image.is_file(), (frame, offset))
                brightness = ImageStat.Stat(Image.open(image).convert("L")).mean[0]
                self.assertAlmostEqual(brightness, 20 * frame * 255 / 219, delta=4, msg=(frame, offset))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_fractional_cuts_show_next_shot_on_its_first_frame(self):
        root = Path(self.fixture.temporary.name)
        source = root / "cut-colors.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=red:size=320x180:rate=30000/1001:duration=4",
                "-f",
                "lavfi",
                "-i",
                "color=blue:size=320x180:rate=30000/1001:duration=4",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(source),
            ],
            check=True,
        )
        projects = self.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (), (0,))

        self.call(
            "replace_sequence",
            clips=[
                {
                    "candidate_id": self.candidate,
                    "start_offset_seconds": 0.015 + 4 * (n % 2),
                    "duration_seconds": 2.97125,
                }
                for n in range(12)
            ],
            reprise_reason="交替色塊驗證分數影格剪點與分批邊界",
            summary="字幕切換時不應仍顯示上一鏡",
        )
        timeline = self.tools._timeline()
        output = root / "cut-colors-output.mp4"
        FfmpegPreviewRenderer(Media()).render(
            self.project.project_id, timeline, output, threading.Event(), lambda _: None
        )
        selection = "+".join(f"eq(n\\,{i.start_frame})" for i in self.tools._video().items)
        frames = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(output),
                "-vf",
                "select=" + selection,
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ]
        )
        size = timeline.width * timeline.height * 3
        self.assertEqual(len(frames), 12 * size)
        for n in range(12):
            red, _, blue = frames[n * size : n * size + 3]
            self.assertGreater(blue if n % 2 else red, 180, f"wrong source at cut {n}")
            self.assertLess(red if n % 2 else blue, 40, f"wrong source at cut {n}")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_real_tools_sample_extract_mix_mosaic_grade_render_inspect_revise_and_finish(self):
        root = Path(self.fixture.temporary.name)
        source = root / "source.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=30:duration=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=10",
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
        self.call(
            "insert_clip",
            candidate_id=self.candidate,
            start_offset_seconds=4,
            duration_seconds=4,
            before_item_id=None,
            summary="檢查分批渲染的剪點",
        )
        ninth = self.tools._video().items[-1].item_id
        self.call("set_transition", item_id=ninth, kind="dip_black", duration_frames=12, summary="跨分批邊界的轉場")
        sampled = self.call("sample_source", samples=[{"candidate_id": self.candidate, "offsets_seconds": [0.5, 2, 5]}])
        # Several frames of one candidate come back as one labelled sheet.
        self.assertEqual(len(sampled.images), 1)
        # Each still carries measured colours and its calmest areas, for placing graphics.
        scene = sampled.payload["samples"][0]["frames"][0]["scene"]
        self.assertTrue(all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in scene["colors"]))
        self.assertEqual(len(scene["calm_areas"]), 3)
        self.assertLessEqual({k for a in scene["calm_areas"] for k in a}, {"area", "detail", "tone", "color"})
        # The cut turn only picks shots: no colour readings, which design needs and cutting does not.
        ids = (self.project.project_id, self.run.run_id)
        self.tools.repository.record_cut_turn_started(*ids)
        cutting = self.call("sample_source", samples=[{"candidate_id": self.candidate, "offsets_seconds": [0.5, 2]}])
        self.assertNotIn("scene", cutting.payload["samples"][0]["frames"][0])
        self.assertIn("scene", cutting.payload)
        self.tools.repository.record_first_cut_turn(*ids)
        # The designers sample after the effect plan is recorded; the plan turn itself does not look.
        self.tools.repository.record_run_event(*ids, "effect_plan_recorded", {"effects": []})
        many = self.call(
            "sample_source",
            samples=[
                {"candidate_id": self.candidate, "offsets_seconds": [0.5 * n for n in range(10)]},
                {"candidate_id": self.candidate, "offsets_seconds": [1, 2, 3, 4, 5, 6]},
            ],
        )
        # Eight from the first candidate, then four more until the call's twelve frames are read.
        self.assertEqual(len(many.images), 2)
        self.assertEqual(sum(len(c["frames"]) for c in many.payload["samples"]), 12)
        self.assertEqual(
            many.payload["not_read"],
            [
                {"candidate_id": self.candidate, "offsets_seconds": [4.0, 4.5]},
                {"candidate_id": self.candidate, "offsets_seconds": [5, 6]},
            ],
        )
        with self.assertRaises(ProjectError):
            self.call("sample_source", samples=[{"candidate_id": self.candidate, "offsets_seconds": [11]}])
        prepared = self.call("extract_audio", candidate_id=self.candidate, start_offset_seconds=1, duration_seconds=2)
        asset = prepared.payload["assets"][0]
        self.assertEqual(asset["provenance"]["license"], "user_source_rights_unknown")
        inspected = self.call("inspect_audio", asset_id=asset["asset_id"])
        self.assertFalse(inspected.payload["heard_by_model"])
        self.assertNotIn(str(root), json.dumps(inspected.payload))
        # A track stored when only the start of it was analysed is measured again in full.
        store = self.tools._asset_store()
        records = store.records()
        records[0]["asset"].update(analyzed_seconds=0.5, beats_seconds=[])
        store.manifest.write_text(json.dumps(records))
        remeasured = self.call("inspect_audio", asset_id=asset["asset_id"]).payload["asset"]
        self.assertAlmostEqual(remeasured["analyzed_seconds"], 2, delta=0.1)
        self.assertAlmostEqual(store.records()[0]["asset"]["analyzed_seconds"], 2, delta=0.1)
        # A track measured before off-beats existed is measured again so they can be read.
        records = store.records()
        records[0]["asset"].pop("offbeats_seconds")
        store.manifest.write_text(json.dumps(records))
        remeasured = self.call("inspect_audio", asset_id=asset["asset_id"]).payload["asset"]
        self.assertIn("offbeats_seconds", remeasured)
        # A track measured before the song's sections existed is measured again too.
        records = store.records()
        records[0]["asset"].pop("sections")
        store.manifest.write_text(json.dumps(records))
        self.assertIn("sections", self.call("inspect_audio", asset_id=asset["asset_id"]).payload["asset"])
        self.call(
            "set_mosaic",
            item_id="agent-video-0001",
            regions=[
                {
                    "start_frame": 0,
                    "duration_frames": 120,
                    "x": 0.1,
                    "y": 0.1,
                    "width": 0.5,
                    "height": 0.6,
                    "block_size": 24,
                }
            ],
            summary="對測試圖案加上馬賽克",
        )
        self.call(
            "set_color_grade",
            item_id="agent-video-0001",
            contrast=1.1,
            saturation=0.8,
            brightness=0.01,
            summary="測試顏色",
        )
        self.call("set_source_audio", item_id="agent-video-0001", mode="mute", gain_db=0, summary="測試靜音")
        self.call(
            "set_transition", item_id="agent-video-0002", kind="dip_white", duration_frames=12, summary="測試轉場"
        )
        self.call(
            "place_audio",
            item_id="agent-video-0001",
            layer_id="ambient-one",
            asset_id=asset["asset_id"],
            start_frame=0,
            duration_frames=60,
            source_offset_seconds=0,
            gain_db=-6,
            duck=True,
            fade_seconds=0.1,
            summary="局部混入環境聲",
        )
        self.assertEqual(len(self.call("list_audio_assets").payload["assets"]), 1)
        reviewed_id = self.tools.repository.current_revision(self.project.project_id, self.run.run_id).revision_id
        started = self.call("render_preview").payload
        self.assertEqual(self.call("render_preview").payload["render"]["render_id"], started["render"]["render_id"])
        # One call waits for the render to finish: the AI never has to ask again and again.
        result = self.call(
            "inspect_preview", render_id=started["render"]["render_id"], offsets_seconds=[1, 4.1, 31.98, 32.02]
        )
        self.assertEqual(result.payload["render"]["state"], "succeeded", result.payload)
        self.assertEqual(len(result.images), 4)
        self.assertFalse(result.payload["stale"])
        exported = self.call("export_edit").payload
        self.assertEqual(len(exported["credits"]), 1)
        # The masked area must contain blockwise-constant pixels, not just a black rectangle.
        from PIL import Image, ImageStat

        image = Image.open(result.images[0]).convert("RGB")
        for frame in result.images[-2:]:
            self.assertLess(sum(ImageStat.Stat(Image.open(frame).convert("RGB")).mean) / 3, 60)
        region = image.crop((80, 50, 250, 150))
        self.assertGreater(sum(ImageStat.Stat(region).var), 100)
        self.call("remove_audio", layer_id="ambient-one", summary="移除聲音作為第二版")
        stale = self.call("inspect_preview", render_id=started["render"]["render_id"], offsets_seconds=[]).payload
        self.assertTrue(stale["stale"])
        with self.without_delivery_issues(), self.assertRaises(ProjectError) as error:
            self.call("finish_edit", summary="舊預覽不算目前版本")
        self.assertEqual(error.exception.code, "agent_preview_review_required")
        self.call("restore_revision", revision_id=reviewed_id, summary="選回已檢視版本")
        # Sparse output samples cannot certify an entire cut. Cover every shot,
        # then record concrete revision-bound findings before finishing.
        with self.without_delivery_issues(), self.assertRaises(ProjectError):
            self.call("finish_edit", summary="只看幾張圖還不能完成")
        # Contact sheets cover every required still in a few calls.
        from clipen.editing.production_preview import finish_review_status

        page, sheets = 0, []
        while page is not None:
            sheet = self.call("inspect_preview", render_id=started["render"]["render_id"], coverage_page=page)
            self.assertEqual(len(sheet.images), 1)
            sheets.append(sheet.payload)
            page = sheet.payload["next_page"]
        self.assertEqual(len(sheets), sheets[0]["pages"])
        self.assertTrue(finish_review_status(self.tools)["render_coverage_complete"])
        ids = [i.item_id for i in self.tools._video().items]
        for n in range(0, len(ids), 3):
            seen = self.call("inspect_cut", item_ids=ids[n : n + 3], render_id=started["render"]["render_id"])
            # Each shot after the first opens with one sheet of its cut, in place of the lone start still.
            self.assertEqual(len(seen.images), sum(s["image_count"] for s in seen.payload["shots"]))
            for shot in seen.payload["shots"]:
                self.assertEqual("cut_in" in shot, shot["item_id"] != ids[0])
                # Placement is read on the film's own frame, not the uncropped source.
                self.assertTrue(all("scene" in sample for sample in shot["samples"]))
        first, second = seen.payload["shots"][0], self.call("inspect_cut", item_ids=ids[1:2])
        self.assertEqual(first["cut_in"]["timeline_seconds"][2], self.tools._item(first["item_id"]).start_frame / 30)
        with Image.open(second.images[0]) as sheet, Image.open(second.images[1]) as frame:
            self.assertEqual(sheet.size, (2 * frame.width + 4, 2 * frame.height + 12))
        self.assertEqual(second.payload["shots"][0]["cut_in"]["from_item_id"], ids[0])
        self.assertEqual(len(second.images), 3)
        shots = [
            {"item_id": i, "observation": "測試圖案在三個時間點皆可見，轉場前後位置正確", "decision": "keep"}
            for i in ids
        ]
        review = {
            "shots": shots,
            "text_checks": [],
            "story_assessment": "技術測試素材連續排列，沒有敘事品質判定",
            "audio_limitations": "沒有聽音訊，只驗證本機混音",
            "moments": [],
            "memorable": "測試圖案，沒有要記得的畫面",
        }
        with self.assertRaises(ProjectError) as error:
            self.call(
                "review_cut",
                **review,
                whole_cut={
                    "opening": "看到測試圖案",
                    "development": "中段留足檢查時間",
                    "ending": "末鏡完成淡出",
                    "effects": "僅有片尾淡出，測試素材保留原樣",
                    "gaps": "整段沒有畫面效果，技術測試素材不需要設計",
                },
            )
        self.assertEqual(error.exception.code, "agent_review_incomplete")
        self.assertIn("cut_comparison", str(error.exception))
        plan = {
            "intent": "用測試圖案檢查剪點",
            "sections": [
                {
                    "purpose": "檢查連續畫面",
                    "candidate_ids": [self.candidate],
                    "treatment": "比較開場",
                    "seconds": 60,
                    "visual_moment": "圖案全貌的片名",
                }
            ],
            "ending": "回到圖案全貌",
            "uncertainties": [],
            "moments": [],
        }
        comparison = {
            "options": [
                {"opening": "先看圖案全貌", "development": "再逐段對照", "candidate_ids": [self.candidate]},
                {"opening": "先讓下一個剪點入場", "development": "回看前後差異", "candidate_ids": [self.candidate]},
            ],
            "selected": 0,
            "reason": "先建立圖案基準，觀眾才有辦法判斷後續差異",
        }
        self.call("record_story_plan", **plan, cut_comparison=comparison)
        updated = self.call("record_story_plan", **{**plan, "intent": "從全貌開始檢查剪點"})
        self.assertEqual(updated.payload["story_plan"]["cut_comparison"], comparison)
        with self.assertRaises(ProjectError) as error:
            self.call("review_cut", **review)
        self.assertEqual(error.exception.code, "agent_review_incomplete")
        self.assertIn("whole_cut", str(error.exception))
        whole_cut = {"opening": "看到測試圖案", "development": "中段留足檢查畫面的時間", "ending": "末鏡完成淡出"}
        with self.assertRaises(ProjectError):
            self.call("review_cut", **review, whole_cut=whole_cut)
        whole_cut["effects"] = "僅有片尾淡出，測試素材保留原樣"
        with self.assertRaises(ProjectError):
            self.call("review_cut", **review, whole_cut=whole_cut)
        whole_cut["gaps"] = "整段沒有畫面效果，技術測試素材不需要設計"
        with self.assertRaises(ProjectError) as error:
            self.call("review_cut", **review, whole_cut=whole_cut)
        self.assertIn("survey_source_media", str(error.exception))
        survey = self.call("survey_source_media")
        self.assertEqual(survey.payload["total"], 1)
        self.assertIsNone(survey.payload["next_offset"])
        # Without a source card yet, three frames come straight from the original.
        self.assertEqual(survey.payload["sources"][0]["frames"], 3)
        with Image.open(survey.images[0]) as sheet:
            self.assertEqual(sheet.size, (960, 90))
        reviewed = self.call("review_cut", **review, whole_cut=whole_cut)
        self.assertEqual(reviewed.payload["assessment"]["whole_cut"], whole_cut)
        timing = reviewed.payload["assessment"]["graphics_timing"]
        self.assertEqual(timing["count"], 0)
        self.assertEqual(timing["longest_gaps"][0]["start_seconds"], 0)
        self.assertEqual(timing["longest_gaps"][0]["seconds"], timing["film_seconds"])
        with self.without_delivery_issues():
            finished = self.call(
                "finish_edit", summary="已檢視的版本", changes=[{"what": "檢查分批渲染與效果", "why": "技術測試"}]
            )
        self.assertEqual(finished.payload["state"], "succeeded")
        self.assertEqual(finished.payload["budget"]["preview_renders"], 1)
        self.assertEqual(finished.payload["export"]["revision_id"], finished.payload["final_revision_id"])
        exported = (
            self.projects.root
            / self.project.project_id
            / "agent-production"
            / self.run.run_id
            / "exports"
            / (finished.payload["final_revision_id"] + ".json")
        )
        self.assertEqual(json.loads(exported.read_text())["timeline"], self.tools._timeline().to_payload())
        # Dense subtitle tracks use one event stream rather than 33 live image inputs.
        from clipen.finishing.renderer import verify_output

        current = self.tools._timeline()
        clip = self.tools._video().items[0]
        dense = replace(
            current,
            duration_frames=120,
            tracks=(
                Track("video", TrackKind.VIDEO, (clip,)),
                Track(
                    "captions",
                    TrackKind.TITLE,
                    tuple(TextClip("cap-" + str(n), n * 3, 2, "字" + str(n), "title.caption") for n in range(33)),
                ),
            ),
        )
        dense_output = root / "dense.mp4"
        reported = []
        self.tools.preview_renderer.render(
            self.project.project_id, dense, dense_output, threading.Event(), reported.append
        )
        verify_output(dense_output, dense, threading.Event())
        # Drawing titles reports progress past the 82% media stage instead of sitting still until done.
        self.assertTrue(any(0.82 < value < 1 for value in reported))
        self.assertEqual(reported[-1], 1.0)
        self.assertEqual(reported, sorted(reported))


class ProductionTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.fixture = evidence_fixtures.FinishingEvidenceMappingTests()
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def test_remap_review_and_partial_speech_are_respected(self):
        f = self.fixture
        cues, limits = transcript_cues(f.projects, f.timeline.project_id, f.timeline)
        self.assertEqual(len(cues), 8)
        self.assertEqual(cues[0]["start_frame"], 15)
        self.assertEqual(cues[0]["text"], "我們抵達臺北了")
        f.db.execute("UPDATE transcript_segments SET end_pts='400000'")
        cues, limits = transcript_cues(f.projects, f.timeline.project_id, f.timeline)
        self.assertFalse(cues)
        self.assertEqual(limits[0]["reason"], "partial_utterance")
        self.assertEqual(limits[0]["text"], "我們抵達臺北了")
        self.assertIn("complete_source_span", limits[0])
        # A fast-cut montage hands the slice to music: muted camera sound needs no caption.
        muted = replace(
            f.timeline,
            tracks=tuple(
                replace(
                    t,
                    items=tuple(
                        replace(c, effects=c.effects + (EffectRequest("audio.source", {"mode": "mute", "gain_db": 0}),))
                        for c in t.items
                    ),
                )
                if t.kind is TrackKind.VIDEO
                else t
                for t in f.timeline.tracks
            ),
        )
        self.assertEqual(transcript_cues(f.projects, f.timeline.project_id, muted), ([], []))
        f.db.execute("UPDATE preparation_items SET review_required=1")
        f.db.execute("UPDATE transcript_annotations SET confirmed=0")
        f.db.execute("UPDATE transcript_segments SET confidence='0.64'")
        cues, limits = transcript_cues(f.projects, f.timeline.project_id, f.timeline)
        self.assertFalse(cues)
        self.assertEqual(limits[0]["reason"], "transcript_needs_review")
        # Real low-confidence revisions have status=needs_review, not merely a
        # preparation flag. They must remain visible as limitations, not silence.
        f.db.execute("UPDATE transcription_revisions SET status='needs_review'")
        cues, limits = transcript_cues(f.projects, f.timeline.project_id, f.timeline)
        self.assertFalse(cues)
        self.assertEqual(limits[0]["reason"], "transcript_needs_review")
        self.assertEqual(limits[0]["provisional_text"], "我們抵達臺北了")


if __name__ == "__main__":
    unittest.main()
