"""The Clipen that is open draws for the tools of an AI, and hands them nothing but the one film for it."""

import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import clipen
from clipen.onefilm import browser, drawing, elements, given, outside, turn
from clipen.painting import quiet

KEY, PNG = "0123456789abcdef01234567", b"\x89PNG"
FILM = '<film size="320x180" fps="10"><shot name="s" clip="c1" seconds="1"><layer name="l"><b>字</b></layer></shot></film>'
# Stands in for the program that draws: what it was asked is known afterwards, and it does as `how` says.
DRAWS = """import json, os, sys, time
sys.path.insert(0, {source!r})
from clipen.onefilm.given import Given
how = open({how!r}).read()
if how == "crash": os.write(2, b"the card gave up"); os.abort()
if how == "hang": open({how!r} + ".pid", "w").write(str(os.getpid())); time.sleep(60)
place = Given(*sys.argv[1:4], *map(int, sys.argv[4:]))
for one in place.job()["wanted"]: place.keep(one["file"], b"\\x89PNG"); place.done()
place.answer({{"said": {{}}, "trouble": []}})
"""


@unittest.skipUnless(hasattr(socket, "AF_UNIX") and os.name == "posix", "needs a socket in a folder")
class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.film, self.faces, self.private = self.root / "film", self.root / "fonts", self.root / "Documents"
        for folder in (self.film / "sheets" / KEY, self.film / "frames" / KEY, self.faces / "kai", self.private):
            folder.mkdir(parents=True)
        (self.private / "tax.jpg").write_bytes(b"private")
        (self.film / "frames" / KEY / "00001.jpg").write_bytes(b"frame")
        (self.faces / "kai" / "Kai.ttf").write_bytes(b"face")
        self.enterContext(mock.patch.dict(os.environ, {"CLIPEN_FONT_CACHE": str(self.faces), "CLIPEN_PAINTER": ""}))
        os.environ.pop("CLIPEN_FILM_PAINTER", None)
        self.enterContext(mock.patch("clipen.bootstrap.clipen_data_root", lambda: self.root / "data"))

    def given(self, name=".drawing-a", **job):
        folder = self.film / "sheets" / name
        folder.mkdir(exist_ok=True)
        (folder / "job.json").write_text(json.dumps({"wanted": [], "files": {}, "folders": {}, **job}))
        opened = [os.open(f, os.O_RDONLY) for f in (self.film, self.faces)]
        for one in opened:
            self.addCleanup(os.close, one)
        return given.Given(name, str(self.film), str(self.faces), *opened)


class OnlyThisFilm(Case):
    def test_its_frames_its_typefaces_and_the_page_are_read(self):
        its, frame = self.given(), self.film / "frames" / KEY / "00001.jpg"
        self.assertEqual(its.read(f"clip/{KEY}/00001.jpg", frame), b"frame")
        self.assertEqual(its.read("font/0.ttf", self.faces / "kai" / "Kai.ttf"), b"face")
        carried = next(p for p in drawing.fonts().values() if "rendering" in p.parts)
        self.assertEqual(its.read("font/1.ttf", carried), carried.read_bytes())
        # The page is Clipen's own, whatever file a job names for it.
        self.assertEqual(its.read("page.js", self.private / "tax.jpg"), (drawing.PAGE / "page.js").read_bytes())
        self.assertEqual(json.loads(its.read("job.json", self.private / "tax.jpg"))["wanted"], [])

    def test_nothing_else_is_however_it_is_named(self):
        its, tax = self.given(), self.private / "tax.jpg"
        frames = self.film / "frames"
        (frames / KEY / "00002.jpg").symlink_to(tax)
        os.link(tax, frames / KEY / "00003.jpg")
        (frames / ("a" * 24)).symlink_to(self.private)
        os.mkfifo(frames / KEY / "00004.jpg")
        (self.private / "00001.jpg").write_bytes(b"private")
        (self.faces / "linked").symlink_to(self.private)
        (self.private / "x.ttf").write_bytes(b"private")
        os.link(self.private / "x.ttf", self.faces / "kai" / "x.ttf")
        for address, path in (
            ("a.png", tax),
            (f"clip/{KEY}/00001.jpg", tax),
            (f"clip/{KEY}/00002.jpg", frames / KEY / "00002.jpg"),
            (f"clip/{KEY}/00003.jpg", frames / KEY / "00003.jpg"),
            (f"clip/{KEY}/00004.jpg", frames / KEY / "00004.jpg"),
            (f"clip/{KEY}/00001.jpg", frames / ("a" * 24) / "00001.jpg"),
            (f"clip/{KEY}/00001.jpg", f"{frames}/{KEY}/../../../Documents/00001.jpg"),
            (f"clip/{KEY}/job.json", self.film / "job.json"),
            ("font/0.ttf", tax),
            ("font/0.ttf", self.faces / "linked" / "x.ttf"),
            ("font/0.ttf", self.faces / "kai" / "x.ttf"),
            ("font/0.ttf", f"{self.faces}/../Documents/x.ttf"),
        ):
            with self.subTest(address=address, path=str(path)):
                self.assertIsNone(its.read(address, path))

    def test_the_folders_are_those_there_were_when_the_ai_began(self):
        its = self.given()
        self.film.rename(self.root / "moved")
        self.film.symlink_to(self.private)
        (self.private / "frames" / KEY).mkdir(parents=True)
        (self.private / "frames" / KEY / "00001.jpg").write_bytes(b"private")
        self.assertEqual(its.read(f"clip/{KEY}/00001.jpg", self.film / "frames" / KEY / "00001.jpg"), b"frame")

    def test_pictures_go_to_its_sheets_and_nowhere_else(self):
        footage = self.root / "footage"
        footage.mkdir()
        (footage / "00001.png").write_bytes(b"original")
        (self.film / "sheets" / ("b" * 24)).symlink_to(footage)
        for file in (footage / "00001.png", self.film / "film.html", self.film / "sheets" / KEY / "told.json", f"{self.film}/sheets/{KEY}/../../../footage/00001.png"):
            with self.subTest(str(file)), self.assertRaises(ValueError):
                self.given(wanted=[{"layer": 0, "second": 0, "file": str(file)}]).job()
        with self.assertRaises(OSError):
            self.given().keep(str(self.film / "sheets" / ("b" * 24) / "00001.png"), PNG)
        # A link where the picture is to be is taken away; what it leads to is not touched.
        its, target = self.given(), self.film / "sheets" / KEY / "00001.png"
        for name in ("00001.png", "00001.png.part"):
            (target.parent / name).symlink_to(footage / "00001.png")
        its.keep(str(target), PNG)
        its.same(str(target.with_name("00002.png")), str(target))
        self.assertEqual([target.is_symlink(), target.read_bytes(), target.with_name("00002.png").read_bytes()], [False, PNG, PNG])
        self.assertEqual((footage / "00001.png").read_bytes(), b"original")

    def test_what_a_job_says_of_a_moment_is_a_number(self):
        sheet = str(self.film / "sheets" / KEY / "00001.png")
        with self.assertRaises(ValueError):
            self.given(wanted=[{"layer": "0);alert(1", "second": 0, "file": sheet}]).job()
        self.assertEqual(self.given(wanted=[{"layer": 0, "second": "1", "file": sheet}]).job()["wanted"][0]["second"], 1.0)


class TheRoom(Case):
    def setUp(self):
        super().setUp()
        self.how = self.root / "how"
        self.how.write_text("draws")
        program = self.root / "program.py"
        program.write_text(DRAWS.format(source=str(Path(clipen.__file__).parents[1]), how=str(self.how)))
        started, self.commands = subprocess.Popen, []

        def start(command, **options):
            self.commands.append(command)
            return started([command[0], str(program), *command[3:]], **options)

        self.enterContext(mock.patch.object(outside, "subprocess", types.SimpleNamespace(Popen=start, DEVNULL=subprocess.DEVNULL)))

    def draw(self, name="l"):
        film = elements.read(FILM)
        sheets = drawing.Sheets(self.film / "sheets", film, {}, 10, 1)
        where = sheets.add(film.shots[0].layers[0], (320, 180), 1.0)
        sheets.draw({0: [0, 5]})
        return sorted(p.name for p in where.glob("*.png"))

    def ask(self, room, said):
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(10)
            line.connect(room.where)
            try:
                line.sendall((said if isinstance(said, str) else json.dumps(said)).encode() + b"\n")
            except BrokenPipeError:
                pass  # It hung up before the end of something long. Whatever it answered is read all the same.
            try:
                return line.recv(4096)
            except ConnectionResetError:
                return b""

    def test_the_tools_ask_it_and_it_leaves_nothing_behind(self):
        with outside.Room(self.film) as room, mock.patch.object(drawing, "ROOM", room.where):
            self.assertEqual(self.draw(), ["00000.png", "00005.png"])
        self.assertEqual([c[1:3] for c in self.commands], [["-m", "clipen.onefilm.browser"]])
        self.assertFalse(Path(room.where).parent.exists())
        self.assertEqual([p.name for p in (self.film / "sheets").iterdir() if p.name.startswith(".")], [])

    def test_it_takes_a_job_of_this_film_and_runs_nothing_else(self):
        (self.root / ".drawing-x").mkdir()
        with outside.Room(self.film) as room:
            for folder in (self.root / ".drawing-x", self.film, self.film / "sheets" / KEY, f"{self.film}/sheets/../sheets/.drawing-x", f"{self.film}/sheets/.drawing-x;ls", "--help"):
                self.assertIn(b"no job of this film", self.ask(room, {"folder": str(folder)}))
            for nonsense in ("[]", "{}", "no", json.dumps({"folder": 5}), "x" * 9000):
                self.assertEqual(self.ask(room, nonsense), b"")
        self.assertEqual(self.commands, [])

    def test_one_that_breaks_says_why_at_once(self):
        self.how.write_text("crash")
        with outside.Room(self.film) as room, mock.patch.object(drawing, "ROOM", room.where):
            began = time.monotonic()
            with self.assertRaisesRegex(drawing.NotDrawn, "ended with -6.*the card gave up"):
                self.draw()
            self.assertLess(time.monotonic() - began, 10)
            self.how.write_text("draws")
            self.assertEqual(len(self.draw()), 2)

    def test_one_that_hangs_is_ended_with_whoever_asked(self):
        self.how.write_text("hang")
        with outside.Room(self.film) as room, mock.patch.object(drawing, "ROOM", room.where), mock.patch.object(drawing, "HUNG", 1), mock.patch.object(drawing, "SILENCE", 2):
            with self.assertRaisesRegex(drawing.NotDrawn, "took more than 2 s"):
                self.draw()
            pid = int(Path(f"{self.how}.pid").read_text())
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    break
            else:
                self.fail("it goes on")

    def test_where_nobody_is_any_more_it_is_said_and_no_browser_is_started_here(self):
        with outside.Room(self.film) as room:
            pass
        with mock.patch.object(drawing, "ROOM", room.where), mock.patch.object(drawing.subprocess, "Popen", side_effect=AssertionError("started here")):
            with self.assertRaisesRegex(drawing.NotDrawn, "does not answer"):
                self.draw()

    def test_more_than_it_has_room_for_waits(self):
        with mock.patch.object(outside, "MOST", 1), outside.Room(self.film) as room, mock.patch.object(drawing, "ROOM", room.where):
            self.how.write_text("hang")
            line = quiet.Asked(room.where, self.film / "sheets" / ".drawing-y")
            for _ in range(200):
                if self.commands:
                    break
                time.sleep(0.02)
            self.how.write_text("draws")
            self.assertIn(b"full", self.ask(room, {"folder": str(self.film / "sheets" / ".drawing-z")}))
            threading.Timer(0.5, line.kill).start()
            self.assertEqual(len(self.draw()), 2)

    def test_the_ai_is_given_tools_that_know_where_to_ask(self):
        asked = []

        class Adapter:
            _attempt_root = self.root

            def execute(self, attempt, cancel):
                asked.append(attempt.server)
                asked.append(Path(attempt.server[attempt.server.index("--room") + 1]).is_socket())
                return types.SimpleNamespace(usage=None)

        job = types.SimpleNamespace(folder=self.film, said={"language": "en"}, read=lambda name: "", keep=lambda *_: None)
        with mock.patch.object(turn, "prompt", lambda *_: "x"):
            turn.ask(job, Adapter(), second=False)
            self.assertTrue(asked[1])
            # The app has its own way.
            with mock.patch.dict(os.environ, {"CLIPEN_FILM_PAINTER": '["app"]'}):
                Adapter.execute = lambda self, attempt, cancel: asked.append(attempt.server) or types.SimpleNamespace(usage=None)
                turn.ask(job, Adapter(), second=False)
        self.assertNotIn("--room", asked[2])

    def test_a_process_that_draws_itself_does_as_before(self):
        self.assertIsNone(drawing.ROOM)
        with tempfile.TemporaryDirectory() as folder:
            place = browser.Here(Path(folder))
            place.keep(f"{folder}/a.png", PNG)
            place.same(f"{folder}/b.png", f"{folder}/a.png")
            place.answer({"trouble": []})
            self.assertEqual(sorted(os.listdir(folder)), ["a.png", "b.png", "result.json"])


if __name__ == "__main__":
    unittest.main()
