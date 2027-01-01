"""What Clipen tells its makers: nothing before the person read of it, nothing they made or wrote, nothing once off, and nothing twice."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from test_controller_app import asgi_request
from usage_receiver import Receiver

from clipen import errorlog, places, usage_consent, usage_data, usage_features, usage_shapes
from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
from clipen.controller import app as app_module
from clipen.controller.app import _session_cookie
from clipen.usage_consent import PLACES, Place, collected, starts_on
from clipen.usage_data import UsageData

PRIVATE = {
    "request": "幫我剪成京都婚禮，新郎叫陳大文",
    "file": "陳大文婚禮.mp4",
    "folder": "/Users/chen.dawen/Movies/婚禮",
    "words": "我願意，一輩子照顧你",
    "mail": "dawen@example.com",
    "project": "Dawen and Mei",
}


class UsageDataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.server = Receiver()
        self.addCleanup(self.server.close)

    def usage(self, on=None, **more):
        made = UsageData(self.root, **{"destination": self.server.destination, "where": lambda zone: True, **more})
        self.addCleanup(made.close)
        if on is not None:
            made.choose(on)
        return made

    def add(self, usage, times=1, kind="exported", **facts):
        for n in range(times):
            usage._all_or_nothing(lambda db, n=n: usage._note(db, kind, facts or {"seconds": n}))

    def test_nothing_is_noted_or_sent_or_written_before_the_page_is_answered(self):
        usage = self.usage()
        usage.start()
        usage.tell(usage._opened, "codex", "ready")
        usage.problem("ValueError", None, [])
        time.sleep(0.2)
        self.assertFalse(usage.status("Asia/Taipei")["told"])
        usage.close()
        self.assertEqual((list(self.root.iterdir()), self.server.requests), ([], 0))

    def test_after_the_answer_it_is_sent_and_the_person_reads_the_same_letters(self):
        usage = self.usage(on=True)
        self.add(usage, 3)
        waiting = usage.status()["waiting"]
        self.assertTrue(usage.send())
        told = usage.status()
        self.assertEqual((told["sent"], told["waiting"]), (waiting, []))
        for record in told["sent"]:
            self.assertIn(record, self.server.text)
        body = json.loads(self.server.bodies[0])
        self.assertEqual((body["schema"], body["install"], body["dropped"]), (1, told["code"], 0))
        self.assertEqual([r["seq"] for r in body["records"]], [1, 2, 3])

    def test_only_what_the_other_side_says_it_has_is_taken_off_the_list(self):
        usage = self.usage(on=True)
        self.add(usage, 5)
        self.server.lose = lambda n: n == 1  # It has them, and the answer never came.
        self.assertFalse(usage.send())
        self.assertEqual(len(usage.status()["waiting"]), 5)
        self.assertTrue(usage.send())
        self.assertEqual(len(self.server.records), 5)
        self.assertEqual(len(usage.status()["sent"]), 5)

    def test_what_is_refused_for_good_is_not_sent_again_and_is_counted(self):
        usage = self.usage(on=True)
        self.add(usage, 2)
        self.add(usage, kind="opened", ai="codex", ai_state="ready")
        self.server.refuse = ("opened",)
        self.assertTrue(usage.send())
        told = usage.status()
        self.assertEqual((len(told["sent"]), told["waiting"]), (2, []))
        self.add(usage)
        usage.send()
        self.assertEqual(self.server.dropped[told["code"]], 1)

    def test_the_oldest_go_when_there_are_too_many_or_too_old_ones_and_it_is_counted(self):
        usage = self.usage(on=True)
        self.add(usage, 310)
        self.assertEqual(len(usage.status()["waiting"]), 300)
        self.assertEqual(json.loads(usage.status()["waiting"][-1])["seq"], 11)
        with patch.object(usage_data, "_now", lambda: datetime.now(timezone.utc) + timedelta(days=31)):
            usage._settle()
        self.assertEqual(usage.status()["waiting"], [])
        self.assertEqual(usage._state["dropped"], 310)

    def test_off_throws_away_what_waits_and_nothing_goes_any_more(self):
        usage = self.usage(on=True)
        self.add(usage, 3)
        usage.choose(False)
        self.assertFalse(usage.send())
        self.assertEqual((usage.status()["waiting"], usage.status()["on"], self.server.requests), ([], False, 0))
        self.assertFalse(self.usage().on)

    def test_off_cuts_off_a_send_under_way(self):
        self.server.slow = 1.5
        usage = self.usage(on=True)
        self.add(usage)
        went = []
        sending = threading.Thread(target=lambda: went.append(usage.send()))
        sending.start()
        self.assertTrue(self.server.asked.wait(2))
        began = time.monotonic()
        usage.choose(False)
        sending.join(2)
        self.assertEqual(went, [False])
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(usage.status()["waiting"], [])

    def test_without_an_address_nothing_is_asked_noted_or_written(self):
        for destination in ({}, {**self.server.destination, "url": ""}, {**self.server.destination, "url": "http://example.com/x"}, {"url": self.server.address}):
            usage = self.usage(on=True, destination=destination)
            self.assertEqual((usage.status(), usage.on), ({"available": False}, False))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_new_destination_is_told_of_first(self):
        usage = self.usage(on=True)
        self.add(usage)
        later = self.usage(destination={**self.server.destination, "notice": 2})
        self.assertEqual((later.told, later.on, later.send()), (False, False, False))
        off = self.usage(on=False)
        self.assertTrue(off.answered)
        self.assertTrue(self.usage(destination={**self.server.destination, "notice": 2}).answered)  # A no is not asked about again.

    def test_the_other_side_can_say_it_moved_and_then_it_is_told_first(self):
        usage = self.usage(on=True)
        self.add(usage, 2)
        self.server.say = {"place": {"notice": 2, "name": "Elsewhere", "where": {"zh": "日本", "en": "Japan"}, "contact": "javascript:alert(1)"}}
        usage.send()
        self.assertFalse(usage.on)
        told = usage.status()
        self.assertEqual((told["destination"]["name"], told["destination"]["contact"], told["told"]), ("Elsewhere", "", False))
        usage.choose(True)
        self.assertTrue(self.usage().on)

    def test_a_server_that_is_away_or_broken_keeps_the_records_and_troubles_nobody(self):
        usage = self.usage(on=True)
        self.add(usage)
        for status in (500, 404, 302, 429):
            self.server.status = status
            self.assertFalse(usage.send())
        self.server.status = 200
        for said in (b"", b"[]", b"no", b'{"received": 3}', b'{"received": ["other"]}'):
            with patch.object(self.server, "take", lambda *_, s=said: s):
                self.assertFalse(usage.send(), said)
        with patch.object(usage_data, "_TIMEOUT", 0.3):
            self.server.slow = 1
            began = time.monotonic()
            self.assertFalse(usage.send())
            self.assertLess(time.monotonic() - began, 0.9)
            self.server.slow = 0
        with socket.socket() as nobody:
            nobody.bind(("127.0.0.1", 0))
            away = self.usage(destination={**self.server.destination, "url": f"http://127.0.0.1:{nobody.getsockname()[1]}/"})
            self.assertFalse(away.send())
        self.assertEqual(len(usage.status()["waiting"]), 1)

    def test_it_is_tried_again_later_each_time_and_a_day_later_at_most(self):
        usage, waits = self.usage(on=True), []
        for _ in range(14):
            usage._again(False)
            waits.append(usage._send_at - time.monotonic())
        self.assertLess(waits[0], 3600)
        self.assertGreater(waits[3], waits[0] * 4)
        self.assertLessEqual(max(waits), 24 * 3600)

    def test_a_new_code_has_nothing_to_do_with_the_old_one(self):
        usage = self.usage(on=True)
        self.add(usage)
        usage.send()
        code, film = usage.status()["code"], usage._film("run-1")
        self.add(usage)
        usage.new_code()
        told = usage.status()
        self.assertNotEqual((told["code"], usage._film("run-1")), (code, film))
        self.assertEqual(told["waiting"], [])
        self.add(usage)
        self.assertEqual(json.loads(usage.status()["waiting"][0])["seq"], 1)

    def test_all_that_was_sent_is_deleted_under_every_code_also_when_off(self):
        usage = self.usage(on=True)
        codes = []
        for _ in range(3):
            self.add(usage, 2)
            usage.send()
            codes.append(usage.status()["code"])
            usage.new_code()
        usage.choose(False)
        self.server.status = 503
        usage.forget()
        self.assertFalse(usage.ask_to_forget())
        again = self.usage()  # Clipen was closed meanwhile.
        self.assertTrue(again.status()["forgetting"])
        self.server.status = 200
        self.assertTrue(again.ask_to_forget())
        told = again.status()
        self.assertEqual((self.server.records, sorted(self.server.forgotten)), ([], sorted(codes)))
        self.assertEqual((told["forgetting"], told["can_forget"], told["sent"]), (False, False, []))
        self.assertRegex(told["forgot"], r"\d{4}-\d\d-\d\d")

    def test_nothing_new_goes_before_a_deletion_that_waits(self):
        usage = self.usage(on=True)
        self.add(usage)
        usage.send()
        usage.forget()
        self.add(usage)
        self.assertFalse(usage.send())
        self.assertTrue(usage.ask_to_forget() and usage.send())
        self.assertEqual([key[0] for key in self.server.rows], [usage.status()["code"]])

    def test_whatever_a_field_is_given_words_of_the_persons_never_pass(self):
        """Every place in every record, given each private text: alone, as a key, in a list, and beside what it should be."""
        for kind, shape in usage_shapes.SHAPES.items():
            for text in PRIVATE.values():
                tries = [text, {text: 3}, {text: {"times": 2}}, {"see_footage": text}, {"see_footage": {text: 1, "times": text}}, {"seen": text}]
                tries += [[text], [[text, 3, text]], [[text, text, text, 1]], [["write_film", text, text, 2]], [["usage_data.py", 3, text]]]
                for value in tries:
                    kept = usage_shapes.fitted(kind, {**dict.fromkeys(shape, value), text: 1, "message": text})
                    self.assertNotIn(text, json.dumps(kept, ensure_ascii=False), (kind, value))

    def test_seconds_are_told_to_a_tenth_and_counts_whole(self):
        kept = usage_shapes.fitted("film_round", {"seconds": 12.34, "to_ai": 3.0, "shots": 7.0, "tools": {"listen": {"times": 2, "seconds": 0.26}}})
        self.assertEqual((kept["seconds"], kept["to_ai"], kept["shots"], kept["tools"]["listen"]), (12.3, 3, 7, {"times": 2, "seconds": 0.3}))

    def test_models_are_named_only_by_public_names(self):
        for given, named in (
            ("claude-opus-5-5[1m]", "claude-opus-5-5"),
            ("gpt-5.5-codex", "gpt-5.5-codex"),
            ("models/gemini-3-pro-preview", "gemini-3-pro-preview"),
            ("gpt-acme-dawen-tuned", "other"),
            ("dawens-model", "other"),
        ):
            self.assertEqual(usage_shapes.model_name(given), named)

    def test_an_error_says_what_kind_and_where_and_not_what_it_said(self):
        usage = self.usage(on=True)
        heard = []
        errorlog.listener = lambda *what: heard.append(what)
        self.addCleanup(setattr, errorlog, "listener", None)
        try:
            UsageData(self.root / "x", destination=self.server.destination)._post(None, "x", "y")  # a real error in Clipen's own code
        except AttributeError as error:
            errorlog.note(PRIVATE["file"], ValueError(PRIVATE["folder"]).with_traceback(error.__traceback__))
        [(name, code, at, _)] = heard
        for _ in range(3):
            usage._problem(name, code, at, datetime.now(timezone.utc))
        with patch.object(usage_data, "_today", lambda: "2099-01-01"):
            usage._settle()
        [record] = map(json.loads, usage.status()["waiting"])
        self.assertEqual((record["kind"], record["error"], record["times"], record["stage"]), ("error", "ValueError", 3, "idle"))
        self.assertEqual([(p[0], p[2]) for p in record["places"]], [("usage_data.py", "_post")])
        self.assertNotIn("dawen", json.dumps(record))

    def test_a_day_of_features_is_told_once_it_is_over_and_only_yes_or_no(self):
        usage = self.usage(on=True)
        usage._features(["note", "history", PRIVATE["words"]], False)
        for _ in range(4):
            usage._features(["note"], True)
        usage._settle()
        self.assertEqual(usage.status()["waiting"], [])
        with patch.object(usage_data, "_today", lambda: "2099-01-01"):
            usage._settle()
        [told] = map(json.loads, usage.status()["waiting"])
        self.assertEqual((told["note"], told["history"]), ({"seen": True, "used": True}, {"seen": True, "used": False}))
        self.assertNotEqual(told["day"], "2099-01-01")
        self.assertNotIn("undo", told)

    def test_changes_by_hand_are_told_together_once_they_have_stopped(self):
        usage = self.usage(on=True)
        usage._by_hand("run-1", {"place": 2})
        usage._by_hand("run-1", {"place": 1, "words": 1})
        usage._settle()
        self.assertEqual(usage.status()["waiting"], [])
        with patch.object(usage_data, "_SETTLED", timedelta(0)):
            usage._settle()
        [told] = map(json.loads, usage.status()["waiting"])
        self.assertEqual((told["kind"], told["place"], told["words"], "run-1" in str(told)), ("hand_changes", 3, 1, False))

    def test_what_an_earlier_clipen_kept_goes_and_its_no_stays(self):
        folder = self.root / usage_data.FOLDER
        for on, answered in ((False, True), (True, False)):
            folder.mkdir(exist_ok=True)
            (folder / "state.json").write_text(json.dumps({"told": "x", "on": on, "code": "old"}), encoding="utf-8")
            (folder / "waiting.json").write_text("[]", encoding="utf-8")
            usage = self.usage()
            self.assertEqual((usage.answered, usage.on, usage.status()["code"]), (answered, False, None))
            self.assertEqual([path for path in folder.iterdir() if path.suffix == ".json"], [])
            for path in folder.iterdir():
                path.unlink()

    def test_notes_that_cannot_be_read_are_put_away_and_the_person_is_asked_again(self):
        usage = self.usage(on=True)
        usage._database.close()
        usage.file.write_bytes(b"not a database" * 400)
        again = self.usage()
        self.assertFalse(again.answered)
        again.choose(True)
        self.add(again)
        self.assertEqual(len(again.status()["waiting"]), 1)

    def test_what_is_thrown_away_is_not_left_in_the_file(self):
        usage = self.usage(on=True)
        self.add(usage, kind="exported", film="abcdefabcdef", seconds=4)
        usage.choose(False)
        usage._database.close()
        self.assertNotIn(b"abcdefabcdef", b"".join(path.read_bytes() for path in usage.folder.iterdir()))

    def test_beside_a_running_clipen_it_goes_by_itself_and_closes_at_once(self):
        usage = self.usage(on=True)
        usage.start()
        usage.tell(usage._exported, "run-1", {"ended": "succeeded", "side": 2160})
        until = time.monotonic() + 3
        while not self.server.records and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual([r["kind"] for r in self.server.records], ["exported"])
        began = time.monotonic()
        usage.close()
        self.assertLess(time.monotonic() - began, 1)
        with sqlite3.connect(usage.file) as kept:
            self.assertEqual(kept.execute("SELECT name,used FROM features").fetchall(), [("export_4k", 1)])

    def test_it_is_collected_in_the_places_of_the_list_alone(self):
        for country, zone, here in (
            ("TW", "Asia/Taipei", True),
            ("US", "America/Los_Angeles", True),
            ("US", "Pacific/Honolulu", True),
            ("US", "America/Indiana/Knox", True),
            ("US", "Pacific Standard Time", True),
            ("US", "US Mountain Standard Time", True),
            ("JP", "Asia/Tokyo", True),
            ("KR", "Asia/Seoul", True),
            ("KR", "Korea Standard Time", True),
            ("SG", "Asia/Singapore", True),
            ("AU", "Australia/Sydney", True),
            ("AU", "Australia/Lord_Howe", True),
            ("AU", "Cen. Australia Standard Time", True),
            ("TW", "America/New_York", True),  # Both in the list, though apart.
            ("TW", "Europe/Paris", False),
            ("DE", "Asia/Taipei", False),
            ("DE", "Europe/Berlin", False),
            ("GB", "Europe/London", False),
            ("CN", "Asia/Shanghai", False),
            ("TW", "Asia/Shanghai", False),
            ("CN", "Asia/Taipei", False),
            ("HK", "Asia/Hong_Kong", False),
            ("CA", "America/New_York", False),
            ("US", "America/Toronto", False),
            ("US", "America/Mexico_City", False),
            ("US", "Eastern Standard Time (Mexico)", False),
            ("IN", "Asia/Kolkata", False),
            ("TW", None, False),
            (None, "Asia/Taipei", False),
            ("TW", "UTC", False),
            (None, None, False),
        ):
            with self.subTest(country=country, zone=zone), patch.object(usage_consent, "country", return_value=country), patch.object(usage_consent, "clock", return_value=zone):
                self.assertEqual(collected(country, zone), here)
                usage = self.usage(where=None)  # As the program itself looks.
                told = usage.status()
                self.assertEqual(told, {"available": False}) if not here else self.assertEqual((told["on"], told["ask_first"], told["told"]), (True, False, False))
                usage.choose(True)  # Not even if somebody presses it.
                self.assertEqual(usage.on, here)
                self.assertEqual(usage.folder.exists(), here)
                shutil.rmtree(usage.folder, ignore_errors=True)
                usage._database = None

    def test_a_place_is_one_line_more_or_less(self):
        with patch.dict(PLACES, {"NZ": Place("紐西蘭", "New Zealand", re.compile("Pacific/Auckland"))}):
            self.assertTrue(collected("NZ", "Pacific/Auckland") and collected("TW", "Pacific/Auckland"))
            del PLACES["TW"]
            self.assertFalse(collected("TW", "Pacific/Auckland") or collected("NZ", "Asia/Taipei"))

    @unittest.skipIf(places.WINDOWS, "the system says it otherwise there")
    def test_the_computer_says_itself_where_its_clock_is(self):
        with patch.dict(os.environ, {"TZ": ":Asia/Tokyo"}):
            self.assertEqual(usage_consent.clock(), "Asia/Tokyo")
        for at, zone in (
            ("/private/var/db/timezone/tz/2026b.1.0/zoneinfo/Asia/Taipei", "Asia/Taipei"),
            ("/usr/share/zoneinfo/America/Indiana/Knox", "America/Indiana/Knox"),
            ("/etc/localtime", None),
        ):
            with patch.dict(os.environ), patch("os.path.realpath", return_value=at):
                os.environ.pop("TZ", None)
                self.assertEqual(usage_consent.clock(), zone)
        # The page's word counts only for a computer that has none.
        with patch.object(usage_consent, "country", return_value="TW"):
            with patch.object(usage_consent, "clock", return_value=None):
                self.assertTrue(usage_consent.here("Asia/Taipei"))
                self.assertFalse(usage_consent.here(None))
            with patch.object(usage_consent, "clock", return_value="Europe/Paris"):
                self.assertFalse(usage_consent.here("Asia/Taipei"))

    def test_somebody_who_goes_elsewhere_is_left_alone_until_they_are_back(self):
        now = {"here": True}
        usage = self.usage(on=True, where=lambda zone: now["here"])
        self.add(usage, 2)
        self.assertTrue(usage.send())
        self.add(usage, 3)
        now["here"] = False
        self.assertFalse(usage.send())
        self.assertFalse(usage.on)
        self.assertEqual(len(self.server.rows), 2)
        self.assertEqual(usage._db().execute("SELECT count(*) FROM waiting").fetchone()[0], 0)
        # What was sent before can still be deleted, and nothing is asked.
        told = usage.status()
        self.assertEqual((told["here"], told["on"], told["told"], told["can_forget"]), (False, False, True, True))
        # Closed and opened there: still nothing.
        usage.close()
        usage = self.usage(where=lambda zone: now["here"])
        usage.start()
        usage.tell(usage._exported, "run", {"seconds": 1})
        time.sleep(0.3)
        self.assertEqual((usage.on, len(self.server.bodies)), (False, 1))
        self.assertEqual(usage._db().execute("SELECT count(*) FROM waiting").fetchone()[0], 0)
        # Back: as they chose it, without being asked.
        now["here"] = True
        self.assertEqual((usage.status()["on"], usage.status()["told"], usage.on), (True, True, True))
        self.add(usage)
        self.assertTrue(usage.send())
        self.assertEqual(len(self.server.rows), 3)
        # Whoever had turned it off finds it off.
        usage.choose(False)
        now["here"] = False
        usage.look()
        now["here"] = True
        self.assertEqual((usage.status()["on"], usage.status()["told"]), (False, True))

    def test_beside_a_running_clipen_it_is_looked_at_again_and_comes_back_by_itself(self):
        now = {"here": True}
        with patch.object(usage_data, "_WHERE_SECONDS", 0), patch.object(usage_data, "_LOOK_SECONDS", 0.05):
            usage = self.usage(on=True, where=lambda zone: now["here"])
            usage.start()
            for here in (False, True, False, True):
                now["here"] = here
                end = time.monotonic() + 3
                while usage.on != here and time.monotonic() < end:
                    time.sleep(0.02)
                self.assertEqual(usage.on, here)
            usage.close()

    def test_nobody_can_tell_from_the_records_which_film_of_a_problem_report_it_is(self):
        usage = self.usage(on=True)
        run = "editrun_" + "a" * 32
        usage._exported(run, {"seconds": 1})
        key, code = usage._state["key"], usage._state["code"]
        self.assertTrue(usage.send())
        sent, film = self.server.bodies[0], usage._film(run)
        self.assertIn(film, json.dumps(sent))
        self.assertNotIn(key, json.dumps(sent) + json.dumps(usage.status()))
        # Whoever has the records has the code, and a report may name the run: together they still do not give the film's number.
        self.assertNotEqual(film, hashlib.sha256(f"{code}:{run}".encode()).hexdigest()[:12])
        usage.new_code()
        self.assertNotEqual((usage._state["key"], usage._film(run)), (key, film))

    def test_once_a_place_in_europe_is_in_the_list_it_is_asked_first_there(self):
        for country, zone, on in (
            ("TW", "Asia/Taipei", True),
            ("US", "America/New_York", True),
            ("DE", "Europe/Berlin", False),
            ("TW", "Europe/Paris", False),
            ("DE", "Asia/Taipei", False),
            ("GB", "Europe/London", False),
            (None, None, False),
            (None, "UTC", False),
            (None, "Asia/Taipei", True),
            ("TW", None, True),
            ("TW", "America/New_York", True),
        ):
            with self.subTest(country=country, zone=zone), patch("clipen.usage_consent.country", lambda c=country: c), patch("clipen.usage_consent.clock", lambda: None):
                self.assertEqual(starts_on(country, zone), on)
                told = self.usage().status(zone)  # Where it is collected.
                self.assertEqual((told["on"], told["ask_first"], told["told"]), (on, not on, False))

    def test_the_kind_of_computer_says_no_name(self):
        with patch("platform.node", return_value="Dawen-MacBook"):
            self.assertNotIn("Dawen", str(usage_shapes.computer()))
            self.assertLessEqual(set(usage_shapes.computer()), set(usage_shapes.HEAD))


class PageTests(unittest.TestCase):
    """What the page asks of the server."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        folder = Path(self.temporary.name)
        (folder / "index.html").write_text("Clipen", encoding="utf-8")
        authority = LocalSessionAuthority()
        self.app = create_app(ControllerConfig(folder), ProviderStatus("Codex", ProviderState.READY, "ok"), authority)
        session = authority.connect_local_browser()
        self.ours = {
            "origin": "http://localhost:4200",
            "sec-fetch-site": "same-origin",
            "content-type": "application/json",
            "cookie": f"{_session_cookie('http://localhost:4200')}={session.session_token}",
            "x-clipen-csrf": session.csrf_token,
        }
        self.usage = UsageData(folder / "data", destination={"url": "http://127.0.0.1:9/", "notice": 1, "name": "Test"}, where=lambda zone: True)
        self.addCleanup(self.usage.close)

    def ask(self, method, path, body=None, headers=None):
        sent = b"" if body is None else json.dumps(body).encode()
        return asyncio.run(asgi_request(self.app, method, f"/api/system/{path}", self.ours if headers is None else headers, body=sent))

    def test_the_page_reads_it_and_turns_it_off_and_a_stranger_cannot(self):
        self.assertEqual(self.ask("GET", "usage-data").json(), {"available": False})
        with patch.object(usage_data, "_current", self.usage):
            self.assertFalse(self.ask("GET", "usage-data").json()["told"])
            self.assertEqual(self.ask("GET", "usage-data", headers={}).status, 401)
            stranger = {k: v for k, v in self.ours.items() if k != "x-clipen-csrf"}
            for path, body in (("commands/usage-data", {"on": True}), ("commands/usage-data/forget", {}), ("usage-data/features", {"seen": [], "used": []})):
                self.assertEqual(self.ask("POST", path, body, stranger).status, 403)
            for wrong in ({"on": "yes"}, {}, {"on": True, "more": 1}):
                self.assertGreaterEqual(self.ask("POST", "commands/usage-data", wrong).status, 400)
            self.assertFalse(self.usage.told)
            self.assertTrue(self.ask("POST", "commands/usage-data", {"on": True}).json()["on"])
            code = self.usage.status()["code"]
            self.assertNotEqual(self.ask("POST", "commands/usage-data/new-code", {}).json()["code"], code)
            self.assertFalse(self.ask("POST", "commands/usage-data/forget", {}).json()["can_forget"])
            self.assertGreaterEqual(self.ask("POST", "commands/usage-data/other", {}).status, 400)
            self.assertFalse(self.ask("POST", "commands/usage-data", {"on": False}).json()["on"])
            self.assertFalse(self.usage.on)

    def test_the_page_tells_which_features_and_nothing_else(self):
        with patch.object(usage_data, "_current", self.usage):
            self.usage.choose(True)
            self.assertLess(self.ask("POST", "usage-data/features", {"seen": ["note"], "used": ["undo", PRIVATE["words"]]}).status, 300)
            while not self.usage._notes.empty():
                work, what = self.usage._notes.get()
                work(*what)
            self.assertEqual(self.usage._db().execute("SELECT name,seen,used FROM features ORDER BY name").fetchall(), [("note", 1, 0), ("undo", 1, 1)])
            for wrong in ({}, {"seen": "note", "used": []}, {"seen": [], "used": [3]}, {"seen": ["note"] * 200, "used": []}):
                self.assertGreaterEqual(self.ask("POST", "usage-data/features", wrong).status, 400, wrong)

    def test_every_request_a_feature_is_read_off_is_one_the_program_answers(self):
        app = self.app
        while not hasattr(app, "routes"):
            app = app.app
        source = Path(app_module.__file__).read_text(encoding="utf-8")
        for method, fits, feature in usage_features._USED:
            asked = fits.pattern.replace("[^/]+", "x")
            routes = [r.path for r in app.routes if method in (getattr(r, "methods", None) or ()) and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", r.path), asked)]
            self.assertTrue(routes, asked)
            self.assertEqual(usage_features.of(method, asked), feature)
            if all(path.endswith("{operation}") for path in routes):
                self.assertIn(f'"{asked.rsplit("/", 1)[1]}"', source)


if __name__ == "__main__":
    unittest.main()
