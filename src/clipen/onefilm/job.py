"""The folder one film is made in: what was asked for, the clips, the songs, what was measured, and the film so far."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, replace
from fractions import Fraction
from pathlib import Path

from clipen import in_use, on_disk, originals

from . import book, footage
from .making import Maker

# What one round of asking an AI leaves in the folder.
ROUND = ("used.json", "to-hear.json", "calls.jsonl", "seen.json", "second-wanted.html", "handed.json", "asked.json", "cut.html", "second.json", "second-told", "songs-come.json", "songs-told", "sounds-told", "heard.json", "ahead.txt", "within.html", "refused-outside", "language-told", "say-told.json", "say-asked", "signals.json")


class Job:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.said = json.loads((self.folder / "job.json").read_text(encoding="utf-8"))
        self.clips = {k: footage.Source(**{**v, "rate": Fraction(v["rate"])}) for k, v in self.said["clips"].items()}
        if gone := [k for k, s in self.clips.items() if s.origin and not Path(s.path).is_file() and Path(s.origin).is_file()]:
            # What was made of the person's file was cleared away: it is made again.
            made = footage.of([Path(self.clips[k].origin) for k in gone], {self.clips[k].origin: k for k in gone}, Path(self.clips[gone[0]].path).parent)
            self.clips |= {k: replace(s, small=self.clips[k].small) for k, s in made.items()}
        self.songs = dict(self.said["songs"])
        self.sounds = {k: footage.Heard(**v) for k, v in self.said.get("sounds", {}).items()}
        # The AI's tools run in a program of their own, which reads the footage and no more either. What was added to the project
        # is a copy that goes with the project.
        project = Path(os.path.realpath(self.folder)).parents[min(2, len(Path(os.path.realpath(self.folder)).parents) - 1)]
        originals.protect(*(own for s in (*self.clips.values(), *self.sounds.values()) if not Path(os.path.realpath(own := getattr(s, "file", s.path))).is_relative_to(project)))
        self._as_it_stands(project)
        self.book = json.loads((self.folder / "book.json").read_text(encoding="utf-8"))
        self._reading = threading.Lock()
        self._read, self.measured = 0, not (self.folder / "measured.jsonl").is_file()
        if not self.measured:
            self.read_on()
        self.come()
        self.listened()

    def _as_it_stands(self, project):
        """What is on a disk that is away is still known by what was taken out of it, and what stands elsewhere now is read there."""
        gone = [s.path for s in (*self.clips.values(), *self.sounds.values()) if not Path(s.path).is_file()]
        if not gone:
            return
        from clipen.media import whence

        there = whence.again(project, gone)
        self.clips |= {k: replace(s, path=there[s.path][0], was=(s.path, *there[s.path][1:])) for k, s in self.clips.items() if s.path in there}
        self.sounds |= {k: replace(s, path=there[s.path][0]) for k, s in self.sounds.items() if s.path in there}

    # Songs that somebody looks for while the film is made already

    def wait_for_songs(self):
        self.keep("songs-come.json", "null")

    def bring_songs(self, songs, why="", told=None):
        """songs: {name: file}; told: {name: a line about it}. None at all, with why, is an answer too."""
        measured = {k: book.song(v) for k, v in songs.items()}
        self.keep("songs-come.json", json.dumps({"files": {k: str(v) for k, v in songs.items()}, "book": measured, "told": told or {}, "why": why}, ensure_ascii=False))

    def coming(self):
        """Whether songs are looked for and not here yet."""
        return self.read("songs-come.json") == "null"

    def come(self):
        """The songs that were found, from now on among those there are; None while nothing came."""
        found = json.loads(self.read("songs-come.json") or "null")
        if found is None:
            return None
        self.songs |= found["files"]
        self.book["songs"] |= found["book"]
        return found

    # What is said in the clips, which somebody listens to beside whoever makes the film, when it is asked for

    def to_hear(self):
        """The clips whose words are asked for, in the order they were asked for."""
        return json.loads(self.read("to-hear.json") or "[]")

    def ask_to_hear(self, names):
        self.keep("to-hear.json", json.dumps(list(dict.fromkeys([*names, *self.to_hear()]))))

    def heard(self, said, more):
        """said: {clip: [(from, to, text, unsure, language)]} of the clips that were listened to; more: whether somebody
        is there to listen to others."""
        self.keep("heard.json", json.dumps({"said": said, "more": more}, ensure_ascii=False))

    def listened(self):
        """Takes in what was heard meanwhile; whether there is somebody to listen to more."""
        known = json.loads(self.read("heard.json") or "null")
        if known is None:
            return False
        for name, rows in known["said"].items():
            for where in ("clips", "sounds"):
                if name in self.book.get(where, {}):
                    self.book[where][name]["speech"] = rows
        return known["more"]

    def afresh(self, keep_film):
        """Before the film is asked for again: what the last round left is put away, the film and what was measured stay."""
        rounds = self.folder / "rounds"
        put = rounds / str(1 + len(list(rounds.glob("*")))) if rounds.is_dir() else rounds / "1"
        for name in ROUND if keep_film else (*ROUND, "film.html", "good.html"):
            if (self.folder / name).is_file():
                on_disk.folder(put)
                (self.folder / name).replace(put / name)

    @classmethod
    def begin(cls, folder, clips, songs, asked, *, size=(1920, 1080), fps=30, language="zh-TW", data_root=None, rough=False, known=None, base=None, cancel=None, progress=None, settled=None, change=None, spoken=False, wait=True, sounds=None, earlier=None):
        """Measures everything an AI has to know. songs: {name: file}. sounds: {name: footage.Heard}. settled: what the person set apart from
        what they wrote. change: what is asked of a film that is there already. earlier: what was asked of it before that. spoken: they want captions as it is spoken (tongues.py). known, base: as book.of takes them. wait: until everything is measured; else it goes on beside."""
        folder = Path(folder)
        on_disk.folder(folder)
        said = {
            "asked": asked,
            "settled": settled or {},
            "steadying": 3,
            "change": change,
            **({"earlier": earlier} if earlier else {}),
            **({"captions_as_spoken": True} if spoken else {}),
            "size": list(size),
            "fps": fps,
            "language": language,
            "data_root": str(data_root) if data_root else None,
            "rough": rough,
            # A project may be somebody else's, so nothing in it says what program is run or where one is (cutter() below; what the
            # tools are to know is told as they are started, trial.for_the_tools). An earlier Clipen looks for this line.
            "environment": {},
            "songs": {k: str(v) for k, v in (songs or {}).items()},
            "clips": {k: {**{f: v for f, v in asdict(s).items() if f != "was"}, "rate": str(s.rate)} for k, s in clips.items()},
            **({"sounds": {k: asdict(s) for k, s in sounds.items()}} if sounds else {}),
        }
        # Nobody waits for the footage to be measured: what is known of a clip is told as soon as it is.
        told = {"clips": {name: {} for name in clips}, "songs": {}, **({"sounds": {k: {"seconds": s.seconds} for k, s in sounds.items()}} if sounds else {})}
        for name, value in (("job.json", said), ("book.json", told)):
            on_disk.write(folder / name, json.dumps(value, ensure_ascii=False, indent=1))
        (folder / "measured.jsonl").write_text("", encoding="utf-8")
        job = cls(folder)
        job.measuring = threading.Thread(target=job._measure, args=(clips, songs, cancel, known, base, progress), daemon=True)
        job.measuring.start()
        if wait:
            job.measuring.join()
            job.read_on()
        return job

    def _measure(self, clips, songs, cancel, known, base, progress):
        writing = threading.Lock()

        def tell(row):
            with writing, open(self.folder / "measured.jsonl", "a", encoding="utf-8") as file:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")

        def listen():
            tell({"songs": {name: book.song(path) for name, path in (songs or {}).items()}})

        listening = threading.Thread(target=listen, daemon=True)
        listening.start()
        try:
            book.of(clips, self.folder / "book", cancel, known, None, progress, base, lambda name, told: tell({"clip": name, "told": told}))
        finally:
            listening.join()
            tell({"over": True})

    def read_on(self):
        """Takes in what was measured since; whether all of it is there. A clip that is not has no entries of its own yet."""
        with self._reading:
            if self.measured:
                return True
            with open(self.folder / "measured.jsonl", "rb") as file:
                file.seek(self._read)
                fresh = file.read()
            fresh = fresh[: fresh.rfind(b"\n") + 1]
            self._read += len(fresh)
            over = False
            for line in fresh.splitlines():
                row = json.loads(line)
                if "clip" in row:
                    self.book["clips"][row["clip"]] |= row["told"]
                for name, told in row.get("songs", {}).items():
                    self.book["songs"].setdefault(name, told)
                over = over or row.get("over", False)
            self.measured = over
            return over

    def maker(self, cancel=None):
        if not self.measured:
            self.read_on()
        # What was heard since this was begun: without it the lines that are said stand in no picture.
        self.listened()
        maker = Maker(self.folder, self.clips, self.songs, cancel, cutter(self.said["data_root"], cancel), self.said["rough"], self.book)
        maker.sounds = self.sounds
        # A film made before steadying was mended keeps what it has, shot by shot, until somebody changes the shot.
        maker.steadied_before = set(json.loads(self.read("steadied-before.json") or "[]")) if self.said.get("steadying") else None
        # The same for one made before a hand that goes along with what it films was steadied.
        maker.untrembled = set(json.loads(self.read("untrembled.json") or "[]")) if self.said.get("steadying") == 3 else None
        return maker

    def keep(self, name, text):
        """A file is there whole or not at all."""
        on_disk.write(self.folder / name, text)

    def left_of_a_change(self):
        """[what became different so far] (plainly.compared) of a change that was begun and never handed over; [] when there is none."""
        from . import elements, plainly

        was, now = self.read("before.html"), self.read("film.html")
        if not was or not now or was == now:
            return []
        try:
            return plainly.compared(elements.read(was), elements.read(now))
        except ValueError:
            return []

    def read(self, name):
        try:
            # The AI's tools and Clipen write these for each other.
            return in_use.read_text(self.folder / name)
        except FileNotFoundError:
            return ""


def cutter(wanted, cancel=None):
    """The cutout model set up on this computer, as clipen.post.marks takes it, or None. wanted: what the film's own file says, of
    which only counts whether it is to have one: the model runs in a program of its own, and that is Clipen's, wherever the
    file says it is."""
    if not wanted:
        return None
    from types import SimpleNamespace

    from clipen.bootstrap import clipen_data_root
    from clipen.editing.painting_tools import PaintingTools

    asked = SimpleNamespace(local_data_root=clipen_data_root(), _cancel_event=lambda: cancel or threading.Event())
    for name in ("_cutout_answers", "_cutout_shapes"):
        setattr(asked, name, getattr(PaintingTools, name).__get__(asked))
    return PaintingTools._cutout_model(asked)


def listener(data_root, requirements, cancel=None):
    """What says what is said in a clip, or None where speech is not set up: hear(source, folder) -> [(from, to, text, unsure, language)]"""
    import subprocess

    from clipen.analysis.setup import ASRSetupManager
    from clipen.editing.source_cards import AUTO, transcribe

    binding = ASRSetupManager(Path(data_root), Path(requirements)).runtime_binding()
    if binding is None:
        return None
    adapter, turn, cancel = binding[0](), threading.Lock(), cancel or threading.Event()

    def hear(source, folder):
        on_disk.folder(Path(folder))
        wav = Path(folder) / "speech.wav"
        done = subprocess.run(
            [footage.ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", source.path, "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True,
        )
        if done.returncode:
            return None
        try:
            with turn:
                transcribe(adapter, wav, Path(folder) / "heard", cancel)
            return json.loads((Path(folder) / f"heard.speech-{AUTO}.json").read_text(encoding="utf-8"))["segments"]
        finally:
            wav.unlink(missing_ok=True)

    return hear
