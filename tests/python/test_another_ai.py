"""A film one AI was at goes on with another, from where it stood, and only where the person said whose usage it takes; and whoever changes
a film is told what was asked of it before. Stand-ins make the calls of all three AIs."""

import hashlib
import json
import sqlite3
import threading
import time
import unittest
import uuid
from unittest import mock

import test_one_film as films
from clipen.editing import asked_before, film_elements
from clipen.editing.auto_resume import AutoResume
from clipen.editing.coordinator import EditAgentCoordinator
from clipen.editing.one_film import OneFilm
from clipen.editing.workbench import edit, state
from clipen.projects import ProjectError
from clipen.providers.errors import ProviderAuthenticationError, ProviderCancelled, ProviderNetworkError, ProviderUsageLimitError

TWO, DONE = films.TWO, films.DONE
LATER = ("change_film", {"changes": [{"find": 'name="blue" clip="c2" from="0"', "replace": 'name="blue" clip="c2" from="1"'}], "look": False})
RED = ("change_film", {"changes": [{"find": 'clip="c1" from="1"', "replace": 'clip="c1" from="2"'}]})


class HandedOver(unittest.TestCase):
    checked, ended, start, refine, events, played = (vars(films.OneFilmTests)[n] for n in ("checked", "ended", "start", "refine", "events", "played"))

    def setUp(self):
        self.asked = []  # (AI) of every conversation, in turn
        self.used = {"codex": 60, "claude": 5, "antigravity": 20}
        films.OneFilmTests.setUp(self)
        account = mock.patch("clipen.controller.server.provider_account", lambda provider, *_: lambda: self.account(provider))
        account.start()
        self.addCleanup(account.stop)
        self.footage = sorted((self.song.parent / "footage").glob("*.mp4"))
        self.before = self.sums()

    def tearDown(self):
        self.assertEqual(self.sums(), self.before, "the footage is never touched")

    def sums(self):
        return [hashlib.sha256(p.read_bytes()).hexdigest() for p in self.footage]

    def account(self, provider):
        self.used[provider] += 1  # Every look finds a little more used.
        return {"model": {"id": f"{provider}-1", "effort": "high"}, "quota": {"source": "live", "plan": provider, "windows": [{"kind": "five_hour", "used_percent": self.used[provider], "resets_at": None}]}}

    def opened(self, films_=True):
        test = self

        def films_of(provider):
            class One(films.Speaks):
                provider_id, display_name = provider, provider.title()

                def execute(self, attempt, cancel=None):
                    if attempt.server:
                        test.asked.append(provider)
                    return super().execute(attempt, cancel)

            return OneFilm(self.repository, self.attempts, provider, adapter_factory=lambda root: One(root, self))

        made = EditAgentCoordinator(self.repository, self.attempts, provider_id="codex", films=films_of)
        self.addCleanup(made.close)
        return made

    def goes_on(self, run, *calls, provider=None):
        """The person picks another AI and presses its button."""
        self.coordinator.use(provider)
        self.rounds.append(calls)
        self.coordinator.resume(self.project, run.run_id, True, provider)
        return self.ended(run.run_id)

    def state(self, run):
        return state(self.repository, self.project, run.run_id)

    def restored(self, run, revision):
        run = self.repository.get(self.project, run.run_id)
        edit(self.repository, self.project, run.run_id, "restore_revision", {"revision_id": revision, "summary": "back"}, run.current_revision_id, str(uuid.uuid4()))
        return self.repository.get(self.project, run.run_id)

    def test_a_first_film_goes_on_with_another_ai_and_each_is_told_its_own_share(self):
        run = self.start(("write_film", {"film": TWO, "look": False}), ProviderUsageLimitError("used up"))
        self.assertEqual((run.state, run.error_code, run.provider), ("failed", "provider_usage_limit", "codex"))
        run = self.goes_on(run, ("change_film", {"changes": []}), DONE, provider="claude")
        self.assertEqual((run.state, run.error_code, run.provider), ("succeeded", None, "claude"))
        self.assertEqual(self.asked, ["codex", "claude"])
        # It is given the film as it stood, and none of the footage is measured again.
        self.assertIn("Begun before you", self.prompts[1])
        self.assertIn('name="blue"', self.prompts[1])
        self.assertEqual(self.events(run, "provider_switched"), [{"from": "codex", "to": "claude"}])
        self.assertEqual([one["provider_id"] for one in self.events(run, "one_film_told")], ["codex", "claude"])
        seen = self.state(run)
        self.assertEqual([one["provider"] for one in seen["ai_spent"]], ["codex", "claude"])
        self.assertEqual([one["rounds"] for one in seen["ai_spent"]], [1, 1])
        newest = seen["history"][0]
        self.assertEqual((newest["kind"], newest["by"]), ("ai_complete", "claude"))
        self.assertIn("Claude", newest["label"])
        # A share of one plan and one of another are never added up.
        together = [version for version in seen["history"] if version.get("shares")]
        for version in together:
            self.assertEqual([one["provider"] for one in version["shares"]], ["codex", "claude"])
            own = version["shares"][-1]["used"]["five_hour"]["percent"]
            self.assertEqual(version["spent"]["used"]["five_hour"], own)
        self.played()

    def test_a_change_goes_on_with_another_ai_and_back_again(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        run = self.refine(run, "兩顆都換一段", LATER, ProviderNetworkError("gone"))
        self.assertEqual((run.state, run.provider), ("failed", "codex"))
        self.assertEqual(self.coordinator.status(self.project)["production"]["left_of_a_change"], 1)
        run = self.goes_on(run, ("change_film", {"changes": []}), ProviderAuthenticationError("signed out"), provider="antigravity")
        self.assertEqual((run.state, run.error_code, run.provider), ("failed", "provider_authentication_required", "antigravity"))
        # What the first had done is still there for the third.
        run = self.goes_on(run, RED, DONE, provider="codex")
        self.assertEqual((run.state, run.provider), ("succeeded", "codex"))
        self.assertEqual(self.asked, ["codex", "codex", "antigravity", "codex"])
        for prompt in self.prompts[2:]:
            self.assertIn("兩顆都換一段", prompt)
            self.assertIn("was cut off", prompt)
            self.assertIn('name="blue" clip="c2" from="1"', prompt)
        self.assertEqual([one["shot"] for one in self.events(run, "run_finished")[-1]["report"]["edits"]], ["red", "blue"])
        seen = self.state(run)
        self.assertEqual({one["provider"]: one["rounds"] for one in seen["ai_spent"]}, {"codex": 3, "antigravity": 1})
        self.assertEqual({one["provider"] for one in seen["history"][0]["shares"]}, {"codex", "antigravity"})
        self.played()

    def test_what_the_person_did_by_hand_is_told_to_whichever_ai_goes_on(self):
        """Taken out, put elsewhere and in another order by hand: the AI that takes over a change is told of it as the first was, also of
        what was done while nobody was at it, and it is all still so in the film it makes."""
        box = lambda name, x: f'<layer name="{name}"><div style="position:absolute;left:{x}px;top:100px;width:200px;height:200px;background:#fff"></div></layer>'
        film = f'<film size="1920x1080"><shot name="red" clip="c1" from="1" seconds="1">{box("card", 100)}{box("star", 600)}</shot><shot name="blue" clip="c2" from="0" seconds="1" look="exposure: -1">{box("sun", 900)}</shot></film>'
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))

        def by_hand(*changes):
            now = self.repository.get(self.project, run.run_id).current_revision_id
            done = film_elements.edit(self.repository, self.project, run.run_id, now, str(uuid.uuid4()), list(changes), wait=True)
            self.assertEqual(done["state"], "done", done)

        ids = lambda: {one["name"] or one["kind"]: one["id"] for one in self.state(run)["in_the_picture"]}
        shots = lambda: [item.item_id for item in self.repository.current_revision(self.project, run.run_id).timeline.tracks[0].items]
        by_hand({"id": ids()["card"], "gone": True}, {"id": ids()["star"], "by": [50, 0], "from": [600, 100]}, {"order": list(reversed(shots()))})
        run = self.refine(self.repository.get(self.project, run.run_id), "都換一段", ("change_film", {"changes": [{"find": 'clip="c2" from="0"', "replace": 'clip="c2" from="1"'}], "look": False}), ProviderUsageLimitError("used up"))
        self.assertEqual((run.state, run.provider), ("failed", "codex"))
        run = self.goes_on(run, ("change_film", {"changes": []}), ProviderUsageLimitError("used up"), provider="claude")
        told = lambda prompt: [part for part in ("taken_out_by_hand", "card (red)", "placed_by_hand", "star (red)", "order_by_hand", "the look of blue", "sun (blue)") if part in prompt]
        for prompt in self.prompts[1:]:
            self.assertEqual(told(prompt), ["taken_out_by_hand", "card (red)", "placed_by_hand", "star (red)", "order_by_hand"])
            self.assertNotIn('name="card"', prompt)
        # While it stands still the person goes on by hand; then a third AI is at it.
        by_hand({"id": ids()["sun"], "gone": True}, {"id": next(one["id"] for one in self.state(run)["in_the_picture"] if one["kind"] == "shot"), "gone": "look"})
        run = self.goes_on(run, RED, DONE, provider="antigravity")
        self.assertEqual((run.state, run.error_code, run.provider), ("succeeded", None, "antigravity"))
        self.assertEqual(len(told(self.prompts[-1])), 7, self.prompts[-1][-4000:])
        self.assertIn("都換一段", self.prompts[-1])
        there = self.state(run)["in_the_picture"]
        self.assertEqual([(one["name"], one["start_frame"], one["kind"]) for one in there], [("star", 30, "graphic")])
        rows = self.state(run)["moved_by_hand"]
        self.assertEqual({one["name"] or one.get("what") for one in rows}, {"card", "star", "order", "sun", "look"})
        self.played()

    def test_usage_data_tells_each_round_by_the_ai_that_was_at_it(self):
        """Also of a round that is only looked at after another AI went on, as when Clipen opens again."""
        from contextlib import closing

        from clipen import usage_rounds

        ais = []

        def rounds(run):
            with closing(usage_rounds._open(self.projects.root, self.project)) as database:
                presses = usage_rounds.pressed(database, run.run_id)
            return [(p["round"], (told := usage_rounds.over(self.projects.root, self.project, run.run_id, p["sequence"]))["ai"], told["ended"]) for p in presses]

        begun = lambda run: ais.append(usage_rounds.begun(self.projects.root, self.project, run.run_id)["ai"])
        run = self.start(("write_film", {"film": TWO, "look": False}), ProviderUsageLimitError("used up"))
        begun(run)
        self.assertEqual(rounds(run), [("new_film", "codex", "usage_limit")])
        run = self.goes_on(run, ("change_film", {"changes": []}), DONE, provider="claude")
        begun(run)
        run = self.refine(run, "兩顆都換一段", LATER, ProviderNetworkError("gone"))
        begun(run)
        run = self.goes_on(run, ("change_film", {"changes": []}), DONE, provider="codex")
        begun(run)
        self.assertEqual(ais, ["codex", "claude", "claude", "codex"])
        self.assertEqual(rounds(run), [("new_film", "codex", "usage_limit"), ("continue", "claude", "finished"), ("change", "claude", "ai_disconnected"), ("continue", "codex", "finished")])

    def test_nobody_elses_usage_is_spent_without_the_person_saying_so(self):
        run = self.start(("write_film", {"film": TWO, "look": False}), ProviderUsageLimitError("used up"))
        self.coordinator.use("claude")
        with self.assertRaises(ProjectError) as refused:  # As a draft that goes on by itself asks.
            self.coordinator.resume(self.project, run.run_id, True)
        self.assertEqual(refused.exception.code, "provider_mismatch")
        with self.assertRaises(ProjectError) as refused:  # The button named one, and another is in use by now.
            self.coordinator.resume(self.project, run.run_id, True, "antigravity")
        self.assertEqual(refused.exception.code, "another_ai_now")
        with self.assertRaises(ProjectError):
            self.coordinator.resume(self.project, run.run_id, False, "claude")
        after = self.repository.get(self.project, run.run_id)
        self.assertEqual((after.state, after.error_code, after.provider), ("failed", "provider_usage_limit", "codex"))
        self.assertEqual(self.asked, ["codex"])
        # And one that goes on by itself never does so with another.
        there = {"quota": {"source": "live", "limited": False, "windows": [{"kind": "five_hour", "used_percent": 1}]}}
        later = AutoResume(self.coordinator, lambda: there, clock=lambda: time.time() + 3600)
        later.set_enabled(self.project, run.run_id, True)
        self.assertEqual(later.tick(), [])
        self.assertIsNone(later.plan(self.project))

    def test_what_only_has_to_be_made_takes_no_ai_whichever_is_in_use(self):
        from clipen.onefilm import turn

        with mock.patch.object(turn, "finish", side_effect=OSError("the computer went to sleep")):
            run = self.start(("write_film", {"film": TWO}), DONE)
        self.assertTrue(self.coordinator.status(self.project)["production"]["only_to_be_made"])
        run = self.goes_on(run, provider="claude")
        self.assertEqual((run.state, run.provider, self.asked), ("succeeded", "codex", ["codex"]))
        self.assertEqual(self.events(run, "provider_switched"), [])

    def test_gone_back_after_a_stop_the_change_begins_anew_from_there(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        first = run.current_revision_id
        run = self.refine(run, "紅的換一段", RED, DONE)
        run = self.refine(run, "藍的換一段", LATER, ProviderUsageLimitError("used up"))
        run = self.restored(run, first)
        self.assertEqual(self.coordinator.status(self.project)["production"]["left_of_a_change"], 0)
        run = self.goes_on(run, LATER, DONE, provider="claude")
        self.assertEqual((run.state, run.provider), ("succeeded", "claude"))
        self.assertNotIn("was cut off", self.prompts[-1])
        # The film they went back to, not the one after it, and it is told that they did.
        self.assertIn('clip="c1" from="1"', self.prompts[-1])
        self.assertIn('- "紅的換一段": taken back', self.prompts[-1])

    def test_clipen_closed_and_opened_again_with_another_ai(self):
        box = '<div style="position:absolute;left:200px;top:100px;width:300px;height:120px;background:#fff"></div>'
        film = TWO.replace('seconds="1"/>', f'seconds="1"><layer name="card">{box}</layer></shot>')
        run = self.start(("write_film", {"film": film}), DONE)
        card = next(one for one in self.state(run)["in_the_picture"] if one["name"] == "card")
        film_elements.move(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), {card["id"]: {"by": [400, 50], "from": [200, 100]}}, wait=True)
        run = self.repository.get(self.project, run.run_id)
        at_work = threading.Event()

        def closed(table):
            at_work.set()
            until = time.monotonic() + 30
            while not self.coordinator._closed and time.monotonic() < until:
                time.sleep(0.02)

        self.rounds.append((LATER, closed, ProviderCancelled("closed")))
        self.coordinator.refine(self.project, run.run_id, str(uuid.uuid4()), run.current_revision_id, "藍的換一段", True)
        self.assertTrue(at_work.wait(60))
        self.coordinator.close()
        run = self.repository.get(self.project, run.run_id)
        self.assertEqual((run.state, run.error_code), ("interrupted", "controller_stopped"))
        self.coordinator = self.opened()
        self.coordinator.recover()
        run = self.goes_on(run, ("change_film", {"changes": []}), DONE, provider="claude")
        self.assertEqual((run.state, run.provider), ("succeeded", "claude"))
        self.assertIn('name="blue" clip="c2" from="1"', self.prompts[-1])
        # What the person had put somewhere is told to the next one and still stands there.
        self.assertIn("placed_by_hand", self.prompts[-1])
        self.assertEqual([(one["name"], one["to"]) for one in self.state(run)["moved_by_hand"]], [("card", [600, 150])])


class AskedBefore(unittest.TestCase):
    """The film's own record, as whoever changes it next is told it."""

    checked, ended, start, refine, setUp, tearDown, sums, account, opened, state, restored = (vars(HandedOver)[n] for n in ("checked", "ended", "start", "refine", "setUp", "tearDown", "sums", "account", "opened", "state", "restored"))

    def test_the_next_one_is_told_what_was_asked_and_what_became_of_it(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        self.assertNotIn("Asked for before", self.prompts[-1])
        first = self.refine(run, "紅的換一段", RED, ("hand_over", {"says": "紅的從 2 秒開始。", "missing": ["沒有更早的"]}))
        self.assertNotIn("Asked for before", self.prompts[-1])
        run = self.refine(first, "藍的換一段", LATER, DONE)
        self.assertIn("# Asked for before, the oldest first", self.prompts[-1])
        self.assertIn('- "紅的換一段": done; 紅的從 2 秒開始。\n', self.prompts[-1])
        # The person goes back to before the second, and asks for something else.
        run = self.restored(run, first.current_revision_id)
        run = self.refine(run, "照上次那樣，再短一點", RED, DONE)
        told = self.prompts[-1]
        self.assertIn('- "藍的換一段": taken back', told)
        self.assertLess(told.index('- "紅的換一段"'), told.index('- "藍的換一段"'))
        self.assertLess(told.index('- "藍的換一段"'), told.index("照上次那樣"))
        # One that was cut off and given up for another request is told as that.
        run = self.refine(run, "全部放慢", ProviderUsageLimitError("used up"))
        run = self.refine(run, "不用了，維持原速", ("change_film", {"changes": []}), DONE)
        self.assertIn('- "全部放慢": not done', self.prompts[-1])

    def test_it_never_grows_beyond_its_room(self):
        def record(count, text):
            db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE edit_agent_events (sequence INTEGER PRIMARY KEY, run_id TEXT, event_type TEXT, payload_json TEXT)")
            put = lambda kind, **payload: db.execute("INSERT INTO edit_agent_events (run_id,event_type,payload_json) VALUES ('r',?,?)", (kind, json.dumps(payload)))
            put("run_created", revision_id="v0")
            for n in range(1, count + 1):
                put("refinement_requested", instruction=f"{n}：{text}", base_revision_id=f"v{n - 1}")
                put("run_started")
                put("revision_created", revision_id=f"v{n}")
                put("run_finished", summary="改好了。" * 60, report={"not_done": [{"what": "沒做的" * 50}] * 9})
            put("refinement_requested", instruction="現在要的", base_revision_id=f"v{count}")
            return asked_before.told(db, "r", f"v{count}")

        self.assertEqual(record(0, ""), [])
        for count, text in ((1, "短一點"), (50, "短一點"), (50, "很長的要求" * 1600), (1, "很長的要求" * 1600)):
            told = record(count, text)
            self.assertLessEqual(len("\n".join(told)), asked_before.ROOM, (count, len(text)))
            self.assertTrue(told[-1].startswith(f'- "{count}：'), told[-1])
        long = record(50, "短一點")
        # The last ones as they were written with what was said of them, the others in a line, and the first ones not at all.
        self.assertEqual(["改好了" in one for one in long], [False] * asked_before.LINES + [True] * asked_before.WHOLE)
        self.assertEqual(long[0], '- "39：短一點": done')


if __name__ == "__main__":
    unittest.main()
