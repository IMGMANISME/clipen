"""A film made in one conversation, as a run of a project: from Start to a film that plays, is changed, stops and goes on.
The AI is a stand-in that makes the calls a test gives it, at the same table and by the same tools."""

import json
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from clipen.editing import EditAgentRepository, film_export, one_film, round_cost
from clipen.editing.coordinator import EditAgentCoordinator
from clipen.editing.one_film import OneFilm
from clipen.editing.production_requirements import production_contents
from clipen.media import InventoryCoordinator, InventoryRepository
from clipen.onefilm.table import Table
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError, ProjectRepository
from clipen.providers.errors import ProviderCancelled, ProviderUsageLimitError
from clipen.rendering import PreviewRenderRepository

TWO = '<film size="1920x1080" fps="30">\n<shot name="red" clip="c1" from="1" seconds="1"/>\n<shot name="blue" clip="c2" from="0" seconds="1.5" sound="1"/>\n</film>'
DONE = ("hand_over", {"says": "先紅再藍。", "missing": ["沒有字"]})


class Speaks:
    """In place of an AI's program: what it does is a list of calls, or something that is raised."""

    display_name = "Stand-in"

    def __init__(self, root, films):
        self._attempt_root, self.films = root, films

    def execute(self, attempt, cancel=None):
        if not attempt.server:
            return SimpleNamespace(payload={"says": ["red: 停太久"]}, usage=None)
        self.films.prompts.append(attempt.prompt)
        table = Table(Path(attempt.server[attempt.server.index("--folder") + 1]))
        try:
            for one in self.films.rounds.pop(0):
                if isinstance(one, Exception):
                    raise one
                if callable(one):
                    one(table)
                    continue
                self.films.answers.append(table.call(*one).payload)
        finally:
            table.close()
        return SimpleNamespace(payload={}, usage=SimpleNamespace(to_dict=lambda: {"input_tokens": 90, "cached_input_tokens": 70, "output_tokens": 8}))


QUOTA = {"windows": [{"kind": "five_hour", "used_percent": 11}, {"kind": "weekly", "used_percent": 40}]}


class OneFilmTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # What measures the footage beside a film that was stopped may still be closing.
        self.addCleanup(home.cleanup)
        # As when Clipen is closed: the measuring for the export dialog is over before its project goes.
        self.addCleanup(film_export.stop_beside)
        root = Path(home.name).resolve()
        footage = root / "footage"
        footage.mkdir()
        for n, colour in enumerate(("red", "blue")):
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={colour}:s=1280x720:r=30:d=4", "-f", "lavfi", "-i", f"sine={300 + 200 * n}:d=4"]
                + ["-pix_fmt", "yuv420p", "-c:a", "aac", str(footage / f"{n}.mp4")],
                check=True,
            )
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:d=8", str(root / "song.mp3")], check=True)
        self.song = root / "song.mp3"
        self.projects = ProjectRepository(root / "projects")
        made = self.projects.create_project(str(uuid.uuid4()), "測試")
        info = footage.stat()
        reference = DirectoryReference(DirectoryRole.SOURCE, str(footage), str(footage), "footage", info.st_dev, info.st_ino, "2026-01-01T00:00:00+00:00")
        made = self.projects.set_directory(made.project_id, str(uuid.uuid4()), "a" * 64, made.revision, reference)
        self.project = made.project_id
        self.checked(made)
        self.repository = EditAgentRepository(self.projects)
        self.attempts = root / "attempts"
        self.attempts.mkdir(mode=0o700)
        self.rounds, self.prompts, self.answers = [], [], []
        account = mock.patch("clipen.controller.server.provider_account", lambda *_: lambda: {"model": {"id": "stand-in-1", "effort": "high"}, "quota": QUOTA})
        account.start()
        self.addCleanup(account.stop)
        self.coordinator = self.opened()

    def checked(self, project):
        inventories = InventoryRepository(self.projects)
        one = InventoryCoordinator(inventories)
        run = one.start(project.project_id, str(uuid.uuid4()), project.revision)
        while inventories.get_run(project.project_id, run.run_id).state.value not in ("succeeded", "failed"):
            time.sleep(0.05)
        one.close()

    def opened(self, films=True):
        adapter = lambda root: Speaks(root, self)
        made = EditAgentCoordinator(
            self.repository, self.attempts, provider_id="codex", films=(lambda provider: OneFilm(self.repository, self.attempts, provider, adapter_factory=adapter)) if films else None
        )
        self.addCleanup(made.close)
        return made

    def ended(self, run_id):
        until = time.monotonic() + 240
        while time.monotonic() < until:
            run = self.repository.get(self.project, run_id)
            if run.state not in {"queued", "running"} and not self.coordinator._cancel:
                return run
            time.sleep(0.05)
        self.fail("the run never ended")

    def start(self, *calls, **production):
        self.rounds.append(calls)
        production = {"skill_id": "clipen-basic", "intent": "剪一支紅藍的片", "no_music": True, **production}
        run = self.coordinator.start(self.project, str(uuid.uuid4()), True, production={k: v for k, v in production.items() if v is not None})
        return self.ended(run.run_id)

    def refine(self, run, instruction, *calls, **more):
        self.rounds.append(calls)
        self.coordinator.refine(self.project, run.run_id, str(uuid.uuid4()), run.current_revision_id, instruction, True, **more)
        return self.ended(run.run_id)

    def events(self, run, kind):
        with self.projects.connect(self.project) as db:
            rows = db.execute("SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type=? ORDER BY sequence", (run.run_id, kind)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def played(self):
        status = self.coordinator.status(self.project)["production"]["preview"]
        self.assertEqual(status["state"], "succeeded", status)
        self.assertFalse(status["stale"])
        return PreviewRenderRepository(self.projects).output_path(self.project, status["render_id"], prepare=False)

    def test_a_drawing_that_hides_all_of_the_picture_is_made_like_any_other(self):
        """One with nothing clear in it, standing still and with something quick in it, is kept without how clear it is."""
        board = lambda name, inner: f'<layer name="{name}"><div style="position:absolute;inset:0;background:#808000"><b style="position:absolute;left:700px;top:400px;font-size:300px">地圖</b>{inner}</div></layer>'
        quick = '<i class="q" style="position:absolute;top:800px;width:200px;height:200px;background:#fff"></i><script>frame(t => { layer.querySelector(".q").style.left = `${t * 3000}px` })</script>'
        film = f'<film size="1920x1080"><shot name="a" clip="c1" seconds="0.5">{board("still", "")}</shot><shot name="b" clip="c2" seconds="0.5">{board("quick", quick)}</shot></film>'
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))

    def test_a_new_film_plays_as_it_was_made_and_says_what_it_took(self):
        run = self.start(("see_footage", {}), ("write_film", {"film": TWO}), DONE, target_duration_seconds=15, captions="none")
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        self.assertEqual([(i.start_frame, i.duration_frames) for i in timeline.tracks[0].items], [(0, 30), (30, 45)])
        self.assertEqual((timeline.width, timeline.height), (1920, 1080))
        film = next((self.projects.root / self.project / "added-footage" / ".films").glob("film-*.mp4"))
        # The film that plays is the one that was made, not made or compressed again.
        self.assertEqual(self.played().read_bytes(), film.read_bytes())
        self.assertIn('"length_seconds": 15', self.prompts[0])
        self.assertIn("紅藍", self.prompts[0])
        said = self.events(run, "run_finished")[0]
        self.assertEqual(said["summary"], "先紅再藍。")
        self.assertEqual(said["report"]["not_done"][0]["what"], "沒有字")
        told = self.events(run, "one_film_told")[0]
        self.assertEqual((told["model"], told["effort"], told["calls"], told["usage"]["cached_input_tokens"]), ("stand-in-1", "high", 3, 70))
        self.assertEqual(set(told["seconds"]) & {"measured", "asked", "rendered"}, {"measured", "asked", "rendered"})
        self.assertIn("ai_waited_for_tools", told)
        from clipen.film_times import newest

        text = newest(self.projects.root)[0][1]
        self.assertIn("tokens: read 90 (from the cache 70, not from it 20), written 8", text)
        at = told["at"]
        self.assertEqual(set(at) - {"to_watch"}, {"ai_began", "first_cut", "ai_done", "all_made"})
        self.assertTrue(at["ai_began"] <= at["ai_done"] <= at["all_made"], at)
        self.assertRegex(text, r"從按開始算（分:秒）：AI 動手 00:\d\d，第一次看得到粗剪 00:\d\d，AI 交片 00:\d\d，剪完可以看 0\d:\d\d，全部算好 0\d:\d\d\n")
        self.assertRegex(text, r"交片時算好的鏡頭：\d，全部 2\n")
        self.assertIn("模型：stand-in-1；強度：high; token: 讀入 90（快取 70）、寫出 8", text)
        self.assertIn("額度用掉：開始前 五小時 11%、每週 40%；剪完 五小時 11%、每週 40%", text)

    def frames(self, path):
        done = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
        return [row.split(",")[-1].strip() for row in done.stdout.splitlines() if not row.startswith("#")]

    def test_what_is_made_is_watched_before_the_rest_and_an_export_asked_for_meanwhile_waits_for_it(self):
        from clipen.editing import film_export
        from clipen.onefilm import turn

        finish, seen = turn.finish, {}

        def slowly(job, target, cancel, progress):
            maker, made = turn.last(job, cancel)
            maker.one_by_one(made.film, lambda: False, only=[0])  # Drawn side by side, either could be there first.
            run = self.repository.latest(self.project)
            until = time.monotonic() + 40
            while time.monotonic() < until and "file" not in seen:
                said = self.repository.current_revision(self.project, run.run_id)
                shown = self.coordinator.status(self.project)["production"].get("preview") or {}
                if said.timeline.width == 1920 and shown.get("state") == "succeeded" and not shown["stale"]:
                    seen["file"] = target.parent / "seen.mp4"
                    path = PreviewRenderRepository(self.projects).output_path(self.project, shown["render_id"], prepare=False)
                    seen["file"].write_bytes(path.read_bytes())
                time.sleep(0.1)
            seen["frames"] = self.frames(seen["file"])
            progress(30, 75)
            seen["asked"] = film_export.start_when_made(self.repository, self.project, run.run_id, 1080, "high")
            time.sleep(0.5)
            seen["waits"] = film_export.status(self.project, run.run_id)
            return finish(job, target, cancel, progress)

        with mock.patch.object(turn, "finish", slowly), mock.patch("clipen.editing.resolve_export.reveal"), mock.patch("clipen.onefilm.ahead.Ahead.start"):
            run = self.start(("write_film", {"film": TWO}), DONE)
            self.assertEqual((run.state, run.error_code), ("succeeded", None))
            until = time.monotonic() + 30
            while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
                time.sleep(0.1)
        whole = self.frames(self.played())
        self.assertEqual(len(whole), 75)
        # The shot that was made is the finished film's own; the other was only the bare footage.
        self.assertEqual(seen["frames"][:30], whole[:30])
        self.assertEqual(len(seen["frames"]), 75)
        self.assertEqual((seen["waits"]["state"], seen["waits"]["stage"]), ("running", "等剩下的鏡頭算好"))
        self.assertEqual((job["state"], job["error"]), ("succeeded", None))
        self.assertEqual(Path(job["path"]).read_bytes(), self.played().read_bytes())
        told = self.events(run, "one_film_told")[0]
        self.assertIn("to_watch", told["at"])

    def test_a_film_of_many_shots_plays_and_is_exported(self):
        # The bounds of a film put together on the timeline (30 shots) kept a finished one of 31 from being watched at all.
        from clipen.editing import film_export

        shots = "".join(f'<shot name="n{n}" clip="c{n % 2 + 1}" from="{n % 7 * 0.5}" seconds="0.2"/>' for n in range(40))
        run = self.start(("write_film", {"film": f'<film size="1920x1080">{shots}</film>'}), DONE, target_duration_seconds=60)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual(len(self.repository.current_revision(self.project, run.run_id).timeline.tracks[0].items), 40)
        self.assertEqual(len(self.frames(self.played())), 240)
        # A film whose file lacks its last frames, as an earlier Clipen could make it, is still played and exported as it is.
        film = next((self.projects.root / self.project / "added-footage" / ".films").glob("film-*.mp4"))
        self.assertEqual(self.played().read_bytes(), film.read_bytes())
        # It is there at 1080p and saved as it is; only at 720p is there anything to compress.
        offered = film_export.options(self.repository, self.project, run.run_id)
        self.assertEqual([(r["short_side"], r["as_made"]) for r in offered["resolutions"]], [(720, False), (1080, True), (2160, False)])
        # The footage has no more points than that, so 4K stands there and says why it cannot be chosen.
        self.assertEqual([bool(r["off"]) for r in offered["resolutions"]], [False, False, True])
        self.assertIsNone(offered["in_4k"])
        self.assertEqual(offered["estimated_sizes"]["1080"]["high"]["likely"], film.stat().st_size)
        with mock.patch("clipen.editing.resolve_export.reveal"):
            film_export.start(self.repository, self.project, run.run_id, 1080, "high")
            until = time.monotonic() + 30
            while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
                time.sleep(0.1)
        self.assertEqual((job["state"], job["error"]), ("succeeded", None))

    def test_the_person_moves_what_is_drawn_and_only_its_shot_is_made_again(self):
        import cv2
        import numpy as np

        from clipen.editing import doing, film_elements
        from clipen.editing.workbench import state

        box = '<div style="position:absolute;left:200px;top:100px;width:300px;height:120px;background:#fff"></div>'
        film = f"""<film size="1920x1080"><shot name="a" clip="c1" seconds="1"><layer name="card">{box}</layer></shot>
<shot name="b" clip="c2" seconds="1"><layer name="other">{box}</layer></shot></film>"""
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        said = state(self.repository, self.project, run.run_id)
        card = next(e for e in said["in_the_picture"] if e["name"] == "card")
        seen = film_elements.look(self.repository, self.project, run.run_id, run.current_revision_id, card["id"])
        self.assertEqual((seen["box"], seen["fills"]), ([200, 100, 300, 120], False))
        pieces = lambda: {f.name for f in (self.projects.root / self.project / "agent-production" / run.run_id / "onefilm" / "pieces").glob("*.mp4")}
        before, asked = pieces(), len(self.prompts)
        moved = lambda run, by: film_elements.move(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), {card["id"]: {"by": by, "from": [200, 100]}}, wait=True)
        self.assertEqual(moved(run, [400, 50])["state"], "done", film_elements.state(run.run_id))
        self.assertEqual((len(pieces() - before), len(self.prompts)), (1, asked))
        now = self.repository.get(self.project, run.run_id)
        self.assertNotEqual(now.current_revision_id, run.current_revision_id)
        until = time.monotonic() + 30
        while self.coordinator.status(self.project)["production"]["preview"]["state"] in ("queued", "running") and time.monotonic() < until:
            time.sleep(0.1)
        reader = cv2.VideoCapture(str(self.played()))
        reader.set(cv2.CAP_PROP_POS_FRAMES, 15)
        white = (reader.read()[1].min(axis=2) > 200).astype(np.uint8)
        self.assertEqual(cv2.boundingRect(white), (600, 150, 300, 120))
        said = state(self.repository, self.project, run.run_id)
        self.assertEqual([(m["name"], m["from"], m["to"]) for m in said["moved_by_hand"]], [("card", [200, 100], [600, 150])])
        self.assertEqual(said["history"][0]["kind"], "manual")
        self.assertEqual(film_elements.look(self.repository, self.project, run.run_id, now.current_revision_id, card["id"])["box"], [600, 150, 300, 120])
        # An AI's cursor points at the same place; nothing is drawn for it.
        with mock.patch("clipen.onefilm.drawing.Sheets.draw", side_effect=AssertionError):
            self.assertEqual(doing.stands(self.repository, self.project, run.run_id, card["id"]), {"box": [600, 150, 300, 120]})
            self.assertEqual(doing.stands(self.repository, self.project, run.run_id, "nothing"), {"box": None})
        # An AI that is asked for something else is told of it, and what the person placed stays.
        after = self.refine(now, "第二顆短一點", ("change_film", {"changes": [{"find": '<shot name="b" clip="c2" seconds="1">', "replace": '<shot name="b" clip="c2" seconds="0.5">'}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        self.assertIn('move="400 50"', self.prompts[-1])
        self.assertIn("placed_by_hand", self.prompts[-1])
        said = state(self.repository, self.project, run.run_id)
        self.assertEqual([m["name"] for m in said["moved_by_hand"]], ["card"])

    def test_a_thing_moved_twice_with_a_change_between_is_told_once_and_where_it_is_now(self):
        from clipen.editing import film_elements
        from clipen.editing.workbench import state

        box = lambda left: f'<div style="position:absolute;left:{left}px;top:100px;width:300px;height:120px;background:#fff"></div>'
        film = f"""<film size="1920x1080"><shot name="a" clip="c1" seconds="1"><layer name="card" from="0.2" seconds="0.5">{box(200)}</layer><layer>{box(900)}</layer></shot></film>"""
        run = self.start(("write_film", {"film": film}), DONE)

        def move(name, by):
            now = self.repository.get(self.project, run.run_id)
            one = next(e for e in state(self.repository, self.project, run.run_id)["in_the_picture"] if e["name"] == name)
            done = film_elements.move(self.repository, self.project, run.run_id, now.current_revision_id, str(uuid.uuid4()), {one["id"]: {"by": by, "from": [200, 100]}}, wait=True)
            self.assertEqual(done["state"], "done", done)

        moved = lambda: [(m["name"], m["shot"], m["start_frame"], m["duration_frames"], m["from"], m["to"]) for m in state(self.repository, self.project, run.run_id)["moved_by_hand"]]
        move("card", [100, 0])
        self.assertEqual(moved(), [("card", "a", 6, 15, [200, 100], [300, 100])])
        first = '<shot name="new" clip="c2" seconds="2"/><shot name="a" clip="c1" seconds="1">'
        after = self.refine(self.repository.get(self.project, run.run_id), "前面加一顆", ("change_film", {"changes": [{"find": '<shot name="a" clip="c1" seconds="1">', "replace": first}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        self.assertEqual(moved(), [("card", "a", 66, 15, [200, 100], [300, 100])])
        move("card", [0, 50])
        self.assertEqual([m[:5] for m in moved()], [("card", "a", 66, 15, [200, 100])])
        # Another one beside it is another one, though nobody gave it a name.
        move("layer2", [10, 0])
        self.assertEqual([m[0] for m in moved()], ["card", "layer2"])

    def test_what_is_listed_has_the_frames_it_is_drawn_on(self):
        import cv2

        times = [(0.15, 0.75), (0.0, 0.35), (0.25, 1.05), (0.65, None), (1.35, 0.04), (1.45, 3)]
        boxes = [f'<layer name="n{n}" from="{a}"' + (f' seconds="{b}"' if b else "") + f'><div style="position:absolute;left:{n * 300}px;top:0;width:200px;height:200px;background:#fff"></div></layer>' for n, (a, b) in enumerate(times)]
        over = '<over name="o" from="1.75" seconds="0.85"><div style="position:absolute;left:0;top:800px;width:200px;height:200px;background:#fff"></div></over>'
        run = self.start(("write_film", {"film": f'<film size="1920x1080"><shot name="z" clip="c1" seconds="1.05"/><shot name="a" clip="c2" seconds="1.95">{"".join(boxes)}</shot>{over}</film>'}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        found = one_film.inside(self.projects, self.project, self.repository.current_revision(self.project, run.run_id).timeline)
        listed = {e["name"]: (e["start_frame"], e["duration_frames"]) for e in found if e["name"]}
        reader, seen, k = cv2.VideoCapture(str(self.played())), {}, 0
        while (read := reader.read())[0]:
            for name, x, y in [*((f"n{n}", n * 300 + 100, 100) for n in range(len(times))), ("o", 100, 900)]:
                if read[1][y - 20 : y + 20, x - 20 : x + 20].min() > 200:
                    seen.setdefault(name, []).append(k)
            k += 1
        self.assertEqual({name: (there[0], len(there)) for name, there in seen.items()}, listed)
        self.assertEqual(len(listed), 7)

    def test_what_a_shot_cannot_be_told_is_said_when_it_is_written(self):
        wrong = [
            ('camera="steady: strong; zoom: big; hold: nobody"', ['a camera.steady: "strong" does not go. It takes one number', 'a camera.zoom: "big" is not a number', 'a camera hold: there is no mark "nobody"']),
            ('camera="steady: 0 -> 1"', ["a camera.steady: "]),
            ('camera="zomm: 2" look="exposure: high; glow_size: big; shadows: warm"', ["a camera does not know zomm", "a look.exposure: ", "a look.glow_size: ", 'a look.shadows: "warm" is not a colour']),
            ('speed="fast"', ['"fast" is not a number']),
            ('sound="loud"', ['a sound: "loud" is not a number']),
        ]
        write = lambda said: {"film": f'<film size="1920x1080"><shot name="z" clip="c2" seconds="1"/><shot name="a" clip="c1" seconds="1" {said}/></film>', "look": False}

        def refused(table):
            for said, lines in wrong:
                with self.subTest(said), self.assertRaises(ProjectError) as caught:
                    table.call("write_film", write(said))
                for line in lines:
                    self.assertIn(line, str(caught.exception))
            # What goes, goes: also what was always allowed.
            table.call("write_film", write('camera="steady: .8; zoom: 1 -> 1.2; x: 0: .5, .5: .6 out; hold: scene; hold_amount: .5" look="exposure: .2; shadows: #203040; vignette: .3 -> .1" speed="1 -> .5" sound="1"'))

        run = self.start(refused, ("write_film", write('camera="zoom: 1 -> 1.1"')), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))

    def heard(self, rows):
        from clipen.editing import source_cards

        with self.projects.connect(self.project) as db:
            streams = db.execute("SELECT version_id,stream_index FROM media_streams WHERE kind='video'").fetchall()
        cards = source_cards.folder(self.projects, self.project)
        cards.mkdir(mode=0o700, exist_ok=True)
        for version, stream in streams:
            (cards / f"{source_cards.name(version, stream)}.speech-{source_cards.AUTO}.json").write_text(json.dumps({"segments": rows}, ensure_ascii=False), encoding="utf-8")

    TALKS = """<film size="1920x1080"><captions><p style="position:absolute;left:0;top:900px;width:100%;font-size:60px;color:#fff">{words}</p></captions>
<shot name="a" clip="c1" seconds="2" sound="1"/><shot name="b" clip="c2" seconds="1"/></film>"""

    def said_now(self, run):
        from clipen.editing.workbench import state

        now = state(self.repository, self.project, run.run_id)
        return [e["text"] for e in now["in_the_picture"] if e["kind"] == "caption"], now["caption_language"]

    def test_what_is_said_in_another_language_is_there_in_both(self):
        from clipen.editing import film_elements

        self.heard([[0.1, 0.9, "This is so good", False, "en"], [1.1, 1.9, "這句是中文", False, "zh"]])
        run = self.start(("see_footage", {}), ("write_film", {"film": self.TALKS}), ("change_film", {"add": '<say clip="c1" at="0.5">這也太好吃</say>', "look": False}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("another language", self.answers[0]["captions_language"])
        self.assertIn("c1 0.1-0.9, up to 6: This is so good", self.answers[1]["captions_to_say"])
        self.assertNotIn("這句是中文", self.answers[1]["captions_to_say"])
        self.assertEqual(self.said_now(run), (["這也太好吃", "這句是中文"], {"shown": "said", "both": True, "language": "zh"}))
        asked = len(self.prompts)
        turned = film_elements.caption_language(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), "spoken", wait=True)
        self.assertEqual(turned["state"], "done", turned)
        self.assertEqual(self.said_now(run), (["This is so good", "這句是中文"], {"shown": "spoken", "both": True, "language": "zh"}))
        self.assertEqual(len(self.prompts), asked)
        # A change by an AI leaves the lines and the choice as they are.
        after = self.refine(self.repository.get(self.project, run.run_id), "第二顆長一點", ("write_film", {"film": self.TALKS.replace('clip="c2" seconds="1"', 'clip="c2" seconds="1.5"')}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        self.assertEqual(self.said_now(after), (["This is so good", "這句是中文"], {"shown": "spoken", "both": True, "language": "zh"}))

    def test_a_film_is_not_handed_over_before_its_lines_were_asked_for_once(self):
        self.heard([[0.1, 0.9, "This is so good", False, "en"]])
        seen = []

        def twice(table):
            for _ in range(2):
                try:
                    seen.append(table.call(*DONE).payload)
                except Exception as error:  # noqa: BLE001 - what the AI would read
                    seen.append(str(error))

        run = self.start(("write_film", {"film": self.TALKS}), twice)
        self.assertIn("This is so good", str(seen[0]))
        self.assertEqual((run.state, seen[1]), ("succeeded", {"handed_over": True}))
        words, language = self.said_now(run)
        self.assertEqual((words, language["both"]), (["This is so good"], False))
        # Asked for afterwards, the lines come with the request, and nothing has to be looked at for them.
        after = self.refine(self.repository.get(self.project, run.run_id), "把講話字幕翻譯成中文", ("change_film", {"add": '<say clip="c1" at="0.5">太好吃</say>', "look": False}), DONE)
        self.assertIn("c1 0.1-0.9, up to 6: This is so good", self.prompts[-1])
        self.assertEqual(self.said_now(after)[0], ["太好吃"])

    def test_nothing_is_different_for_an_ai_where_the_languages_are_the_same_or_only_the_spoken_one_is_wanted(self):
        self.heard([[0.1, 0.9, "這也太好吃", False, "zh"]])
        run = self.start(("see_footage", {}), ("write_film", {"film": self.TALKS}), DONE)
        self.assertIsNone(self.said_now(run)[1])
        self.heard([[0.1, 0.9, "This is so good", False, "en"]])
        self.start(("see_footage", {}), ("write_film", {"film": self.TALKS}), DONE, caption_language="spoken")
        for one in self.answers:
            self.assertFalse({"captions_language", "captions_to_say"} & set(one))
        self.assertFalse(any("<say" in prompt for prompt in self.prompts))

    def test_what_was_not_heard_clearly_is_marked_and_a_person_writes_it_in(self):
        from clipen.editing import film_elements, source_cards
        from clipen.editing.workbench import state

        with self.projects.connect(self.project) as db:
            streams = db.execute("SELECT version_id,stream_index FROM media_streams WHERE kind='video'").fetchall()
        cards = source_cards.folder(self.projects, self.project)
        cards.mkdir(mode=0o700, exist_ok=True)
        said = {"segments": [[0.1, 0.9, "第一句", False, "zh"], [1.1, 1.9, "聽不清楚", True, "zh"]]}
        for version, stream in streams:
            (cards / f"{source_cards.name(version, stream)}.speech-{source_cards.AUTO}.json").write_text(json.dumps(said, ensure_ascii=False), encoding="utf-8")
        film = """<film size="1920x1080"><captions><p style="position:absolute;left:0;top:900px;width:100%;font-size:60px;color:#fff">{words}</p></captions>
<shot name="a" clip="c1" seconds="2" sound="1"/><shot name="b" clip="c2" seconds="1"/></film>"""
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        [told] = self.events(run, "one_film_told")
        self.assertEqual((told["change"], told["film_seconds"], told["captions"]), (False, 3.0, {"language": None, "shown": 1, "left": [[1.1, 1.9, "unsure"]]}))
        # It stands in the picture of the finished film, not only on the timeline.
        import cv2

        reader = cv2.VideoCapture(str(self.played()))
        reader.set(cv2.CAP_PROP_POS_FRAMES, 15)
        self.assertGreater((reader.read()[1][880:1000].min(axis=2) > 200).sum(), 500)
        now = state(self.repository, self.project, run.run_id)
        [mark] = now["unsaid"]
        self.assertEqual((mark["text"], mark["start_frame"], mark["duration_frames"]), ("聽不清楚", 33, 24))
        asked = len(self.prompts)
        written = film_elements.caption(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), mark["id"], "其實是這句", wait=True)
        self.assertEqual(written["state"], "done", film_elements.state(run.run_id))
        self.assertEqual(len(self.prompts), asked)
        now = state(self.repository, self.project, run.run_id)
        self.assertEqual(now["unsaid"], [])
        self.assertIn("其實是這句", [e.get("text") for e in now["in_the_picture"]])
        # The page goes on being told how it stands, whatever else lies beside the films.
        self.assertEqual(self.coordinator.status(self.project)["latest_run"]["state"], "succeeded")
        after = self.refine(self.repository.get(self.project, run.run_id), "第二顆長一點", ("change_film", {"changes": [{"find": 'clip="c2" seconds="1"', "replace": 'clip="c2" seconds="1.5"'}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        self.assertIn("其實是這句", [e.get("text") for e in state(self.repository, self.project, run.run_id)["in_the_picture"]])
        rounds = round_cost._found(self.projects.root)
        self.assertEqual([(r["provider"], r["change"], r["film_seconds"]) for r in rounds], [("codex", False, 3.0), ("codex", True, 3.5)])

    def test_a_place_that_needs_no_caption_is_not_shown_again(self):
        self.projects.added_footage_folder(self.project).joinpath(one_film.FILMS).mkdir(exist_ok=True)
        one_film.leave_out(self.projects, self.project, "c1@2.0")
        one_film.leave_out(self.projects, self.project, "c1@3.0")
        one_film.leave_out(self.projects, self.project, "c1@2.0", off=False)
        self.assertEqual(one_film._read_list(self.projects.added_footage_folder(self.project) / one_film.FILMS / one_film._OFF), ["c1@3.0"])

    def test_the_person_changes_the_words_and_what_they_are_set_in(self):
        from clipen.editing import film_elements
        from clipen.editing.workbench import state

        film = """<film size="1920x1080"><style>.t{position:absolute;left:200px;top:300px;margin:0;font:400 100px/1.2 "Noto Sans TC";color:#fff}</style>
<shot name="a" clip="c1" seconds="0.5"><layer name="title"><h1 class="t">東京<br>散步</h1><script>frame(t => { layer.querySelector('h1').style.color = 'rgb(0, 200, 0)' })</script></layer><layer name="cut"><p class="t" style="top:800px"><i>一</i><i>字</i><i>字</i></p></layer></shot>
<shot name="b" clip="c2" seconds="0.5"></shot></film>"""
        run = self.start(("write_film", {"film": film}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        ids = {e["name"]: e["id"] for e in state(self.repository, self.project, run.run_id)["in_the_picture"]}
        look = lambda run, name, **more: film_elements.look(self.repository, self.project, run.run_id, run.current_revision_id, ids[name], **more)
        seen = look(run, "title")
        self.assertEqual({k: seen["letters"][k] for k in ("size", "colour", "texts", "type")}, {"size": 100, "colour": "#00c800", "texts": ["東京", "散步"], "type": {}})
        # Only typefaces that have several weights are named, with the lightest and the heaviest they have.
        self.assertEqual(seen["letters"]["weights"]["Noto Sans TC"], (100, 900))
        self.assertTrue(all(least < most for least, most in seen["letters"]["weights"].values()))
        self.assertEqual(look(run, "cut")["letters"]["texts"], ["一字字"])
        style = {"type": {"size": 2, "colour": "#ff0000"}, "words": {"散步": "慢慢走 & 吃"}}
        would = look(run, "title", frame=seen["frame"], style=style)
        self.assertEqual((would["letters"]["size"], would["letters"]["colour"]), (200, "#ff0000"))
        self.assertGreater(would["box"][2], 2 * seen["box"][2])
        self.assertNotIn("without", would)
        pieces = lambda: {f.name for f in (self.projects.root / self.project / "agent-production" / run.run_id / "onefilm" / "pieces").glob("*.mp4")}
        before, asked = pieces(), len(self.prompts)
        done = film_elements.move(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), {ids["title"]: {"by": [0, 0], "from": seen["box"][:2], "style": style}}, wait=True)
        self.assertEqual((done["state"], len(pieces() - before), len(self.prompts)), ("done", 1, asked), done)
        now = self.repository.get(self.project, run.run_id)
        self.assertEqual(look(now, "title")["box"], would["box"])
        # An AI that writes the layer anew and forgets it leaves it as the person had it; the design below is still its own.
        after = self.refine(now, "換個進場", ("change_film", {"changes": [{"find": ' type="size: 2; colour: #ff0000"', "replace": ""}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None), self.answers[-1:])
        self.assertIn("move, scale, colours, type and designed attributes", self.prompts[-1])
        again = look(after, "title")
        self.assertEqual((again["letters"]["type"], again["letters"]["texts"]), ({"size": 2, "colour": "#ff0000"}, ["東京", "慢慢走 & 吃"]))
        self.assertEqual(state(self.repository, self.project, run.run_id)["moved_by_hand"][0]["style"], style)
        theirs = lambda: [c["yours"] for e in state(self.repository, self.project, run.run_id)["history"][0]["report"]["edits"] for c in e["changes"] if c.get("yours")]
        self.assertEqual(theirs(), [])
        # What the person wrote is written anew by an AI: it is done as it says, and told, with what puts it back. Meanwhile they can look at the film there is.
        looked = lambda table: self.assertEqual(look(after, "title")["letters"]["texts"], ["東京", "慢慢走 & 吃"])
        other = self.refine(after, "換一句", looked, ("change_film", {"changes": [{"find": "慢慢走 &amp; 吃", "replace": "快快跑"}]}), DONE)
        self.assertEqual((other.state, other.error_code), ("succeeded", None), self.answers[-2:])
        self.assertEqual(look(other, "title")["letters"]["texts"], ["東京", "快快跑"])
        self.assertEqual(theirs(), [{"of": ["words"], "back": {"words": {"快快跑": "慢慢走 & 吃"}}}])
        film_elements.move(self.repository, self.project, run.run_id, other.current_revision_id, str(uuid.uuid4()), {ids["title"]: {"by": [0, 0], "from": [0, 0], "style": {**style, "words": {"快快跑": "慢慢走 & 吃"}}}}, wait=True)
        after = self.repository.get(self.project, run.run_id)
        # Taken off again, it is the design as it was.
        film_elements.move(self.repository, self.project, run.run_id, after.current_revision_id, str(uuid.uuid4()), {ids["title"]: {"by": [0, 0], "from": [0, 0], "style": {"type": {}, "words": {"慢慢走 & 吃": "散步"}}}}, wait=True)
        self.assertEqual(look(self.repository.get(self.project, run.run_id), "title")["box"], seen["box"])

    def test_what_the_person_placed_and_an_ai_put_elsewhere_is_told_with_where_it_stood(self):
        from clipen.editing import film_elements
        from clipen.editing.workbench import state

        film = """<film size="1920x1080"><style>.t{position:absolute;left:200px;top:300px;margin:0;font:900 100px/1 "Noto Sans TC";color:#fff}</style>
<shot name="a" clip="c1" seconds="0.5"><layer name="title"><p class="t">東京</p></layer></shot></film>"""
        run = self.start(("write_film", {"film": film}), DONE)
        [title] = state(self.repository, self.project, run.run_id)["in_the_picture"]
        box = lambda: film_elements.look(self.repository, self.project, run.run_id, self.repository.get(self.project, run.run_id).current_revision_id, title["id"])["box"]
        move = lambda by, frm: film_elements.move(self.repository, self.project, run.run_id, self.repository.get(self.project, run.run_id).current_revision_id, str(uuid.uuid4()), {title["id"]: {"by": by, "from": frm}}, wait=True)
        first = box()
        self.assertEqual(move([400, 200], first[:2])["state"], "done")
        put = box()
        self.assertEqual(put[:2], [first[0] + 400, first[1] + 200])
        # The AI moves it by the film's own style; the person's move is still written on it, and adds up with that.
        after = self.refine(self.repository.get(self.project, run.run_id), "往下一點", ("change_film", {"changes": [{"find": "top:300px", "replace": "top:500px"}]}), DONE)
        self.assertEqual((after.state, after.error_code), ("succeeded", None))
        now = box()
        self.assertEqual(now[1], put[1] + 200)
        [yours] = [c["yours"] for e in state(self.repository, self.project, run.run_id)["history"][0]["report"]["edits"] for c in e["changes"] if c.get("yours")]
        self.assertEqual(yours, {"of": ["place"], "back": {"place": put[:2]}})
        # Put back, it stands in the picture where the person had put it.
        self.assertEqual(move([yours["back"]["place"][0] - now[0], yours["back"]["place"][1] - now[1]], now[:2])["state"], "done")
        self.assertEqual(box(), put)

    def test_what_is_in_a_film_stays_its_own_through_many_changes(self):
        from clipen.editing import film_elements
        from clipen.editing.workbench import state
        box = lambda x, words: f'<div style="position:absolute;left:{x}px;top:100px;width:200px;height:90px;background:#111;color:#fff;font-size:70px;line-height:90px">{words}</div>'
        layer = lambda name, x, words: f'<layer name="{name}">{box(x, words)}</layer>'
        film = f"""<film size="1920x1080"><shot name="a" clip="c1" seconds="0.5">{layer("one", 100, "一")}{layer("two", 500, "二")}</shot>
<shot name="b" clip="c2" seconds="0.5">{layer("three", 900, "三")}</shot><over name="four"><p style="position:absolute;left:1300px;top:700px;margin:0;color:#fff;font-size:80px">四</p></over></film>"""
        run = self.start(("write_film", {"film": film}), DONE)
        pieces = lambda: {f.name for f in (self.projects.root / self.project / "agent-production" / run.run_id / "onefilm" / "pieces").glob("*.mp4")}

        def there():
            said = state(self.repository, self.project, run.run_id)
            return {e["name"]: (e.get("text"), e.get("moved")) for e in said["in_the_picture"]}, {e["name"]: e["id"] for e in said["in_the_picture"]}, said

        def by_hand(name, by):
            now = self.repository.get(self.project, run.run_id)
            asked = len(self.prompts)
            done = film_elements.move(self.repository, self.project, run.run_id, now.current_revision_id, str(uuid.uuid4()), {there()[1][name]: {"by": by, "from": [0, 0]}}, wait=True)
            self.assertEqual((done["state"], len(self.prompts)), ("done", asked), done)

        def by_ai(*calls):
            now = self.refine(self.repository.get(self.project, run.run_id), "改一下", *calls)
            self.assertEqual((now.state, now.error_code), ("succeeded", None))

        change = lambda find, replace: ("change_film", {"changes": [{"find": find, "replace": replace}]})
        ids = there()[1]
        by_hand("one", [50, 60])
        self.assertEqual(there()[0], {"one": ("一", [50, 60]), "two": ("二", None), "three": ("三", None), "four": ("四", None)})
        # Another thing is changed: the rest stays.
        by_ai(change(">二<", ">貳<"), DONE)
        self.assertEqual(there()[0], {"one": ("一", [50, 60]), "two": ("貳", None), "three": ("三", None), "four": ("四", None)})
        before = pieces()
        by_hand("three", [-100, 0])
        self.assertEqual(len(pieces() - before), 1)
        # It writes all of it anew, forgets both places, renames one, turns the order round and loses another.
        anew = f"""<film size="1920x1080"><shot name="b" clip="c2" seconds="0.5">{layer("drei", 900, "三")}</shot>
<shot name="a" clip="c1" seconds="0.5">{layer("two", 500, "貳")}{layer("one", 100, "一")}</shot></film>"""
        by_ai(("write_film", {"film": anew}), lambda table: self.assertRaisesRegex(ProjectError, '"four" .over.: in the film before and gone now', table.call, *DONE), ("hand_over", {**DONE[1], "taken_out": [{"name": "four", "why": "你要少一點字"}]}))
        found, now, said = there()
        self.assertEqual(found, {"drei": ("三", [-100, 0]), "two": ("貳", None), "one": ("一", [50, 60])})
        self.assertIn("four（你要少一點字）", "".join(said["history"][0]["report"]["notices"]))
        self.assertEqual((now["one"], now["two"]), (ids["one"], ids["two"]))
        self.assertEqual(sorted(m["name"] for m in said["moved_by_hand"]), ["drei", "one"])
        by_hand("one", [-50, -60])
        self.assertEqual(there()[0]["one"], ("一", None))
        # The film before it can be gone back to, with all that was in it, and is changed from there.
        earlier = said["history"][2]["revision_id"]
        latest = self.repository.get(self.project, run.run_id)
        self.coordinator.workbench_edit(self.project, run.run_id, "restore_revision", {"revision_id": earlier, "summary": "回去"}, latest.current_revision_id, str(uuid.uuid4()))
        self.assertEqual(there()[0], {"one": ("一", [50, 60]), "two": ("貳", None), "three": ("三", None), "four": ("四", None)})
        by_hand("four", [0, -300])
        self.assertEqual(there()[0], {"one": ("一", [50, 60]), "two": ("貳", None), "three": ("三", None), "four": ("四", [0, -300])})
        # Every version is made of the footage itself, never of a film that was made before.
        job = json.loads((self.projects.root / self.project / "agent-production" / run.run_id / "onefilm" / "job.json").read_text(encoding="utf-8"))
        self.assertFalse([c for c in job["clips"].values() if ".films" in c["path"]])

    def test_what_an_ai_takes_out_leaves_no_shell_on_the_timeline_and_what_was_not_drawn_is_told_apart(self):
        from clipen.editing import as_shown, film_elements

        round_ = lambda x: f'<svg viewBox="0 0 1920 1080" style="position:absolute;inset:0"><circle cx="{x}" cy="500" r="120" fill="#fd4"/></svg>'
        layer = lambda name, inner: f'<layer name="{name}">{inner}</layer>'
        film = lambda *inner: f'<film size="1920x1080"><shot name="a" clip="c1" seconds="0.5" camera="steady: .8">{"".join(inner)}</shot></film>'
        whole = film(layer("plane", round_(300)), layer("fruit", round_(900)), layer("leaf", round_(1500)))
        run = self.start(("write_film", {"film": whole}), DONE)

        def there(run):
            timeline = self.repository.current_revision(self.project, run.run_id).timeline
            until = time.monotonic() + 40
            while (known := one_film.known_of(self.projects, self.project, timeline)) and one_film.shown_of(self.projects, self.project, known) is None and time.monotonic() < until:
                time.sleep(0.1)
            return {e["name"]: e["id"] for e in one_film.inside(self.projects, self.project, timeline)}, known

        # The footage stands still, so nothing was steadied, and nothing says it was.
        self.assertEqual(set(there(run)[0]), {"plane", "fruit", "leaf"})
        self.assertNotIn("steady", there(run)[1]["html"].read_text(encoding="utf-8"))
        # Told that something is gone, an AI puts back a tag with nothing to be seen in it; another is hidden, a third cannot be drawn.
        less = film(layer("leaf", "<script>nowhere.draw()</script><b></b>"))
        shells = film(layer("plane", "<span></span>"), layer("fruit", f'<style>.off{{transform:scale(0)}}</style><div class="off">{round_(900)}</div>'), layer("leaf", "<script>nowhere.draw()</script><b></b>"))
        refused = lambda table: self.assertRaisesRegex(ProjectError, '"plane" .a., "fruit" .a.: in the film before and gone now', table.call, *DONE)
        run = self.refine(run, "動畫少一點", ("write_film", {"film": less}), refused, ("write_film", {"film": shells}), DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None), self.answers[-1:])
        found, known = there(run)
        self.assertEqual(set(found), {"leaf"})
        self.assertNotRegex(known["html"].read_text(encoding="utf-8"), "plane|fruit")
        look = film_elements.look(self.repository, self.project, run.run_id, run.current_revision_id, found["leaf"])
        self.assertEqual((look["box"], look["why"], look["without"][:22]), (None, "broken", "data:image/jpeg;base64"))
        # A film an earlier Clipen left them in is listed as it looks, and is not changed for it.
        old = json.loads(known["html"].with_suffix(".json").read_text(encoding="utf-8"))
        known["html"].write_text(shells, encoding="utf-8")
        known["html"].with_suffix(".json").write_text(json.dumps({**old, "steadying": 2}), encoding="utf-8")
        known["html"].with_suffix(".shown.json").unlink()
        as_shown._FINDING.clear()
        self.assertEqual(set(there(run)[0]), {"leaf"})
        self.assertEqual(known["html"].read_text(encoding="utf-8"), shells)
        self.assertEqual(json.loads(known["html"].with_suffix(".shown.json").read_text(encoding="utf-8")), {"out": [["a", "fruit", 0]], "idle": ["a"], "undrawn": [["a", "leaf", 0, mock.ANY]]})
        # What is changed next begins without them.
        run = self.refine(run, "再改一下", DONE)
        self.assertNotRegex(self.prompts[-1].split("# The film as it stands")[1], "plane|fruit|steady:")
        # Asked before Clipen has found them out: none waits for the other, and they are gone from what is made all the same.
        known = there(run)[1]
        known["html"].write_text(shells, encoding="utf-8")
        known["html"].with_suffix(".json").write_text(json.dumps({**json.loads(known["html"].with_suffix(".json").read_text(encoding="utf-8")), "steadying": 2}), encoding="utf-8")
        known["html"].with_suffix(".shown.json").unlink()
        as_shown._FINDING.clear()
        run = self.refine(run, "短一點", ("change_film", {"changes": [{"find": 'seconds="0.5"', "replace": 'seconds="0.4"'}]}), lambda table: self.assertRaisesRegex(ProjectError, "Not handed over yet", table.call, *DONE), DONE)
        self.assertEqual((run.state, run.error_code, set(there(run)[0])), ("succeeded", None, {"leaf"}), self.answers[-2:])

    def test_a_redrawn_graphic_is_never_lost(self):
        """Seen on a person's own film: asked to draw all of them again, an AI drew two in two layers of one name each, one of which showed
        nothing. Both went from the timeline, though they were in the picture, and the next change would have lost them for good."""
        circle = lambda x, colour="#fd4": f'<svg viewBox="0 0 1920 1080" style="position:absolute;inset:0"><circle cx="{x}" cy="500" r="120" fill="{colour}"/></svg>'
        hidden = lambda x: f'<style>.off{{transform:scale(0)}}</style><div class="off">{circle(x)}</div>'
        over = lambda name, inner: f'<over name="{name}">{inner}</over>'
        film = lambda *inner: f'<film size="1920x1080"><shot name="a" clip="c1" seconds="0.5"/>{"".join(inner)}</film>'
        told = []

        def hands_over(table):
            try:
                table.call(*DONE)
            except ProjectError as error:
                told.append(str(error))
                table.call(*DONE)

        def there(run):
            timeline = self.repository.current_revision(self.project, run.run_id).timeline
            report = next(v["report"] for v in workbench.state(self.repository, self.project, run.run_id)["history"] if v["revision_id"] == run.current_revision_id)
            return [(e["name"], e.get("undrawn", False)) for e in one_film.inside(self.projects, self.project, timeline)], "".join(report.get("lacking") or ())

        from clipen.editing import workbench

        run = self.start(("write_film", {"film": film(over("avocado", hidden(300)), over("clap", hidden(900)), over("sun", circle(1500)))}), hands_over)
        found, lacks = there(run)
        self.assertEqual(found, [("avocado", True), ("clap", True), ("sun", False)])
        self.assertIn("avocado、clap", lacks)
        # Nothing can be asked to be drawn again but what is not there to be seen, and the AI is told which that is.
        two = film(over("avocado", hidden(310)), over("avocado", circle(300, "#4c4")), over("clap", hidden(910)), over("sun", circle(1500)))
        run = self.refine(run, "全部重畫", ("write_film", {"film": two}), hands_over, draw_again=True)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        asked = json.loads(self.prompts[-1].split("stays exactly as it is. change_film with no changes shows the film as it stands. In hand_over, says is what you changed, and missing what they asked for now that was not done.\n\n")[1].split("\n\n# ")[0])["draw_again"]
        self.assertEqual((asked["names"], [one["shot"] for one in asked["what"]]), (["avocado", "clap"], ["over", "over"]))
        self.assertNotIn("in the film before and gone now", told[-1])
        # The one that shows is there, and so is what could not be drawn, said to be so.
        self.assertEqual(there(run)[0], [("avocado", True), ("avocado", False), ("clap", True), ("sun", False)])
        # It leaves two of them out and does not say why: they are back; what it says it was asked to take out is not.
        less = film(over("clap", circle(900)))
        out = ("hand_over", {**DONE[1], "taken_out": [{"name": "sun", "why": "你要拿掉太陽"}]})
        run = self.refine(run, "重畫那兩個，太陽拿掉", ("write_film", {"film": less}), lambda table: self.assertRaisesRegex(ProjectError, '"avocado" .over., "avocado" .over.: in the film before and gone now', table.call, *out), out)
        self.assertEqual([name for name, _ in there(run)[0]], ["clap", "avocado", "avocado"])
        self.assertIn('"nothing_is_seen_of"', self.prompts[-1])
        run = self.refine(run, "那個不要了", ("write_film", {"film": less}), ("hand_over", {**DONE[1], "taken_out": [{"name": "avocado", "why": "你說不要了"}]}))
        self.assertEqual(there(run)[0], [("clap", False)])
        with self.assertRaises(ProjectError) as nothing:
            self.refine(run, "全部重畫", draw_again=True)
        self.assertEqual(nothing.exception.code, "nothing_to_draw")

    def test_the_film_is_no_footage(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        self.checked(self.projects.get_project(self.project))
        from clipen.editing.production_media import source_rows

        self.assertEqual(sorted({r["display_name"] for r in source_rows(self.projects, self.project)}), ["0.mp4", "1.mp4"])
        self.assertTrue(self.played().is_file())
        room = self.coordinator.workbench_render(self.project, run.run_id, run.current_revision_id)
        self.assertTrue(room["reused"])

    def test_a_change_keeps_what_was_not_spoken_of(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        first = self.repository.current_revision(self.project, run.run_id)
        run = self.refine(run, "藍的長一點", ("change_film", {"changes": [{"find": 'seconds="1.5"', "replace": 'seconds="2"'}]}), ("hand_over", {"says": "藍的長了半秒。", "missing": []}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("藍的長一點", self.prompts[1])
        self.assertIn('name="blue"', self.prompts[1])
        self.assertEqual(self.answers[-2]["pictures"], "of the shots that became different")
        self.assertEqual(self.repository.current_revision(self.project, run.run_id).timeline.duration_frames, 90)
        # Back on the first version, a change begins from that one.
        self.coordinator.workbench_edit(self.project, run.run_id, "restore_revision", {"revision_id": first.revision_id, "summary": "回到上一版"}, run.current_revision_id, str(uuid.uuid4()))
        run = self.refine(self.repository.get(self.project, run.run_id), "再短一點", ("change_film", {"changes": []}), ("hand_over", {"says": "一樣。", "missing": []}))
        self.assertIn('seconds="1.5"', self.prompts[2])
        self.assertEqual(self.repository.current_revision(self.project, run.run_id).timeline.duration_frames, 75)

    def test_handing_over_is_not_told_as_a_step_of_its_own(self):
        """What is handed over may come back to be mended: the page would say that it is done and then that it is being written."""
        told = []

        def look(table):
            time.sleep(1)  # Its calls are read every moment.
            progress = self.coordinator.status(self.project)["production"]["progress"]
            told.append((progress["activity"][-1]["label"], progress["now"]))

        def refused(table):
            table.told_of, table.broken = False, {"blue": ["blue: black"]}
            with self.assertRaisesRegex(ProjectError, "Not handed over yet"):
                table.call(*DONE)
            table.broken = {}

        change = ("change_film", {"changes": [{"find": 'seconds="1.5"', "replace": 'seconds="2"'}]})
        run = self.start(("write_film", {"film": TWO}), look, refused, look, change, look, DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual(told, [("寫整支片：鏡頭、字和動畫", 1)] * 3)
        told.clear()
        self.refine(run, "再長一點", ("change_film", {"changes": [{"find": 'seconds="2"', "replace": 'seconds="2.5"'}]}), look, refused, look, DONE)
        self.assertEqual(told, [("改片", 1)] * 2)

    def test_what_became_different_is_told_from_the_film_and_not_from_what_the_ai_says(self):
        from clipen.editing import workbench

        run = self.start(("write_film", {"film": TWO.replace('seconds="1"/>', 'seconds="1" camera="steady: 1; shake: .3; zoom: 1.1"/>')}), DONE)
        seen = {one["id"]: one for one in workbench.state(self.repository, self.project, run.run_id)["in_the_picture"]}
        # One colour gives nothing to steady by, so it was not, and it is not said to be.
        self.assertEqual([f["is"] for f in next(iter(seen.values()))["facts"]], ["closer", "shake"])
        long = "我把兩顆都改了。" * 60
        run = self.refine(run, "運鏡拿掉", ("change_film", {"changes": [{"find": "shake: .3; ", "replace": ""}]}), ("hand_over", {"says": long, "missing": ["第二顆換不到更穩的，" * 30]}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        state = workbench.state(self.repository, self.project, run.run_id)
        gone = [{"shot": "red", "n": 1, "changes": [{"what": "shake", "was": {"is": "shake", "by": 0.3}, "now": None}]}]
        self.assertEqual(state["film_changed"], gone)
        report = next(v["report"] for v in state["history"] if v["revision_id"] == run.current_revision_id)
        self.assertEqual(report["edits"], gone)
        # Nothing of what it says is cut off.
        self.assertEqual((report["summary"], report["not_done"][0]["what"]), (long, "第二顆換不到更穩的，" * 30))
        # A round that changes nothing says so, whatever the AI says.
        run = self.refine(run, "再穩一點", ("change_film", {"changes": []}), ("hand_over", {"says": "更穩了。", "missing": []}))
        self.assertEqual(self.events(run, "run_finished")[-1]["report"]["edits"], [])

    def test_only_what_the_person_had_changed_is_told_as_theirs(self):
        from clipen.onefilm import elements, plainly

        def told(before, after, by_hand=(), boxes=(None, None), styles=("", "")):
            read = lambda inside, style: elements.read(f'<film size="1920x1080"><style>{style}</style><shot name="a" clip="c1" seconds="2">{inside}</shot></film>')
            one, two = read(before, styles[0]), read(after, styles[1])
            return [c.get("yours") for r in plainly.of_the_person(plainly.compared(one, two), one, two, by_hand, lambda film, layer: boxes[film is two]) for c in r["changes"] if c["what"] == "layer"]

        layer = lambda words, said="", name="t": f'<layer name="{name}"{said}><p>{words}</p></layer>'
        mine = [{"shot": "a", "name": "t", "from": [100, 100], "to": [100, 100], "style": {"words": {"大": "小"}}}]
        self.assertEqual(told(layer("小"), layer("中")), [None])
        self.assertEqual(told(layer("小"), layer("中"), mine), [{"of": ["words"], "back": {"words": {"中": "小"}}}])
        # What they had not set in another way is not theirs; what they had is, with how it was.
        self.assertEqual(told(layer("小"), layer("小", ' type="size: 2"'), mine), [None])
        self.assertEqual(told(layer("小", ' type="colour: #ff0000"'), layer("小", ' type="size: 2"'), mine), [{"of": ["type"], "back": {"type": {"colour": "#ff0000"}}}])
        self.assertEqual(told(layer("小"), layer("無關", name="other"), mine)[0], {"of": ["gone"]})
        # Words of one line that are three now: what stands for which is not guessed, and half of it is not offered.
        self.assertEqual(told(layer("小"), '<layer name="t"><p>一<br>二<br>三</p></layer>', mine), [{"of": ["words"]}])
        # A caption that they wrote is theirs without having been moved.
        self.assertEqual(told(layer("我寫的", name="caption-by-hand-1"), layer("你寫的", name="caption-by-hand-1")), [{"of": ["words"], "back": {"words": {"你寫的": "我寫的"}}}])
        # Where they had put it is measured in the picture: only the film's style is another here, and their mark on it is as it was.
        put, there, below = [{"shot": "a", "name": "t", "from": [100, 100], "to": [300, 400]}], layer("小", ' move="200 300"'), [300, 700, 80, 90]
        self.assertEqual(told(there, there, put, ([301, 402, 80, 90], below), ("p{top:1px}", "p{top:301px}")), [{"of": ["place"], "back": {"place": [300, 400]}}])
        self.assertEqual(told(there, there, put, ([301, 402, 80, 90], [303, 402, 80, 90]), ("p{top:1px}", "p{top:2px}")), [])
        # Longer words in the middle still stand there; where it was put elsewhere since, that is where it stood; unknown, it is only told.
        self.assertEqual(told(there, layer("小小小", ' move="200 300"'), put, ([300, 400, 80, 90], [220, 400, 240, 90])), [None])
        self.assertEqual(told(there, there, put, ([900, 402, 80, 90], below), ("p{top:1px}", "p{top:301px}")), [{"of": ["place"], "back": {"place": [900, 402]}}])
        self.assertEqual(told(there, layer("小", ' move="30 20"'), put), [{"of": ["place"]}])

    def test_what_the_ai_is_at_is_told_while_it_works(self):
        from clipen.editing import doing

        run = self.start(("write_film", {"film": TWO}), DONE)
        seen = []

        def look(table, until=lambda told: True):
            end = time.monotonic() + 90  # Comes after 12 s where other tests run beside it.
            while True:
                told = doing.doing(self.repository, self.project, run.run_id)
                if until(told) or time.monotonic() > end:
                    seen.append(told)
                    return
                time.sleep(0.1)

        change = [{"find": 'clip="c2" from="0"', "replace": 'clip="c2" from="1" camera="zoom: 1.2"'}]
        run = self.refine(
            run, "藍的放大",
            ("look_closer", {"places": [{"clip": "c2", "from": 0.5, "to": 1}, {"clip": "c1", "from": 3, "to": 4}]}), lambda table: look(table, lambda told: told["calls"]),
            ("change_film", {"changes": change}), lambda table: look(table, lambda told: any(c["is"] == "made" for c in told["calls"])), DONE,
        )  # fmt: skip
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        looks = seen[0]["calls"][0]["looks"]
        self.assertEqual([(one["clip"], one["shots"], one["here"]) for one in looks], [("c2", ["blue"], [2]), ("c1", [], [])])
        self.assertTrue(all(one["version_id"] for one in looks))
        edits = next(c for c in seen[1]["calls"] if "edits" in c)["edits"]
        self.assertEqual([(e["shot"], e["here"], [c["what"] for c in e["changes"]]) for e in edits], [("blue", 2, ["footage", "closer"])])
        [made] = [c for c in seen[1]["calls"] if c["is"] == "made"]
        self.assertEqual((made["shot"], made["here"]), ("blue", 2))
        self.assertTrue(doing.piece(self.repository, self.project, run.run_id, made["piece"]).is_file())
        for name in ("../job.json", "a.mp4", "0" * 24 + ".mp4"):
            with self.assertRaises(ProjectError):
                doing.piece(self.repository, self.project, run.run_id, name)
        # Only what came since is told again, and nothing once it is over.
        self.assertEqual(doing.doing(self.repository, self.project, run.run_id)["calls"], [])

    def test_a_shot_whose_drawing_did_not_come_out_is_marked_and_made_again(self):
        from clipen.editing import film_elements, workbench
        from clipen.onefilm.making import Maker

        ready, broken = Maker.ready, [True]

        def fails(maker, made, frames, blurred):
            if broken[0] and blurred and any(made.film.shots[maker.where(made, f)[0]].name == "blue" for f in frames):
                raise RuntimeError("the page fell over")
            return ready(maker, made, frames, blurred)

        with mock.patch.object(Maker, "ready", fails):
            run = self.start(("write_film", {"film": TWO.replace('sound="1"/>', 'sound="1" look="exposure: .2"/>')}), DONE)
            self.assertEqual((run.state, run.error_code), ("succeeded", None))
            report = self.events(run, "run_finished")[0]["report"]
            self.assertIn("第 2 顆", report["lacking"][0])
            marks = lambda run: [bool(one.get("lacking")) for one in workbench.state(self.repository, self.project, run.run_id)["in_the_picture"]]
            self.assertEqual(marks(run), [True])
            again = lambda run: film_elements.again(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), wait=True)
            self.assertIn("還是沒做出來", again(run)["error"])
            self.assertEqual(self.repository.get(self.project, run.run_id).current_revision_id, run.current_revision_id)
            broken[0] = False
            self.assertEqual(again(run)["state"], "done", film_elements.state(run.run_id))
        run = self.repository.get(self.project, run.run_id)
        self.assertEqual(marks(run), [False])
        self.assertEqual(self.prompts[1:], [])

    def test_words_a_person_changed_do_not_go_to_another_line_that_says_the_same(self):
        from types import SimpleNamespace

        def film(*shots):
            body = "".join(f'<shot name="{n}" colour="#101418" seconds="2">' + "".join(f'<layer name="{m}"><p>{w}</p></layer>' for m, w in layers) + "</shot>" for n, layers in shots)
            return f'<film size="1080x1920" fps="30">{body}</film>'

        hand = {"shot": "s1", "name": "one", "style": {"words": {"謝謝": "謝謝大家"}}}
        after = lambda before, text: one_film._Round._words_as_said(SimpleNamespace(by_hand=[hand]), text, before)
        two = film(("s1", [("one", "謝謝大家")]), ("s2", [("two", "謝謝")]))
        back = film(("s1", [("one", "謝謝")]), ("s2", [("two", "謝謝")]))
        self.assertEqual(after(two, back), two)  # Theirs is written as it was before: it is as they put it, and only that.
        for text in (
            film(("s1", [("one", "多謝")]), ("s2", [("two", "謝謝")])),  # An AI was asked for other words.
            film(("s1", []), ("s2", [("two", "謝謝")])),  # Or theirs is gone.
            film(("s1", []), ("s3", [("two", "謝謝")])),
        ):
            self.assertEqual(after(two, text), text)
        # Two of one name lie over the film: the one that said it all along is not theirs.
        over = lambda *said: '<film size="1080x1920" fps="30"><shot name="s1" colour="#101418" seconds="4"></shot>' + "".join(
            f'<over from="{at}" seconds="1" name="one"><p>{w}</p></over>' for at, w in enumerate(said)
        ) + "</film>"
        hand["shot"] = None
        for said in (("謝謝大家", "謝謝"), ("謝謝", "謝謝大家")):
            self.assertEqual(after(over(*said), over(*said)), over(*said))
        self.assertEqual(after(over("謝謝大家", "謝謝"), over("謝謝", "謝謝")).count("謝謝大家"), 1)
        hand["shot"] = "s1"
        # It stands under another name now, and nothing else ever said that.
        self.assertIn("謝謝大家", after(film(("s1", [("one", "謝謝大家")])), film(("s1", [("eins", "謝謝")]))))

    def test_a_change_to_one_stretch_leaves_the_others(self):
        run, told = self.start(("write_film", {"film": TWO}), DONE), []
        one = [{"start_frame": 30, "end_frame": 75}]

        def refused(table, *changes):
            with self.assertRaises(ProjectError) as caught:
                table.call("change_film", {"changes": [{"find": a, "replace": b} for a, b in changes], "look": False})
            told.append(str(caught.exception))

        def both(table):
            was = table.job.read("film.html")
            refused(table, ('clip="c1" from="1"', 'clip="c1" from="2"'), ('from="0"', 'from="1"'), ('size="1920x1080"', 'size="1080x1920"'))
            # Nothing of it is in the document, and it is told all at once what may not be.
            self.assertEqual(table.job.read("film.html"), was)

        mine = ("change_film", {"changes": [{"find": 'from="0" seconds="1.5"', "replace": 'from="1" seconds="2"'}]})
        run = self.refine(run, "這顆換一段", both, mine, DONE, scope=one)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("is blue", told[0])
        self.assertIn("- red: from\n- the film's size\n", told[0])
        shots = lambda: [(i.start_frame, i.duration_frames) for i in self.repository.current_revision(self.project, run.run_id).timeline.tracks[0].items]
        self.assertEqual(shots(), [(0, 30), (30, 60)])
        # An AI that goes on all the same and hands it over has made nothing: the person's film stays what it was, and they are told.
        revision, asked = run.current_revision_id, len(self.prompts)
        run = self.refine(run, "這顆換一段", lambda table: refused(table, ('name="red"', 'name="red" look="contrast: .5"')), DONE, scope=one)
        self.assertEqual((run.state, run.error_code), ("failed", one_film.OUTSIDE))
        self.assertEqual((run.current_revision_id, len(self.prompts)), (revision, asked + 1))
        self.assertIn("指定範圍外", json.dumps(self.coordinator.status(self.project)["production"]["progress"], ensure_ascii=False))
        self.played()
        # So does one that stops there, and what is handed over was compared once more whatever is in the document by then.
        self.assertEqual(self.refine(run, "這顆換一段", lambda table: refused(table, ('name="red"', 'name="red" look="contrast: .5"')), scope=one).error_code, one_film.OUTSIDE)

        def beside(table):
            table.job.keep("film.html", table.job.read("film.html").replace('name="red"', 'name="red" look="contrast: .5"').replace('from="1" seconds="2"', 'from="0" seconds="1"'))
            with self.assertRaises(ProjectError):
                table.call(*DONE)

        self.assertEqual(self.refine(run, "這顆換一段", beside, DONE, scope=one).error_code, one_film.OUTSIDE)
        self.assertEqual(self.repository.get(self.project, run.run_id).current_revision_id, revision)
        # And the next change is made as ever.
        run = self.refine(run, "這顆短一點", ("change_film", {"changes": [{"find": 'from="1" seconds="2"', "replace": 'from="1" seconds="1"'}]}), DONE, scope=one)
        self.assertEqual((run.state, shots()), ("succeeded", [(0, 30), (30, 30)]))

    def test_a_film_that_was_cut_off_goes_on(self):
        run = self.start(("write_film", {"film": TWO, "look": False}), ProviderUsageLimitError("used up"))
        self.assertEqual((run.state, run.error_code), ("failed", "provider_usage_limit"))
        self.assertEqual(self.events(run, "one_film_told")[0]["ended"], "provider_usage_limit")
        self.rounds.append((("change_film", {"changes": []}), DONE))
        self.coordinator.resume(self.project, run.run_id, True)
        run = self.ended(run.run_id)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("Begun before you", self.prompts[1])
        self.assertIn('name="blue"', self.prompts[1])

    def test_a_film_whose_making_was_cut_off_is_made_without_asking_again(self):
        from clipen.onefilm import turn

        with mock.patch.object(turn, "finish", side_effect=OSError("the computer went to sleep")):
            run = self.start(("write_film", {"film": TWO}), DONE)
        self.assertEqual(run.state, "failed")
        self.coordinator.resume(self.project, run.run_id, True)
        run = self.ended(run.run_id)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(self.events(run, "run_finished")[0]["summary"], "先紅再藍。")
        self.assertTrue(self.played().is_file())
        from clipen.film_times import newest

        text = newest(self.projects.root)[0][1]
        self.assertRegex(text, r"接著算完，沒有再叫 AI：從按下到全部算好 \d\d:\d\d\n")
        self.assertIn("全部算好 沒有到", text)

    def test_an_ai_that_makes_nothing_leaves_a_run_that_can_go_on(self):
        run = self.start(("see_footage", {}))
        self.assertEqual((run.state, run.error_code), ("failed", "provider_stopped_early"))

    def test_an_ai_that_stops_without_handing_over_leaves_the_film_and_a_word(self):
        run = self.start(("write_film", {"film": TWO}))
        self.assertEqual(run.state, "succeeded")
        self.assertIn("沒有交片", self.events(run, "run_finished")[0]["report"]["lacking"][-1])

    def test_a_change_that_was_stopped_goes_on_from_what_was_done(self):
        run = self.start(("write_film", {"film": TWO}), DONE)
        first = run.current_revision_id
        done = ("change_film", {"changes": [{"find": 'name="blue" clip="c2" from="0"', "replace": 'name="blue" clip="c2" from="1"'}], "look": False})
        run = self.refine(run, "兩顆都換一段", done, lambda table: (self.coordinator.cancel(self.project, run.run_id), time.sleep(0.5)), ProviderCancelled("stopped"))
        self.assertEqual((run.state, run.current_revision_id), ("cancelled", first))
        self.assertEqual(self.coordinator.status(self.project)["production"]["left_of_a_change"], 1)
        self.rounds.append((("change_film", {"changes": [{"find": 'clip="c1" from="1"', "replace": 'clip="c1" from="2"'}]}), DONE))
        self.coordinator.resume(self.project, run.run_id, True)
        run = self.ended(run.run_id)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("兩顆都換一段", self.prompts[2])
        self.assertIn("was cut off", self.prompts[2])
        self.assertIn('name="blue" clip="c2" from="1"', self.prompts[2])
        # What was done before it was stopped is in the film, and told with the rest.
        self.assertEqual([one["shot"] for one in self.events(run, "run_finished")[-1]["report"]["edits"]], ["red", "blue"])
        self.assertEqual(self.coordinator.status(self.project)["production"]["left_of_a_change"], 0)

    def test_it_can_be_stopped(self):
        stop = lambda table: (self.coordinator.cancel(self.project, self.repository.latest(self.project).run_id), time.sleep(0.2))
        run = self.start(("write_film", {"film": TWO}), stop, DONE)
        self.assertEqual(run.state, "cancelled")
        # The bare cut may have been there before it was stopped.
        self.assertFalse([f for f in (self.projects.root / self.project).rglob(".films/*.mp4") if not f.name.startswith("rough-")])

    def song_found(self, licence):
        from clipen.editing.production_media import AgentAudioStore

        def hunt(round_, wish):
            self.wish = wish
            store = AgentAudioStore(self.projects, self.project)
            folder = store.directory / "search-1"
            folder.mkdir()
            (folder / "a.mp3").write_bytes(self.song.read_bytes())
            info = folder.stat()
            reference = DirectoryReference(DirectoryRole.SOURCE, str(folder), "s", "s", info.st_dev, info.st_ino, "2026-01-01T00:00:00+00:00").to_storage()
            made = {"title": 'It\'s "Red"', "creator": "Somebody", "license": licence, "source_url": "https://example.org/a", "license_url": "", "catalog_id": "x"}
            store.add([{"asset_id": "fa_1", "role": "music", "name": made["title"], "relative_path": "a.mp3", "stream_index": 0, "duration_seconds": 8.0, "tags": ["calm"], "provenance": made}], reference)
            return store.records(), None

        return hunt

    def test_a_song_is_looked_for_beside_the_work_and_told_when_it_is_in(self):
        from clipen.finishing.music_sites import UNCONFIRMED

        wait = threading.Event()
        found = self.song_found(UNCONFIRMED)
        with mock.patch("clipen.editing.one_film._Round._hunt", lambda round_, wish: (wait.wait(20), found(round_, wish))[1]):
            with_song = {"find": '<shot name="red"', "replace": '<music song="It s Red" from="1"/>\n<shot name="red"'}
            run = self.start(
                ("see_footage", {}),
                ("write_film", {"film": TWO}),
                lambda table: (wait.set(), [time.sleep(0.1) for _ in range(100) if table.job.coming()]),
                ("look_closer", {"places": [{"clip": "c1", "from": 0, "to": 1}]}),
                ("change_film", {"changes": [with_song]}),
                DONE,
                no_music=None,
            )
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("being looked for", self.prompts[0])
        self.assertIn("It s Red: by Somebody", self.answers[2]["songs"])
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        music = production_contents(self.projects, self.project, timeline)["music"]
        self.assertEqual([(m["asset_id"], m["start_seconds"], m["duration_seconds"]) for m in music], [("fa_1", 0, 2.5)])
        self.assertIn("授權狀態未確認", self.events(run, "run_finished")[0]["report"]["notices"][0])
        self.assertEqual(self.events(run, "music_search_ended")[0]["found"], 1)

    def test_a_film_that_is_done_before_its_music_says_where_the_music_will_be(self):
        found, go = self.song_found("CC BY"), threading.Event()
        self.addCleanup(go.set)
        with (
            mock.patch("clipen.editing.one_film._Round._hunt", lambda round_, wish: (go.wait(60), found(round_, wish))[1]),
            mock.patch("clipen.onefilm.table.SONGS", 0.1),
        ):
            run = self.start(("see_footage", {}), ("write_film", {"film": TWO}), DONE, no_music=None)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("配樂還沒找到", self.events(run, "run_finished")[0]["report"]["lacking"][0])
        # Every version of the film is a file of its own; the page knows a shot again by what it shows.
        from clipen.editing.workbench import replay

        steps = [one["same"] for one in replay(self.repository, self.project, run.run_id, -1)["steps"] if one["same"]]
        self.assertTrue(steps and all(len(one) == 2 for one in steps))
        self.assertEqual(len({tuple(sorted(one.values())) for one in steps if all(v.endswith("+") for v in one.values())}), 1)

    def test_a_film_handed_over_before_the_song_is_there_is_told_of_it_once(self):
        found, go = self.song_found("CC BY"), threading.Event()
        with mock.patch("clipen.editing.one_film._Round._hunt", lambda round_, wish: (go.wait(60), found(round_, wish))[1]):
            told = []

            def early(table):
                threading.Timer(1, go.set).start()
                try:
                    table.call(*DONE)
                except ProjectError as error:
                    told.append(str(error))

            run = self.start(("write_film", {"film": TWO}), early, DONE, no_music=None)
        self.assertIn("the songs that were looked for are here", told[0])
        self.assertEqual(run.state, "succeeded")


if __name__ == "__main__":
    unittest.main()
