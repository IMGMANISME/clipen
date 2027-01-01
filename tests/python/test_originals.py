"""The person's own footage is only read: through a whole film, its changes, its export, the project's end, and by whatever is
written later."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import test_one_film

from clipen import originals
from clipen.editing import film_elements, film_export, workbench
from clipen.editing.one_film import inside

SOURCE = Path(originals.__file__).parent
WORDS = (
    '<film size="1920x1080" fps="30"><style>.t{position:absolute;left:100px;top:200px;margin:0;font:700 110px/1.2 "Noto Sans TC";color:#fff}</style>\n'
    '<shot name="a" clip="c1" from="1" seconds="0.5" sound="1"><layer name="title"><h1 class="t">東京散步</h1></layer></shot>\n<shot name="b" clip="c2" seconds="0.5"/></film>'
)


def as_they_are(folder):
    """{file: what is in it, how long it is, when it was changed, who may do what with it}"""
    told = {}
    for path in sorted(folder.iterdir()):
        if path.is_file():
            info = path.stat()
            told[path.name] = (hashlib.sha256(path.read_bytes()).hexdigest(), info.st_size, info.st_mtime_ns, info.st_mode, info.st_nlink, info.st_ino)
    return told


class ThroughAWholeFilm(unittest.TestCase):
    checked, opened, ended, start, refine, events, setUp = (getattr(test_one_film.OneFilmTests, name) for name in ("checked", "opened", "ended", "start", "refine", "events", "setUp"))

    def footage(self):
        return Path(next(d.canonical_path for d in self.projects.get_project(self.project).directories if d.role.value == "source"))

    def exported(self, run):
        with mock.patch("clipen.editing.resolve_export.reveal"):
            film_export.start(self.repository, self.project, run.run_id, 1080, "high")
            until = time.monotonic() + 60
            while (job := film_export.status(self.project, run.run_id))["state"] == "running" and time.monotonic() < until:
                time.sleep(0.05)
        self.assertEqual(job["state"], "succeeded", job)
        return Path(job["path"])

    def whole(self):
        done = test_one_film.DONE
        run = self.start(("see_footage", {}), ("write_film", {"film": WORDS}), done, done)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        now = self.repository.current_revision(self.project, run.run_id)
        one = next(e for e in inside(self.projects, self.project, now.timeline) if e["name"] == "title")
        told = film_elements.move(self.repository, self.project, run.run_id, now.revision_id, str(uuid.uuid4()), {one["id"]: {"by": [40, 0], "from": [100, 200]}}, wait=True)
        self.assertEqual(told["state"], "done", told)
        first, second = self.exported(run), self.exported(run)
        self.assertNotEqual(first, second)
        # What was exported is a file of its own: whoever uses it as footage has nothing to fear from the film it came from.
        self.assertEqual((first.stat().st_nlink, second.stat().st_nlink), (1, 1))
        return self.repository.get(self.project, run.run_id)

    def test_every_original_is_what_it_was_after_a_film_its_changes_its_export_and_the_end_of_the_project(self):
        folder = self.footage()
        for path in folder.iterdir():
            path.chmod(0o444)
        before = as_they_are(folder)
        run = self.whole()
        self.assertEqual(as_they_are(folder), before)
        run = self.refine(run, "換短一點", ("change_film", {"changes": [{"find": 'clip="c2" seconds="0.5"', "replace": 'clip="c2" seconds="0.7"'}]}), test_one_film.DONE, test_one_film.DONE)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        workbench.state(self.repository, self.project, run.run_id)
        self.assertEqual(as_they_are(folder), before)
        self.coordinator.close()
        until = time.monotonic() + 30
        import threading

        while any(t.name.startswith("clipen-agent-preview") for t in threading.enumerate()) and time.monotonic() < until:
            time.sleep(0.05)
        snapshot = self.projects.get_project(self.project)
        self.projects.delete_project(self.project, str(uuid.uuid4()), snapshot.revision, snapshot.name)
        self.assertFalse((self.projects.root / self.project).exists())
        self.assertEqual(as_they_are(folder), before)
        self.assertEqual(len(list((folder / "Clipen 匯出").glob("*.mp4"))), 2)

    def test_a_film_that_means_to_change_them_cannot(self):
        """The AI writes the film's scripts and what the tools are given: names that are paths, and a page that tries every way out."""
        folder = self.footage()
        before, film = as_they_are(folder), next(folder.glob("*.mp4"))
        up = "../" * 12 + str(film).lstrip("/")
        script = """const said=[];const tried=async(name,go)=>{try{await go();said.push(name)}catch(e){}};
(async()=>{await tried('node',()=>require('fs').unlinkSync(FILM));
for(const method of ['PUT','DELETE','POST']){await tried(method+' file',()=>fetch('file://'+FILM,{method,body:'x'}));await fetch('clipen-film://film/'+encodeURIComponent(UP),{method,body:'x'}).catch(()=>{})}
await tried('picker',()=>showSaveFilePicker());
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['x']));a.download=UP;a.click();window.open('file://'+FILM);
throw new Error('GOT OUT BY ['+said.join()+']')})()""".replace("FILM", json.dumps(str(film))).replace("UP", json.dumps(up))
        page = f'<film size="1920x1080" fps="30"><shot name="{film}" clip="CLIP" seconds="0.5"><layer name="{up}"><p>字</p><script>{script}</script></layer></shot></film>'
        told, done = [], test_one_film.DONE

        def tried(name, arguments):
            def go(tools):
                try:
                    told.append(json.dumps(tools.call(name, arguments).payload, ensure_ascii=False))
                except Exception as error:  # noqa: BLE001 - what it is told is what is looked at
                    told.append(str(error))

            return go

        run = self.start(
            ("see_footage", {}), tried("look_closer", {"places": [{"clip": str(film), "from": 0, "to": 1}]}), tried("write_film", {"film": page.replace("CLIP", str(film))}),
            tried("write_film", {"film": page.replace("CLIP", "c1"), "to": str(film)}), tried("hand_over", done[1]), done,
        )  # fmt: skip
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn("GOT OUT BY []", "".join(told))
        self.assertEqual(as_they_are(folder), before)


class NothingOfClipensTouchesThem(unittest.TestCase):
    """Whatever part of Clipen it is that would: code is run here under the name of one."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.footage, self.other = self.root / "毛片", self.root / "clipen"
        for one in (self.footage, self.footage / "第二天", self.other):
            one.mkdir()
        self.film = self.footage / "IMG_0001.MOV"
        self.film.write_bytes(b"the only copy")
        (self.footage / "第二天" / "a.mov").write_bytes(b"another")
        os.symlink(self.film, self.other / "link.mov")
        originals.protect(self.footage)

    def as_clipen(self, code, **names):
        exec(compile(code, "part", "exec"), {"__name__": "clipen.some_part", "os": os, "shutil": shutil, "subprocess": subprocess, "Path": Path, "film": self.film, "footage": self.footage, "other": self.other, **names})  # noqa: S102

    def test_every_way_of_changing_an_original_is_refused(self):
        before = as_they_are(self.footage), as_they_are(self.footage / "第二天")
        (self.other / "new.mov").write_bytes(b"something else")
        for code in (
            "open(film, 'wb')", "open(film, 'ab')", "open(film, 'r+b')", "film.write_bytes(b'x')", "open(other / 'link.mov', 'wb')", "os.truncate(film, 1)",
            "os.remove(film)", "film.unlink()", "film.rename(footage / 'b.mov')", "os.replace(other / 'new.mov', film)", "shutil.move(film, other / 'x.mov')",
            "shutil.copyfile(other / 'new.mov', film)", "shutil.copy2(other / 'new.mov', other / 'link.mov')", "film.chmod(0o600)", "os.utime(film, (1, 1))", "film.touch()",
            "os.link(film, other / 'second.mov')", "shutil.rmtree(footage)", "footage.rename(other / 'moved')", "(footage / '第二天' / 'a.mov').unlink()",
            "shutil.rmtree(footage.parent)", "open(footage / 'x' / '..' / 'IMG_0001.MOV', 'ab')",
            "subprocess.run(['ffmpeg', '-y', '-i', str(other / 'new.mov'), str(film)])", "subprocess.run(['/usr/bin/rm', str(film)])",
        ):  # fmt: skip
            with self.subTest(code), self.assertRaises((originals.OriginalKept, FileNotFoundError) if "'x' /" in code else originals.OriginalKept):
                self.as_clipen(code)
            self.assertEqual((as_they_are(self.footage), as_they_are(self.footage / "第二天")), before, code)

    def test_what_clipen_does_beside_the_footage_goes_on(self):
        self.as_clipen(
            "out = footage / 'Clipen 匯出'; out.mkdir(); part = out / '.film.mp4.part'; part.write_bytes(b'1'); os.replace(part, out / 'film.mp4');"
            "probe = footage / '.clipen-0123456789ab'; probe.write_bytes(b'x'); probe.unlink();"
            "open(film, 'rb').read(); shutil.copy2(film, other / 'copy.mov'); (other / 'copy.mov').chmod(0o600); (other / 'copy.mov').unlink(); (other / 'link.mov').unlink()"
        )
        self.assertEqual((self.footage / "Clipen 匯出" / "film.mp4").read_bytes(), b"1")
        # What was exported before is the person's too by now.
        done = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SOURCE.parent)!r}); from clipen import originals; originals.protect({str(self.footage)!r}); exec(compile(\"open({str(self.footage / 'Clipen 匯出' / 'film.mp4')!r}, 'wb')\", 'x', 'exec'), {{'__name__': 'clipen.later'}})"], capture_output=True, text=True)
        self.assertIn("OriginalKept", done.stderr)

    def test_a_footage_folder_around_clipens_own_things_does_not_stop_them(self):
        own = self.footage / "Clipen 作品"
        own.mkdir()
        originals.own(own)
        self.as_clipen("p = own / 'a.txt'; p.write_text('1'); p.write_text('2'); p.unlink(); shutil.rmtree(own)", own=own)

    def test_a_finished_film_takes_no_name_that_is_taken(self):
        folder = self.root / "out"
        folder.mkdir()
        (folder / "film.mp4").write_bytes(b"mine")
        part = folder / ".film.mp4.part"
        part.write_bytes(b"new")
        # Another file comes by that name just when the film is put there.
        with mock.patch("clipen.editing.resolve_export._unique", side_effect=[folder / "film.mp4", folder / "film (2).mp4"]):
            self.assertEqual(film_export._put_in_place(part, folder, "film").name, "film (2).mp4")
        self.assertEqual(((folder / "film.mp4").read_bytes(), (folder / "film (2).mp4").read_bytes(), part.exists()), (b"mine", b"new", False))


if __name__ == "__main__":
    unittest.main()
