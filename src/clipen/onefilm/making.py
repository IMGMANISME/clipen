"""Makes the film the AI wrote: the frames of the clips, what is marked in them, the drawn layers, the picture, the sound."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path

from clipen import errorlog, on_disk
from clipen.media import whence
from clipen.post.crew import Crew, gently, hands, memory
from clipen.post.recipe import fonts as typefaces
from clipen.post.ways import Unclear, Way, Wrong, tagged

from . import captions, drawing, faces, paper
from .footage import ONLY_SOUND, Shelf, ffmpeg

DRAFT = 960
# How the pieces of a film are encoded; one made in another way is another piece.
# At 14 the quick preset keeps more of the picture than the middle one did at 16 (SSIM and PSNR), in less than half its time.
PIECE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "2", "-video_track_timescale", "90000"]
COLOURS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
# Steadying shows less of the picture; beyond this it costs more than the shaking did.
ROOM = 1.22
WHY_NOT = {
    "small": "it is too small in the picture",
    "crowded": "others stand against it or before it",
    "no_model": "the cutout model is not on this computer yet; it is being fetched where that can be done, so go on and look again later",
    "no_answer": "the cutout model gave no answer",
}


# Why the steadying of a shot whose camera goes along with what it films does nothing (handheld.trembling).
_IN_VAIN = (
    "so it is as it was filmed. That is so for every value of steady: there is nothing to try. Take other seconds of the footage where there are "
    "steadier ones, or leave it and say so in hand_over"
)
WHY_UNSTEADIED = {
    "still": f"there is hardly any trembling here, what moves is where the camera goes and what is before it, {_IN_VAIN}",
    "before": "this shot was made without its hand being steadied, and as long as nobody changes it, it stays so. Give steady another value to have it done anew",
    "mixed": f"how the hand moved cannot be told apart from what moves before it, {_IN_VAIN}",
}


def steadied_as(shot):
    """What a shot's steadying comes from: while this is the same nobody has changed it."""
    return hashlib.sha256(json.dumps([shot.said.get(k) for k in ("clip", "from", "speed", "camera")] + [round(shot.seconds, 4)]).encode()).hexdigest()[:16]


def _followed(steps):
    """How far the way of a hand is known, 0 to 1 (handheld.sure)."""
    from clipen.post import handheld

    return handheld.sure(sorted(row[4] for row in steps)[len(steps) // 2]) if steps else 0.0


class _Encoder:
    """Pictures in, a film without sound out."""

    def __init__(self, target, size, fps, beside=False, slowly=False, code=None):
        self.target, self.beside = target, beside
        self.command = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", f"{fps:g}", "-i", "-"]
        self.command += ["-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", *(code or PIECE), *(["-threads", "1"] if slowly else [])]
        self.command += [*COLOURS, str(target)]

    def __enter__(self):
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stderr=self.errors)
        if self.beside:
            gently(self.process)
        return self

    def write(self, picture):
        self.process.stdin.write(picture.tobytes())

    def __exit__(self, kind, *_):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        code = self.process.wait()
        self.errors.seek(0)
        told = self.errors.read().decode(errors="replace")[-400:]
        self.errors.close()
        if kind or code:
            self.target.unlink(missing_ok=True)
        if code and kind in (None, BrokenPipeError):
            raise RuntimeError(told)


@dataclass
class Made:
    film: object
    said: list  # what the engine is told of every shot, with its neighbours
    scale: float
    sheets: object
    layers: list  # (number, layer, shot or None, first frame of the film, how many)
    facts: dict = field(default_factory=dict)  # {(shot, mark): what was found}
    notes: list = field(default_factory=list)
    trouble: list = field(default_factory=list)
    steadied: dict = field(default_factory=dict)  # {shot: how much of the hand's trembling is taken out, where the camera goes along}
    idle: list = field(default_factory=list)  # the shots whose steady does nothing


class Maker:
    def __init__(self, folder, clips, songs=None, cancel=None, cutter=None, rough=False, book=None):
        """clips: {name: footage.Source}. songs: {name: file}. rough: a lead cut out without the cutout model may stand
        before words all the same; for trying things on a computer that has none."""
        self.folder, self.clips, self.songs = Path(folder), clips, {} if songs is None else songs
        self.cancel, self.cutter, self.rough = cancel or threading.Event(), cutter, rough
        self.book = book or {"clips": {k: {} for k in clips}, "songs": {}}
        self.sounds = {}  # {name: footage.Heard}: what is only listened to, besides the songs
        self.took = {}
        self.bare, self.quiet = [], False  # The shots that stand there without what was drawn; whether the sound lacks something.
        self.slowly = False  # with one hand for each kind of work, for what nobody has asked for yet
        self.beside = False  # made while somebody else works: it stands back for what they wait for
        self.steadied_before = ()  # The shots that keep the steadying they were made with (steadied_as); None: all of them.
        self.untrembled = ()  # The same for shots of which nothing was steadied before a hand that goes along could be.
        self.code = PIECE
        self.before = None  # (a film, its file) that sounds as this one may: its sound does where what it was made of is away
        self.larger = 1.0  # how many times as large as it is laid out a film is made (editing/film_in_4k.py)
        self.found = None  # where what is found in the clips is kept, when that is not in the folder itself
        self.told_of = None  # told how many frames of a film that is made one by one are there, and of how many
        self.front = set()  # (shot, layer) that no longer stand behind anybody: the edge in front of them trembled

    def song(self, name):
        """The file of a song: any sound may be laid under a film as one."""
        return self.songs.get(name) or (self.sounds[name].path if name in self.sounds else None)

    def read(self, text):
        return paper.parse(text, {k: s.seconds for k, s in self.clips.items()})

    def _timed(self, what, began):
        self.took[what] = round(self.took.get(what, 0) + time.monotonic() - began, 1)

    def prepare(self, film, draft, only=None):
        """Everything but the frames of the film. What is wrong is told all at once. only: the number of the one shot that
        is wanted; the others are left out, but for a neighbour that shows in it."""
        size = (film.width, film.height)
        scale = min(1.0, DRAFT / max(size)) if draft else self.larger
        shelf = Shelf(self.folder, self.clips, size, self.cancel, self.cutter, self.found)
        clips, wrong, notes, facts = {}, [], [], {}
        shots = []
        near = range(len(film.shots)) if only is None else self._near(film, only)
        began = time.monotonic()
        with ThreadPoolExecutor(3) as pool:
            asked = [pool.submit(self._shot, shelf, film, n, scale, clips) if n in near else None for n in range(len(film.shots))]
            for n, one in enumerate(asked):
                if one is None:
                    shots.append(None)
                    continue
                try:
                    said, found, told = one.result()
                    shots.append(said)
                    facts |= {(n, k): v for k, v in found.items()}
                    notes += told
                except Unclear as error:
                    wrong.append(Wrong.told(error, f"{film.shots[n].name}: ", "shot"))
                    shots.append(None)
        if wrong:
            raise Unclear.all(wrong)
        self._timed("marks", began)
        spoken, told = captions.lines(film, self.book)
        film = replace(film, over=[*film.over, *spoken])
        notes += told + self._over_the_pictures(film)
        inner = {name for s in (*(film.shots[n] for n in near), None) for l in (s.layers if s else film.over) for name, *_ in paper.footage_in(l.html)}
        inner |= {s.said["clip"] for s in (film.shots[n] for n in near) for l in s.layers if paper.own_picture(l.html)}
        inside = {}
        for name in inner:
            source = self.clips[name]
            one = shelf.whole(source, width=min(source.width, max(size) * scale), look=draft, clear=bool(source.clear))
            inside[name] = {"key": one.key, "folder": str(one.folder), "rate": float(one.rate), "frames": one.frames, "clip": one, **({"clear": True} if one.clear else {})}
        notes += faces.ready(film)
        sheets = drawing.Sheets(self.folder / "sheets", film, inside, film.fps, scale, self.cancel)
        sheets.beside, sheets.slowly = self.beside, self.slowly
        layers, draws, over, steadied, idle = [], [], [], {}, []
        for n in near:
            shot = film.shots[n]
            for layer in shot.layers:
                draws.append((n, self._layer(film, shot, n, layer, sheets, layers, facts, notes)))
        for layer in film.over:
            over.append(self._layer(film, None, None, layer, sheets, layers, facts, notes))
        for n in near:
            if shots[n]:
                camera = film.shots[n].said.get("camera", "")
                # A shot of one colour has no clip.
                source = self.clips.get(film.shots[n].said.get("clip"))
                if source and source.still and "steady" in camera and "hold" not in camera:
                    notes.append(f"{film.shots[n].name}: a photo has no trembling in it, so steady does nothing here")
                    idle.append(film.shots[n].name)
                self._steadied(film, n, shots[n], clips, scale, notes, steadied, idle, self._untrembled(film.shots[n]))
        said = [self._piece(film, n, shots, draws, over, clips, scale) if only in (None, n) else None for n in range(len(shots))]
        made = Made(film, said, scale, sheets, layers, facts, notes, steadied=steadied, idle=idle)
        made.shelf, made.clips, made.inside = shelf, clips, inside
        self._check(made)
        return made

    def bounds(self, film):
        """What can be told to be wrong without looking at any footage."""
        from clipen.post import engine

        wrong = []
        for shot in film.shots:
            try:
                self._used(shot)
            except Unclear as error:
                wrong.append(Wrong.told(error, f"{shot.name}: ", "shot"))
            wrong += self._settings(shot)
        wrong += engine.unread(None, film.look, film.seconds, "film")
        wrong += [Wrong(f"film look: {key} goes with a mark in one shot; give it in that shot's look", "wrong_place", "look") for key in ("only", "except") if key in film.look]
        for said in film.music:
            for key in ("from", "at", "to", "gain", "in", "out", "under-speech"):
                try:
                    paper.number(said.get(key, 0), f'music "{said.get("song", "")}" {key}')
                except Unclear as error:
                    wrong.append(Wrong.told(error, of="music"))
            if self.song(said.get("song")) is None:
                wrong.append(Wrong(f'music: there is no song "{said.get("song")}". There are: {", ".join(self.songs) or "none"}', "no_such_song", "music"))
        for one in film.sounds:
            if (known := self.sounds.get(one.file)) is None:
                wrong.append(Wrong(f'line {one.line}, sound: there is no "{one.file}". There are: {", ".join(self.sounds) or "none"}', "no_such_sound", "sound"))
            elif one.start >= known.seconds:
                wrong.append(Wrong(f'line {one.line}, sound "{one.name}": from {one.start:g} is past the end of {one.file}, which has {known.seconds:.1f} s', "past_the_end", "sound"))
        if wrong:
            raise Unclear.all(wrong)

    def _settings(self, shot):
        """What is wrong with the camera, the look and the sound a shot is told to have, whether it is drawn now or only at the end."""
        from clipen.post import engine

        said, wrong = shot.said, []
        try:
            paper.number(said.get("sound", 0), f"{shot.name} sound", 0, 4)
        except Unclear as error:
            wrong.append(Wrong.told(error, of="shot"))
        try:
            camera, look = (paper.settings(said.get(k), f"{shot.name} {k}") for k in ("camera", "look"))
        except Unclear as error:
            return [*wrong, Wrong.told(error, of="shot")]
        if (source := self.clips.get(said.get("clip"))) and source.still:
            camera = {k: v for k, v in camera.items() if k not in ("steady", "hold", "hold_amount")}  # They do nothing to a photo.
        wrong += engine.unread(camera, look, shot.seconds, shot.name)
        there = ", ".join(shot.marks) or "none"
        for key, names in (("camera hold", camera.get("hold")), ("camera depth_of", camera.get("depth") and camera.get("depth_of")), ("look only", look.get("only")), ("look except", look.get("except"))):
            for name in [names] if isinstance(names, str) else names or ():
                if name not in shot.marks and name != "scene":
                    wrong.append(Wrong(f'{shot.name} {key}: there is no mark "{name}" in this shot; its marks: {there}', "no_such_mark", key.split()[0]))
        return wrong

    def _over_the_pictures(self, film):
        """What whoever makes the film cannot hear: a sound that never comes, one that goes on past the end of the film, somebody cut off
        in a line, two who speak at once."""
        notes, there = [], captions.playing(film, self.book)
        said = [(shot.name, shot.at + max(0, (a - start) / speed), shot.at + min(shot.seconds, (b - start) / speed)) for shot, clip, speed, start in (captions._heard(film, self.book) if film.sounds else ()) for a, b, *_ in captions.speech_of(self.book, clip) or ()]
        for one, a, b in there:
            whole = min(self.sounds[one.file].seconds - one.start, one.seconds or math.inf) if one.file in self.sounds else b - a
            if one.at + whole > film.seconds + 0.05 and (one.speech or whole > 3):
                notes.append(f'sound "{one.name}" goes on {one.at + whole - film.seconds:.1f} s past the end of the film, where it is cut off')
            for x, y, words, *_ in (captions.speech_of(self.book, one.file) or ()) if one.speech else ():
                begins, ends = a + x - one.start, a + y - one.start
                if begins < b - 0.1 and ends > b + 0.25 or begins < a - 0.25 and ends > a + 0.1:
                    notes.append(f'sound "{one.name}" is cut off in a line: 「{words[:20]}」 goes from {x:.1f} to {y:.1f} s of {one.file}')
        notes += [f'sound "{one.name}" begins at {one.at:.1f} s, after the film is over' for one in film.sounds if one.at >= film.seconds]
        for n, (who, a, b) in enumerate(said):
            for other, x, y in said[n + 1 :]:
                if other != who and min(b, y) - max(a, x) > 0.3 and len(notes) < 12:
                    notes.append(f"{who} and {other} speak at once from {max(a, x):.1f} to {min(b, y):.1f} s")
        return notes

    def _used(self, shot):
        """(its clip, the second it starts at, how many seconds of the clip it uses), or None without a clip."""
        said, what = shot.said, shot.name
        if not said.get("clip"):
            return None
        source = self.clips[said["clip"]]
        start = paper.number(said.get("from", 0), f"{what} from", 0)
        speed = paper._value(said["speed"], f"{what} speed") if "speed" in said else 1
        if isinstance(speed, str) or isinstance(speed, list) and any(isinstance(v, str) for v in speed):
            raise Unclear(f'speed: "{said["speed"]}" is not a number. Write one, or a way such as "1 -> 0.4"', "not_a_number", "shot")
        way = Way(speed, shot.seconds, f"{what} speed", 0, 20)
        steps = 200
        used = sum(way(shot.seconds * (k + 0.5) / steps) for k in range(steps)) * shot.seconds / steps
        if start + used > source.seconds + 0.12:
            raise Unclear(
                f"from {start:g} at this speed it uses {used:.1f} s of {said['clip']}, which has {source.seconds:.1f} s; {max(0, source.seconds - start):.1f} are left. "
                "Start earlier, make it shorter or play it slower",
                "past_the_end",
            )
        return source, start, used

    def _shot(self, shelf, film, n, scale, clips):
        """(what the engine is told of a shot, what was found of its marks, notes)"""
        shot = film.shots[n]
        said, notes = shot.said, []
        what = shot.name
        camera, look = (tagged(k, paper.settings, said.get(k), f"{what} {k}") for k in ("camera", "look"))
        speed = paper._value(said["speed"], f"{what} speed") if "speed" in said else 1
        made = {"name": what, "seconds": shot.seconds, "at": shot.at, "speed": speed, "camera": camera, "look": look, "marks": {}}
        if not said.get("clip"):
            key, clip = shelf.blank(said["colour"], (int(film.width * scale) // 2 * 2, int(film.height * scale) // 2 * 2), shot.seconds)
            clips[key] = (clip, None)
            return {**made, "clip": key, "start": 0.0}, {}, notes
        source, start, used = self._used(shot)
        k = max(film.width * scale / source.width, film.height * scale / source.height)
        near = max((float(v[1][0]) for v in tagged("camera", Way, camera.get("zoom", 1), shot.seconds, f"{what} camera zoom", 1, 30).keys))
        step = next((s for s in (1.0, 1.5, 2.0, 3.0) if s * 1.15 >= near), 3.0)
        clip = shelf.whole(source, width=min(source.width, source.width * k * step), look=scale < 1)
        clips[clip.key] = ({"folder": str(clip.folder), "rate": float(clip.rate), "frames": clip.frames, "width": clip.width, "height": clip.height}, clip)
        found = {}
        # To whole half seconds: a shot that is moved a little finds again what was found for it.
        a, b = max(0.0, math.floor((start - 0.5) * 2) / 2), min(source.seconds, math.ceil((start + used + 0.5) * 2) / 2)
        for name, mark in shot.marks.items():
            at = min(b, max(a, mark.get("at", start)))
            gone = min(source.seconds, mark.get("empty_at", at))
            told = {**mark, "from": mark.get("from", min(a, gone)), "to": mark.get("to", max(b, gone)), "at": at}
            if source.still:
                if mark["kind"] == "passing":
                    raise Unclear(f'mark "{name}": {said["clip"]} is a photo, so nothing comes through it; mark what is in it as a subject', "wrong_kind", "mark")
                told = {k: v for k, v in mark.items() if k != "empty_at"} | {"from": 0, "to": 0, "at": 0}
            elif "empty_at" in mark:
                told["empty_at"] = gone
            if mark.get("at", at) != at and not source.still:
                notes.append(f'{what}, mark "{name}": at {mark["at"]:g} is outside what the shot shows of {said["clip"]} ({start:.1f} to {start + used:.1f}); {at:.1f} was used')
            try:
                made["marks"][name], found[name] = shelf.mark(source, told)
            except Unclear as error:
                raise Unclear(Wrong.told(error, f'mark "{name}": ', "mark")) from error
        if source.still:
            # No hand held it while it was looked at: there is nothing to steady, and all of it stays where it is by itself.
            made["camera"] = {k: v for k, v in camera.items() if k not in ("steady", "hold", "hold_amount")}
            return {**made, "clip": clip.key, "start": 0.0, "speed": 1}, found, notes
        settled = camera.get("steady") or camera.get("hold")
        if settled and not self._as_before(shot):
            made["hand"] = str(self._hand(shelf, shot, camera, source, start, used))
            settled = camera.get("hold") == "scene"
        if settled or any(l.said.get("stick") == "scene" for l in shot.layers):
            made["marks"]["scene"], told = shelf.scene(source, start, used)
            if not self._as_before(shot):
                made["marks"]["scene"] = shelf.place(made["marks"]["scene"], shelf.hand(source, start, used), source)
            if any(l.said.get("stick") == "scene" for l in shot.layers):
                found["scene"] = told
        return {**made, "clip": clip.key, "start": start}, found, notes

    def _hand(self, shelf, shot, camera, source, start, used):
        """The file that says how the hand moved: all of its way, or where that cannot be told, its trembling."""
        whole = shelf.hand(source, start, used)
        if camera.get("hold") or not camera.get("steady") or self._untrembled(shot):
            return whole
        followed = _followed(json.loads(whole.read_text(encoding="utf-8"))["steps"])
        if followed >= 0.5:
            return whole
        trembling = shelf.trembling(source, start, used)
        return whole if followed and json.loads(trembling.read_text(encoding="utf-8"))["why"] else trembling

    def _untrembled(self, shot):
        """Whether a shot is one of those made before the trembling of a hand that goes along was taken out, and nobody has changed it since."""
        return self.untrembled is None or steadied_as(shot) in self.untrembled

    def _as_before(self, shot):
        """Whether a shot is steadied the way it was before handheld.py: it was made so and nobody has changed it since."""
        return self.steadied_before is None or steadied_as(shot) in self.steadied_before

    def _layer(self, film, shot, n, layer, sheets, layers, facts, notes):
        whole = shot.seconds if shot else film.seconds
        begins = shot.at if shot else 0.0
        first, count = paper.frames_of(layer, begins, whole, film.fps)
        said = {k: v for k, v in layer.said.items() if k not in ("box", "flat", "move", "scale", "colours", "designed", "type", "only", "tells")}
        size, extra = (film.width, film.height), {}
        if layer.said.get("stick"):
            stick = layer.said["stick"]
            if stick == "scene" and self.clips[shot.said["clip"]].still:
                said["stick"] = "footage"  # The place in a photo is the photo.
            kind = shot.marks[stick]["kind"] if stick in shot.marks else stick
            if layer.said["flat"] and kind != "surface":
                raise Unclear(f'line {layer.line}, "{layer.name}": on lies flat on a mark of the kind surface; "{layer.said["stick"]}" is a {kind}. To go along with it, use follow', "wrong_kind", "layer")
        if layer.said.get("flat"):
            size = tuple(layer.said.get("box") or self._flat(shot.marks[layer.said["stick"]], self.clips[shot.said["clip"]], film.height))
            extra["aspect"] = size[0] / size[1]
        elif stick := layer.said.get("stick"):
            # Whoever draws it reads places off the footage's own pictures, so that is what it is laid out on.
            source = self.clips[shot.said["clip"]]
            size = (max(2, round(film.height * source.width / source.height / 2) * 2), film.height)
            begins_at = float(shot.said.get("from", 0))
            extra |= {"of_footage": max(1e-6, shot.marks[stick].get("at", begins_at) if stick in shot.marks else begins_at)}
        if (shot and shot.name, layer.name) in self.front:
            said.pop("behind", None)
        if behind := said.get("behind"):
            stays = []
            for name in behind:
                bad = [w for w in facts.get((n, name), {}).get("unfit") or () if not (self.rough and w == "no_model")]
                if "no_model" in bad:
                    (self.folder / "wants-cutout").write_text("1")
                if bad and shot.marks[name]["kind"] == "subject":
                    notes.append(
                        f'{shot.name}: "{name}" cannot be cut out cleanly here ({"; ".join(WHY_NOT.get(w, w) for w in bad)}), so "{layer.name}" lies in front of it. '
                        "Put it where it covers nobody, or use a shot where one person stands clear"
                    )
                else:
                    stays.append(name)
            said["behind"] = stays
            if not stays:
                said.pop("behind")
        number = len(sheets.layers)
        own = None
        if paper.own_picture(layer.html):
            # The second of the footage its shot shows at every frame of the layer.
            way, steps = Way(paper._value(shot.said["speed"], "speed") if "speed" in shot.said else 1, shot.seconds, "speed", 0, 20), 8
            at, seconds_of, gone = layer.start, [], float(shot.said.get("from", 0))
            gone += sum(way(at * (k + 0.5) / 100) for k in range(100)) * at / 100
            for k in range(count + 1):
                seconds_of.append(round(gone, 4))
                gone += sum(way(at + (k + (m + 0.5) / steps) / film.fps) for m in range(steps)) / steps / film.fps
            own = (shot.said["clip"], seconds_of)
        folder = sheets.add(layer, size, count / film.fps, own)
        layers.append((number, layer, n, first, count))
        return {
            **said,
            **extra,
            "name": layer.name,
            "pages": str(folder),
            "rate": film.fps,
            "from": first / film.fps - begins,
            "seconds": count / film.fps,
        }

    @staticmethod
    def _flat(mark, source, high):
        """How wide a surface looks against its height, as a box to draw in."""
        (a, b, c, d) = ((x * source.width, y * source.height) for x, y in mark["points"])
        wide = (math.dist(a, b) + math.dist(d, c)) / 2
        tall = (math.dist(a, d) + math.dist(b, c)) / 2
        return [max(2, round(high * wide / max(1, tall) / 2) * 2), high]

    @staticmethod
    def _near(film, n):
        """A shot and whichever of its neighbours shows in it."""
        joined = lambda k: 0 < k < len(film.shots) and film.shots[k].join is not None
        return range(n - 1 if joined(n) else n, n + 2 if joined(n + 1) else n + 1)

    def _piece(self, film, n, shots, draws, over, clips, scale):
        """One shot of the film with whatever of its neighbours shows in it, as the engine takes it."""
        near = self._near(film, n)
        first, last = near[0], near[-1]
        zero = film.shots[n].at
        rows = [{**shots[m], "at": film.shots[m].at - zero} for m in range(first, last + 1)]
        joins = [{**film.shots[m].join, "after": m - 1 - first} for m in range(first + 1, last + 1)]
        draw = [{**d, "on": m - first} for m, d in draws if first <= m <= last]
        a, b = zero, zero + film.shots[n].seconds
        draw += [{**d, "from": d["from"] - zero} for d in over if d["from"] < b and d["from"] + d["seconds"] > a]
        return {
            "size": [film.width, film.height],
            "fps": film.fps,
            "clips": {r["clip"]: clips[r["clip"]][0] for r in rows},
            "shots": rows,
            "joins": joins,
            "draw": draw,
            "look": film.look,
            # Where in the film it stands is told only where that shows: a shot stays what it was when others are put
            # before or after it.
            **({"seconds": film.seconds, "begins": zero} if self._changes(film) else {}),
        }

    @staticmethod
    def _changes(film):
        """Whether the look of the whole film becomes another one while it plays."""
        from clipen.post.engine import Look

        try:
            look = Look(film.look, film.seconds, "film look", None)
        except Unclear:
            return True  # Said where the film is checked.
        return not all(way.still for way in (*look.ways.values(), *look.point, *look.colours.values()))

    @staticmethod
    def _steadied(film, n, shot, clips, scale, notes, steadied, idle, before=False):
        """A hand that shakes too much for as much steadying as was asked for is steadied as far as it goes. What cannot be done, or
        only in part, is told with why, so that nobody tries it again and again. before: it is one of _untrembled."""
        from clipen.post.engine import Film

        camera = shot["camera"]
        asked = camera.get("steady")
        if not asked or camera.get("hold"):
            return
        told, followed = {}, 1.0
        if shot.get("hand"):
            told = json.loads(Path(shot["hand"]).read_text(encoding="utf-8"))
            steps, why, followed = told["steps"], None, 1.0 if "left" in told else _followed(told["steps"])
            if "left" in told:
                why = WHY_UNSTEADIED.get(told["why"])
            elif steps and not any(any(row[:4]) for row in steps) and steps[0][4]:
                why = "the camera stood still here, so there is nothing to steady; what moves is what is before it"
            elif not followed:
                why = WHY_UNSTEADIED["before" if before else "mixed"]
            if why:
                notes.append(f"{shot['name']}: {why}")
                idle.append(shot["name"])
                shot["camera"] = {k: v for k, v in camera.items() if k != "steady"}
                shot.pop("hand")
                return
        alone = lambda: Film(
            {"size": [film.width, film.height], "fps": film.fps, "clips": {shot["clip"]: clips[shot["clip"]][0]}, "shots": [{**shot, "at": 0}], "joins": [], "draw": []},
            scale,
        )
        for much in (1, 0.6, 0.35, 0.15, 0):
            shot["camera"] = {**camera, "steady": asked * much} if much else {k: v for k, v in camera.items() if k != "steady"}
            try:
                if much and alone().shots[0].room > ROOM:
                    continue
            except Unclear as error:
                if "steadying" in str(error):
                    continue
            break
        if not much:
            idle.append(shot["name"])
            shot.pop("hand", None)
        elif "left" in told:
            import numpy as np

            left = float(np.interp(asked * much, (0, 0.25, 0.5, 0.75, 1), told["left"]))
            steadied[shot["name"]] = round(1 - left, 2)
        elif followed < 0.5:
            notes.append(f"{shot['name']}: the hand could be followed only in part here; about {followed * asked * much:.0%} of its shaking is taken out, and a higher value does not find more")
        if much < 1:
            used = f"{asked * much:.2g} was used" if much else "it is as it was filmed, since steadying it would show far less of the picture"
            notes.append(f"{shot['name']}: the hand moves too much here to be steadied by {asked:g}; {used}")

    def _check(self, made):
        """Everything the engine would refuse, before anything is drawn."""
        from clipen.post.engine import Film

        wrong, made.films = [], []
        for said in made.said:
            try:
                made.films.append(said and Film(said, made.scale))
            except Unclear as error:
                # A shot is made with its neighbours, so what is wrong with one is met up to three times.
                wrong.append(Wrong.told(error, of="shot"))
        if wrong:
            raise Unclear.all(wrong)

    # The picture

    def where(self, made, frame):
        """(the shot a frame of the film is in, the frame counted from that shot's start)"""
        starts = [round(s.at * made.film.fps) for s in made.film.shots]
        n = max(k for k, first in enumerate(starts) if first <= frame)
        return n, frame - starts[n]

    def ready(self, made, frames, blurred):
        """The footage and the layers these frames are made of."""
        began = time.monotonic()
        wanted = {}
        by_shot = {}
        for f in frames:
            n, k = self.where(made, f)
            by_shot.setdefault(n, []).append(k)
        for n, some in by_shot.items():
            for key, found in made.films[n].footage(some).items():
                wanted.setdefault(key, set()).update(found)
        inside, pages = {}, {}
        rate = made.film.fps
        half = max([s.join.get("seconds", 0.6) for s in made.film.shots if s.join] or [0]) / 2
        for number, layer, n, first, count in made.layers:
            shot = made.film.shots[n] if n is not None else None
            some = set()
            for f in frames:
                k = f - first
                # A layer that is there from its shot's first moment, or up to its last, is there in the joins as well.
                if shot is not None and -half * rate - 1 <= f - shot.at * rate <= (shot.seconds + half) * rate + 1:
                    k = min(max(k, 0 if layer.start <= 0 else k), count if first + count >= round((shot.at + shot.seconds) * rate) else k)
                elif shot is not None:
                    continue
                if 0 <= k <= count:
                    some.add(k)
            if some:
                pages[number] = some
                if own := made.sheets.layers[number]["own"]:
                    clip = made.inside[own[0]]
                    inside.setdefault(own[0], set()).update(
                        max(0, min(clip["frames"] - 1, math.floor(own[1][min(len(own[1]) - 1, max(0, k + d))] * clip["rate"] + 0.01))) for k in some for d in (-1, 0, 1)
                    )
                for name, start, speed, again in paper.footage_in(layer.html):
                    clip = made.inside[name]
                    # As page.js has it.
                    long = max(1 / clip["rate"], clip["frames"] / clip["rate"] - start)
                    second = lambda k: start + (k / rate * speed % long if again else k / rate * speed)
                    shown = lambda k: max(0, min(clip["frames"] - 1, math.floor(second(k) * clip["rate"] + 0.01)))
                    for k in some:
                        # All that passes while the shutter is open, which is many pictures where it runs fast.
                        a, b = shown(max(0, k - 0.5)), shown(k + 0.5)
                        around = again and a > b
                        inside.setdefault(name, set()).update([*range(a, clip["frames"]), *range(shown(0), b + 1)] if around else range(min(a, b), max(a, b) + 1))
        jobs = [(made.clips[key][1], some) for key, some in wanted.items() if made.clips[key][1] is not None]
        jobs += [(made.inside[name]["clip"], some) for name, some in inside.items()]
        self.using(made, jobs, pages)
        with ThreadPoolExecutor(4) as pool:
            # Pictures to look at are moments far apart; of what is made at full size all are told at once.
            list(pool.map(lambda j: made.shelf.need(*j, few=made.scale < 1, all_told=made.scale >= 1), jobs))
        self._timed("footage", began)
        began = time.monotonic()
        made.sheets.draw(pages, blurred)
        made.trouble = made.sheets.trouble
        self._timed("layers", began)

    def using(self, made, jobs, pages):
        """Told what these frames are made of before it is there: [(clip, its frames)] and {number of a layer: its frames}."""

    def frames(self, made, frames, blurred=False, crew=None, there=False):
        """The film's pictures at these frames, as arrays, in order. there: what they are made of was got ready before."""
        import numpy as np

        frames = list(frames)
        if not there:
            self.ready(made, frames, blurred)
        W, H = self._size(made)
        began = time.monotonic()
        with nullcontext(crew) if crew else self._crew(made, len(frames)) as crew:
            asked = [(crew.film(made.said[n], typefaces()), k) for n, k in (self.where(made, f) for f in frames)]
            for data in crew.draw(asked, made.scale):
                yield np.frombuffer(data, np.uint8).reshape(H, W, 3)
        self._timed("picture", began)

    @staticmethod
    def _size(made):
        return tuple(round(v * made.scale / 2) * 2 for v in (made.film.width, made.film.height))

    def _crew(self, made, count):
        W, H = self._size(made)
        return Crew(1 if self.slowly else min(hands(W * H), count), self.cancel, self.beside)

    # The film

    def _places(self, made):
        """[(the file the picture of a shot goes to, its frames)]: under what it is made of. None for a shot left out."""
        film, folder = made.film, self.folder / "pieces"
        folder.mkdir(exist_ok=True)
        starts = [round(s.at * film.fps) for s in film.shots] + [round(film.seconds * film.fps)]
        rows = []
        for n, said in enumerate(made.said):
            key = json.dumps([self.code, said, starts[n + 1] - starts[n], self._size(made)], default=str, sort_keys=True)
            rows.append((said and folder / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.mp4", range(starts[n], starts[n + 1])))
        return rows

    def pieces(self, made, progress=None):
        """The picture of every shot as a file of its own. One that is there already is not made again, so they can be made
        while the film is still being looked at."""
        rows = self._places(made)
        todo = [n for n, (path, _) in enumerate(rows) if not path.is_file()]

        def get(n):
            self.ready(made, rows[n][1], True)
            return made, rows[n]

        whole = rows[-1][1].stop
        self._drawn(get, todo, sum(len(rows[n][1]) for n in todo), progress and (lambda done, of: progress(whole - of + done, whole)))
        return [path for path, _ in rows]

    def one_by_one(self, film, enough, later=(), made_one=None, only=None):
        """The shots of a film that is still being written: each is made as soon as what it is made of is found, and none
        waits for the others. enough: asked after every shot; when there is, the others are left. later: the numbers of
        shots that will most likely become others still: what they show is read at once, and they are drawn after the rest.
        made_one: told of every shot that is there, by its number and its file. only: the numbers of those that are wanted.
        (how many were made, how many are there, what is wrong with the others)"""
        rows, before, wrong, first = {}, set(), [], set(later)
        wanted = [*range(len(film.shots))] if only is None else [*only]

        def get(n):
            if enough():
                return None
            try:
                made = self.prepare(film, False, n)
                rows[n] = row = self._places(made)[n]
                if row[0].is_file():
                    before.add(n)
                    if made_one:
                        made_one(n, row[0])
                    return None
                self.ready(made, row[1], True)
                if n in first:
                    first.discard(n)
                    return None
            except Exception as error:  # noqa: BLE001 - told; whatever is wrong with one shot, the others are none the worse
                # Whoever writes the film is told by the look at it.
                if not enough():
                    if not isinstance(error, (Unclear, drawing.NotDrawn)):
                        errorlog.note("one shot of a film was not got ready", error)
                    wrong.append(f"{film.shots[n].name}: {error}")
                return None
            return made, row

        names = {}

        def drawn(path):
            if made_one:
                names.update({row[0]: n for n, row in rows.items()})
                made_one(names[path], path)

        self._drawn(get, [*wanted, *sorted(later)], sum(round(film.shots[n].seconds * film.fps) for n in wanted), self.told_of, enough, drawn)
        there = sum(path.is_file() for path, _ in rows.values())
        return there - len(before), there, list(dict.fromkeys(wrong))

    def _drawn(self, get, todo, left, progress=None, enough=lambda: False, there_is=lambda path: None):
        """get: gets a shot ready to be drawn; (its film, (the file it goes to, its frames)), or None when it is not to be."""
        done, crew = 0, None
        # What a shot is made of is got ready for several of them at once, while whichever is ready is drawn: reading
        # footage, drawing layers and putting frames together each want another part of the computer.
        at_once = max(2, min(4, (os.cpu_count() or 4) // 2))
        if self.larger > 1:
            at_once = max(1, min(at_once, int((memory() or 16) / 12)))
        getting = ThreadPoolExecutor(1 if self.slowly else at_once)
        try:
            # In 4K the frames of a shot are so large that only a few shots are got ready before they are drawn.
            ahead, waiting, coming = at_once + 2 if self.larger > 1 else len(todo), deque(enumerate(todo)), {}
            while (coming or waiting) and not enough():
                while waiting and len(coming) < ahead:
                    k, n = waiting.popleft()
                    coming[getting.submit(get, n)] = k
                there, _ = wait(coming, timeout=0.5, return_when=FIRST_COMPLETED)
                if self.cancel.is_set():
                    raise drawing.NotDrawn("called off")
                if not there:
                    continue
                one = min(there, key=coming.get)
                del coming[one]
                if (got := one.result()) is None:
                    continue
                made, (path, some) = got
                crew = crew or self._crew(made, left)
                part = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.part.mp4")
                with _Encoder(part, self._size(made), made.film.fps, self.beside, self.slowly, self.code) as encoder:
                    for picture in self.frames(made, some, blurred=True, crew=crew, there=True):
                        encoder.write(picture)
                        done += 1
                        if progress:
                            progress(done, left)
                os.replace(part, path)
                there_is(path)
        finally:
            getting.shutdown(wait=False, cancel_futures=True)
            if crew:
                crew.close()
            getting.shutdown(wait=True)

    def film(self, made, target, progress=None):
        """The whole film with its sound, as a file."""
        if (heard := self._heard_already(made.film)) is not None:
            return self.joined(self._pieces_or_bare(made, progress), heard, target, as_it_is=True)
        # The sound is mixed while the last shots are made.
        with tempfile.TemporaryDirectory(prefix=".whole-", dir=self.folder) as work, ThreadPoolExecutor(1) as beside:
            sound = beside.submit(self.sound, made.film, Path(work) / "sound.wav")
            return self.joined(self._pieces_or_bare(made, progress), self._or_quiet(sound, made.film, Path(work) / "quiet.wav"), target)

    def _pieces_or_bare(self, made, progress):
        """Every shot, though one of them may not be made as it was written: its bare footage stands there then, the others are none
        the worse, and it is said which."""
        try:
            return self.pieces(made, progress)
        except Exception as error:  # noqa: BLE001 - told below
            away = [c.path for c in self.clips.values() if any(s.said.get("clip") == c.name for s in made.film.shots) and not Path(c.path).is_file()]
            if self.cancel.is_set() or away or shutil.disk_usage(self.folder).free < 50_000_000:
                # The disk the footage is on is not there, or this one is full: the film goes on from here once it is mended.
                raise
            errorlog.note("a shot of a film was not made", error)
        self.one_by_one(made.film, lambda: self.cancel.is_set())
        if self.cancel.is_set():
            raise drawing.NotDrawn("called off")
        from .rough import bare

        there = [path if path and path.is_file() else None for path, _ in self._places(made)]
        self.bare = [made.film.shots[n].name for n, path in enumerate(there) if path is None]
        return bare(self, made.film, there)

    def _heard_already(self, film):
        """The film before, where this one is heard just as that one and what it is heard from is on a disk that is away; None where
        everything is there."""
        listened = [self.clips[s.said["clip"]].path for s in film.shots if s.said.get("clip") in self.clips and self.clips[s.said["clip"]].sound and float(paper.number(s.said.get("sound", 0), "sound", 0, 4))]
        listened += [self.sounds[one.file].path for one in film.sounds if one.file in self.sounds]
        listened += [song for said in film.music if (song := self.song(said.get("song"))) is not None]
        if not (away := [path for path in listened if not Path(path).is_file()]):
            return None
        if self.before is None or not Path(self.before[1]).is_file() or _heard_of(self.before[0]) != _heard_of(film):
            raise whence.away(away[0])
        return self.before[1]

    def _or_quiet(self, sound, film, target):
        """The sound; without what the shots themselves have to say where that is what fails, and silence rather than no film."""
        try:
            return sound.result()
        except Exception as error:  # noqa: BLE001 - told below
            errorlog.note("the sound of a film was not put together", error)
        self.quiet = True
        mute = [replace(s, said={**s.said, "sound": 0}) for s in film.shots]
        for less in (replace(film, shots=mute), *([replace(film, sounds=[]), replace(film, shots=mute, sounds=[])] if film.sounds else [])):
            try:
                return self.sound(less, target)
            except Exception:  # noqa: BLE001, S112 - it was noted
                continue
        return self.sound(replace(film, shots=mute, music=[], sounds=[]), target)

    def joined(self, pieces, sound, target, as_it_is=False):
        """The shots one after another with their sound; no picture is encoded again."""
        # Files whose names are plain wherever the folder is: the list names them beside itself.
        with tempfile.TemporaryDirectory(prefix=".join-", dir=self.folder) as work:
            names = []
            for n, piece in enumerate(pieces):
                one = Path(work) / f"{n:04d}.mp4"
                try:
                    os.link(piece, one)
                except OSError:
                    shutil.copyfile(piece, one)
                names.append(one.name)
            rows = Path(work) / "pieces.txt"
            rows.write_text("".join(f"file '{name}'\n" for name in names), encoding="utf-8")
            command = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(rows), "-i", str(sound), "-map", "0:v", "-map", "1:a"]
            coded = ("-c:a", "copy") if as_it_is else ("-c:a", "aac", "-b:a", "256k")
            # Both are as long as the film. Told to end with the shorter one, FFmpeg left out the last pictures of some films.
            command += ["-c:v", "copy", *coded, "-movflags", "+faststart", str(target)]
            done = subprocess.run(command, capture_output=True)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-400:])
        return Path(target)

    def sounded(self, film, picture, target):
        """A finished film with its sound put together again; its picture stays."""
        with tempfile.TemporaryDirectory(prefix=".sound-", dir=self.folder) as work:
            sound = self.sound(film, Path(work) / "sound.wav")
            command = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(picture), "-i", str(sound), "-map", "0:v:0", "-map", "1:a"]
            done = subprocess.run([*command, "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(target)], capture_output=True)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-400:])
        return Path(target)

    def sound(self, film, target):
        """The shots' own sound where it is wanted, the sounds, the songs, and the songs lower while somebody speaks."""
        began, inputs, parts, own, spoken = time.monotonic(), [], [], [], []
        for shot in film.shots:
            gain = float(paper.number(shot.said.get("sound", 0), f"{shot.name} sound", 0, 4))
            source = self.clips.get(shot.said.get("clip"))
            if not gain or source is None or not source.sound:
                continue
            speed = Way(paper._value(shot.said["speed"], "speed") if "speed" in shot.said else 1, shot.seconds, "speed")
            tempo = speed(shot.seconds / 2) if speed.still else 1.0
            n = len(inputs)
            start = float(shot.said.get("from", 0))
            inputs.append(["-ss", f"{start:.4f}", "-t", f"{shot.seconds * tempo + 0.2:.4f}", "-i", source.path])
            fade = min(0.06, shot.seconds / 4)
            chain = f"[{n}:a:0]{_IN_TIME},aformat=channel_layouts=stereo,atrim=0:{shot.seconds * tempo:.4f}"
            chain += f",atempo={min(100, max(0.5, tempo)):.4f}" if abs(tempo - 1) > 0.01 else ""
            chain += f",afade=t=in:d={fade:.3f},afade=t=out:st={shot.seconds - fade:.4f}:d={fade:.3f},volume={gain:.3f}"
            parts.append(f"{chain},adelay={round(shot.at * 1000)}:all=1[o{n}]")
            own.append(f"[o{n}]")
            spoken.append((shot.at, shot.at + shot.seconds))
        for one in film.sounds:
            if one.file not in self.sounds:
                raise Unclear(f'sound: there is no "{one.file}". There are: {", ".join(self.sounds) or "none"}')
            source = self.sounds[one.file]
            length = min(film.seconds - one.at, max(0.0, source.seconds - one.start), one.seconds if one.seconds is not None else math.inf)
            if length <= 0.01:
                continue
            n = len(inputs)
            inputs.append([*ONLY_SOUND, "-ss", f"{one.start:.4f}", "-t", f"{length + 0.1:.4f}", "-i", source.path])
            into, out = min(max(0.005, one.into), length / 2), min(max(0.005, one.out), length / 2)
            chain = f"[{n}:a:0]{_IN_TIME},aformat=channel_layouts=stereo,atrim=0:{length:.4f},afade=t=in:d={into:.3f},afade=t=out:st={length - out:.4f}:d={out:.3f}"
            parts.append(f"{chain},volume={10 ** (one.gain / 20):.4f},adelay={round(one.at * 1000)}:all=1[o{n}]")
            own.append(f"[o{n}]")
            if one.speech:
                spoken.append((one.at, one.at + length))
        songs = []
        for said in film.music:
            if (song := self.song(said.get("song"))) is None:
                raise Unclear(f'music: there is no song "{said.get("song")}". There are: {", ".join(self.songs) or "none"}')
            n = len(inputs)
            start, at = float(said.get("from", 0)), float(said.get("at", 0))
            length = float(said.get("to", film.seconds)) - at
            into, out = float(said.get("in", 0.02)), float(said.get("out", 1.0))
            inputs.append(["-ss", f"{start:.4f}", "-t", f"{length:.4f}", "-i", str(song)])
            under = float(said.get("under-speech", 0.35))
            chain = f"[{n}:a:0]{_IN_TIME},aformat=channel_layouts=stereo,atrim=0:{length:.4f},afade=t=in:d={max(0.01, into):.3f}"
            chain += f",afade=t=out:st={max(0, length - out):.4f}:d={max(0.01, out):.3f},volume={10 ** (float(said.get('gain', 0)) / 20):.4f},adelay={round(at * 1000)}:all=1"
            if spoken and under < 1:
                # Down before somebody speaks and up again after, never at once.
                low = "+".join(f"clip((t-{a - 0.25:.3f})/0.25,0,1)*clip(({b + 0.35:.3f}-t)/0.35,0,1)" for a, b in _merged(spoken))
                chain += f",volume='1-{1 - under:.3f}*min(1,{low})':eval=frame"
            parts.append(f"{chain}[s{n}]")
            songs.append(f"[s{n}]")
        command = [ffmpeg(), "-v", "error", "-nostdin", "-y", *(v for i in inputs for v in i)]
        every = own + songs
        # Silence as long as the film comes first of all. FFmpeg counts a mix from where its first sound begins, and what was silent
        # before that was lost: all of it came earlier by as much, and its end was empty. It is also what the mix ends with: filled up
        # by apad instead, FFmpeg 9 went on for ever about one time in six.
        command += ["-f", "lavfi", "-t", f"{film.seconds:.4f}", "-i", "anullsrc=r=48000:cl=stereo"]
        if every:
            every.insert(0, f"[{len(inputs)}:a:0]")
            mix = "".join(every) + f"amix=inputs={len(every)}:normalize=0:duration=first,asetpts=N/SR/TB,atrim=0:{film.seconds:.4f},alimiter=limit=0.89:level=0[out]"
            command += ["-filter_complex", ";".join([*parts, mix]), "-map", "[out]"]
        for last in (False, True):
            try:
                # It takes a second or two. One that does not come to an end is begun once more.
                done = subprocess.run([*command, "-c:a", "pcm_s16le", str(target)], capture_output=True, timeout=120 + film.seconds)
                break
            except subprocess.TimeoutExpired:
                if last:
                    raise
        if done.returncode:
            raise RuntimeError(f"the sound could not be put together: {done.stderr.decode(errors='replace')[-400:]}")
        # The silence it stands on is as long as the film. Were anything missing all the same, no telling where: it is said, not filled up
        # and forgotten.
        if (lacks := _as_long(target, film.seconds)) > max(1 / film.fps, 0.05):
            errorlog.note("the sound of a film was shorter than the film", RuntimeError(f"{lacks:.3f} of {film.seconds:.3f} s"))
            self.quiet = True
        self._timed("sound", began)
        return target


# A camera's sound may begin after its picture or have holes in it, down to a single packet left out here and there. Silence stands
# there: what follows would come early otherwise. Without min_hard_comp, FFmpeg lets it come up to a tenth of a second early.
_IN_TIME = "aresample=48000:async=1:min_hard_comp=0.005:first_pts=0"


def _heard_of(film):
    """All that decides what a film sounds like."""
    said = [(s.at, s.seconds, *(s.said.get(k) for k in ("clip", "from", "speed", "sound"))) for s in film.shots if s.said.get("sound") not in (None, "0", 0)]
    return film.seconds, said, [(o.file, o.at, o.start, o.seconds, o.gain, o.into, o.out, o.speech) for o in film.sounds], [dict(m) for m in film.music]


def _as_long(path, seconds):
    """The sound is as long as its film, to the sample: what lacks is silence. How many seconds that was."""
    with wave.open(str(path), "rb") as sound:
        shape, there = sound.getparams(), sound.getnframes()
    want = round(seconds * shape.framerate)
    if there == want:
        return 0
    part, left = Path(path).with_suffix(".part.wav"), want
    with wave.open(str(path), "rb") as sound, wave.open(str(part), "wb") as made:
        made.setnchannels(shape.nchannels)
        made.setsampwidth(shape.sampwidth)
        made.setframerate(shape.framerate)
        while left and (some := sound.readframes(min(left, 1 << 16))):
            made.writeframes(some)
            left -= len(some) // (shape.nchannels * shape.sampwidth)
        while left:
            made.writeframes(bytes(min(left, 1 << 16) * shape.nchannels * shape.sampwidth))
            left -= min(left, 1 << 16)
    os.replace(part, path)
    return (want - there) / shape.framerate


def _merged(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 0.7:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def kept(path, value):
    on_disk.write(path, json.dumps(value, ensure_ascii=False, indent=1))
