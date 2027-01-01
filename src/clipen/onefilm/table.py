"""What an AI does at this table: see the footage, look closer, hear what is said, write the film, change it. Then it hands it over."""

from __future__ import annotations

import json
import re
import threading
import time
import traceback

from clipen import errorlog, on_disk
from clipen.editing import ToolResult
from clipen.editing.sent_shapes import fitted, unpacked
from clipen.post.ways import Unclear, Wrong
from clipen.projects import ProjectError

from . import book, cover, elements, kept, looking, moving, paper, placing, plainly, tongues, within
from .ahead import Ahead
from .drawing import NotDrawn
from .job import Job, cutter

NUMBER = {"type": "number", "minimum": 0}
LOOK = {"type": "boolean", "description": "false: set it down only, and go on at once"}
SECOND = {
    "type": "boolean",
    "description": "true, once, when you are unsure of the order: somebody who knows nothing of it looks at the bare cut as it stands, beside you; what they say comes with a later answer and nobody waits for it",
}
TOOLS = (
    (
        "see_footage",
        "What there is to work with: a line for every clip (its name, seconds, movement, what is said and when), the songs with their beats, "
        "and pictures of every clip with the second each was taken. With much footage it comes in several answers: each call shows the next "
        "clips you were not shown yet, and says how many are left. Go on with the film whenever you have seen enough. again: from the first clip.",
        {"again": {"type": "boolean"}},
        (),
    ),
    (
        "look_closer",
        "Larger pictures of stretches of clips, with lines at every tenth to read places off (0 to 1 across and down). Ask for every place "
        "you need in one call: where words will stand, what will be marked, the exact second something happens.",
        {
            "places": {
                "type": "array",
                "minItems": 1,
                "maxItems": 16,
                "items": {
                    "type": "object",
                    "properties": {"clip": {"type": "string"}, "from": NUMBER, "to": NUMBER, "pictures": {"type": "integer", "minimum": 1, "maximum": 8}},
                    "required": ["clip", "from", "to"],
                    "additionalProperties": False,
                },
            }
        },
        ("places",),
    ),
    (
        "listen",
        "What is said in these clips, with the seconds. Nobody listens to footage by himself: ask for the clips where somebody speaks and it matters "
        "to the film, and leave it where it does not. A few are answered at once; of many the rest comes with later answers.",
        {"clips": {"type": "array", "minItems": 1, "items": {"type": "string"}}},
        ("clips",),
    ),
    (
        "write_film",
        "Sets the film down as one document, whole or as far as it is. With look (the default) it is made and its pictures come back with "
        "what was measured to be off. look false: it is read and answered at once, and what takes long, finding and cutting out what is "
        "marked, is begun while you go on. What cannot be read is told all at once.",
        {"film": {"type": "string", "minLength": 40}, "look": LOOK, "second_opinion": SECOND},
        ("film",),
    ),
    (
        "change_film",
        "Changes to the film as it stands, as many as you like in one call. find is text that stands in the document exactly once; replace "
        "takes its place. With look, pictures of what became different come back; with no changes at all, pictures of the whole film as it stands.",
        {
            "changes": {
                "type": "array",
                "maxItems": 60,
                "items": {
                    "type": "object",
                    "properties": {"find": {"type": "string", "minLength": 1}, "replace": {"type": "string"}},
                    "required": ["find", "replace"],
                    "additionalProperties": False,
                },
            },
            "add": {"type": "string", "description": "what goes on after all that is there: further shots with their joins, or an <over>. A part that is thought through can be made while you go on with the next"},
            "look": LOOK,
            "second_opinion": SECOND,
        },
        (),
    ),
    (
        "hand_over",
        "The film as it stands goes to the person. What is broken in it (black pictures, words nobody can read, an edge that trembles) is told "
        "once, all together; hand it over again and it goes as it is. says: one or two plain sentences on what the film is now, from how it opens to how it ends. "
        "missing: what they asked for that the film does not do, or that looks wrong and was left; empty when there is nothing. "
        "cover: the picture that is saved beside the film, from what you have seen of it; leave it out where none is better than another, or where the one there is stays.",
        {
            "says": {"type": "string", "minLength": 1, "maxLength": 600},
            "missing": {"type": "array", "maxItems": 10, "items": {"type": "string", "maxLength": 300}},
            "taken_out": {
                "type": "array",
                "maxItems": 60,
                "items": {"type": "object", "properties": {"name": {"type": "string", "maxLength": 120}, "why": {"type": "string", "maxLength": 200}}, "required": ["name", "why"], "additionalProperties": False},
                "description": "only in a change: every layer the film had and has no more, by its name, and why: what they asked to have out, or what stands in its place now. The person reads it. A layer that is gone and not named here is put back as it was",
            },
            "cover": {
                "type": "object",
                "properties": {
                    "shot": {"type": "string"},
                    "at": {**NUMBER, "description": "the second of that shot, counted from where it begins in the film"},
                    "title": {"type": "string", "maxLength": 6000, "description": "HTML of a title over the whole picture, kept for when the person wants one"},
                    "title_on": {"type": "boolean", "description": "true only where they asked for a title on the cover"},
                    "asked": {"type": "boolean", "description": "true only where this request asks for another cover or title; what the person chose themselves stays otherwise"},
                },
                "required": ["shot", "at"],
                "additionalProperties": False,
            },
        },
        ("says", "missing"),
    ),
)
NAMES = tuple(name for name, *_ in TOOLS)
MOST_CLOSER, AT_ONCE = 30, 4
# A film handed over before the songs that are looked for are there waits this long for them, once; so does one with
# captions for what is said in it.
SONGS = SPEECH = 150
# So many clips are worth a look; so long see_footage waits for them while the footage is being measured.
SOME, READING = 12, 60
# So long an answer is held back for what is being listened to; what is not heard by then comes later.
HEARING = 20


def listed():
    return [
        {"name": n, "description": d, "inputSchema": {"type": "object", "properties": p, "additionalProperties": False, **({"required": list(r)} if r else {})}}
        for n, d, p, r in TOOLS
    ]


class Outside(Unclear):
    """Something of the film became different that the person wants left as it is."""


class Table:
    def __init__(self, folder):
        self.job = Job(folder)
        self.found = self.job.read("film.html")
        self.folder = self.job.folder
        self.maker = self.job.maker()
        self.ahead = Ahead(self.job, self._say)
        self.used = json.loads(self.job.read("used.json") or "[]")
        self.before, self.broken, self.told_of, self.saying, self.gone, self.once_gone = {}, {}, False, threading.Lock(), [], set()
        # The cover there was: only another one is shown.
        self.covered = _cover_of(self.found)
        self.more = self.job.listened()  # whether somebody still listens to clips
        self.heard = {name for name, told in self._all_heard() if told.get("speech") is not None}
        self.moving, self.moves = moving.asked_of(self.job.said.get("change")), None
        if self.moving:
            # Measured beside whoever makes the change: it is there with an answer of theirs, and nobody waits for it.
            threading.Thread(target=self._measure_moves, daemon=True).start()

    def _all_heard(self):
        """(name, what is known of it) of everything somebody may speak in."""
        return [*self.job.book["clips"].items(), *self.job.book.get("sounds", {}).items()]

    def _known(self, name):
        return self.job.book["clips" if name in self.job.book["clips"] else "sounds"][name]

    def _measure_moves(self):
        try:
            maker = self.job.maker()
            maker.beside = True
            made = maker.prepare(maker.read(self.job.read("before.html") or self.job.read("film.html")), True)
            self.moves = moving.told(moving.measured(maker, made))
        except Exception as error:  # noqa: BLE001 - the film is changed without it
            errorlog.note("how much the shots of a film move", error)

    def activate(self):
        """There is nothing to start."""

    def close(self):
        self.ahead.stop()

    def call(self, name, arguments):
        if name not in NAMES:
            raise ProjectError("tool_not_allowed", f"There is no {name} here.", status_code=404)
        schema = next(t["inputSchema"] for t in listed() if t["name"] == name)
        arguments = unpacked(arguments)
        arguments = fitted(arguments, schema) if isinstance(arguments, dict) else {}
        began = time.time()
        row = {"tool": name, "at": round(began, 1)}
        self._say({"tool": name, "is": "called"})
        self.maker.took, self.counted = {}, {}
        try:
            if missing := [k for k in schema.get("required", ()) if k not in arguments]:
                raise Unclear(f"{name}: give {', '.join(missing)}", "not_given", "request")
            answer = getattr(self, f"_{name}")(arguments)
            row |= {"pictures": len(answer.images)}
            return answer
        except (Unclear, NotDrawn) as error:
            row |= {"wrong": str(error), "faults": error.faults}
            raise ProjectError("cannot_be_made", str(error), status_code=422) from error
        except Exception as error:
            errorlog.note(f"a film's tool, {name}", error)
            row |= {"wrong": repr(error)[:300], "where": traceback.format_exc()[-1500:], "broke": {"error": type(error).__name__, "places": errorlog.places(error)}}
            raise ProjectError("tool_failed", f"{name} did not get through: {repr(error)[:200]}. Try it once more; if it fails again, do without.", status_code=500) from error
        finally:
            row |= {"seconds": round(time.time() - began, 1), "took": self.maker.took, **self.counted}
            self.used.append(row)
            self._say({"tool": name, "is": "failed" if "wrong" in row else "completed", **({"wrong": row["wrong"][:300]} if "wrong" in row else {}), **({"broke": True} if "broke" in row else {})})
            self.job.keep("used.json", json.dumps(self.used, ensure_ascii=False, indent=1))

    def broke(self, name, code, places, text=""):
        """An error of Clipen's own in the program these tools run in (errorlog.listener), for the one that asked for it: that one keeps
        the log."""
        self._say({"is": "broke", "error": name, "code": code, "places": places, "text": text[-3000:]})

    def _say(self, row):
        """For whoever follows from outside, as it happens."""
        with self.saying, open(self.folder / "calls.jsonl", "a", encoding="utf-8") as calls:
            calls.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _at(self, work, *what):
        """What a call is about, for whoever watches: read from what was given, beside the call and never in its way."""
        try:
            self._say({"is": "at", **work(*what)})
        except Unclear:
            pass  # It cannot be read yet: whoever wrote it is told so by the call itself.
        except Exception as error:  # noqa: BLE001 - it is only not shown
            errorlog.note("what an AI is at", error)

    def _looks(self, places):
        text = self.job.read("film.html")
        film = elements.read(text) if text else None
        return {"tool": "look_closer", "looks": [{"clip": name, "from": round(a, 2), "to": round(b, 2), "shots": plainly.showing(film, name, a, b) if film else []} for name, a, b, _ in places]}

    def _edits(self, before, after):
        before, after = before and elements.read(before), elements.read(after)
        if before is None:
            return {"tool": "write_film", "edits": [{"shot": s.name, "n": n, "changes": [{"what": "shot", "is": "new"}]} for n, s in enumerate(after.shots, 1)]}
        return {"tool": "change_film", "edits": plainly.compared(before, after)}

    def _see_footage(self, arguments):
        clips, seen = self.job.clips, [] if arguments.get("again") else json.loads(self.job.read("seen.json") or "[]")
        left = [name for name in clips if name not in set(seen)]
        until = time.monotonic() + READING
        # What is measured is shown; the rest is measured on, and comes with the next call. Only when there is nothing at all
        # to show yet is it waited for.
        ready = lambda: [name for name in left if self.job.book["clips"][name].get("times") is not None]
        while not self.job.read_on() and len(ready()) < min(SOME, len(left)) and time.monotonic() < until:
            time.sleep(0.2)
        self.job.come()
        self.more = self.job.listened()
        told, most, some, count = self.job.book, book.shown(clips), [], 0
        for name in ready():
            count += min(most[name], len(told["clips"][name]["times"]))
            if some and count > AT_ONCE * book.TILES:
                break
            some.append(name)
        some = {name: clips[name] for name in some}
        first = not seen
        pages = book.pages(some, told, self.folder / "book", most) if some else ()
        text = [f"{len(clips)} clips in all; {len(some)} of them here. A picture says clip and second; a clip begins where the red line is."] if first else []
        text += book.lines(some, told)
        rest = len(left) - len(some)
        if rest:
            text.append(f"{rest} clips are left; call see_footage again for the next" + ("" if self.job.measured else ". They are being measured meanwhile"))
        if self.more and (unheard := self._unheard()):
            text.append(f"nobody listened to {unheard} of the clips; call listen for those where what is said matters")
        if not self.job.read("songs-told"):
            text += book.songs_told(told) or (["songs are being looked for"] if self.job.coming() else ["no song was given"] if first else [])
            if told["songs"] or not self.job.coming() and self.job.measured:
                self.job.keep("songs-told", "1")
        if self.job.sounds and not self.job.read("sounds-told"):
            text += book.sounds_told(self.job.sounds, told, self.job.songs)
            self.heard |= {name for name in self.job.sounds if told["sounds"][name].get("speech") is not None}
            self.job.keep("sounds-told", "1")
        self.heard |= {name for name in some if told["clips"][name].get("speech") is not None}
        self.job.keep("seen.json", json.dumps([*seen, *some]))
        return ToolResult({"footage": "\n".join(text), **self._language([*some, *self.job.sounds]), **self._second_look()}, tuple(pages))

    def _look_closer(self, arguments):
        asked, left = [], MOST_CLOSER
        for place in arguments["places"]:
            source = self.job.clips.get(place["clip"])
            if source is None:
                raise Unclear(f'there is no clip "{place["clip"]}"', "no_such_clip", "request")
            a, b = sorted((float(place["from"]), float(place["to"]))) if not source.still else (0.0, 0.0)
            if a >= source.seconds:
                raise Unclear(f"{place['clip']} has {source.seconds:.1f} s; {a:g} is past its end", "past_the_end", "request")
            count = min(left, int(place.get("pictures", 3)) if not source.still else 1)
            left -= count
            if count > 0:
                asked.append((place["clip"], a, b, count))
        from .footage import Shelf

        self._at(self._looks, asked)
        pages = looking.closer(Shelf(self.folder, self.job.clips, tuple(self.job.said["size"])), asked, self.folder / "closer")
        told = {"pictures": "each says clip and second; the lines stand at every tenth"}
        if left <= 0:
            told["note"] = f"only the first {MOST_CLOSER} pictures are here"
        return ToolResult({**told, **self._news()}, tuple(pages))

    def _listen(self, arguments):
        names = list(dict.fromkeys(arguments["clips"]))
        there = {**self.job.clips, **self.job.sounds}
        if unknown := [name for name in names if name not in there]:
            raise Unclear(f"there is no clip {', '.join(unknown)}", "no_such_clip", "request")
        silent = [name for name in names if not there[name].sound]
        # Nobody listens for words in a song: its beats are what is heard of it.
        songs = [name for name in names if name in self.job.sounds and self.job.sounds[name].seems == "music"]
        unheard = lambda: [name for name in names if name not in silent and name not in songs and self._known(name).get("speech") is None]
        self.more = self.job.listened()
        if left := unheard():
            self.job.ask_to_hear(left)
            until = time.monotonic() + HEARING
            while (left := unheard()) and self.more and time.monotonic() < until:
                time.sleep(0.2)
                self.more = self.job.listened()
        told = [name for name in names if name not in left and name not in silent and name not in songs]
        self.heard |= set(told)
        rows = [line for name in told for line in book.said(name, self._known(name)["speech"]) or [f"{name}: nobody speaks"]]
        rows += book.songs_told({"songs": {name: self.job.book["songs"].get(name) or book.song(self.job.sounds[name].path) for name in songs}})
        rows += [f"{name} has no sound" for name in silent]
        if left:
            rows.append(f"{', '.join(left)}: " + ("being listened to; it comes with a later answer" if self.more else "nothing on this computer can listen; go on without it"))
        return ToolResult({"said": "\n".join(rows), **self._language(told), **self._second_look(), **self._songs()}, ())

    def _write_film(self, arguments):
        self.job.keep("film.html", _bare(arguments["film"]))
        self._only_there(self.job.read("film.html"))
        self._at(self._edits, None, self.job.read("film.html"))
        return self._set_down(arguments.get("look", True), changed=False, second=arguments.get("second_opinion"))

    def _change_film(self, arguments):
        text = self.job.read("film.html")
        if not text:
            raise Unclear("there is no film yet; write_film first", "no_film_yet", "request")
        wrong, changes = [], arguments.get("changes") or ()
        for n, one in enumerate(changes, 1):
            count = text.count(one["find"])
            if count != 1:
                wrong.append(Wrong(f"change {n}: 「{one['find'][:60]}」 stands in the document {count} times; give text that stands there once", "not_there_once", "document"))
                continue
            text = text.replace(one["find"], one["replace"])
        if wrong:
            raise Unclear.all(wrong, "nothing was changed.\n")
        if more := (arguments.get("add") or "").strip():
            at = text.rfind("</film>")
            text = f"{text[:at].rstrip()}\n{_bare(more)}{text[at:]}" if at >= 0 else f"{text}\n{more}\n"
        if not changes and not more and not arguments.get("second_opinion"):
            self.counted["only_shown"] = True
            return self._made(text, changed=True, whole=True)
        was = self.job.read("film.html")
        self.job.keep("film.html", text)
        self._only_there(text)
        self._at(self._edits, was, text)
        try:
            return self._set_down(arguments.get("look", True), changed=True, second=arguments.get("second_opinion"))
        except Unclear as error:
            raise Unclear(Wrong.told(error, "your changes are in the document; mend only this with another change_film:\n")) from error

    def _set_down(self, look, changed, second=False):
        text = self.job.read("film.html")
        film = self.maker.read(text)
        asked = tuple(self.job.said["size"])
        if (film.width, film.height) != asked and not self.job.said.get("change"):
            raise Unclear(f'the film is {asked[0]}x{asked[1]}; write size="{asked[0]}x{asked[1]}" and lay it out for that', "wrong_size", "film")
        self.maker.bounds(film)
        self.job.keep("cut.html", text)
        if "<captions" in text and (unheard := [name for name in self._spoken(film) if self._known(name).get("speech") is None]):
            self.job.ask_to_hear(unheard)
        if second and not self.job.read("second-wanted.html"):
            self.job.keep("second-wanted.html", text)
        if look:
            return self._made(text, changed)
        self.ahead.start(text, new=True)
        return ToolResult({**_length(film), **self._news(), "begun": "what is marked is being found; go on, nothing waits for it"})

    def _spoken(self, film):
        """The clips whose sound the film lets be heard."""
        return {s.said["clip"] for s in film.shots if s.said.get("clip") and s.said.get("sound") not in (None, "0") and self.job.clips[s.said["clip"]].sound} | {one.file for one in film.sounds if one.speech}

    def _never_seen(self, text):
        """What was drawn and shows nothing at any moment, in the shots that are this round's."""
        try:
            film, only = self.maker.read(text), None
            if self.job.said.get("change") and (was := self.job.read("before.html")):
                old = plainly.alike(self.maker.read(was))
                only = {name for name, said in plainly.alike(film).items() if old.get(name) != said}
            return [f'{shot or "the film"}: "{name}" shows nothing at any moment: its drawing is empty or stands outside the picture. If it is not wanted, take out the whole layer, tag and all, and name it in taken_out; otherwise it stays on their timeline as something that was not drawn' for shot, name, _ in placing.unseen(self.maker, self.maker.prepare(film, True), only)]
        except Exception as error:  # noqa: BLE001 - it is handed over without being told
            errorlog.note("whether something drawn is ever seen", error)
            return []

    def _only_there(self, text):
        """Where the person let only some stretches of the film change: a document that is different anywhere else is put back to the last
        one that kept to that, so nothing of it is ever handed over, and all that is wrong with it is told at once."""
        scope = (self.job.said.get("change") or {}).get("scope")
        if not scope:
            return
        try:
            film = self.maker.read(text)
        except Unclear:
            return  # What cannot be read is told by whoever makes it.
        was = self.job.read("before.html") or self.found
        before = self.maker.read(was)
        lengths = {name: one["seconds"] for name, one in (self.job.book.get("sounds") or {}).items()}
        if not (wrong := within.outside(before, film, scope, lengths)):
            self.job.keep("within.html", text)
            return
        if not (last := self.job.read("within.html")):
            # What there was when this round began, which may be a change somebody was in the middle of.
            last = was if within.outside(before, self.maker.read(self.found), scope, lengths) else self.found
        self.job.keep("film.html", last)
        self.job.keep("refused-outside", "1")
        where = ", ".join(f"{r['start_seconds']:g}-{r['end_seconds']:g} s" for r in scope)
        raise Outside(
            f"Nothing of this was taken in. The person lets only {where} of the film they watched change, which is {', '.join(within.free_shots(before, scope))}. "
            + "This is outside of it and has to be as it was:\n"
            + "\n".join(f"- {line}" for line in wrong)
            + "\nThe document is again the last one that kept to this. Make your change once more without these. Inside, everything may change: a shot can be longer, shorter, gone, new or several, and what comes after moves along by itself.",
            "outside_the_scope",
            "document",
        )

    def _made(self, text, changed, whole=False):
        if self.maker.cutter is None and self.job.read("wants-cutout"):
            self.maker.cutter = cutter(self.job.said["data_root"])
        made = self.maker.prepare(self.maker.read(text), True)
        film = made.film
        parts = {s.name: json.dumps(said, default=str, sort_keys=True) for s, said in zip(film.shots, made.said)}
        frames = looking.moments(film)
        # After a film that was only set down, whatever was not seen yet is new.
        if changed and not self.before and self.job.said.get("change") and (known := self.job.read("good.html")) != text:
            # The film was there before anybody was asked: only what differs from it is new.
            was = self.maker.prepare(self.maker.read(known), True)
            self.before = {s.name: json.dumps(said, default=str, sort_keys=True) for s, said in zip(was.film.shots, was.said)}
        if changed and self.before and not whole:
            new = {name for name, said in parts.items() if self.before.get(name) != said}
            frames = [f for f in frames if film.shots[self.maker.where(made, f)[0]].name in new]
        self.before = parts
        self.job.keep("good.html", text)
        pages, notes, broken = looking.shown(self.maker, made, self.folder / "shown", frames) if frames else ((), made.notes, {})
        seen = {film.shots[self.maker.where(made, f)[0]].name for f in frames}
        # What was found before still holds for the shots that did not change.
        self.broken = {k: v for k, v in self.broken.items() if k and k in parts and k not in seen} | broken
        self.ahead.start(text)
        told = {**_length(film), "look_at": notes or "nothing was measured to be off", **self._news(), **self._to_say(film)}
        if calmed := {name: much for name, much in made.steadied.items() if name in seen}:
            told["steadied"] = [f"{name}: the camera goes along here, so only the hand's trembling is taken out, about {much:.0%} of it; the going itself stays" for name, much in calmed.items()]
        if self.moving and changed and seen and not whole and (rows := moving.told(moving.measured(self.maker, made, seen))):
            told["how_much_these_move_now"] = rows
        if changed:
            told["pictures"] = "of the whole film" if whole else "of the shots that became different" if frames else "nothing became different"
        picture, said = self._cover(made, text)
        return ToolResult({**told, **said}, (*pages, *picture))

    def _cover(self, made, text):
        """The cover as it would be saved with its title, once for each that this conversation wrote into the document."""
        said, mark = made.film.cover, _cover_of(text)
        if not said or mark == self.covered:
            return (), {}
        self.covered = mark
        if said["wrong"]:
            return (), {"cover": said["wrong"]}
        try:
            import cv2

            frame, wrong = cover.there(made.film, said)["frame"], None
            # A title takes the place of what is written in the film there.
            picture = cover.under(self.maker, self.maker.read(text), frame) if said["html"] else None
            if picture is None:
                picture = next(iter(self.maker.frames(made, [frame])))
            if said["html"]:
                drawn, words = cover.title(self.folder, made.film, said["html"], made.scale)
                wrong = cover.amiss(drawn, words)
                picture = cover.over(picture, drawn)
            path = self.folder / "cover.png"
            on_disk.write(path, cv2.imencode(".png", picture)[1].tobytes())
            return (path,), {"cover": "the last picture is the cover" + (", with its title as it is when that is shown" if said["html"] else "") + (f"; {wrong}" if wrong else "")}
        except Exception as error:  # noqa: BLE001 - the film is none the worse
            errorlog.note("the cover of a film", error)
            return (), {"cover": f"it could not be drawn: {str(error)[:200]}"}

    def _news(self):
        return {**self._second_look(), **self._songs(), **self._speech(), **self._moved()}

    def _moved(self):
        """How much each shot moved before the change, once and when it is measured."""
        rows, self.moves = self.moves, None
        return {"how_much_each_shot_moved": rows} if rows else {}

    def _unheard(self):
        return sum(source.sound and self.job.book["clips"][name].get("speech") is None for name, source in self.job.clips.items())

    def _speech(self):
        """What was heard since it was last told, of the clips that were shown or asked for."""
        self.more = self.job.listened()
        shown = {*json.loads(self.job.read("seen.json") or "[]"), *self.job.to_hear(), *(self.job.sounds if self.job.read("sounds-told") else ())}
        new = [name for name, told in self._all_heard() if name in shown and name not in self.heard and told.get("speech") is not None]
        self.heard |= set(new)
        rows = [line for name in new for line in book.said(name, self._known(name)["speech"])]
        return {"said_in_the_clips": "\n".join(rows), **self._language(new)} if rows else {}

    def _language(self, names):
        """Told once, and only where another language is spoken than the person writes in."""
        if self.job.read("language-told") or not (told := tongues.told_of(self.job, names)):
            return {}
        self.job.keep("language-told", "1")
        return {"captions_language": told}

    def _to_say(self, film):
        """The lines the film lets be heard that are not there in the person's language yet, each told once."""
        known = {tuple(one) for one in json.loads(self.job.read("say-told.json") or "[]")}
        rows = [row for row in tongues.missing(film, self.job) if row[:2] not in known]
        if not rows:
            return {}
        self.job.keep("say-told.json", json.dumps([*known, *(row[:2] for row in rows)]))
        return {"captions_to_say": tongues.lines_to_say(rows, self.job)}

    def _songs(self):
        """The songs that were looked for, once and when they are there."""
        if self.job.read("songs-told"):
            return {}
        if not self.job.read("songs-come.json"):
            # The songs of the project itself, measured since.
            self.job.read_on()
            if self.job.songs and self.job.book["songs"]:
                self.job.keep("songs-told", "1")
                return {"songs": "\n".join(book.songs_told(self.job.book))}
            return {}
        if (found := self.job.come()) is None:
            return {}
        self.job.keep("songs-told", "1")
        if not found["files"]:
            return {"songs": f"none was found ({found['why']}); make the film without one"}
        return {"songs": "\n".join([*(f"{k}: {v}" for k, v in found["told"].items()), *book.songs_told({"songs": found["book"]})])}

    def _second_look(self):
        """What somebody else said of the cut they were asked to look at, once and when it is there."""
        said = self.job.read("second.json")
        if not said or self.job.read("second-told"):
            return {}
        self.job.keep("second-told", "1")
        return {"somebody_else_says_of_the_cut": found} if (found := json.loads(said).get("says")) else {}

    def _as_it_was(self, text, why):
        """In a change: what the person had moved by hand and only lost its place is put back; what else of the film is gone
        is told, since nobody may have meant that, and is back in the film where nobody then says why. why: {name: why it was taken
        out}. (the document, [lines])"""
        before = self.job.read("before.html")
        if not before or not self.job.said.get("change"):
            return text, []
        # A tag with nothing in it is a way to say that it was meant to go; what they asked to have drawn again is never meant to.
        again = set((self.job.said["change"].get("draw_again") or {}).get("names") or ())
        said_out = ({*why, *elements.emptied(text)}) - again
        if self.told_of and (back := kept.missed(before, text, self.maker.read, said_out)):
            text = kept.put_back(before, text, back, self.maker.read)
            self.once_gone -= {one.name for _, one in back}
        text, _, gone, elsewhere = kept.mended(before, text, self.maker.read)
        text = tongues.kept(before, text)
        said = lambda one: f'"{one[1]}" ({one[0] or "over"})'
        self.gone = [one[1] for one in gone]
        self.once_gone |= set(self.gone)
        gone = [one for one in gone if one[1] not in why or one[1] in again]
        gone += kept.sounds_gone(self.maker.read(before), self.maker.read(text))
        # What was taken out on purpose stays out. Told to put things back, an AI once left their empty tags for them.
        lines = [
            f"{', '.join(map(said, gone))}: in the film before and gone now. What they asked to have out, or what something else stands for now, stays out and nothing stands in for it: name each in taken_out, with why. "
            "What was only to be drawn anew is drawn anew under its own name, and what went by mistake is put back whole; one you cannot draw stays as it was and is said in missing. A layer in neither is put back as it was"
        ] if gone else []
        return text, lines + [f"{said(one)} no longer stands where the person put it by hand; put it back unless they asked for that" for one in elsewhere]

    def _hand_over(self, arguments):
        text = self.job.read("film.html")
        if not text:
            raise Unclear("there is no film yet; write_film first", "no_film_yet", "request")
        if given := arguments.get("cover"):
            text = paper.with_cover(text, {"shot": given["shot"], "at": float(given["at"]), "html": (given.get("title") or "").strip(), "on": bool(given.get("title_on"))})
        why = {one["name"]: one["why"] for one in arguments.get("taken_out") or ()}
        text, lost = self._as_it_was(text, why)
        self.job.keep("film.html", text)
        self._only_there(text)
        if (seen := self.job.read("good.html")) and paper.with_cover(seen, None) == paper.with_cover(text, None):
            # The cover is no part of the film: another one asks for no other look at that.
            self.job.keep("good.html", text)
        else:
            # It was changed and nobody looked at it since: what is broken is found out now.
            self._made(text, changed=bool(self.before))
        until = time.monotonic() + SONGS
        while self.job.coming() and "<music" not in text and time.monotonic() < until:
            time.sleep(0.5)
        if "<music" not in text and (songs := self._songs()) and self.job.songs:
            raise Unclear("Not handed over yet: the songs that were looked for are here. Choose one and put it in with <music>, or hand it over again without:\n" + songs["songs"], "songs_came", "music")
        if "<captions" in text:
            wanted = self._spoken(self.maker.read(text))
            missing = lambda: self.job.listened() and any(self._known(name).get("speech") is None for name in wanted)
            waited, until = False, time.monotonic() + SPEECH
            while missing() and time.monotonic() < until:
                waited = True
                time.sleep(0.5)
            if waited or not wanted <= self.heard:
                # Its captions are drawn from what is known by now, and looked at like everything else.
                self._speech()
                self._made(text, changed=bool(self.before))
        if (rows := tongues.missing(self.maker.read(text), self.job)) and not self.job.read("say-asked"):
            self.job.keep("say-asked", "1")
            raise Unclear("Not handed over yet; add these with change_film, then hand it over again:\n" + tongues.lines_to_say(rows, self.job), "lines_to_say", "say")
        broken = [line for lines in self.broken.values() for line in lines] + ([] if self.told_of else self._never_seen(text)) + lost
        if broken and not self.told_of:
            self.told_of, self.counted["warned"] = True, len(broken)
            raise Unclear("Not handed over yet. Mend with one change_film what is wrong of these; where nothing is, hand it over again and it goes as it is:\n" + "\n".join(broken), "left_broken", "document")
        # An edge that trembles goes to nobody: what was drawn behind somebody lies in front of them then.
        front = sorted({tuple(m.groups()) for line in broken if (m := _TREMBLES.match(line))})
        handed = {"says": arguments["says"], "missing": arguments["missing"], "front": front, "left": [line for line in broken if line not in lost], "gone": self.gone, "why_gone": {name: why[name] for name in self.gone if name in why}, "once_gone": sorted({*self.once_gone, *why}), "cutter": self.maker.cutter is not None, **({"cover_asked": True} if (arguments.get("cover") or {}).get("asked") else {})}
        self.job.keep("handed.json", json.dumps(handed, ensure_ascii=False, indent=1))
        return ToolResult({"handed_over": True})


def _cover_of(text):
    said = elements.read(text).cover if "<cover" in text else None
    return said and (said["shot"], said["at"], said["html"])


_TREMBLES = re.compile(r'(.+?), "(.+?)": from .+ trembles when the film plays')


def _length(film):
    return {
        "film": f"{film.seconds:.1f} s, {len(film.shots)} shots",
        "shots": [f"{s.name} {s.at:.2f}-{s.at + s.seconds:.2f}" for s in film.shots],
    }


def _bare(text):
    """The document without what is written around it."""
    if fence := re.search(r"```(?:html)?\s*\n(.*?)\n```", text, re.S):
        text = fence[1]
    return text.strip() + "\n"
