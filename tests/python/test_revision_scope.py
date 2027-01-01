"""A change round the person limits to parts of the film, such as the shots they slipped: the AI may change only
what plays there, and its captions are replaced only there."""

import json
import unittest
from dataclasses import replace

import test_skill_production as fixtures

from clipen.domain import TextClip, Track, TrackKind
from clipen.editing.revision_scope import normalize_scope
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

    def test_people_editing_by_hand_are_never_limited(self):
        self.hand_over([{"start_frame": 120, "end_frame": 240}])
        self.repository.cancel(self.project, self.run)
        base = self.current().timeline
        self.repository.save_revision(
            self.project, self.run, self.with_caption("caption-one", 30, "手動改"), "手動", allow_user_edit=True
        )
        self.assertNotEqual(base, self.current().timeline)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
