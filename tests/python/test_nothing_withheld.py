"""A film made whole is watched, changed and exported whatever a check says of it.

Which checks there are is not written down here: everything in Clipen that is asked on the way from a finished film to its preview,
its page and its export, and that is able to refuse, is made to refuse in turn. One that is new is found the same way, and it either
leaves the film alone or stands in MAY_STOP with its reason."""

import ast
import contextlib
import functools
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

import test_one_film

import clipen
from clipen.editing import film_elements, film_export, whole_file, workbench
from clipen.editing.one_film import inside
from clipen.editing.production_preview import render_preview
from clipen.rendering import PreviewRenderRepository

DONE = test_one_film.DONE
SOURCE = str(Path(clipen.__file__).parent)
WORDS = (
    '<film size="1920x1080" fps="30"><style>.t{position:absolute;left:100px;top:200px;margin:0;font:700 110px/1.2 "Noto Sans TC";color:#fff}</style>\n'
    '<shot name="a" clip="c1" from="1" seconds="0.5" sound="1"><layer name="title"><h1 class="t">東京散步</h1></layer></shot>\n<shot name="b" clip="c2" seconds="0.5"/></film>'
)
# What may keep a film from being shown, and why. Nothing here judges the film.
MAY_STOP = {
    "the project's own records are gone or cannot be read": {
        "ProjectRepository.connect", "ProjectRepository._project_dir", "ProjectRepository.get_project", "ProjectRepository._read_snapshot",
        "EditAgentRepository._validate_run_id", "EditAgentRepository._read_run", "EditAgentRepository._read_revision", "EditAgentRepository.final_revision",
        "ArtifactStore.__init__", "PreviewRenderRepository.create", "PreviewRenderRepository.get", "PreviewRenderRepository.mark_running",
        "PreviewRenderRepository.complete", "PreviewRenderRepository.output_path", "PreviewRenderRepository._transition", "PreviewRenderRepository._validate",
        "restrict_permissions",
    },
    "the disk is full, is not there, or cannot be written to": {"check_room", "_room", "_check_room", "_open_place", "_writable", "export_folder", "_copy", "_put_in_place"},
    "one is being made already, or a size was asked for that there is none of": {"render_preview", "_render_preview", "_start"},
}
# The shapes the records are read into: what they refuse is a record that is damaged.
RECORDS = {"domain/timeline.py", "domain/media_time.py", "domain/validation.py", "projects/models.py"}


@functools.lru_cache(maxsize=None)
def _refusing(path):
    """{(name, line)} of the functions of a file that are able to refuse."""
    found = set()

    def look(node, names):
        for one in ast.iter_child_nodes(node):
            if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([one.lineno, *(d.lineno for d in one.decorator_list)])
                inner = [n for n in ast.walk(one)]
                if any(isinstance(n, ast.Raise) and n.exc is not None for n in inner):
                    found.add((".".join([*names, one.name]), first))
                look(one, [*names, one.name, "<locals>"])
            else:
                look(one, [*names, one.name] if isinstance(one, ast.ClassDef) else names)

    look(ast.parse(Path(path).read_text(encoding="utf-8")), [])
    return found


def _asked(work):
    """The refusing functions that are called while something is done, on whichever thread."""
    seen = set()

    def tell(frame, event, _):
        if event == "call" and frame.f_code.co_filename.startswith(SOURCE):
            seen.add(frame.f_code)

    threading.setprofile(tell)
    sys.setprofile(tell)
    try:
        work()
    finally:
        sys.setprofile(None)
        threading.setprofile(None)
    return [c for c in list(seen) if (c.co_qualname, c.co_firstlineno) in _refusing(c.co_filename)]


def _function(code):
    """The function a code belongs to, or None for one that is made anew at every call."""
    module = next((m for m in list(sys.modules.values()) if getattr(m, "__file__", None) == code.co_filename), None)
    value = module
    for name in code.co_qualname.split("."):
        value = inspect.getattr_static(value, name, None) if value is not None else None
        value = getattr(value, "__func__", value)
        value = value.fget if isinstance(value, property) else value
    value = inspect.unwrap(value) if callable(value) else None
    return value if isinstance(value, types.FunctionType) and value.__code__ is code and not code.co_freevars else None


def _refuse(*_, **__):
    from clipen.projects import ProjectError

    raise ProjectError("made_to_refuse", "故意沒過", status_code=409)


class NothingWithheldTests(unittest.TestCase):
    # What makes a film there; its tests are its own.
    checked, opened, ended, start, events, setUp = (getattr(test_one_film.OneFilmTests, name) for name in ("checked", "opened", "ended", "start", "events", "setUp"))

    def shown(self, run):
        """What the person does with a finished film: opens its page, plays it, saves it."""
        said = self.coordinator.status(self.project)["production"]
        page = workbench.state(self.repository, self.project, run.run_id)
        self.assertEqual(len(page["revision"]["timeline"]["tracks"][0]["items"]), 2)
        with self.projects.connect(self.project) as db:
            db.execute("DELETE FROM edit_agent_events WHERE event_type='production_preview'")
        tools = workbench.tools_for(self.repository, self.project, run.run_id)
        render = render_preview(tools).payload["render"]["render_id"]
        for _, thread in tools._preview_jobs.values():
            thread.join(30)
        store = PreviewRenderRepository(self.projects)
        self.assertEqual(store.get(self.project, render)["state"], "succeeded", store.get(self.project, render))
        film = store.output_path(self.project, render, prepare=False)
        film_export.start(self.repository, self.project, run.run_id, 1080, "high")
        until = time.monotonic() + 30
        while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(job["state"], "succeeded", job)
        self.assertEqual(Path(job["path"]).read_bytes(), film.read_bytes())
        Path(job["path"]).unlink()
        return said, page

    def each_refuses(self, run, work, least):
        """work is done once as it is, and then once for every check on its way with that check refusing."""
        asked = _asked(work)
        tried, withheld = [], []
        for code in sorted(asked, key=lambda c: (c.co_filename, c.co_firstlineno)):
            name, file = code.co_qualname, str(Path(code.co_filename).relative_to(SOURCE))
            if any(name in some for some in MAY_STOP.values()) or file in RECORDS or (function := _function(code)) is None:
                continue
            tried.append(name)
            function.__code__ = _refuse.__code__
            try:
                work()
            except Exception as error:  # noqa: BLE001 - gathered below
                way = " < ".join(f"{Path(f.filename).stem}.{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(error.__traceback__)) if f.filename.startswith(SOURCE))
                withheld.append(f"{file} {name}: {type(error).__name__} {str(error)[:200]} at {way}")
            finally:
                function.__code__ = code
        self.assertGreaterEqual(len(tried), least, tried)
        self.assertEqual(withheld, [], "\n" + "\n".join(withheld))

    def made(self, film=WORDS):
        reveal = mock.patch("clipen.editing.resolve_export.reveal")
        reveal.start()
        self.addCleanup(reveal.stop)
        run = self.start(("write_film", {"film": film}), DONE, DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        return run

    def test_no_check_keeps_a_film_from_being_watched_or_exported(self):
        run = self.made()
        self.each_refuses(run, lambda: self.shown(run), 20)

    def settled(self):
        """Nothing is being made any more."""
        until = time.monotonic() + 30
        while any(t.name.startswith("clipen-agent-preview") for t in threading.enumerate()) and time.monotonic() < until:
            time.sleep(0.02)

    def test_whatever_goes_wrong_while_a_film_is_changed_by_hand_it_stays_whole_and_can_be_changed(self):
        run, turns = self.made(), iter(range(1, 1000))
        now = lambda: self.repository.current_revision(self.project, run.run_id)

        def change():
            revision, by = now(), 1 if next(turns) % 2 else -1
            one = next(e for e in inside(self.projects, self.project, revision.timeline) if e["name"] == "title")
            told = film_elements.move(self.repository, self.project, run.run_id, revision.revision_id, str(uuid.uuid4()), {one["id"]: {"by": [by, 0], "from": [100, 200]}}, wait=True)
            self.settled()
            return told["state"]

        tried = []
        for code in sorted(_asked(change), key=lambda c: (c.co_filename, c.co_firstlineno)):
            if code.co_qualname in MAY_STOP["the project's own records are gone or cannot be read"] or (function := _function(code)) is None:
                continue
            tried.append(code.co_qualname)
            function.__code__ = _refuse.__code__
            try:
                with contextlib.suppress(Exception):
                    change()
            finally:
                function.__code__ = code
            with self.subTest(code.co_qualname):
                self.assertNotEqual(film_elements.state(run.run_id)["state"], "running")
                self.assertTrue(whole_file._pictured(whole_file.film_file(self.projects, self.project, now().timeline)))
        self.assertGreater(len(tried), 20, tried)
        self.assertEqual(change(), "done")
        self.shown(run)

    # What the footage may be like, and what may go wrong with a file

    def pieces(self, path):
        """(frames, seconds of the picture, seconds of the sound)"""
        told = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], capture_output=True, check=True).stdout)["streams"]
        picture, sound = (next(s for s in told if s["codec_type"] == kind) for kind in ("video", "audio"))
        return int(picture["nb_frames"]), float(picture["duration"]), float(sound["duration"])

    def loud(self, path):
        """When it is to be heard, in tenths of a second."""
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
        heard = memoryview(raw[: len(raw) // 2 * 2]).cast("h")
        return [n for n in range(len(heard) // 800) if max(map(abs, heard[n * 800 : n * 800 + 800])) > 900]

    def film(self):
        return next(p for p in (self.projects.root / self.project / "added-footage" / ".films").glob("film-*.mp4") if ".sound" not in p.name)

    def test_the_sound_of_any_footage_is_as_long_as_its_film_and_in_time(self):
        """Sound that begins after its picture, has a hole in it, ends early or runs at another rate; a changing frame rate; an odd number of frames."""
        from clipen.onefilm import footage
        from clipen.onefilm.making import Maker

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        made = {
            "late": ["-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-itsoffset", "0.5", "-f", "lavfi", "-i", "sine=440:d=3.5"],
            "hole": ["-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-f", "lavfi", "-i", "sine=440:d=4", "-af", "aselect='not(between(t,1,1.8))'"],
            "short": ["-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-f", "lavfi", "-i", "sine=440:d=1"],
            "uneven": ["-f", "lavfi", "-i", "testsrc=s=180x320:r=30:d=4", "-f", "lavfi", "-i", "sine=440:d=4:r=44100", "-vf", "select='not(eq(mod(n,7),3))'", "-fps_mode", "vfr", "-ac", "1"],
        }
        for name, how in made.items():
            subprocess.run(["ffmpeg", "-v", "error", *how, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(folder / f"{name}.mkv")], check=True)
        clips = {name: footage.probe(folder / f"{name}.mkv", name) for name in made}
        (folder / "work").mkdir()
        expected = {"late": range(5, 13), "hole": [*range(0, 10), *range(18, 13)], "short": range(0, 10), "uneven": range(0, 13)}
        for name in made:
            for size in ("320x180", "180x320"):
                with self.subTest(name, size=size):
                    maker = Maker(folder / "work", clips)
                    film = maker.read(f'<film size="{size}" fps="30"><shot name="a" clip="{name}" seconds="1.3667" sound="1"/><shot name="b" clip="{name}" from="2" seconds="0.1"/></film>')
                    maker.film(maker.prepare(film, False), out := folder / "out.mp4")
                    frames, picture, sound = self.pieces(out)
                    self.assertEqual(frames, round(film.seconds * 30))
                    self.assertAlmostEqual(sound, picture, delta=0.03)
                    heard = self.loud(out)
                    self.assertTrue(set(range(expected[name][0] + 1, expected[name][-1])) <= set(heard) if name != "hole" else 12 not in heard, heard)
                    self.assertEqual(4 in heard, name != "late", heard)

    def test_a_film_of_an_earlier_clipen_gets_its_sound_in_time_without_being_made_again(self):
        """Its first shot is silent: everything that is heard came early by as long, 21 left the end without sound, and 22 put silence there."""
        run = self.made(WORDS.replace('sound="1"', "").replace('clip="c2"', 'clip="c1" from="1" sound="1"'))
        film, revision = self.film(), self.repository.current_revision(self.project, run.run_id).timeline
        right, asked, store = self.loud(film), len(self.prompts), PreviewRenderRepository(self.projects)
        self.assertGreaterEqual(min(right), 5)
        self.settled()
        shown = lambda: next(p for p in self.coordinator.status(self.project)["production"].values() if isinstance(p, dict) and "media_url" in p)
        self.assertNotIn("sound", shown())
        # The version whose film this is, not one of the cut it was before.
        of_it = lambda said: isinstance(said, dict) and "sound" in said and said["shots"][0]["item_id"].startswith(film.stem)
        known = next(f for f in film.parent.glob("*.json") if of_it(json.loads(f.read_text())))
        fault, filled = film.with_suffix(".cut.mp4"), film.with_suffix(".sound.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(film), "-ss", "0.5", "-i", str(film), "-map", "0:v", "-map", "1:a", "-c:v", "copy", str(fault)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(film), "-ss", "0.5", "-i", str(film), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "apad", "-t", "1", str(filled)], check=True)
        early = film.with_suffix(".early")
        shutil.copyfile(filled, early)
        for name, how, there in (("21", None, False), ("22, of one 21 had made", 1, True), ("22, its own", 2, False)):
            with self.subTest(name):
                film.with_suffix(".sound3.mp4").unlink(missing_ok=True)
                shutil.copyfile(fault if how is None else early, film.with_suffix(".part"))
                os.replace(film.with_suffix(".part"), film)
                filled.unlink(missing_ok=True)
                if there:
                    shutil.copyfile(early, filled)
                said = json.loads(known.read_text())
                known.write_text(json.dumps({**{k: v for k, v in said.items() if k != "sound"}, **({} if how is None else {"sound": how})}), encoding="utf-8")
                # The preview the person has of it is of that film.
                preview = store.output_path(self.project, shown()["render_id"], prepare=False)
                preview.unlink()
                shutil.copyfile(filled if there else film, preview)
                self.assertNotEqual(self.loud(preview), right)
                before = film.read_bytes()
                self.assertEqual(shown().get("sound"), "waits")
                tools = workbench.tools_for(self.repository, self.project, run.run_id)
                render = render_preview(tools).payload["render"]["render_id"]
                for _, thread in tools._preview_jobs.values():
                    thread.join(30)
                made = store.output_path(self.project, render, prepare=False)
                self.assertEqual(self.loud(made), right)
                self.assertEqual(self.pieces(made)[0], 30)
                self.assertNotIn("sound", shown())
                self.assertTrue(render_preview(workbench.tools_for(self.repository, self.project, run.run_id)).payload.get("reused"))
                self.assertEqual(film.read_bytes(), before)
                for size in (1080, 720):
                    film_export.start(self.repository, self.project, run.run_id, size, "standard")
                    until = time.monotonic() + 60
                    while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
                        time.sleep(0.02)
                    self.assertEqual(job["state"], "succeeded", job)
                    self.assertEqual(self.loud(Path(job["path"])), right, size)
                    Path(job["path"]).unlink()
        self.assertEqual(self.repository.current_revision(self.project, run.run_id).timeline, revision)
        self.assertEqual(len(self.prompts), asked)

    def test_a_film_whose_file_is_gone_damaged_or_other_than_it_was_is_shown_all_the_same(self):
        run = self.made()
        film = self.film()
        for what in ("gone", "damaged", "touched"):
            with self.subTest(what):
                if what == "gone":
                    film.unlink()
                elif what == "damaged":
                    film.unlink()
                    film.write_bytes(b"no film at all")
                else:
                    os.utime(film, (1, 1))
                self.shown(run)
                self.assertEqual(self.pieces(film)[0], 30)
        self.assertEqual(len(self.prompts), 1)

    def test_a_shot_or_a_sound_that_cannot_be_made_does_not_take_the_film_with_it(self):
        from clipen.onefilm import turn
        from clipen.onefilm.drawing import NotDrawn
        from clipen.onefilm.making import Maker

        ready, sound = Maker.ready, Maker.sound

        def not_the_first(maker, made, frames, blurred):
            if min(frames) < 15:
                raise NotDrawn("故意畫不出來")
            return ready(maker, made, frames, blurred)

        def only_silence(maker, film, target):
            if any(float(s.said.get("sound", 0)) for s in film.shots):
                raise RuntimeError("故意接不起來")
            return sound(maker, film, target)

        finish = turn.finish

        def badly(*asked):
            shutil.rmtree(asked[0].folder / "pieces", ignore_errors=True)
            with mock.patch.object(Maker, "ready", not_the_first), mock.patch.object(Maker, "sound", only_silence):
                return finish(*asked)

        with mock.patch.object(turn, "finish", badly):
            run = self.start(("write_film", {"film": WORDS}), DONE, DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        said = " ".join(self.events(run, "run_finished")[0]["report"]["lacking"])
        self.assertIn("第 1 顆", said)
        self.assertIn("聲音沒有全部接上", said)
        self.shown(run)


if __name__ == "__main__":
    unittest.main()
