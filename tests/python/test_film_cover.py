"""The cover that is saved beside an exported film: who chose it, that it stays the same picture while the film becomes another, that it
is taken out of the exported file, and that nothing about it keeps a film from anybody."""

import base64
import subprocess
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np
import test_one_film

from clipen.editing import cover, film_elements, film_export
from clipen.editing.workbench import edit, state
from clipen.i18n import speaking
from clipen.onefilm import cover as pictures
from clipen.onefilm import drawing, elements, paper
from clipen.projects import ProjectError

LONG = 64  # So many blocks across say which second of its footage a picture is.
TITLE = '<div style="position:absolute;left:0;top:0;width:100%;height:50%;background:#00ff00"><b>週末小店</b></div>'


def film(*shots, more=""):
    return f'<film size="1920x1080">{"".join(shots)}{more}</film>'


def shot(name, clip="c1", begins=0, seconds=1):
    return f'<shot name="{name}" clip="{clip}" from="{begins}" seconds="{seconds}"/>'


def over(says="先紅再藍。", **said):
    return "hand_over", {"says": says, "missing": [], **said}


def opened(path):
    # By its data: on Windows OpenCV opens no file with Chinese in its name.
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


class DocumentTests(unittest.TestCase):
    TEXT = film(shot("a"), shot("b", "c2", 1, 2))

    def test_a_cover_stands_in_the_document_and_never_spoils_it(self):
        text = paper.with_cover(self.TEXT, {"shot": "b", "at": 1.5, "html": "<b>字</b>", "on": True})
        read = elements.read(text)
        self.assertEqual({k: read.cover[k] for k in ("shot", "at", "html", "on", "wrong")}, {"shot": "b", "at": 1.5, "html": "<b>字</b>", "on": True, "wrong": None})
        self.assertEqual(len(read.shots), 2)
        # One takes the place of the other, and without it the document is what it was.
        self.assertEqual(paper.with_cover(text, {"shot": "a", "at": 0, "html": "", "on": False}).count("<cover"), 1)
        self.assertEqual("".join(paper.with_cover(text, None).split()), "".join(self.TEXT.split()))
        for wrong in ('<cover shot="gone" at="1"/>', '<cover shot="a" at="soon"/>', "<cover/>", '<cover shot="a" at="1" colour="red"><b>x</b></cover>'):
            self.assertTrue(elements.read(self.TEXT.replace("</film>", wrong + "</film>")).cover["wrong"], wrong)

    def test_it_is_followed_by_what_is_in_the_picture(self):
        was = pictures.there(elements.read(self.TEXT), {"shot": "b", "at": 0.5})
        self.assertEqual((was["frame"], was["clip"], was["second"]), (45, "c2", 1.5))
        now = lambda *shots: (pictures.again(elements.read(film(*shots)), was) or {}).get("frame")
        self.assertEqual(now(shot("a", seconds=2), shot("b", "c2", 1, 2)), 75)  # What came before became longer.
        self.assertEqual(now(shot("new", "c2", 1.2, 1), shot("a")), 9)  # Another shot shows it now.
        self.assertEqual(now(shot("a"), shot("b", "c2", 2, 2)), None)  # That second was cut away.
        self.assertEqual(now(shot("a")), None)

    def test_a_picture_nobody_chose_is_away_from_joins_and_words(self):
        text = film(shot("a", seconds=2), '<join seconds="1" zoom="2"/>', shot("b", "c2", 0, 2), more="")
        frames = [frame for frame, free in pictures.quiet(elements.read(text), [(0.0, 1.0, "字")])]
        self.assertTrue(30 <= frames[0] < 45 and frames[1] > 75, frames)

    def test_who_chose_it_counts(self):
        read = elements.read
        first, _ = cover.follow({}, read(paper.with_cover(self.TEXT, {"shot": "a", "at": 0.5, "html": TITLE, "on": False})), None, None)
        self.assertEqual((first["ai"]["frame"], first["title"]), (15, {"by": "ai", "html": TITLE, "on": False}))
        mine = {**first, "person": pictures.there(read(self.TEXT), {"shot": "b", "at": 1}), "title": {"by": "person", "html": "<b>我的</b>", "on": True}}
        text = cover.into(self.TEXT, mine)
        given = read(text).cover
        self.assertEqual((given["shot"], given["at"], given["html"], given["on"]), ("b", 1, "<b>我的</b>", True))
        self.assertIn("the picture and its title", cover.told_of(mine))
        self.assertIsNone(cover.told_of(first))
        # Left as it was given; another that nobody asked for; and one that was asked for.
        same, _ = cover.follow(mine, read(text), given, None)
        self.assertEqual((same["person"]["frame"], same["ai"]["frame"], same["title"]), (60, 15, mine["title"]))
        other = paper.with_cover(self.TEXT, {"shot": "a", "at": 0.2, "html": "<b>AI</b>", "on": False})
        kept, gone = cover.follow(mine, read(other), given, None)
        self.assertEqual((kept["person"]["frame"], kept["title"]["html"], gone), (60, "<b>我的</b>", False))
        asked, gone = cover.follow(mine, read(other), given, "one")
        self.assertEqual((asked.get("person"), asked["ai"]["frame"], asked["title"]["html"], gone), (None, 6, "<b>AI</b>", False))
        # What the person chooses after that, while the shots are still being made, is theirs again.
        later = {**asked, "person": mine["person"]}
        self.assertEqual(cover.follow(later, read(other), given, "one")[0]["person"]["frame"], 60)
        # The same picture once more, asked for in another request.
        self.assertEqual(cover.follow(later, read(other), given, "two")[0].get("person"), None)
        # Cut away: told, but not while the film is only half there.
        short = read(film(shot("a")))
        half, gone = cover.follow(mine, short, given, None, bare=True)
        self.assertEqual((half.get("person"), gone), (None, False))
        self.assertEqual(cover.follow(half, read(text), given, None)[0]["person"]["frame"], 60)
        whole, gone = cover.follow(half, short, given, None)
        self.assertEqual((whole.get("person"), gone), (None, True))


class CoverTests(unittest.TestCase):
    Films = test_one_film.OneFilmTests
    checked, opened, ended, start, refine, events = Films.checked, Films.opened, Films.ended, Films.start, Films.refine, Films.events
    del Films

    def setUp(self):
        test_one_film.OneFilmTests.setUp(self)
        # Footage whose every picture says which one it is: so many of the blocks across are light.
        folder = Path(self.projects.get_project(self.project).directories[0].canonical_path)
        for n, row in enumerate((0, 1)):
            path = folder / f"{n}.mp4"
            path.unlink()
            light = f"if(lt(X,1+floor(N/2))*lt(abs(Y-{9 + 18 * row}),9),225,if(lt(Y,18)*{row}+gte(Y,18)*{1 - row},60,30))"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={LONG}x36:r=30:d=4,geq=lum='{light}':cb=128:cr=128,scale=1280:720:flags=neighbor", "-f", "lavfi", "-i", "sine=300:d=4"]
                + ["-pix_fmt", "yuv420p", "-crf", "8", "-c:a", "aac", str(path)],
                check=True,
            )
        self.checked(self.projects.get_project(self.project))
        reveal = mock.patch("clipen.editing.resolve_export.reveal")
        reveal.start()
        self.addCleanup(reveal.stop)

    def second(self, picture):
        """(which clip, and which second of it) a picture shows."""
        grey = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
        rows = [grey[round(grey.shape[0] * at)] for at in (0.25, 0.75)]
        clip = int(np.median(rows[1][-20:]) > np.median(rows[0][-20:]))
        clip = max((0, 1), key=lambda n: int((rows[n] > 150).sum()))
        return clip, (round(float((rows[clip] > 150).mean()) * LONG) - 1) / 15

    def look(self, run):
        run = self.repository.get(self.project, run.run_id)
        return cover.look(self.repository, self.project, run.run_id, run.current_revision_id)

    def choose(self, run, **said):
        run = self.repository.get(self.project, run.run_id)
        cover.choose(self.repository, self.project, run.run_id, run.current_revision_id, said)

    def shown(self, run):
        data = base64.b64decode(self.look(run)["picture"].partition(",")[2])
        return self.second(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR))

    def export(self, run, side=1080):
        film_export.start(self.repository, self.project, run.run_id, side, "high")
        until = time.monotonic() + 60
        while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual((job["state"], job["error"]), ("succeeded", None))
        return job

    def near(self, told, clip, second):
        self.assertEqual(told[0], clip)
        self.assertAlmostEqual(told[1], second, delta=0.07)

    def test_the_picture_a_person_chose_goes_with_the_film(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 2), shot("b", "c2", 1, 2))}), over(cover={"shot": "a", "at": 1}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"], self.look(run)["chosen"]), (30, "ai", False))
        self.near(self.shown(run), 0, 1.0)
        job = self.export(run)
        path = Path(job["cover"]["path"])
        self.assertEqual((path.name, job["cover"]["lacks"]), (f"{Path(job['path']).stem} 封面.jpg", None))
        saved = opened(str(path))
        self.assertEqual(saved.shape, (1080, 1920, 3))
        self.near(self.second(saved), 0, 1.0)

        self.choose(run, frame=75)
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (75, "person"))
        self.near(self.shown(run), 1, 1.5)
        first = self.repository.get(self.project, run.run_id).current_revision_id

        # An AI makes what comes before it shorter, and offers another cover that nobody asked for.
        change = lambda find, put: ("change_film", {"changes": [{"find": find, "replace": put}]})
        run = self.refine(run, "前面短一點", change(shot("a", "c1", 0, 2), shot("a", "c1", 0, 1)), over(cover={"shot": "a", "at": 0.5}))
        self.assertIn("they ask for another now", self.prompts[-1])
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (45, "person"))
        self.near(self.shown(run), 1, 1.5)

        # Saved twice, the first is still there; at another size it is as large as that film.
        again, small = self.export(run), self.export(run, 720)
        self.assertNotEqual(again["cover"]["path"], job["cover"]["path"])
        self.assertEqual((path.is_file(), opened(small["cover"]["path"]).shape), (True, (720, 1280, 3)))
        self.near(self.second(opened(again["cover"]["path"])), 1, 1.5)

        # Its shot goes: another picture, and it is said.
        run = self.refine(run, "後面換掉", change(shot("b", "c2", 1, 2), shot("b", "c2", 2.5, 1)), over())
        self.assertNotEqual(self.look(run)["by"], "person")
        self.assertIn("你選的封面那一格被剪掉了，換了一格。", self.events(run, "succeeded")[-1]["report"]["notices"] if self.events(run, "succeeded") else str(self.coordinator.status(self.project)))
        # The earlier film has the cover it had.
        now = self.repository.get(self.project, run.run_id).current_revision_id
        edit(self.repository, self.project, run.run_id, "restore_revision", {"revision_id": first, "summary": "還原"}, now, str(uuid.uuid4()))
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (75, "person"))
        self.near(self.shown(run), 1, 1.5)
        # And the one that was chosen for the person comes back when they take theirs away.
        self.choose(run, frame=None)
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (30, "ai"))

    def test_nobody_chose_and_what_goes_wrong_keeps_no_film(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1), shot("b", "c2", 1, 1))}), over(cover={"shot": "nowhere", "at": 9}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        # Saving the film chooses one without noting it, and it is the one the page shows.
        noted = lambda: {path.name: path.read_bytes() for path in (self.projects.root / self.project / "added-footage" / ".films").iterdir()}
        before = noted()
        with speaking("en"):
            job = self.export(run)
        self.assertEqual(noted(), before)
        told = self.look(run)
        self.assertEqual((told["by"], self.look(run)["frame"]), ("auto", told["frame"]))
        clip, second = self.second(opened(job["cover"]["path"]))
        self.near(self.shown(run), clip, second)
        self.assertTrue(job["cover"]["path"].endswith(" cover.jpg"))
        with mock.patch("clipen.editing.cover._still", side_effect=RuntimeError("no")):
            job = self.export(run)
        self.assertEqual((job["cover"], Path(job["path"]).is_file()), ({"path": None, "lacks": "picture"}, True))
        # A title that cannot be drawn leaves the picture.
        self.choose(run, words={"": "週末小店"}, title_on=True)
        with mock.patch("clipen.onefilm.drawing.Sheets.draw", side_effect=drawing.NotDrawn("no")):
            job = self.export(run)
        self.assertEqual(job["cover"]["lacks"], "title")
        self.assertTrue(Path(job["cover"]["path"]).is_file())
        # A file damaged by whatever is as good as none.
        for kept in (self.projects.root / self.project / "added-footage" / ".films").glob("*.cover.json"):
            kept.write_text("[broken", encoding="utf-8")
        self.assertEqual(self.look(run)["by"], "auto")

    def test_what_a_person_moves_in_the_film_leaves_its_cover(self):
        card = '<layer name="card"><div style="position:absolute;left:200px;top:100px;width:300px;height:120px;background:#fff"></div></layer>'
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1), shot("b", "c2", 1, 1).replace("/>", f">{card}</shot>"))}), over(cover={"shot": "a", "at": 0.5}))
        self.choose(run, frame=40)
        self.assertEqual(state(self.repository, self.project, run.run_id)["cover"], {"frame": 40, "chosen": True})
        one = next(e for e in state(self.repository, self.project, run.run_id)["in_the_picture"] if e["name"] == "card")
        moved = film_elements.move(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), {one["id"]: {"by": [300, 0], "from": [200, 100]}}, wait=True)
        self.assertEqual(moved["state"], "done", moved)
        self.assertEqual(state(self.repository, self.project, run.run_id)["cover"], {"frame": 40, "chosen": True})
        self.choose(run, frame=None)
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (15, "ai"))

    def test_a_film_made_the_earlier_way_has_a_cover_too(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1), shot("b", "c2", 1, 1))}), over())
        with mock.patch("clipen.editing.cover.one_film.known_of", return_value=None):
            until = time.monotonic() + 30
            while not self.look(run)["picture"] and time.monotonic() < until:
                time.sleep(0.2)
            self.assertIsNotNone(self.look(run)["picture"])
            self.assertEqual(self.look(run)["by"], "auto")
            self.choose(run, frame=45, words={"": "週末小店"}, title_on=True)
            told = self.look(run)
            self.assertEqual((told["frame"], told["by"], told["title"]["texts"], told["title"]["wrong"]), (45, "person", ["週末小店"], False))
            self.near(self.shown(run), 1, 1.5)
            job = self.export(run)
        self.assertEqual(job["cover"]["lacks"], None)
        self.assertEqual(opened(job["cover"]["path"]).shape, (1080, 1920, 3))

    def test_what_the_page_sends_is_checked(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1))}), over())
        for wrong in ({}, {"frame": -1}, {"frame": 30}, {"frame": True}, {"title_on": 1}, {"words": {}}, {"words": {"": "  "}}, {"words": {"": "字" * 200}}, {"other": 1}):
            with self.assertRaises(ProjectError, msg=str(wrong)):
                self.choose(run, **wrong)
        with self.assertRaises(ProjectError):
            cover.look(self.repository, self.project, run.run_id, "tlrev_other")

    def test_a_title_is_shown_only_when_wanted_and_its_words_are_the_persons_to_change(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1), shot("b", "c2", 1, 1))}), over(cover={"shot": "a", "at": 0.5, "title": TITLE}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        told = self.look(run)["title"]
        self.assertEqual((told["on"], told["there"], told["texts"]), (False, True, ["週末小店"]))
        green = lambda picture: float(((picture[..., 1] > 200) & (picture[..., 0] < 80)).mean())
        self.assertEqual(green(opened(self.export(run)["cover"]["path"])), 0)
        self.choose(run, title_on=True)
        self.choose(run, words={"週末小店": "平日也開"})
        told = self.look(run)["title"]
        self.assertEqual((told["on"], told["texts"], told["wrong"]), (True, ["平日也開"], False))
        job = self.export(run)
        self.assertGreater(green(opened(job["cover"]["path"])), 0.4)
        # An AI that changes the film leaves the title the person made of it.
        run = self.refine(run, "後面短一點", ("change_film", {"changes": [{"find": 'from="1" seconds="1"', "replace": 'from="1" seconds="0.5"'}]}), over(cover={"shot": "b", "at": 0.2, "title": TITLE}))
        told = self.look(run)
        self.assertEqual((told["title"]["on"], told["title"]["texts"]), (True, ["平日也開"]))
        # Asked for by the person, it is the AI's.
        run = self.refine(run, "封面換第二顆，不要字", over(cover={"shot": "b", "at": 0.2, "title": TITLE, "title_on": False, "asked": True}))
        told = self.look(run)
        self.assertEqual((told["frame"], told["by"], told["title"]["on"], told["title"]["texts"]), (36, "ai", False, ["週末小店"]))

    def test_a_title_takes_the_place_of_what_is_written_there(self):
        """The same picture with the title, without the card and the caption that stand in it; without the title it is the film's own."""
        block = lambda x, y, colour, says, more="": f'<div style="position:absolute;left:{x}px;top:{y}px;width:400px;height:120px;background:{colour};{more}">{says}</div>'
        card = f'<layer name="card">{block(100, 700, "#ff0000", "開店了", "font-size:80px;color:#fff")}</layer>'
        logo = f'<layer name="logo">{block(1400, 700, "#0000ff", "")}</layer>'
        # Its colour fills the picture, and only what it says goes.
        board = '<layer name="board"><div style="position:absolute;inset:0;background:#808000"><b style="position:absolute;left:700px;top:400px;font-size:300px;color:#ff00ff">地圖</b></div></layer>'
        text = film(shot("a", "c1", 0, 1).replace("/>", f">{logo}</shot>"), shot("b", "c2", 1, 1).replace("/>", f">{board}</shot>"), more="<over>" + card.replace('name="card"', 'name="card" seconds="0.8"') + "</over>")
        run = self.start(("write_film", {"film": text}), over(cover={"shot": "a", "at": 0.5, "title": TITLE}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        share = lambda picture, b, g, r: float((np.abs(picture.astype(int) - (b, g, r)).max(axis=2) < 60).mean())
        red, blue, green, pink = (0, 0, 255), (255, 0, 0), (0, 255, 0), (255, 0, 255)

        def shown():
            told = self.look(run)
            self.assertFalse(told["title"].get("failed") or told["title"].get("words_stay"), told["title"])
            return cv2.imdecode(np.frombuffer(base64.b64decode(told["picture"].partition(",")[2]), np.uint8), cv2.IMREAD_COLOR)

        saved = lambda side=1080: opened(self.export(run, side)["cover"]["path"])
        for picture in (shown(), saved()):
            self.assertGreater(min(share(picture, *red), share(picture, *blue)), 0.01)
        self.choose(run, title_on=True)
        for picture, wide in ((shown(), 960), (saved(), 1920), (saved(720), 1280)):
            self.assertEqual(picture.shape[1], wide)
            self.assertLess(share(picture, *red), 0.0005)
            self.assertGreater(min(share(picture, *blue), share(picture, *green)), 0.01)
        self.choose(run, frame=45, title_on=False)
        self.assertGreater(share(shown(), *pink), 0.01)
        self.choose(run, title_on=True)
        self.assertLess(share(shown(), *pink), 0.0005)
        self.assertGreater(share(shown(), 0, 128, 128), 0.3)
        # What cannot be made without its words has the title over it all the same, and says so.
        cover._bare.clear()
        with mock.patch("clipen.onefilm.cover.unwritten", side_effect=RuntimeError("no")):
            told = self.look(run)["title"]
            self.assertEqual((told["words_stay"], told["wrong"], told.get("failed")), (True, False, None))
            self.assertEqual(self.export(run)["cover"]["lacks"], None)

    def test_the_ai_sees_the_cover_it_writes_once(self):
        with_cover = paper.with_cover(film(shot("a", "c1", 0, 1)), {"shot": "a", "at": 0.5, "html": TITLE, "on": False})
        seen = []

        def write(table):
            answer = table.call("write_film", {"film": with_cover})
            seen.append((answer.payload.get("cover"), len(answer.images), opened(str(answer.images[-1]))))
            answer = table.call("change_film", {"changes": [{"find": 'seconds="1"', "replace": 'seconds="0.8"'}]})
            seen.append(answer.payload.get("cover"))

        run = self.start(write, over())
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("the last picture is the cover, with its title", seen[0][0])
        self.assertGreater(float(((seen[0][2][..., 1] > 200) & (seen[0][2][..., 0] < 80)).mean()), 0.4)
        self.assertIsNone(seen[1])
        self.assertEqual((self.look(run)["frame"], self.look(run)["by"]), (15, "ai"))

    def test_an_ai_writes_the_title_when_it_is_asked_to(self):
        run = self.start(("write_film", {"film": film(shot("a", "c1", 0, 1))}), over())
        asked = []

        class Writes:
            provider_id, _attempt_root = "stand-in", self.attempts
            answers = ['<div style="position:absolute;left:1800px;top:0;font-size:200px;color:#fff">太長的標題</div>', TITLE]

            def probe(self):
                return SimpleNamespace(available=True)

            def execute(self, attempt, cancel):
                asked.append((attempt.prompt, opened(str(attempt.images[0])), attempt.light))
                return SimpleNamespace(payload={"html": self.answers.pop(0)}, usage=None)

        def wrote(adapter):
            now = self.repository.get(self.project, run.run_id)
            cover.write(self.repository, self.project, run.run_id, now.current_revision_id, adapter)
            until = time.monotonic() + 60
            while (told := self.look(run))["writing"] and told["writing"]["state"] == "asking" and time.monotonic() < until:
                time.sleep(0.05)
            return told

        told = wrote(Writes)
        self.assertEqual((told["writing"], told["title"]["on"], told["title"]["texts"]), (None, True, ["週末小店"]))
        # What ran out of the picture was given back once, and no more than a small question was asked.
        self.assertEqual((len(asked), all(light for *_, light in asked)), (2, True))
        self.assertIn("runs out of the picture", asked[1][0])
        # Another picture costs nothing by itself; a title asked for after that is laid out for the picture there is now.
        self.choose(run, frame=24)
        self.assertEqual((len(asked), self.look(run)["title"]["texts"]), (2, ["週末小店"]))
        Writes.answers = [TITLE.replace("週末小店", "平日也開")]
        self.assertEqual(wrote(Writes)["title"]["texts"], ["平日也開"])
        self.near(self.second(asked[2][1]), 0, 0.8)
        self.assertIn("anew for the one you see", asked[2][0])
        self.assertIn("週末小店", asked[2][0])

        def none():
            raise ProjectError("ai_unavailable", "請重新啟動 Clipen，才能請 AI 看。", status_code=503)

        told = wrote(none)
        self.assertEqual((told["writing"]["state"], told["title"]["texts"]), ("failed", ["平日也開"]))


if __name__ == "__main__":
    unittest.main()
