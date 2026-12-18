"""A change round the person limits to parts of the film, such as the shots they slipped: the AI may change only
what plays there, and its captions are replaced only there."""

import json
import unittest
from dataclasses import replace

import test_skill_production as fixtures

from clipen.domain import TextClip, Track, TrackKind
from clipen.editing.revision_scope import in_scope, normalize_scope, outside_changes
from clipen.projects import ProjectError


class ScopeRulesTests(unittest.TestCase):
    def test_ranges_are_checked_merged_and_given_in_seconds(self):
        scope = normalize_scope(
            [{"start_frame": 120, "end_frame": 240}, {"start_frame": 200, "end_frame": 260}], 300, 30
        )
        self.assertEqual(scope, [{"start_frame": 120, "end_frame": 260, "start_seconds": 4.0, "end_seconds": 8.667}])
        self.assertIsNone(normalize_scope(None, 300, 30))
        for bad in (
            [],
            [{"start_frame": 10, "end_frame": 10}],
            [{"start_frame": 0, "end_frame": 301}],
            [{"start_frame": True, "end_frame": 5}],
            "all",
        ):
            with self.assertRaises(ProjectError):
                normalize_scope(bad, 300, 30)

    def test_an_item_belongs_to_the_ranges_when_at_least_half_plays_there(self):
        scope = [{"start_frame": 120, "end_frame": 240}]
        self.assertTrue(in_scope(150, 30, scope))
        self.assertTrue(in_scope(100, 40, scope))  # 20 of 40 frames inside
        self.assertFalse(in_scope(90, 40, scope))  # 10 of 40 frames inside
        self.assertFalse(in_scope(0, 300, scope))  # music under the whole film


class ScopedRoundTests(unittest.TestCase):
    """Two 4-second shots at 30 fps (frames 0-119 and 120-239), a caption over each."""

    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.cut()
        self.repository, self.project, self.run = self.f.repository, self.f.project.project_id, self.f.run.run_id
        self.tools = self.f.tools
        timeline = self.tools._timeline()
        captions = Track(
            "agent-subtitles",
            TrackKind.TITLE,
            (TextClip("caption-one", 30, 30, "第一句", "plain"), TextClip("caption-two", 150, 30, "第二句", "plain")),
        )
        self.tools._expected_revision_id = self.current().revision_id
        self.tools._save(replace(timeline, tracks=timeline.tracks + (captions,)), "兩句字幕")
        self.repository.cancel(self.project, self.run)

    def current(self):
        return self.repository.current_revision(self.project, self.run)

    def hand_over(self, scope, request_id="scoped-round"):
        self.repository.request_refinement(
            self.project, self.run, request_id, self.current().revision_id, "只重做第二個鏡頭", scope=scope
        )
        self.repository.activate(self.project, self.run)
        self.tools._session_cache = None
        self.tools._expected_revision_id = None

    def captions(self):
        return {
            i.item_id: (i.start_frame, i.text)
            for t in self.current().timeline.tracks
            if t.track_id == "agent-subtitles"
            for i in t.items
        }

    def with_caption(self, item_id, start, text):
        timeline = self.current().timeline
        tracks = tuple(
            replace(
                t, items=tuple(replace(i, start_frame=start, text=text) if i.item_id == item_id else i for i in t.items)
            )
            if t.track_id == "agent-subtitles"
            else t
            for t in timeline.tracks
        )
        return replace(timeline, tracks=tracks)

    def test_the_request_keeps_its_ranges_for_the_ai(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        with self.f.repository.projects.connect(self.project) as database:
            intent = json.loads(
                database.execute("SELECT intent_json FROM production_sessions WHERE run_id=?", (self.run,)).fetchone()[
                    "intent_json"
                ]
            )
        self.assertEqual(intent["latest_revision_request"]["scope"][0]["start_frame"], 120)

    def test_the_ai_may_change_what_plays_inside_the_ranges(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        self.tools._save(self.with_caption("caption-two", 160, "新的第二句"), "改第二句")
        self.assertEqual(self.captions()["caption-two"], (160, "新的第二句"))

    def test_a_save_that_reaches_outside_the_ranges_is_refused(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        with self.assertRaises(ProjectError) as refused:
            self.tools._save(self.with_caption("caption-one", 30, "改到範圍外"), "改第一句")
        self.assertEqual(refused.exception.code, "revision_out_of_scope")
        self.assertIn("第一句", str(refused.exception))
        self.assertEqual(self.captions()["caption-one"], (30, "第一句"))

    def test_a_round_on_the_whole_film_is_not_limited(self):
        self.hand_over(None, "whole-round")
        self.tools._save(self.with_caption("caption-one", 30, "整支都能改"), "改第一句")
        self.assertEqual(self.captions()["caption-one"], (30, "整支都能改"))

    def test_people_editing_by_hand_are_never_limited(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        self.repository.cancel(self.project, self.run)
        base = self.current().timeline
        self.repository.save_revision(
            self.project, self.run, self.with_caption("caption-one", 30, "手動改"), "手動", allow_user_edit=True
        )
        self.assertNotEqual(base, self.current().timeline)

    def test_outside_changes_names_what_moved_and_ignores_what_did_not(self):
        base = self.current().timeline
        scope = [{"start_frame": 120, "end_frame": 240}]
        self.assertEqual(outside_changes(base, base, scope), [])
        self.assertEqual(outside_changes(base, self.with_caption("caption-two", 160, "x"), scope), [])
        # A caption inside may not be stretched out across the range's edge.
        self.assertEqual(len(outside_changes(base, self.with_caption("caption-two", 100, "x"), scope)), 1)
        self.assertEqual(len(outside_changes(base, replace(base, duration_frames=base.duration_frames + 1), scope)), 1)

    def test_replacing_captions_in_a_limited_round_keeps_those_outside(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        built = [TextClip("caption-new", 130, 40, "換過的話", "plain")]
        with (
            unittest.mock.patch.object(type(self.tools), "_production_list_transcripts") as cues,
            unittest.mock.patch("clipen.editing.program_subtitles.make_subtitle_items", return_value=built),
        ):
            cues.return_value.payload = {"cues": [{"cue_id": "c1", "text": "換過的話"}]}
            self.tools._production_replace_subtitles(
                {"captions": [{"cue_id": "c1", "text": "換過的話"}], "summary": "重做第二個鏡頭的字幕"}
            )
        self.assertEqual(self.captions(), {"caption-one": (30, "第一句"), "caption-new": (130, "換過的話")})

    def test_a_caption_sent_for_outside_the_ranges_is_refused(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        built = [TextClip("caption-out", 20, 40, "範圍外的話", "plain")]
        with (
            unittest.mock.patch.object(type(self.tools), "_production_list_transcripts") as cues,
            unittest.mock.patch("clipen.editing.program_subtitles.make_subtitle_items", return_value=built),
        ):
            cues.return_value.payload = {"cues": [{"cue_id": "c1", "text": "範圍外的話"}]}
            with self.assertRaises(ProjectError) as refused:
                self.tools._production_replace_subtitles(
                    {"captions": [{"cue_id": "c1", "text": "範圍外的話"}], "summary": "改字幕"}
                )
        self.assertIn("範圍外", str(refused.exception))


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
