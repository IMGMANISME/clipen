"""What a person does by hand on the timeline, in a film that is really made: what is seen afterwards, what comes back, and what an AI is told."""

import base64
import subprocess
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
import test_one_film as whole
from test_one_film import DONE

from clipen.editing import cover, film_elements, one_film, refinement_references, workbench
from clipen.projects import mounts

BOX = '<div style="position:absolute;left:{}px;top:100px;width:300px;height:120px;background:{}"></div>'
FILM = f"""<film size="1920x1080"><style>@keyframes in{{from{{opacity:0}}}}@keyframes out{{to{{opacity:0}}}}</style>
<shot name="a" clip="c1" seconds="1"><layer name="card">{BOX.format(200, "#fff")}</layer></shot>
<join seconds=".2" open="fade"/>
<shot name="b" clip="c2" seconds="1"><layer name="gone-soon"><div style="position:absolute;left:1000px;top:600px;width:200px;height:200px;background:#0f0;animation:out .1s .9s both"></div></layer></shot>
<shot name="c" clip="c1" from="2" seconds="1" camera="zoom: 1 -> 1.3; shake: .1" look="exposure: -1"/></film>"""


class ByHandFilmTests(unittest.TestCase):
    for _name in ("setUp", "checked", "opened", "ended", "start", "refine", "events", "played"):
        locals()[_name] = getattr(whole.OneFilmTests, _name)

    def begin(self, film=FILM):
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        return run.run_id

    def state(self, run):
        return workbench.state(self.repository, self.project, run)

    def now(self, run):
        return self.repository.get(self.project, run).current_revision_id

    def do(self, run, *changes):
        done = film_elements.edit(self.repository, self.project, run, self.now(run), str(uuid.uuid4()), list(changes), wait=True)
        self.assertEqual(done["state"], "done", done)

    def ids(self, run):
        return {e["name"] or f"{e['kind']}/{e['shot']}": e["id"] for e in self.state(run)["in_the_picture"]}

    def seen(self, *frames):
        """[(the mean colour as red, green, blue, the box of what is nearly white)] of these frames as the person sees them."""
        until = time.monotonic() + 60
        while self.coordinator.status(self.project)["production"]["preview"]["state"] in ("queued", "running") and time.monotonic() < until:
            time.sleep(0.1)
        reader, found = cv2.VideoCapture(str(self.played())), []
        for frame in frames:
            reader.set(cv2.CAP_PROP_POS_FRAMES, frame)
            picture = reader.read()[1]
            found.append((tuple(int(v) for v in picture[900, 300][::-1]), cv2.boundingRect((picture.min(axis=2) > 200).astype(np.uint8)), picture))
        self.length = int(reader.get(cv2.CAP_PROP_FRAME_COUNT))
        return found

    def test_what_is_taken_out_is_gone_comes_back_and_is_not_put_back_by_an_ai(self):
        run = self.begin()
        first, asked = self.now(run), len(self.prompts)
        shots = [i.item_id for i in self.repository.current_revision(self.project, run).timeline.tracks[0].items]
        note = {"reference_id": str(uuid.uuid4()), "kind": "change", "item_id": shots[2], "start_offset_frames": 3, "duration_frames": 9, "note": "亮一點", "at_offset_frames": 5}
        refinement_references.update(self.repository, self.project, run, first, 0, str(uuid.uuid4()), note)
        ids = self.ids(run)
        self.do(run, {"id": ids["card"], "gone": True}, {"id": ids["join/b"], "gone": True}, {"id": ids["shot/c"], "gone": "look"}, {"id": ids["shot/c"], "gone": "shake"})
        self.assertEqual(self.seen(15)[0][1][2], 0)
        self.assertEqual(self.length, 90)
        said = self.state(run)
        self.assertEqual(sorted((e["kind"], [f["is"] for f in e.get("facts") or ()]) for e in said["in_the_picture"]), [("graphic", []), ("shot", ["zoom"])])
        self.assertIn("刪除「card」、刪除轉場、刪除調色 等 4 項", said["history"][0]["label"])
        self.assertIn("刪除「card」、刪除轉場", said["history"][0]["changes"])
        # A note stays with its shot though every version is another file.
        self.assertEqual([n["current_range"]["at_frame"] for n in said["references"]["items"]], [65])
        self.do(run, {"shot": self.shots(run)[1], "gone": True})
        self.seen(5)
        self.assertEqual((self.length, [n["current_range"]["at_frame"] for n in self.state(run)["references"]["items"]]), (60, [35]))
        self.assertEqual(len(self.prompts), asked)
        after = self.refine(self.repository.get(self.project, run), "亮一點", ("change_film", {"changes": [{"find": 'clip="c1" seconds="1"', "replace": 'clip="c1" seconds="1" look="exposure: .3"'}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        for part in ("taken_out_by_hand", "card (a)", "the look of c", "the shot b", "they stay out"):
            self.assertIn(part, self.prompts[-1])
        self.assertEqual([e["kind"] for e in self.state(run)["in_the_picture"] if e["kind"] != "shot"], [])
        # Back to how it was, all of it.
        workbench.edit(self.repository, self.project, run, "restore_revision", {"revision_id": first, "summary": "x"}, self.now(run), str(uuid.uuid4()))
        self.assertEqual(self.ids(run), ids)
        self.assertEqual(self.state(run)["moved_by_hand"], [])

    def test_while_the_disk_of_the_footage_is_away_the_film_stays_and_what_needs_it_says_so(self):
        run = self.begin()
        first, asked = self.now(run), len(self.prompts)
        footage = self.projects.root.parent / "footage"
        away = self.attempts / "drawer"  # Not beside it: there it would be the same disk under another name, and found.
        with mock.patch.object(mounts, "root_of", lambda path: footage if footage in (Path(path), *Path(path).parents) else None), mock.patch.object(mounts, "is_away", lambda path: not footage.exists()):
            subprocess.run(["mv", str(footage), str(away)], check=True)
            self.assertGreater(self.seen(10)[0][0][0], 150)
            ids = self.ids(run)
            done = film_elements.edit(self.repository, self.project, run, first, str(uuid.uuid4()), [{"id": ids["card"], "gone": True}], wait=True)
            self.assertEqual((done["state"], self.now(run)), ("failed", first))
            self.assertIn("素材磁碟「footage」未連接", done["error"])
            with self.assertRaisesRegex(film_elements.ProjectError, "未連接") as refused:
                self.coordinator.refine(self.project, run, str(uuid.uuid4()), first, "亮一點", True)
            self.assertEqual((refused.exception.code, len(self.prompts)), ("footage_away", asked))
            # The last shot is in no other: nothing has to be read for it to go.
            self.do(run, {"shot": self.shots(run)[2], "gone": True})
            self.assertEqual(self.seen(5) and self.length, 60)
            subprocess.run(["mv", str(away), str(footage)], check=True)
            self.do(run, {"id": self.ids(run)["card"], "gone": True})
            self.assertEqual(self.seen(15)[0][1][2], 0)

    def shots(self, run):
        return [i.item_id for i in self.repository.current_revision(self.project, run).timeline.tracks[0].items]

    def test_the_last_shot_stays_and_what_cannot_be_done_changes_nothing(self):
        run = self.begin('<film size="1920x1080"><shot name="a" clip="c1" seconds="1"/></film>')
        first = self.now(run)
        with self.assertRaisesRegex(film_elements.ProjectError, "至少要留一個"):
            self.do(run, {"shot": self.shots(run)[0], "gone": True})
        self.assertEqual(self.now(run), first)

    def test_shots_in_another_order_show_what_is_theirs(self):
        run = self.begin()
        a, b, c = self.shots(run)
        self.do(run, {"order": [b, a, c]})
        (one, _, _), (two, white, _) = self.seen(10, 45)
        self.assertGreater(one[2], 150)  # Blue first, then red with its card.
        self.assertGreater(two[0], 150)
        self.assertEqual(white, (200, 100, 300, 120))
        self.assertEqual(self.length, 90)
        said = self.state(run)
        self.assertEqual([(e["name"], e["start_frame"]) for e in said["in_the_picture"] if e["kind"] == "graphic"], [("gone-soon", 0), ("card", 30)])
        self.assertIn("換了片段順序", said["history"][0]["label"])

    def test_the_cover_goes_where_its_shot_goes_and_is_away_with_it(self):
        run = self.begin(FILM.replace("</film>", '<cover shot="c" at=".5"/></film>'))
        of = lambda: cover.read(one_film.known_of(self.projects, self.project, self.repository.current_revision(self.project, run).timeline)["html"].with_suffix(".cover.json")).get("ai")
        self.assertEqual((of()["shot"], of()["frame"]), ("c", 75))
        a, b, c = self.shots(run)
        self.do(run, {"order": [c, a, b]})
        self.assertEqual((of()["shot"], of()["frame"]), ("c", 15))
        self.do(run, {"shot": self.shots(run)[0], "gone": True})
        self.assertIsNone(of())

    def test_a_cover_with_a_title_goes_along_with_whatever_is_done_to_the_film(self):
        """The picture the person chose, without what is written in the film there, and their title: when the card in it is made larger, put
        at another time and taken out, when its shot goes elsewhere, and when that shot is taken out and comes back."""
        card = '<layer name="card"><div style="position:absolute;left:200px;top:600px;width:400px;height:160px;background:#fff;color:#000;font-size:90px">開店了</div></layer>'
        logo = f'<layer name="logo">{BOX.format(1400, "#0f0").replace("top:100px", "top:700px")}</layer>'
        run = self.begin(f'<film size="1920x1080"><shot name="a" clip="c1" seconds="1">{card}{logo}</shot><shot name="b" clip="c2" seconds="1"/><shot name="c" clip="c1" from="2" seconds="1" look="exposure: -1"/></film>')
        cover.choose(self.repository, self.project, run, self.now(run), {"frame": 12, "title_on": True, "words": {"": "週末小店"}})
        share = lambda picture, colour: float((np.abs(picture.astype(int) - colour).max(axis=2) < 60).mean())
        green, white, red = (0, 255, 0), (255, 255, 255), (0, 0, 255)

        def look():
            told = cover.look(self.repository, self.project, run, self.now(run))
            self.assertFalse(told["title"].get("words_stay") or told["title"].get("failed"), told["title"])
            self.assertEqual((told["title"]["on"], told["title"]["texts"]), (True, ["週末小店"]))
            picture = cv2.imdecode(np.frombuffer(base64.b64decode(told["picture"].partition(",")[2]), np.uint8), cv2.IMREAD_COLOR)
            # The lower left, where the card stands: only the title's own letters are light there.
            return told["frame"], told["by"], share(picture[300:380, 100:300], white) > 0.5, share(picture, green) > 0.01, picture

        bare = lambda: cv2.imdecode(np.frombuffer(cover.bare(self.repository, self.project, run, self.repository.current_revision(self.project, run)), np.uint8), cv2.IMREAD_COLOR)
        first = self.now(run)
        self.assertEqual(look()[:4], (12, "person", False, True))
        self.assertGreater(share(bare(), white), 0.02)  # What a template is known by is the film's own picture.
        ids = self.ids(run)
        self.do(run, {"id": ids["card"], "by": [0, 0], "from": [200, 600], "style": {"scale": [1.5, 200, 600]}})
        self.assertEqual(look()[:4], (12, "person", False, True))
        self.do(run, {"id": self.ids(run)["card"], "start_frame": 40, "duration_frames": 20})
        self.assertEqual(look()[:4], (12, "person", False, True))
        self.assertLess(share(bare(), white), 0.005)
        self.do(run, {"id": self.ids(run)["logo"], "gone": True})
        self.assertEqual(look()[:4], (12, "person", False, False))
        a, b, c = self.shots(run)
        self.do(run, {"order": [b, c, a]})
        self.assertEqual(look()[:4], (72, "person", False, False))
        self.assertGreater(share(bare(), red), 0.5)
        self.do(run, {"shot": self.shots(run)[2], "gone": True})
        frame, by, *_ = look()
        self.assertNotEqual(by, "person")
        self.assertLess(frame, 60)
        workbench.edit(self.repository, self.project, run, "restore_revision", {"revision_id": first, "summary": "x"}, self.now(run), str(uuid.uuid4()))
        self.assertEqual(look()[:4], (12, "person", False, True))
        self.assertGreater(share(bare(), white), 0.02)

    def test_larger_in_another_colour_and_at_another_time(self):
        run = self.begin()
        ids = self.ids(run)
        look = film_elements.look(self.repository, self.project, run, self.now(run), ids["card"])
        self.assertEqual((look["box"], look["colours"], look.get("recoloured"), look.get("scale")), ([200, 100, 300, 120], ["#ffffff"], {}, None))
        style = {"scale": [2, 200, 100], "colours": {"#ffffff": "#00ffff"}}
        drawn = film_elements.look(self.repository, self.project, run, self.now(run), ids["card"], look["frame"], style)
        self.assertEqual((drawn["box"], drawn["colours"]), ([200, 100, 600, 240], ["#ffffff"]))
        self.do(run, {"id": ids["card"], "by": [100, 0], "from": [200, 100], "style": style, "start_frame": 15, "duration_frames": 30}, {"id": ids["gone-soon"], "start_frame": 30, "duration_frames": 60})
        (early, _, before), (_, _, there), (_, _, late), (_, _, over) = self.seen(8, 20, 40, 70)
        at = lambda picture, x, y: tuple(int(v) for v in picture[y, x][::-1])
        self.assertGreater(at(before, 500, 200)[0], 150)
        for picture in (there, late):
            r, g, b = at(picture, 850, 320)
            self.assertTrue(r < 60 and g > 200 and b > 200, (r, g, b))
        # Twice as long: it goes out at its end, as it did, not where it once ended.
        self.assertGreater(at(over, 1100, 700)[1], 200)
        self.assertLess(at(self.seen(89)[0][2], 1100, 700)[1], 120)
        again = film_elements.look(self.repository, self.project, run, self.now(run), self.ids(run)["card"])
        self.assertEqual((again["box"], again["recoloured"], again["scale"]), ([300, 100, 600, 240], {"#ffffff": "#00ffff"}, [2, 200, 100]))
        rows = {m["name"]: m for m in self.state(run)["moved_by_hand"]}
        self.assertEqual((rows["card"]["shot"], rows["card"]["to"], rows["card"]["when"]), (None, [300, 100], [[0, 30], [15, 30]]))
        self.refine(self.repository.get(self.project, run), "第三顆亮一點", ("change_film", {"changes": [{"find": "exposure: -1", "replace": "exposure: 0"}]}), DONE)
        self.assertIn("placed_by_hand", self.prompts[-1])
        self.assertEqual(sorted(m["name"] for m in self.state(run)["moved_by_hand"]), ["card", "gone-soon"])

    def test_a_project_can_be_deleted_while_what_was_done_by_hand_is_being_made(self):
        run = self.begin()
        footage = {f.name: f.read_bytes() for f in (self.projects.root.parent / "footage").glob("*.mp4")}
        ids, begun, going_on = self.ids(run), threading.Event(), one_film._Round.put_by_hand
        making = film_elements.turn.last

        def slowly(*args):
            begun.set()
            time.sleep(0.5)
            return making(*args)

        with mock.patch.object(film_elements.turn, "last", slowly), mock.patch.object(one_film._Round, "put_by_hand", side_effect=going_on, autospec=True) as put:
            film_elements.edit(self.repository, self.project, run, self.now(run), str(uuid.uuid4()), [{"id": ids["card"], "gone": True}])
            film_elements.edit(self.repository, self.project, run, self.now(run), str(uuid.uuid4()), [{"order": ["b", "a", "c"]}])
            self.assertTrue(begun.wait(30))
            project = self.projects.get_project(self.project)
            self.projects.delete_project(self.project, str(uuid.uuid4()), project.revision, project.name)
            self.assertFalse(film_elements._moving[run]["_thread"].is_alive())
        self.assertEqual((put.call_count, film_elements.state(run)["state"]), (0, "cancelled"))
        self.assertEqual((self.projects.list_projects(), (self.projects.root / self.project).exists()), ((), False))
        self.assertEqual({name: (self.projects.root.parent / "footage" / name).read_bytes() for name in footage}, footage)

    def test_nobody_waits_for_what_is_being_made(self):
        run = self.begin()
        first, ids = self.now(run), self.ids(run)
        edit = lambda *changes: film_elements.edit(self.repository, self.project, run, first, str(uuid.uuid4()), list(changes))
        one = edit({"id": ids["card"], "gone": True})
        self.assertEqual([s["name"] for s in one["ahead"]["shots"]], ["a", "b", "c"])
        self.assertNotIn("card", [e["name"] for e in one["ahead"]["elements"]])
        two = edit({"order": ["b", "a", "c"]})
        self.assertEqual([(s["name"], s["start_frame"]) for s in two["ahead"]["shots"]], [("b", 0), ("a", 30), ("c", 60)])
        # What was done last goes first when it is taken back, and what is made meanwhile goes on.
        edit({"shot": "c", "gone": True})
        self.assertEqual(film_elements.back(run)["ahead"]["shots"], two["ahead"]["shots"])
        with self.assertRaises(film_elements.ProjectError):
            edit({"id": ids["card"], "gone": True})
        film_elements._moving[run]["_thread"].join()
        done = film_elements.state(run)
        self.assertEqual((done["state"], done["revision_id"]), ("done", self.now(run)))
        said = self.state(run)
        self.assertEqual([h["label"] for h in said["history"][:3]], ["手動修改：換了片段順序", "手動修改：刪除「card」", said["history"][2]["label"]])
        self.assertEqual([(e["name"], e["start_frame"], e["duration_frames"]) for e in said["in_the_picture"]], [(e["name"], e["start_frame"], e["duration_frames"]) for e in two["ahead"]["elements"]])
        # The page may not have heard yet that it is made.
        last = film_elements.edit(self.repository, self.project, run, first, str(uuid.uuid4()), [{"shot": "c", "gone": True}], wait=True)
        self.assertEqual((last["state"], self.seen(5) and self.length), ("done", 60))


if __name__ == "__main__":
    unittest.main()
