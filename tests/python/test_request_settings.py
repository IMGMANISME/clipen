"""What the request and the settings settled before a film began holds until the person says otherwise."""

import unittest

import test_skill_production as fixtures

from clipen.editing import EditAgentTools
from clipen.editing.request_settings import follow_revision
from clipen.projects import ProjectError


class SettledFilmTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.repository, self.project = self.f.repository, self.f.project.project_id
        self.repository.cancel(self.project, self.f.run.run_id)  # one film runs at a time
        self.started = 0

    def start(self, **production):
        self.started += 1
        run, _ = self.repository.create_run(
            self.project,
            f"settled-request-{self.started}",
            production={"skill_id": "clipen-basic", "intent": "剪一支影片", **production},
        )
        tools = EditAgentTools(self.repository, self.project, run.run_id)
        self.repository.activate(self.project, run.run_id)
        self.addCleanup(tools.close_production)
        return run, tools

    def intent(self, run):
        return self.repository.production_session(self.project, run.run_id)["intent"]

    def refine(self, run, words, **more):
        self.repository.cancel(self.project, run.run_id)
        revision = self.repository.current_revision(self.project, run.run_id).revision_id
        self.started += 1
        self.repository.request_refinement(
            self.project, run.run_id, f"settled-refine-{self.started}", revision, words, **more
        )
        return self.intent(run)

    def test_a_film_left_open_is_recorded_as_before(self):
        run, _ = self.start()
        intent = self.intent(run)
        self.assertFalse({"captions", "brief_overruled"} & set(intent))
        self.assertIsNone(intent["music_choice"])

    def test_settings_that_make_no_sense_are_refused(self):
        for wrong in (
            {"captions": "some"},
            {"no_music": False},
            {"no_music": True, "music_asset_id": "asset"},
            {"brief_overruled": []},
            {"brief_overruled": [{"setting": "colour", "words": "藍"}]},
            {"brief_overruled": [{"setting": "shape", "words": ""}]},
            {"brief_overruled": [{"setting": "shape", "words": "直式"}] * 2},
        ):
            with self.assertRaises(ProjectError, msg=wrong) as refused:
                self.start(**wrong)
            self.assertEqual(refused.exception.code, "production_input_invalid", wrong)

    def test_the_same_start_sent_twice_is_one_film_and_another_setting_is_another(self):
        production = {"skill_id": "clipen-basic", "intent": "剪一支影片", "captions": "none"}
        first, made = self.repository.create_run(self.project, "settled-replay", production=production)
        again, twice = self.repository.create_run(self.project, "settled-replay", production=production)
        self.assertEqual((first.run_id, made, twice), (again.run_id, True, False))
        with self.assertRaises(ProjectError) as reused:
            self.repository.create_run(self.project, "settled-replay", production={**production, "captions": "wanted"})
        self.assertEqual(reused.exception.code, "request_reused")


class WordsTests(unittest.TestCase):
    def test_a_note_on_the_film_speaks_for_the_person_too(self):
        intent = {
            "captions": "none",
            "music_choice": {"mode": "none"},
            "latest_revision_request": {"instruction": "照註記改", "references": {"items": [{"note": "這裡加字幕"}]}},
        }
        follow_revision(intent, new_music=False)
        self.assertEqual(intent.get("captions"), None)
        self.assertEqual(intent["music_choice"], {"mode": "none"})

    def test_a_song_the_person_picks_for_a_revision_stands(self):
        song = {"mode": "user", "asset_id": "a", "name": "歌"}
        intent = {"music_choice": song, "latest_revision_request": {"instruction": "換這首"}}
        follow_revision(intent, new_music=True)
        self.assertEqual(intent["music_choice"], song)

    def test_captions_wanted_are_let_go_when_the_person_takes_them_back(self):
        for words, left in (
            ("字幕拿掉", None),
            ("不要字幕了", None),
            ("字幕大一點", "wanted"),
            ("no captions please", None),
        ):
            intent = {"captions": "wanted", "latest_revision_request": {"instruction": words}}
            follow_revision(intent, new_music=False)
            self.assertEqual(intent.get("captions"), left, words)


class TemplateBriefTests(unittest.TestCase):
    def test_a_template_names_its_own_request_in_both_languages(self):
        from clipen.i18n import speaking
        from clipen.skills import list_skills

        for code in ("zh-TW", "en"):
            with speaking(code):
                templates = [t for skill in list_skills() for t in skill.get("templates", [])]
            self.assertTrue(templates)
            for template in templates:
                self.assertEqual(len(template["given_briefs"]), 2, template["template_id"])
                self.assertIn(template["default_brief"], template["given_briefs"])


if __name__ == "__main__":
    unittest.main()
