"""Lines nobody is sure of stay off the captions until the person has heard them."""

import json
import unittest

import test_skill_production as production

from clipen.editing import left_out
from clipen.editing.production_media import load_text_styles
from clipen.editing.workbench import edit, state
from clipen.projects import ProjectError
from clipen.projects.storage import utc_now


def cue(text, *, confidence="0.9", language="zh", **more):
    return {
        "cue_id": "c",
        "text": text,
        "verification": "asr_draft",
        "confidence": confidence,
        "language": language,
        "source": {
            "version_id": "v",
            "stream_index": 0,
            "start_pts": "1000",
            "end_pts": "3000",
            "time_base": {"num": 1, "den": 1000},
        },
        **more,
    }


class DoubtTests(unittest.TestCase):
    def test_a_line_is_doubted_for_what_gives_it_away(self):
        same = [(0.5, 3.2, "我們今天要去鎌倉看海")]
        self.assertEqual(left_out.doubt(cue("我們今天要去鎌倉看海。"), same), (None, None))
        self.assertEqual(left_out.doubt(cue("我們今天要去鎌倉看海。", confidence="0.6"), same), ("unclear", None))
        self.assertEqual(left_out.doubt(cue("안녕하세요", language="und"), None), ("language", None))
        why, other = left_out.doubt(cue("我們今天要去連聽看害"), same)
        self.assertEqual((why, other), ("two_ways", "我們今天要去鎌倉看海"))
        # The first listen heard nobody there.
        self.assertEqual(left_out.doubt(cue("謝謝觀看"), [(8, 9, "好吃")])[0], "two_ways")
        # Footage listened to before languages were told apart says nothing either way.
        self.assertEqual(left_out.doubt(cue("我們今天要去連聽看害"), None), (None, None))
        self.assertEqual(left_out.doubt(cue("隨便", confidence="0.1", verification="reviewed_source"), None)[0], None)

    def test_two_readings_agree_on_words_that_only_sound_alike(self):
        self.assertEqual(left_out.agreement("她說他很開心", "他說她很開心！"), 1.0)
        self.assertLess(left_out.agreement("你好", "我們走吧"), left_out._AGREES)


class SettledByThePersonTests(production.SkillProductionTests):
    """Runs only what is below; the fixture is the production tests'."""

    def said(self, *segments):
        self.cut()
        clip = self.tools._video().items[0]
        result = {"source": clip.source.span.to_storage(), "source_start_seconds": 1, "segments": list(segments)}
        with self.projects.connect(self.project.project_id) as db:
            db.execute(
                "INSERT INTO production_evidence_jobs VALUES(?,?,?,?,?,?,?,?,?)",
                ("speech-1", self.run.run_id, "k", "transcribe", "succeeded", "{}", json.dumps(result), None, utc_now()),
            )

    def test_a_doubted_line_gets_no_caption_until_the_person_says_what_it_is(self):
        self.said(
            {"text": "這裡好漂亮", "start_seconds": 0.2, "end_seconds": 1.2, "confidence": "0.95", "language": "zh"},
            {"text": "連聽到了", "start_seconds": 1.6, "end_seconds": 2.6, "confidence": "0.62", "language": "zh"},
        )
        heard = self.tools.list_transcripts({"include_drafts": True}).payload["cues"]
        self.assertEqual([row["cue"]["text"] for row in left_out.left_out(self.tools, heard)], ["連聽到了"])
        sure = [{"cue_id": x["cue_id"], "text": x["text"]} for x in heard if x["text"] == "這裡好漂亮"]
        self.call("replace_subtitles", captions=sure, allow_asr_draft=True, summary="字幕")
        self.assertEqual(self.shown(), ["這裡好漂亮"])
        waiting = left_out.for_the_person(self.tools)
        self.assertEqual([(w["text"], w["why"]) for w in waiting], [("連聽到了", "unclear")])

        self.repository.finish(self.project.project_id, self.run.run_id, "完成")
        edit(
            self.repository,
            self.project.project_id,
            self.run.run_id,
            "add_captions",
            {"lines": [{"cue_id": waiting[0]["cue_id"], "text": "鎌倉到了"}]},
            self.revision(),
            "settle-1",
        )
        self.assertEqual(self.shown(), ["這裡好漂亮", "鎌倉到了"])
        now = state(self.repository, self.project.project_id, self.run.run_id)
        self.assertEqual(now["lines_to_check"], [])
        self.assertEqual(left_out.settled(self.tools), {waiting[0]["cue_id"]: "鎌倉到了"})
        with self.assertRaises(ProjectError):
            left_out.captions_by_person(self.tools, [{"cue_id": "nowhere", "text": "好"}])


    def revision(self):
        return self.repository.current_revision(self.project.project_id, self.run.run_id).revision_id

    def shown(self):
        timeline = self.repository.current_revision(self.project.project_id, self.run.run_id).timeline
        styles = load_text_styles(self.projects, self.project.project_id)
        track = next((t for t in timeline.tracks if t.track_id == "agent-subtitles"), None)
        self.assertTrue(all(c.style_id in styles for c in track.items))
        return [c.text for c in track.items]


for _name in dir(production.SkillProductionTests):
    if _name.startswith("test_"):
        setattr(SettledByThePersonTests, _name, None)


if __name__ == "__main__":
    unittest.main()
