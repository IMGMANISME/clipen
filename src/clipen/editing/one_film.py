"""A film made by one AI in one conversation (clipen.onefilm), as a run of a project: what was asked and granted goes in,
and the finished film comes back as a version that can be watched, noted on, changed and exported like any other."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from clipen import errorlog, on_disk
from clipen.domain import ClipSource, EditTimeline, MediaClip, Rational, SourceSpan, Track, TrackKind
from clipen.i18n import tr
from clipen.onefilm import elements, footage, kept, letters, paper, reckoning, turn, within
from clipen.onefilm.drawing import NotDrawn
from clipen.onefilm.job import Job, listener
from clipen.post.ways import Unclear
from clipen.projects import DirectoryRole, ProjectError
from clipen.projects.storage import utc_now
from clipen.providers import footage_guard, liveness
from clipen.rendering import own_brand
from clipen.rendering.stage import set_stage

from . import as_shown, by_hand, cover, round_cost
from .agent_models import encoded
from .production_media import AgentAudioStore, atomic_json
from .source_proxies import _FOLDER as PROXIES
from .source_proxies import ai_first, stand_in
from .whole_file import or_else

# The run was begun this way; one without it is an earlier film and stays with the tools that made it.
EVENT = "one_film"
TOLD = "one_film_told"
# What a change is filed under that would only have changed what the person wants left as it is.
OUTSIDE = "only_outside_the_scope"
# Where the finished films lie among the project's own footage: a folder the footage check passes over.
FILMS = ".films"
RATE, HD = 30, 1080
# {run: what Clipen itself does for it just now}; it only means something while Clipen runs.
OWN_WORK = {}
_SHOWN_SONGS, _OWN_SONGS = 6, 8


def guarded(held, same):
    """What the person is told of their footage: nothing where the system kept the AI from it and it is what it was."""
    lines = []
    if held is False:
        lines.append(tr(
            "這台 Mac 沒有開成系統層的毛片保護，這次只靠 Clipen 自己的限制。" + ("剪完比對過，毛片的大小和時間都沒變。" if same else ""),
            "This Mac did not switch on its own protection of the footage, so only Clipen's limits held this time." + (" Compared afterwards, the footage has the size and dates it had." if same else ""),
        ))  # fmt: skip
    if same is False:
        lines.append(tr("AI 工作的時候，有毛片檔案變了或不見了。請先檢查原檔，再繼續剪。", "While the AI worked, a footage file changed or went away. Look at your originals before going on."))
    return lines


def is_one(repository, project_id, run_id):
    return repository.run_event(project_id, run_id, EVENT) is not None


def left_of_a_change(projects, project_id, run_id, revision_id):
    """How many shots a change that was stopped had made different: whoever goes on with it keeps them. 0 where nothing is left of
    one, or the film went on since from the version it was of (revision_id: the version there is now)."""
    folder = projects.root / project_id / "agent-production" / run_id / "onefilm"
    if not all((folder / name).is_file() for name in ("before.html", "film.html", "round.json", "job.json")):
        return 0
    try:
        if json.loads((folder / "round.json").read_text(encoding="utf-8")).get("revision_id") != revision_id:
            return 0
        return len(Job(folder).left_of_a_change())
    except (OSError, ValueError, KeyError):
        return 0


def only_to_be_made(projects, project_id, run_id):
    """Whether the AI is through with a film and only the making of it was stopped: it goes on without asking an AI."""
    folder = projects.root / project_id / "agent-production" / run_id / "onefilm"
    return all((folder / name).is_file() for name in ("asked.json", "good.html", "round.json"))


def goes_on_alone(repository, project_id, run_id):
    """Whether a run that goes on now is Clipen's own work to the end: the AI was through with the very film and request it stands at."""
    if not only_to_be_made(repository.projects, project_id, run_id):
        return False
    try:
        begun = json.loads((repository.projects.root / project_id / "agent-production" / run_id / "onefilm" / "round.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    session = repository.production_session(project_id, run_id) or {"intent": {}}
    return begun == _round_of(repository.get(project_id, run_id).current_revision_id, session["intent"].get("latest_revision_request"))


def _round_of(revision_id, request):
    """What a round is known by when it goes on after a stop."""
    return {"revision_id": revision_id, "request": (request or {}).get("created_at")}


def known_of(projects, project_id, timeline):
    """What is known of the film a version shows, or None: {"version_id", "html": its document, "shots", "songs", "spoken"}."""
    video = next((t for t in timeline.tracks if t.kind is TrackKind.VIDEO), None)
    folder = projects.root / project_id / projects.ADDED_FOOTAGE / FILMS
    for version in {i.source.span.version_id for i in video.items} if video else ():
        known = folder / f"{version}.json"
        if known.is_file() and (folder / f"{version}.html").is_file():
            return {**json.loads(known.read_text(encoding="utf-8")), "html": folder / f"{version}.html"}
    return None


def same_shots(projects, project_id, timeline):
    """{item: what it shows}: every version of a film is a file of its own, and this is how a shot of one is known again in the next. A shot
    that showed only its footage is another once it is made."""
    video = next((t for t in timeline["tracks"] if t["kind"] == "video"), None)
    folder = projects.root / project_id / projects.ADDED_FOOTAGE / FILMS
    for version in {i["source"]["version_id"] for i in video["items"] if i.get("source")} if video else ():
        if (known := _known_of(folder / f"{version}.json")) is not None:
            return {one["item_id"]: one["is"] for one in known["shots"] if one.get("is")}
    return {}


def follow_notes(repository, project_id, run_id, before, after):
    """The notes on a film stay with their shots where a person changed the film by hand, or went back to an earlier version: every
    version is a file of its own. before, after: the timelines."""
    from . import refinement_references

    was, now = (known_of(repository.projects, project_id, one) for one in (before, after))
    if was is None or now is None or was["version_id"] == now["version_id"]:
        return
    items = {one["name"]: one["item_id"] for one in now["shots"]}
    refinement_references.follow(repository, project_id, run_id, after, {one["item_id"]: items.get(one["name"]) for one in was["shots"]})


def _made_of(projects, project_id, version_id):
    """(the film a version was made as, whoever makes it)"""
    text = (projects.root / project_id / projects.ADDED_FOOTAGE / FILMS / f"{version_id}.html").read_text(encoding="utf-8")
    with projects.connect(project_id) as db:
        row = db.execute("SELECT run_id FROM edit_agent_revisions WHERE instr(payload_json,?)>0 LIMIT 1", (version_id,)).fetchone()
    return text, Job(projects.root / project_id / "agent-production" / row["run_id"] / "onefilm")


def as_it_was(maker, job, known, text):
    """Whoever makes a version once more, set to make it just as it was. What the version says of itself counts, not what was done to
    the film since."""
    maker.steadied_before = set(known.get("steadied_before") or ()) if known.get("steadying") else None
    maker.untrembled = set(known.get("untrembled") or ()) if known.get("steadying") == as_shown.NOW else None
    told = known
    if "front" not in told and (good := job.read("good.html")) and kept.named(good, elements.read) == text:
        told = json.loads(job.read("handed.json") or "{}")
    maker.front = {tuple(one) for one in told.get("front") or ()}
    if not told.get("cutter", True):
        maker.cutter = None
    return maker


def made_again(projects, project_id, version_id, path, cancel=None, progress=None):
    """The file of a film that is gone, made once more from its document as it was: only what is not kept of its shots is drawn, and no
    AI is asked. The shots that showed only their footage then show only that."""
    text, job = _made_of(projects, project_id, version_id)
    known = _known_of(path.parent / f"{version_id}.json") or {}
    maker, part = as_it_was(job.maker(cancel), job, known, text), path.with_name(f".{path.stem}.{secrets.token_hex(4)}.mp4")
    if known.get("sound", 1) < SOUND and _behind(path) is not None:
        path = _of_film(path).with_suffix(f".sound{SOUND}.mp4")  # Its sound is where it belongs this time.
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        film, bare = maker.read(text), known.get("bare")
        if not bare:
            maker.film(maker.prepare(film, False), part, progress)
        else:
            from clipen.onefilm.rough import rough

            made = ()
            if len(bare) < len(film.shots):
                pieces = maker.pieces(maker.prepare(film, False), progress)
                made = [None if s.name in bare else piece for s, piece in zip(film.shots, pieces)]
            rough(maker, film, part, made)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def can_be_made_again(projects, project_id, version_id):
    """Whether everything a version's film was made of is still there: its document, the footage in it, its songs."""
    try:
        text, job = _made_of(projects, project_id, version_id)
        films = projects.root / project_id / projects.ADDED_FOOTAGE / FILMS
        if (known := _known_of(films / f"{version_id}.json")) is None:
            return False
        film = paper.parse(text, {k: s.seconds for k, s in job.clips.items()})
        layers = [*(l for s in film.shots for l in s.layers), *film.over]
        clips = {name for s in film.shots if (name := s.said.get("clip"))} | {name for l in layers for name, *_ in paper.footage_in(l.html)}
        songs, maker = {m.get("song") for m in film.music}, job.maker()
        if known.get("cutter", True) and any(l.said.get("behind") for l in layers) and maker.cutter is None and not job.said["rough"]:
            return False
        return all(name in job.clips and Path(job.clips[name].path).is_file() for name in clips) and all((where := maker.song(name)) and Path(where).is_file() for name in songs) and all(one.file in job.sounds and Path(job.sounds[one.file].path).is_file() for one in film.sounds)
    except (OSError, ValueError, KeyError, TypeError) as error:
        errorlog.note("whether a film can be made again", error)
        return False


# Which way of putting the sound together a film has (what is known of it says "sound"). 1: a sound that began after its picture came
# early. 2: everything came early by as long as the first shots were silent (making.py, sound). A film with less than this one is
# given its sound anew once it is opened or exported; its picture and its document stay as they are.
SOUND = 3
_NOT_MENDED = set()  # The films whose sound could not be put together again since Clipen was started.


def _of_film(path):
    """The film a file is, or is with another sound."""
    return path.with_name(re.sub(r"\.sound\d*$", "", path.stem) + ".mp4")


def sounding(path):
    """The file of a film with the best sound there is of it."""
    film = _of_film(path)
    return next((one for one in (film.with_suffix(f".sound{SOUND}.mp4"), film.with_suffix(".sound.mp4")) if one.is_file()), film)


def _known_of(path):
    """What a version's own file says of it; None for what lies beside it under other names, and for one that cannot be read."""
    try:
        said = json.loads(path.read_text(encoding="utf-8")) if "." not in path.stem else None
    except (OSError, ValueError):
        return None
    return said if isinstance(said, dict) and said.get("shots") else None


def _behind(path):
    """What is known of a film whose sound was put together in an earlier way, or None."""
    film = _of_film(path)
    if film.parent.name != FILMS:
        return None
    said = next((v for v in map(_known_of, film.parent.glob("av_*.json")) if v and v["shots"][0]["item_id"].startswith(film.stem + "-")), None)
    if said is None or said.get("sound", 1) >= SOUND:
        return None
    html = film.parent / f"{said['version_id']}.html"
    return said if html.is_file() and any(float(shot.said.get("sound") or 0) for shot in elements.read(html.read_text(encoding="utf-8")).shots) else None


def in_time(projects, project_id, path, cancel):
    """The finished film with its sound put together again, for one of an earlier Clipen (SOUND). No picture is made again, no AI is
    asked, and the film itself is kept as it is. Where that fails the film is what it was, and sound_left says so."""
    film = _of_film(path)
    target = film.with_suffix(f".sound{SOUND}.mp4")
    if target.is_file():
        return target
    part = film.parent / f".{film.stem}.{secrets.token_hex(4)}.mp4"
    try:
        if (said := _behind(film)) is None:
            return path
        set_stage("把聲音接到對的位置")
        text, job = _made_of(projects, project_id, said["version_id"])
        maker = job.maker(cancel)
        maker.sounded(maker.read(text), film, part)
        if maker.quiet:
            raise RuntimeError("a part of the sound is missing")
        os.replace(part, target)
        film.with_suffix(".sound.mp4").unlink(missing_ok=True)
        _NOT_MENDED.discard(film)
        return target
    except Exception as error:  # noqa: BLE001 - the film is there to be watched as it is
        part.unlink(missing_ok=True)
        if not cancel.is_set():
            errorlog.note("the sound of a finished film put together again", error)
            _NOT_MENDED.add(film)
        return path
    finally:
        set_stage(None)


def sound_left(projects, project_id, timeline, preview=None):
    """Whether the sound of the film a version shows is still one of an earlier Clipen: "waits" for it to be put together again, which
    opening the film does, "failed" when that did not go, or None. preview: a file made of it, which may be older than its sound."""
    from .whole_file import film_file

    try:
        if (path := film_file(projects, project_id, timeline)) is None:
            return None
        made = _of_film(path).with_suffix(f".sound{SOUND}.mp4")
        if made.is_file():
            return "waits" if preview is not None and preview.is_file() and preview.stat().st_mtime < made.stat().st_mtime - 0.001 else None
        if _behind(path) is None:
            return None
        return "failed" if _of_film(path) in _NOT_MENDED else "waits"
    except (OSError, ValueError, KeyError) as error:
        errorlog.note("whether a film's sound is an earlier one", error)
        return None


def shown_of(projects, project_id, known):
    """What stands in the document of a version and cannot be seen in it (as_shown.of)."""

    def maker():
        text, job = _made_of(projects, project_id, known["version_id"])
        return as_it_was(job.maker(), job, known, text)

    return as_shown.of(known, maker)


def not_drawn(projects, project_id, timeline):
    """What is on the timeline of a version and shows nothing at any moment of it, as whoever is to draw it is told."""
    known = known_of(projects, project_id, timeline)
    found = (shown_of(projects, project_id, known) or {}).get("undrawn", ()) if known else ()
    return [{"name": name, "shot": shot or "over", "why": f"it could not be drawn: {said[:200]}" if said else "its drawing is empty or stands outside the picture"} for shot, name, _, said in found]


_HEARD = ("music", "voice", "effect")


def inside(projects, project_id, timeline):
    """What is drawn into the film a version shows, and the songs under it (onefilm/elements.py)."""
    from clipen.onefilm.elements import listed

    if (known := known_of(projects, project_id, timeline)) is None:
        return []
    video = next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO)
    frames = [*(i.start_frame for i in video.items), timeline.duration_frames]
    found = listed(known["html"].read_text(encoding="utf-8"), frames, RATE, known.get("spoken"), known.get("sounds"), known.get("pictures"), **(shown_of(projects, project_id, known) or {}))
    if known.get("bare"):
        # Not in the picture yet: its shot is still being made.
        shown = [s["name"] for s in known["shots"]]
        spans = [(frames[n], frames[n + 1]) for n, name in enumerate(shown) if name in known["bare"]]
        for one in found:
            a, b = one["start_frame"], one["start_frame"] + one["duration_frames"]
            if one["kind"] not in _HEARD and (one.get("shot") in known["bare"] if one.get("shot") else 2 * sum(max(0, min(b, y) - max(a, x)) for x, y in spans) > b - a):
                one["waiting"] = True
    for one in found:
        if known.get("lacking") and one.get("shot") in known["lacking"] and one["kind"] not in _HEARD:
            one["lacking"] = True
    songs = {}
    if any(one["kind"] == "music" for one in found):
        songs = {a["asset_id"]: a["name"] for a in AgentAudioStore(projects, project_id).public_assets()}
        names = iter([songs.get(s["asset_id"]) for s in known.get("songs") or ()])
        # A song whose own file is not known goes by its name in the document.
        if len(known.get("songs") or ()) != sum(one["kind"] == "music" for one in found):
            names = iter(())
        for one in found:
            if one["kind"] == "music":
                one["text"] = next(names, None) or one["name"]
    return found


_LISTENING: dict = {}
_OFF = "captions-left-out.json"  # Places a person wants no caption at, by their id, for every version of the film.


def unsaid(projects, project_id, run_id, timeline):
    """Where something is said in the film a version shows and stands in no caption (onefilm/voices.py), but for what the person has put
    aside; None while it is being found out, which happens once for a film, beside the page."""
    if (known := known_of(projects, project_id, timeline)) is None or "bare" in known:
        return []
    folder, kept = known["html"].parent, known["html"].with_suffix(".unsaid.json")
    if not kept.is_file():
        if _LISTENING.get(kept) is None:
            job = projects.root / project_id / "agent-production" / run_id / "onefilm"
            if not (job / "book.json").is_file():
                return []
            if not (job / "heard.json").is_file():
                return None  # A round has just begun: what was heard is put there again in a moment.
            _LISTENING[kept] = threading.Thread(target=_listen_for, args=(job, known["html"], kept), name="clipen-captions-left-out", daemon=True)
            _LISTENING[kept].start()
        if _LISTENING[kept].is_alive():
            return None
        if not kept.is_file():
            return []  # It failed, which was noted; it is tried again when Clipen is started again.
    off = set(_read_list(folder / _OFF))
    return [
        {**{k: one[k] for k in ("id", "shot", "why", "text")}, "start_frame": round(one["at"] * RATE), "duration_frames": max(1, round((one["to"] - one["at"]) * RATE))}
        for one in json.loads(kept.read_text(encoding="utf-8"))
        if one["id"] not in off
    ]


def _listen_for(job, document, kept):
    from clipen.onefilm import voices

    try:
        job = Job(job)
        atomic_json(kept, voices.places(elements.read(document.read_text(encoding="utf-8")), job.book, {**job.clips, **job.sounds}))
    except Exception as error:  # noqa: BLE001 - the film is the same without the marks
        errorlog.note("where a film has no caption", error)


def _counted(work):
    """What only counts a film never stops one."""
    try:
        return work()
    except Exception as error:  # noqa: BLE001 - the film goes on without its account
        errorlog.note("the account of one film", error)
        return {}


def _rows(text):
    """The whole lines of a file that is added to."""
    found = []
    for line in text.splitlines():
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found


def _read_dict(path):
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _read_list(path):
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if isinstance(found, list) else []
    except (OSError, ValueError):
        return []


def leave_out(projects, project_id, place, off=True):
    """The person wants no caption at a place, or the mark of it back."""
    path = projects.added_footage_folder(project_id) / FILMS / _OFF
    now = [one for one in _read_list(path) if one != place]
    atomic_json(path, [*now, place][-500:] if off else now)


class OneFilm:
    def __init__(self, repository, attempt_root, provider_id, local_runtime=None, adapter_factory=None):
        from clipen.provider_registry import exec_adapter_factory, get_provider

        self.repository, self.projects, self.attempt_root = repository, repository.projects, Path(attempt_root)
        self.provider_id, self.name = provider_id, get_provider(provider_id).display_name
        self.data_root, self.requirements = local_runtime or (None, None)
        self.adapter_factory = adapter_factory or exec_adapter_factory(provider_id)

    def execute(self, project_id, run_id, *, cancel=None):
        from clipen.providers.model_selection import model_lock

        cancel = cancel or threading.Event()
        with model_lock(self.attempt_root):
            _Round(self, project_id, run_id, cancel).work()


class _Round:
    """One request: a new film, a change to it, or one that was cut off and goes on."""

    def __init__(self, maker, project_id, run_id, cancel):
        self.of, self.repository, self.projects = maker, maker.repository, maker.projects
        self.project_id, self.run_id, self.cancel = project_id, run_id, cancel
        self.key = (project_id, run_id)
        self.folder = self.projects.root / project_id / "agent-production" / run_id / "onefilm"
        self.attempt = "film-" + secrets.token_hex(16)
        self.by_hand, self.watched, self.heard, self.sound_ids, self.song_ids = [], None, {}, {}, {}
        self.told, self.adapter = {"provider": maker.name, "provider_id": maker.provider_id, "seconds": {}, "at": {}, "quota_before": None, "attempt": self.attempt}, None
        self.ai_over = None
        self.putting, self.whole, self.began = threading.Lock(), False, time.monotonic()
        self.full_at = None  # When the disk was last seen to be full.
        # Seconds between the press of Start and here.
        self.since = 0.0

    def note(self, kind, payload=None):
        self.repository.record_run_event(*self.key, kind, payload or {})

    def reached(self, what):
        """What the person waits for is there: how long after they pressed Start."""
        self.told["at"].setdefault(what, round(self.since + time.monotonic() - self.began, 1))

    @contextmanager
    def timed(self, what):
        began = time.monotonic()
        try:
            yield
        finally:
            self.told["seconds"][what] = round(self.told["seconds"].get(what, 0) + time.monotonic() - began, 1)

    def work(self):
        from clipen.i18n import speaking
        from clipen.power import awake
        from clipen.providers.attempt_cleanup import sweep_now_and_then
        from clipen.providers.errors import code_of

        self.repository.activate(*self.key)
        self.session = self.repository.production_session(*self.key)
        self.intent = self.session["intent"]
        self.request = self.intent.get("latest_revision_request")
        sweep_now_and_then(self.of.attempt_root)
        code = None
        try:
            # Whatever else is made of the same footage waits until the film is there.
            with speaking(self.intent.get("language", "zh-TW")), ai_first(self.projects, self.project_id):
                awake(self._work)()
        except Exception as error:
            code = code_of(error)
            if self.cancel.is_set() or getattr(error, "code", "") == "user_cancelled":
                code = "provider_cancelled"
            elif code == "provider_failed" and not type(error).__module__.startswith("clipen.providers"):
                # Not the AI's doing: it says so, and the same film can be gone on with.
                code = "clipen_error"
            if getattr(error, "code", "") == OUTSIDE:
                code = OUTSIDE
            why = " ".join(str(error).split())[:300] or None
            if code in ("clipen_error", "provider_stopped_early", "provider_protocol_error"):
                code, why = self._stood_in_the_way(error) or (code, why)
            self.told["why"] = getattr(error, "code", None) if code == "clipen_error" else code
            if code == OUTSIDE:
                pass
            elif code != "provider_cancelled":
                errorlog.note(f"one film stopped: {code}", error)
            self._end(code, why)

    def _stood_in_the_way(self, error):
        """(the code, what it is about) of what on the computer stopped it: an AI without footage or room seems to stop by itself."""
        from clipen import trouble

        try:
            disk = trouble.of_the_disk(self.projects.root, error)
            if not disk and self.full_at and time.monotonic() - self.full_at < 180:
                disk = "disk_full"  # There is room again, but it is what the AI met with.
            return (disk, None) if disk else trouble.of_the_footage(self.projects, self.project_id, [row["version_id"] for row in self.session["sources"] if not row.get("made")])
        except Exception as again:  # noqa: BLE001 - then it stays what it was taken for
            code = getattr(again, "code", None)
            if code in trouble.WORDS:
                return code, None
            errorlog.note("what stood in the way of one film", again)
            return None

    def _end(self, code=None, reason=None, message=None):
        self.told["ended"] = code or "finished"
        self.told["change"] = bool(self.request)
        try:
            self.note(TOLD, self.told)
        except Exception as error:  # noqa: BLE001 - the film matters more than its account
            errorlog.note("the account of one film", error)
        if self.ai_over is not None:
            threading.Thread(target=self._along, args=(self._quota_settled, self.ai_over, self.told.get("model")), name="clipen-quota", daemon=True).start()
        from clipen import trouble

        usage = self.told.get("usage")
        # A film that has ended never stays "being made" because there was no room to write that down.
        return trouble.written(
            lambda: self.repository.record_provider_outcome(*self.key, self.attempt, usage=usage, error_code=code, error_reason=reason, message=message),
            self.cancel,
        )

    # What there is

    def _clips(self):
        """The footage this film was granted, under names that stay the same from one change to the next."""
        from clipen.media import MediaPreviewRepository

        media, names, files, streams = MediaPreviewRepository(self.projects), {}, {}, {}
        kept = self.folder / "names.json"
        before = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {}
        for row in self.session["sources"]:
            if row["kind"] not in ("video", "image") or row.get("made") or row["version_id"] in files:
                continue
            path, _ = media.locate(self.project_id, row["version_id"])
            files[row["version_id"]] = str(path)
            streams[str(path)] = row["stream_index"]
            if row["version_id"] in before:
                names[str(path)] = before[row["version_id"]]
        clips = footage.of([Path(p) for p in files.values()], names, self.projects.root / self.project_id / PROXIES)
        if not clips:
            raise ProjectError("source_required", "這些素材裡沒有可以剪的影片或照片。", status_code=409)
        versions = {path: version for version, path in files.items()}
        self.clip_ids = {name: (versions[c.file], streams[c.file]) for name, c in clips.items()}
        atomic_json(kept, {**before, **{version: name for name, (version, _) in self.clip_ids.items()}})
        self.heard = self._sounds(set(clips))
        return {name: c if c.still or c.origin else replace(c, small=str(stand_in(self.projects, self.project_id, *self.clip_ids[name]))) for name, c in clips.items()}

    def _sounds(self, taken):
        """{name: footage.Heard} of the sound files among the footage, under names that stay the same. taken: names of clips."""
        from clipen.media import MediaPreviewRepository

        from . import sounds

        self.sound_ids, rows, seen = {}, {}, {row["version_id"] for row in self.session["sources"] if row["kind"] != "audio"}
        for row in self.session["sources"]:
            if row["version_id"] not in seen and row["version_id"] not in rows:
                rows[row["version_id"]] = row
        if not rows:
            return {}
        media, files = MediaPreviewRepository(self.projects), {}
        for version, row in rows.items():
            try:
                files[version] = (str(media.locate(self.project_id, version)[0]), row["duration_seconds"])
            except ProjectError:
                continue  # It went away since the footage was checked: the film is made of what is there.
        told, found = sounds.told(self.projects, self.project_id, files), {}
        for version, name in self._names({version: rows[version]["display_name"] for version in files}, taken).items():
            path, seconds = files[version]
            this = told[version]
            found[name] = footage.Heard(name, path, seconds, this["is"], this["by_hand"], this["loudest"], this["level"])
            self.sound_ids[name] = (version, rows[version]["stream_index"])
        return found

    def _speech(self):
        """{clip or sound: what is said in it, or None while nobody listened to it}"""
        from .source_cards import read_speech

        rows = {name: read_speech(self.projects, self.project_id, *ids) for name, ids in {**self.clip_ids, **self.sound_ids}.items()}
        return {name: said for name, said in rows.items() if said is not None}

    def _listen(self, job, tools, over):
        """Beside the AI, which begins without it: what is said in the clips. Listening to all of the footage takes long
        and many films need none of it, so only what is wanted is listened to: what the AI asks for, and everything where
        the person wants words to be read."""
        from .request_settings import _refuses, speaks_of

        def everything():
            return {**self._speech(), **own}

        own, live, before = {}, None, None
        with_sound = [name for name, clip in job.clips.items() if clip.sound]
        hearable = {*with_sound, *job.sounds}
        spoken = [name for name, one in job.sounds.items() if one.seems == "voice"]
        brief, captions = self.intent["brief"], self.intent.get("captions")
        wanted = captions == "wanted" or captions != "none" and speaks_of(brief, "captions") and not _refuses(brief, "captions")
        while not over.is_set():
            said = everything()
            there = live is not None or tools.transcriber_binding() is not None
            # Somebody who speaks over the pictures is what a film is cut to: listened to unasked where that can be done.
            queue = [*job.to_hear(), *(spoken if there or wanted else ()), *(with_sound if wanted else ())]
            queue = [name for name in dict.fromkeys(queue) if name in hearable and name not in said]
            if before != (now := (len(said), len(said) < len(hearable) and (there or self.setup is not None))):
                before = now
                job.heard(said, now[1])
            if not queue:
                over.wait(0.5)
                continue
            if not there:
                # Nothing on this computer hears it yet.
                self._set_up(tools, tools.prepare_local_speech, wait=over)
                if tools.transcriber_binding() is None:
                    return job.heard(said, False)
            live = live or listener(self.of.data_root, self.of.requirements, over)
            if live is None:
                return job.heard(said, False)
            own[queue[0]] = self._hear(live, job, queue[0])

    def _hear(self, live, job, name):
        """What is said in a clip, kept with the footage: it is not listened to again."""
        from . import source_cards

        where = self.folder / "heard" / name
        said = live(job.clips.get(name) or job.sounds[name], where) or []
        cards = source_cards.folder(self.projects, self.project_id)
        kept = where / f"heard.speech-{source_cards.AUTO}.json"
        if kept.is_file() and not cards.is_symlink():
            cards.mkdir(mode=0o700, exist_ok=True)
            atomic_json(cards / f"{source_cards.name(*(self.clip_ids.get(name) or self.sound_ids[name]))}.speech-{source_cards.AUTO}.json", json.loads(kept.read_text(encoding="utf-8")))
        return said

    def _set_up(self, tools, start, wait=None):
        """wait: what ends the waiting for it; without it nobody waits."""
        try:
            job = start().payload["job"]
            while wait and job["state"] == "running" and not wait.wait(0.5):
                job = tools._evidence_job(job["job_id"])
        except Exception as error:  # noqa: BLE001 - the film is made without it
            errorlog.note("a local model for one film", error)

    def _tools(self):
        from .workbench import tools_for

        tools = tools_for(self.repository, *self.key)
        tools.transcriber_binding = lambda: None
        self.setup = None
        if self.of.data_root is not None:
            from clipen.analysis.setup import ASRSetupManager

            self.setup = ASRSetupManager(Path(self.of.data_root), Path(self.of.requirements))
            tools.local_data_root = Path(self.of.data_root)
            tools.transcriber_binding, tools.asr_setup_manager = self.setup.runtime_binding, self.setup
        return tools

    # Songs

    def _songs(self):
        """{name: file} of the songs there are: the one the person chose, or those of the project."""
        choice = self.intent.get("music_choice") or {}
        if choice.get("mode") == "none":
            return {}
        store = AgentAudioStore(self.projects, self.project_id)
        records = [r for r in store.records() if r["asset"]["role"] == "music"]
        if choice.get("mode") == "user":
            records = [r for r in records if r["asset"]["asset_id"] == choice["asset_id"]]
        used = set(self._used_songs())
        # A change keeps the song the film has; beyond that the newest ones are enough to choose from.
        some = [r for r in records if r["asset"]["asset_id"] in used]
        some += [r for r in reversed(records) if r not in some][: _OWN_SONGS - len(some)]
        songs = self._named(some)
        if choice.get("mode") != "user":
            # Songs that lie beside the clips are the person's own as well, and need not be chosen first.
            for name, one in self.heard.items():
                if one.seems == "music" and name not in songs and len(songs) < _OWN_SONGS:
                    songs[name] = Path(one.path)
        return songs

    def _named(self, records):
        # A song that was taken from beside the clips keeps the name it has there.
        there = {version: name for name, (version, _) in self.sound_ids.items()}
        own = {r["asset"]["asset_id"]: name for r in records if (name := there.get((r["asset"].get("provenance") or {}).get("version_id")))}
        names = self._names({r["asset"]["asset_id"]: r["asset"]["name"] for r in records}, own=own)
        self.song_ids |= {name: asset_id for asset_id, name in names.items()}
        songs = {names[r["asset"]["asset_id"]]: Path(r["reference"]["canonical_path"]) / r["asset"]["relative_path"] for r in records}
        return {name: path for name, path in songs.items() if path.is_file()}

    def _names(self, called, taken=(), own=None):
        """{id: a name that stays the same from one change to the next}, for songs and sounds. called: {id: what its file is called}.
        own: {id: its name} of those that have one."""
        kept = self.folder / "song-names.json"
        before = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {}
        names = {}
        for one, shown in called.items():
            if (name := (own or {}).get(one) or before.get(one)) is None:
                plain = re.sub(r"""["'<>&\\]+""", " ", Path(shown).stem if shown.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff")) else shown)
                plain = " ".join(plain.split())[:60] or "song"
                name, n = plain, 1
                while name in before.values() or name in taken:
                    n += 1
                    name = f"{plain} {n}"
            names[one] = before[one] = name
        atomic_json(kept, before)
        return names

    def _used_songs(self):
        from .production_requirements import production_contents

        timeline = self.repository.current_revision(*self.key).timeline
        return [m["asset_id"] for m in production_contents(self.projects, self.project_id, timeline)["music"]]

    def _look_for_songs(self, wish):
        """Beside everything else: an AI looks on the web, Clipen reads the pages and fetches what may be used."""
        found, why = {}, "no usable song"
        began = time.monotonic()
        try:
            songs, usage = self._hunt(wish)
            found = self._named(songs)
            self.told["song_search_usage"] = usage
        except Exception as error:  # noqa: BLE001 - the film is made without a song then, and says so
            why = getattr(error, "message", None) or type(error).__name__
            if not self.cancel.is_set() and not isinstance(error, ProjectError):
                errorlog.note("songs for one film", error)
        self.told["seconds"]["songs"] = round(time.monotonic() - began)
        if self.cancel.is_set():
            return
        self.note("music_search_ended", {"seconds": round(time.monotonic() - began), "found": len(found)})
        self.brought = (found, why)

    def _hunt(self, wish):
        from clipen.finishing.catalog import PublicMusicCatalog
        from clipen.music_vocabulary import tags_in

        from .music_hunt import hunt, nothing_fetched, nothing_found
        from .music_scout import MusicScout

        catalog, store = PublicMusicCatalog(), AgentAudioStore(self.projects, self.project_id)
        scout = MusicScout(lambda: self.of.adapter_factory(self.of.attempt_root), self.of.name, liveness.beside(self.run_id, "songs"))
        songs, notes = hunt(catalog, scout, wish, tags_in(wish), self.cancel, seconds=self.intent.get("target_duration_seconds"))
        if not songs:
            raise nothing_found(notes)
        assets, reference, _, _ = catalog.acquire(songs, store.directory / ("search-" + secrets.token_hex(12)), self.cancel, words=wish)
        if not assets:
            raise nothing_fetched()
        store.add(assets, reference)
        ids = {a["asset_id"] for a in assets}
        return [r for r in store.records() if r["asset"]["asset_id"] in ids][:_SHOWN_SONGS], notes["usage"]

    def _about(self, names):
        """A line about each song for the AI: what its page says and nobody has heard."""
        assets = {a["asset_id"]: a for a in AgentAudioStore(self.projects, self.project_id).public_assets()}
        told = {}
        for name in names:
            asset = assets.get(self.song_ids[name], {})
            made = asset.get("provenance") or {}
            told[name] = "; ".join(
                filter(None, [made.get("creator") and f"by {made['creator']}", asset.get("tags") and "described as " + ", ".join(asset["tags"][:10]), "nobody has listened to it"])
            )
        return told

    # The conversation

    def _asked(self):
        intent = self.intent
        settled = {}
        if "target_duration_seconds" in intent:
            settled["length_seconds"] = intent["target_duration_seconds"]
        if intent.get("captions"):
            settled["captions"] = "none, though what is said may be heard" if intent["captions"] == "none" else "of what is said"
        if (intent.get("music_choice") or {}).get("mode") == "none":
            settled["music"] = "none"
        elif (intent.get("music_choice") or {}).get("mode") == "user":
            settled["music"] = "the song they chose"
        if intent.get("brief_overruled"):
            settled["where_the_request_says_otherwise"] = "what stands here was settled with them afterwards and holds"
        return settled | own_brand.told(self.projects, self.project_id)

    def _change(self, names):
        """What the person asks for, with the shots by the names the film gives them."""
        if not self.request:
            return None
        value = {k: self.request[k] for k in ("instruction", "references", "scope", "known_places", "left_last_time", "draw_again") if self.request.get(k)}
        if arrived := self.request.get("new_sources"):
            ids = {version: name for name, (version, _) in self.clip_ids.items()}
            value["new_clips"] = [ids[s["version_id"]] for s in arrived if s["version_id"] in ids and s["kind"] in ("video", "image")]
            files = {version: name for name, (version, _) in self.sound_ids.items()}
            if sounds_ := list(dict.fromkeys(files[s["version_id"]] for s in arrived if s["version_id"] in files)):
                value["new_sounds"] = sounds_
        if hand := self.by_hand:
            value |= by_hand.told_an_ai(hand)
        if again := value.get("draw_again"):
            value["draw_again"] = {**again, "how": "of these nothing is to be seen in the film. Draw each anew under its own name, in the look of the rest; they are all there afterwards. One you cannot draw stays as it is and is said in missing. Everything else stays exactly as it is"}
        elif lost := not_drawn(self.projects, self.project_id, self.repository.current_revision(*self.key).timeline):
            value["nothing_is_seen_of"] = lost
        if own := getattr(self, "cover_told", None):
            value["cover"] = own
        if value.get("scope"):
            value["only_there"] = "outside scope the whole film stays exactly as it is: the other shots and their order, the music, what is laid over it, the captions, its size and shared style. Inside, shots may be longer, shorter, gone, new or several"
        text = json.dumps(value, ensure_ascii=False)
        for item_id, name in sorted(names.items(), key=lambda pair: -len(pair[0])):
            text = text.replace(f'"{item_id}"', json.dumps(name, ensure_ascii=False))
        return json.loads(text)

    def _to_draw_again(self):
        """What the person asked to have drawn because nothing of it is to be seen: it is there after the round too."""
        return ((self.request or {}).get("draw_again") or {}).get("names") or ()

    def _earlier(self):
        """What was asked of this film before and what came of it (asked_before.py); a film without it is changed all the same."""
        from . import asked_before

        if not self.request:
            return None
        try:
            with self.projects.connect(self.project_id) as db:
                return asked_before.told(db, self.run_id, self.repository.get(*self.key).current_revision_id, self.request)
        except Exception as error:  # noqa: BLE001 - it is only background
            errorlog.note("what was asked of a film before", error)
            return None

    def _skills(self):
        """The template and the Skills the person chose, whole; Clipen's own craft is in the film's Skill already."""
        skill, told = self.session["skill"], []
        for entry in skill.get("skill_chain") or []:
            if entry["skill_id"] == "clipen-basic":
                continue
            folder = entry["resource"].rsplit("/", 1)[0] + "/"
            texts = [skill["resources"].get(entry["resource"], "")]
            texts += [v for k, v in sorted(skill["resources"].items()) if k.startswith(folder) and k.endswith(".md") and k != entry["resource"]]
            told.append((entry.get("name") or (skill.get("template") or {}).get("name") or entry["skill_id"], "\n\n".join(texts)[:40_000]))
        return told

    def _work(self):
        on_disk.folder(self.folder, mode=0o700)
        with self.timed("opening"):
            clips = self._clips()
        base = self.repository.current_revision(*self.key)
        made = self._film_of(base.timeline)
        self.by_hand, self.watched = (made or {}).get("by_hand") or [], made
        self.shown = [one["name"] for one in (made or {}).get("shots") or ()]
        self.cover_told = None
        this = _round_of(base.revision_id, self.request)
        begun = self.folder / "round.json"
        going_on = begun.is_file() and json.loads(begun.read_text(encoding="utf-8")) == this
        if going_on and (done := json.loads(Job(self.folder).read("asked.json") or "null")) and Job(self.folder).read("good.html"):
            # The AI was through and only the making was cut off: nothing is asked of it again.
            self.handed = done
            self.since = self._since_start(on) if (on := self._carried_on()) else 0.0
            self._songs()
            return self._make(Job(self.folder), base)
        self.since = 0.0 if going_on and not (on := self._carried_on()) else self._since_start(on if going_on else this["request"])
        threading.Thread(target=self._along, args=(self._quota_before,), daemon=True).start()
        if (self.folder / "job.json").is_file():
            Job(self.folder).afresh(keep_film=going_on or bool(self.request and made))
        if not going_on:
            (self.folder / "before.html").unlink(missing_ok=True)
        if made and self.request and not going_on:
            # The film the person is looking at, which need not be the one made last. What was in it is known to the end.
            here = shown_of(self.projects, self.project_id, made) or {}
            text = as_shown.cleaned(made["html"].read_text(encoding="utf-8"), here.get("idle", ()), here.get("out", ()))
            text, self.cover_told = or_else((text, None), self._cover_so_far, made, text)
            for name in ("before.html", "film.html", "good.html"):
                on_disk.write(self.folder / name, text)
            self._steadied_before(made, text)
        atomic_json(begun, this)
        songs = self._songs()
        looking = None
        if wish := self._song_wanted(songs):
            self.note("music_search_started")
            looking = threading.Thread(target=self._look_for_songs, args=(wish,), daemon=True)
            looking.start()
        self.looking = looking
        tools = self._tools()
        try:
            job = self._measure(clips, songs, made)
            if looking is not None:
                job.wait_for_songs()
            self._ask(job, looking, tools, base)
            self._make(job, base)
        finally:
            tools.close_production()
            if self.setup:
                self.setup.close()

    @staticmethod
    def _cover_so_far(made, text):
        """The film's document with the cover it has by now, and what of that the person chose."""
        state = cover.read(made["html"].with_suffix(".cover.json"))
        return cover.into(text, state), cover.told_of(state)

    def _follow_the_cover(self, film, target, bare, by_hand):
        """The cover goes with the film into its next version (cover.py)."""
        now = self._film_of(self.repository.current_revision(*self.key).timeline)
        # By hand the document is the one it was; an AI was given one with the cover the film had.
        given = now["html"] if by_hand is not None and now else self.folder / "before.html"
        given = elements.read(given.read_text(encoding="utf-8")).cover if given.is_file() else None
        asked = self.request.get("created_at") if by_hand is None and self.request and _read_dict(self.folder / "handed.json").get("cover_asked") else None
        state, gone = cover.follow(cover.read(now["html"].with_suffix(".cover.json")) if now else {}, film, given, asked, cover.photos(self.folder), bare is not None)
        atomic_json(target, state)
        self.told["cover_gone"] = gone

    def _steadied_before(self, made, text=None):
        """The shots of the film that keep the steadying they were made with, for as long as nobody changes them (making.steadied_as).
        text: its document as it is gone on with: a steadying that did nothing and is no more in it may be asked for anew."""
        from clipen.onefilm.making import steadied_as

        kept_ = self.folder / "steadied-before.json"
        known = _read_list(kept_)
        shots = elements.read(text or made["html"].read_text(encoding="utf-8")).shots
        cameras = [steadied_as(s) for s in shots if s.said.get("camera")]
        atomic_json(kept_, list(dict.fromkeys([*known, *(made.get("steadied_before", []) if made.get("steadying") else cameras)])))
        kept_ = self.folder / "untrembled.json"
        atomic_json(kept_, list(dict.fromkeys([*_read_list(kept_), *(made.get("untrembled", []) if made.get("steadying") == as_shown.NOW else cameras)])))

    def _since_start(self, asked):
        """asked: when a change was asked for; a new film was asked for when its run was made."""
        from datetime import datetime, timezone

        pressed = asked or self.repository.get(*self.key).created_at
        return max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(pressed)).total_seconds() - (time.monotonic() - self.began))

    def _carried_on(self):
        """When the person had it go on, or None where that is not known."""
        with self.projects.connect(self.project_id) as db:
            row = db.execute("SELECT created_at FROM edit_agent_events WHERE run_id=? AND event_type='run_resumed' ORDER BY sequence DESC LIMIT 1", (self.run_id,)).fetchone()
        return row and row["created_at"]

    def _quota_before(self):
        from clipen.controller.server import provider_account

        self.told["quota_before"] = provider_account(self.of.provider_id, self.of.attempt_root)().get("quota")

    def _quota_settled(self, over, model):
        """What the round took is all in the plan's figures only a while after the AI ended (round_cost.py): they are read once more
        then, unless the next round has begun, which would be counted with it."""
        from clipen.controller.server import provider_account

        read, of = None, lambda name: round_cost.pool(self.of.provider_id, name)
        settled = time.time() + over - time.monotonic() + round_cost.SETTLES
        for again in range(3):
            time.sleep(max(0.0, settled + again * round_cost.SETTLES / 2 - time.time()))
            if self.repository.get(*self.key).state in {"queued", "running"}:
                break
            account = provider_account(self.of.provider_id, self.of.attempt_root)()
            quota = account.get("quota") or {}
            # Its program may still tell what it was told while the AI worked, and another model may have been chosen since.
            if round_cost.windows(quota) and (quota.get("observed_at") or settled) >= int(settled) and of((account.get("model") or {}).get("id")) == of(model):
                read = quota
                break
        self.note(round_cost.SETTLED, {"attempt": self.attempt, "quota": read})

    def _song_wanted(self, songs):
        """What to look for on the web, or None: a new film without a song gets one unless the person wants none; a change
        only when it speaks of the music."""
        from .request_settings import _refuses, speaks_of

        brief, said = self.intent["brief"], (self.request or {}).get("instruction", "")
        if (self.intent.get("music_choice") or {}).get("mode") in ("none", "user") or _refuses(said or brief, "music"):
            return None
        if self.request:
            return f"{brief}\n{said}" if speaks_of(said, "music") else None
        return None if songs else brief

    def _measure(self, clips, songs, made):
        """The footage is measured beside the AI, which is shown what there is of it: most was measured when it came."""
        from .aspect import aspect_of, canvas

        timeline = self.repository.current_revision(*self.key).timeline
        size = canvas(self.intent.get("aspect_ratio") or aspect_of(timeline.width, timeline.height), HD)
        names = {i["item_id"]: i["name"] for i in made["shots"]} if made else {}
        from . import source_cards

        cards = source_cards.folder(self.projects, self.project_id)
        base = None if cards.is_symlink() else lambda source: cards / source_cards.name(*self.clip_ids[source.name])
        job = Job.begin(
            self.folder, clips, songs, self.intent["brief"], size=size, fps=RATE, language=self.intent.get("language", "zh-TW"),
            data_root=self.of.data_root, base=base, cancel=self.cancel, settled=self._asked(), change=self._change(names), earlier=self._earlier(), sounds=self.heard, spoken=self.intent.get("caption_language") == "spoken", wait=False,
        )  # fmt: skip

        def until_measured():
            with self.timed("measured"):
                job.measuring.join()

        threading.Thread(target=self._along, args=(until_measured,), daemon=True).start()
        return job

    @contextmanager
    def _step(self, name):
        """Something Clipen does by itself, shown among the steps like a call of the AI's."""
        self.repository.consume_tool_call(*self.key, name, counted=False)
        yield
        self.note("tool_completed", {"tool": name})

    def _ask(self, job, looking, tools, base):
        from clipen.providers.errors import ProviderStoppedEarly

        over = threading.Event()
        before = self._footage_now(job)
        beside = threading.Thread(target=self._beside, args=(job, looking, tools, over, base), daemon=True)
        beside.start()
        listening = threading.Thread(target=self._along, args=(self._listen, job, tools, over), daemon=True)
        listening.start()
        try:
            self.adapter = self.of.adapter_factory(self.of.attempt_root)
            # Said while it goes on (production_progress.py) and once more with the film.
            self.told["footage_guard"] = footage_guard.holds(self.of.provider_id)
            self.reached("ai_began")
            self.note("ai_called")
            with self.timed("asked"):
                told = turn.ask(job, self.adapter, self.cancel, self._skills(), second=not self.request, run_id=self.run_id, kept=self.session["skill"]["resources"])
        finally:
            self.ai_over = time.monotonic()
            over.set()
            beside.join(20)
            listening.join(20)
            self._count(job)
            self.told["footage_same"] = self._footage_now(job) == before
        self.told["missing"] = len(told.get("missing") or ())
        self.told |= {k: told[k] for k in ("second_look", "out_of_time", "not_handed_over", "left", "front") if told.get(k)}
        if not job.read("good.html"):
            raise ProviderStoppedEarly(f"{self.of.name} stopped before there was a film")
        self.reached("ai_done")
        self.handed = told

    @staticmethod
    def _footage_now(job):
        """How long every file of the footage is and when it was changed."""
        found = {}
        for clip in job.clips.values():
            try:
                info = os.stat(clip.file)
                found[str(clip.file)] = (info.st_size, info.st_mtime_ns)
            except OSError:
                found[str(clip.file)] = None
        return found

    def _count(self, job):
        """What it took, also when it was cut off: the AI's own time, the tools', the tokens."""
        calls = json.loads(job.read("used.json") or "[]")
        in_tools = sum(c["seconds"] for c in calls)
        asked = json.loads(job.read("asked.json") or "{}")
        signs = json.loads(job.read("signals.json") or "{}")
        ran = self.told["seconds"].get("asked", 0)
        # What Clipen gets ready before the AI's program is there, and puts away after it, is not the AI's time.
        if "ran_from" in signs and (at := self.since + time.monotonic() - self.began - time.time() + signs["ran_from"]) >= self.told["at"].get("ai_began", at) - 0.1:
            self.told["at"]["ai_began"], ran = round(at, 1), signs["ran_for"]
        self.told |= {
            "calls": len(calls),
            "calls_that_showed_pictures": sum(bool(c.get("pictures")) for c in calls),
            "ai_waited_for_tools": round(in_tools, 1),
            "waited_by_tool": {t: round(sum(c["seconds"] for c in calls if c["tool"] == t)) for t in dict.fromkeys(c["tool"] for c in calls)},
            "ai_alone": round(max(0, ran - in_tools), 1),
            # Of a round that was cut off, what its messages took until then.
            "usage": asked.get("usage") or signs.get("usage"),
            "signs": signs,
            "refused": sum("wrong" in c for c in calls),
            "measured": job.measured or job.read_on(),
            "reckoned": _counted(lambda: {**reckoning.tally(calls), **reckoning.changes(_rows(job.read("calls.jsonl")))}),
            "in_the_background": job.read("ahead.txt").splitlines()[-12:],
        }
        self.told |= self._model()

    def _model(self):
        """The model and effort that ran, as its account says them; nothing is asked of a model."""
        from clipen.controller.server import provider_account
        from clipen.providers.antigravity import named_effort

        try:
            account = provider_account(self.of.provider_id, self.of.attempt_root)()
            told, asked = account.get("model") or {}, getattr(self.adapter, "asked", None) or {}
            # What the AI's program was started with, whatever was chosen since; where it was given nothing, it went by
            # its own settings, as its account tells them.
            model = asked.get("model") or told.get("id")
            effort = asked.get("effort") or named_effort(model) or (told.get("effort") if model == told.get("id") else None)
            # `opus` is the newest of its family: which one made this film is what the record is asked about later.
            ran = getattr(self.adapter, "ran", None)
            return {"model": model or ran, "ran": ran, "effort": effort or "the AI's own setting", "quota_after": account.get("quota")}
        except Exception:  # noqa: BLE001 - a film does not wait for its bookkeeping
            return {"model": None}

    def _beside(self, job, looking, tools, over, base):
        """While the AI works: its calls are shown, the songs are brought when they are there, and a model it turned out
        to need is set up."""
        from clipen import trouble

        calls, read, begun, shown, showing, written = self.folder / "calls.jsonl", 0, False, 0, None, 0.0
        while True:
            last = over.is_set()
            if trouble.of_the_disk(self.projects.root) == "disk_full":
                self.full_at = time.monotonic()
            try:
                if calls.is_file():
                    with open(calls, "rb") as file:
                        file.seek(read)
                        fresh = file.read()
                    fresh = fresh[: fresh.rfind(b"\n") + 1]
                    read += len(fresh)
                    for line in fresh.splitlines():
                        self._show(json.loads(line))
                if not last and time.monotonic() - written > 10 and (signs := liveness.told(self.run_id)):
                    # For a problem report made while it works.
                    written = time.monotonic()
                    job.keep("signals.json", json.dumps({**signs, "asked": getattr(self.adapter, "asked", None)}, ensure_ascii=False))
                if looking is not None and not looking.is_alive():
                    looking = None
                    found, why = getattr(self, "brought", ({}, "it was called off"))
                    job.bring_songs(found, why, self._about(found))
                if not self.request and (showing is None or not showing.is_alive()):
                    # Shown as soon as there is something, and again once it has grown well beyond that.
                    shots = len(re.findall(r"<shot\b", job.read("cut.html")))
                    if shots > 1.3 * shown:
                        shown = shots
                        showing = threading.Thread(target=self._along, args=(self._first_cut, job, base), daemon=True)
                        showing.start()
                if not begun and self.of.data_root and job.read("wants-cutout"):
                    begun = True
                    self._set_up(tools, tools.prepare_local_cutout)
            except Exception as error:  # noqa: BLE001 - the film goes on; what was missed is only not shown
                errorlog.note("beside one film", error)
            if last:
                return
            over.wait(0.4)

    @staticmethod
    def _along(work, *what):
        """Something that goes on beside a film never stops it."""
        try:
            work(*what)
        except Exception as error:  # noqa: BLE001 - the film goes on without it
            errorlog.note("beside one film", error)

    def _show(self, row):
        if row["is"] in ("at", "made"):
            self.note("ai_at", self._in_the_film_shown(row))
        elif row["is"] == "called":
            self.repository.consume_tool_call(*self.key, row["tool"])
        elif row["is"] == "broke":
            errorlog.passed_on("in the program with a film's tools", row["error"], row["code"], row["places"], row["text"])
        else:
            wrong = {"error_code": "tool_failed" if row.get("broke") else "cannot_be_made", "message": row["wrong"]} if "wrong" in row else {}
            self.note("tool_failed" if wrong else "tool_completed", {"tool": row["tool"], **wrong})

    def _in_the_film_shown(self, row):
        """What the AI is at, with where that is in the film the person has before them (here: the number of its shot there, or None),
        and the footage by its file."""
        shown = {name: n for n, name in enumerate(self.shown, 1)}
        row = {k: v for k, v in row.items()}
        if "edits" in row:
            row["edits"] = [{**one, "here": shown.get(one["shot"])} for one in row["edits"]][:80]
        if "looks" in row:
            row["looks"] = [{**one, "here": [shown[s] for s in one["shots"] if s in shown], "version_id": (self.clip_ids.get(one["clip"]) or [None])[0]} for one in row["looks"]]
        if "shot" in row:
            row["here"] = shown.get(row["shot"])
        return row

    # The film as a version

    def _films(self):
        folder = self.projects.added_footage_folder(self.project_id) / FILMS
        folder.mkdir(mode=0o700, exist_ok=True)
        return folder

    def _film_of(self, timeline):
        """What is known of the film a version shows, or None: {"version_id", "html", "shots", "songs"}."""
        return known_of(self.projects, self.project_id, timeline)

    def _kept_out(self, job):
        """An AI that only ever changed what the person wants left alone made nothing: their film stays the one they have, and it is said so."""
        before, now = job.read("before.html"), job.read("good.html")
        if not job.read("refused-outside") or not before or within.outside(elements.read(before), elements.read(now), ()):
            return
        for name in ("asked.json", "round.json"):  # There is nothing to go on with.
            (self.folder / name).unlink(missing_ok=True)
        raise ProjectError(OUTSIDE, "AI 要改的都在指定範圍外面，沒有收。影片還是原來的。", status_code=409)

    def _make(self, job, base):
        self._kept_out(job)
        try:
            self._finish(job, base)
        except NotDrawn:
            # Making it once more would end the same way; whoever wrote it has to look at it.
            if not self.cancel.is_set():
                (self.folder / "asked.json").unlink(missing_ok=True)
            raise

    def _finish(self, job, base):
        # Songs that came while the AI worked are the job's from here on.
        job.come()
        self._keep_what_was_moved(job)
        name = f"film-{secrets.token_hex(8)}"
        part = self.folder / f"{name}.mp4"
        meanwhile = threading.Thread(target=self._along, args=(self._as_it_comes, job, base), daemon=True)
        meanwhile.start()
        listening = threading.Thread(target=self._along, args=(self._left_out, job), daemon=True)
        listening.start()
        with self.timed("rendered"), self._step("make_film"), self._doing("make") as done_so_far:
            done = turn.finish(job, part, self.cancel, done_so_far)
        if self.cancel.is_set():
            part.unlink(missing_ok=True)
            raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
        self.told["render_took"] = done["took"]
        self._as_shown(job, done)
        said = self.handed.get("says") or tr("這一版做好了，但 AI 沒有留下說明就停了。", "The film is made, but the AI stopped without an account of it.")
        film = job.maker().read(job.read("good.html"))
        # The numbers the timeline gives them.
        self.told["made_of"] = {"seconds": round(film.seconds, 1), "shots": len(film.shots), **_counted(lambda: reckoning.made_of(film))}
        self.told["lacking"] = [n for n, s in enumerate(film.shots, 1) if s.name in (done.get("bare") or ())]
        self.told["sound_lacks"] = bool(done.get("quiet"))
        self.told["changed"] = self._became_different(film)
        with self.putting:
            self.whole = True
            listening.join(20)
            revision, used = self._put(film, part, job.read("good.html"), base, said, lacking=done.get("bare") or ())
        self.repository.finish(*self.key, said, expected_revision_id=revision.revision_id, report=self._report(said, used))
        self.reached("all_made")
        # The footage's frames are many and quickly taken out again; the shots that were made stay for the next change.
        shutil.rmtree(self.folder / "frames", ignore_errors=True)
        # Whether it was gone on with is known by the version it began from; this one is over.
        (self.folder / "round.json").unlink(missing_ok=True)
        self._end(message=said)
        self._preview()

    def _as_shown(self, job, done):
        """What was made says what is in it: what the AI took out and left an empty tag of, and a steadying that did nothing, are in its
        document no more (as_shown.py). What could not be drawn stays, to be seen to."""
        try:
            text = as_shown.cleaned(job.read("good.html"), done["idle"])
            # Found out by now, if it was not yet when the round began.
            hollow = (shown_of(self.projects, self.project_id, self.watched) or {}).get("out", ()) if self.request and self.watched else ()
            out = as_shown.meant_to_go(text, done["unseen"], done["trouble"], self.handed, self._to_draw_again(), job.read("before.html") if self.request else "", hollow)
            self.told["gone"] = [*(self.told.get("gone") or ()), *(name for _, name, _ in out)]
            self.undrawn = as_shown.undrawn(done["unseen"], done["trouble"], out)
            self.told["undrawn"] = list(dict.fromkeys(name for _, name, *_ in self.undrawn))
            job.keep("good.html", as_shown.cleaned(text, out=out))
        except (Unclear, OSError) as error:
            errorlog.note("what of a film is not to be seen in it", error)

    def _left_out(self, job):
        """What is said in the film and stands in no caption, told with it: how much, when and why, never what."""
        from clipen.onefilm import captions, voices

        # This one was begun before anybody had listened.
        job = Job(self.folder)
        film = job.maker().read(job.read("good.html"))
        self.told["film_seconds"] = round(film.seconds, 1)
        self.unsaid = voices.places(film, job.book, {**job.clips, **job.sounds})
        if film.captions or self.unsaid:
            self.told["captions"] = {"language": self._told_language(film, job), "shown": len(captions.spoken(film, job.book)[0]), "left": [[one["at"], one["to"], one["why"]] for one in self.unsaid]}

    @staticmethod
    def _told_language(film, job):
        """Which language its captions are in and how many lines there are in the other one, for the account of it; None where one is all there is."""
        from clipen.onefilm import tongues

        if (state := tongues.state(film, job)) is None:
            return None
        return {"shown": state["shown"], "request": state["language"], "said": len(film.captions["says"]), "not_yet": len(tongues.missing(film, job))}

    def put_by_hand(self, film, file, html, base, said, by_hand, lacking=()):
        """The film with something moved in it by the person: by_hand says what, for whoever changes it next."""
        return self._put(film, file, html, base, said, by_hand=by_hand, lacking=lacking)[0]

    def _keep_what_was_moved(self, job):
        """Whoever changed the film may have stopped without handing it over: what the person had moved by hand is back in its
        place all the same, and what is gone is said."""
        if not (before := job.read("before.html")) or not self.request:
            return
        text, _, gone, _ = kept.mended(before, job.read("good.html"), job.maker().read)
        job.keep("good.html", self._words_as_said(text, before))
        self.told["gone"] = [name for _, name in [*gone, *kept.sounds_gone(elements.read(before), elements.read(text))]]

    def _words_as_said(self, text, before):
        """Words the person had changed by hand and that say again what they said before that are as the person put them;
        whatever else an AI was asked to make of them stands. Another thing that says the same is not theirs and stays."""
        every = lambda film: kept._all(elements.read(film))
        says = lambda film, was: [l for _, l in every(film) if was in (letters.fields(l.html) or ())]
        stand = every(text)
        names = {l.name for _, l in stand}
        by = {}
        for hand in self.by_hand:
            words = (hand.get("style") or {}).get("words") or {}
            for was, now in words.items():
                for _ in words:  # Changed once and then again: what counts is the last.
                    now = words.get(now, now)
                if now == was:
                    continue
                there = says(text, was)
                if own := {l.at for shot, l in stand if (shot, l.name) == (hand.get("shot"), hand["name"])}:
                    # Two things may bear one name, one in a shot and one over the film: where theirs still stands, the other is none of theirs.
                    there = [l for l in there if l.at in own]
                if hand["name"] in names or says(before, was):
                    there = [l for l in there if l.name == hand["name"]]
                    # What said it in the film as it was is another thing of that name, and none of theirs.
                    others = [(l.html, l.start, l.seconds) for l in says(before, was) if l.name == hand["name"]]
                    there = [l for l in there if (l.html, l.start, l.seconds) not in others] if len(there) > len(others) else []
                if len(there) == 1:
                    by.setdefault(there[0].at, {}).setdefault("words", {})[was] = now
        return paper.changed(text, by) if by else text

    def _put(self, film, file, html, base, said, size=None, by_hand=None, bare=None, lacking=()):
        """A file of the film becomes a version of it. size: of the file, where it is not the film's. bare: the shots that show only
        their footage in it yet. lacking: those that do so because what is drawn in them could not be made."""
        os.replace(file, target := self._films() / file.name)
        row = self._register(target)
        used = [s for m in film.music if (s := self._used(m, film)) is not None]
        shots = [{"item_id": f"{file.stem}-{n:03d}", "name": s.name, "is": f"{s.said.get('clip')}@{float(s.said.get('from') or 0):.0f}{'' if bare and s.name in bare else '+'}"} for n, s in enumerate(film.shots, 1)]
        atomic_json(self._films() / f"{row['version_id']}.json", {"version_id": row["version_id"], "shots": shots, "songs": used, "spoken": self._spoken(film), "sound": SOUND, **({"sounds": self._lengths(film)} if film.sounds or film.music else {}), **({"pictures": shown} if (shown := self._pictures(film)) else {}), **self._handed_over(), **self._steadying(film), **({"lacking": list(lacking)} if lacking else {}), **({"changed": changed} if bare is None and by_hand is None and (changed := self.told.get("changed")) is not None else {}), **({"bare": bare} if bare is not None else {}), **({"by_hand": hand} if (hand := by_hand or self._still_by_hand(film, base)) else {})})
        on_disk.write(self._films() / f"{row['version_id']}.html", kept.named(html, elements.read))
        if bare is None and by_hand is None and (unsaid := getattr(self, "unsaid", None)) is not None:
            atomic_json(self._films() / f"{row['version_id']}.unsaid.json", unsaid)
        if by_hand is not None and (known := self._film_of(base.timeline)) and (left := known["html"].with_suffix(".unsaid.json")).is_file():
            # Nothing is heard anew: what is said in a shot goes where the shot goes, and the words they wrote stand there now.
            from clipen.onefilm.captions import _not_there

            old, there = ({s.name: s.at for s in one.shots} for one in (Job(self.folder).maker().read(known["html"].read_text(encoding="utf-8")), film))
            by = lambda one: there[one["shot"]] - old.get(one["shot"], there[one["shot"]])
            rows = [{**one, "at": round(one["at"] + by(one), 2), "to": round(one["to"] + by(one), 2)} for one in _read_list(left) if one["shot"] in there]
            atomic_json(self._films() / f"{row['version_id']}.unsaid.json", _not_there(film, rows))
        shown = self._films() / f"{row['version_id']}.html"
        if bare is None and by_hand is None:
            as_shown.keep(shown, {"out": [], "idle": [], "undrawn": getattr(self, "undrawn", [])})
        if by_hand is not None and (known := self._film_of(base.timeline)) and "undrawn" in (was := shown_of(self.projects, self.project_id, known) or {}):
            # What was made once more may be there to be seen now.
            was = as_shown.followed(was, known["html"].read_text(encoding="utf-8"), shown.read_text(encoding="utf-8"))
            as_shown.keep(shown, {**was, "undrawn": [one for one in was["undrawn"] if one[0] not in (known.get("lacking") or ())]})
        timeline = self._timeline(base.timeline, film, shots, row, size or (film.width, film.height))
        more = {"allow_user_edit": True, "expected_revision_id": base.revision_id} if by_hand is not None else {}
        with cover.held():
            or_else(None, self._follow_the_cover, film, self._films() / f"{row['version_id']}.cover.json", bare, by_hand)
            return self.repository.save_revision(*self.key, timeline, said[:4000], whole=True, **more)[0], used

    def _lengths(self, film):
        """{file: its seconds} of the sounds and the songs in a film: how long each is there, and may be, is told from it."""
        there = Job(self.folder).sounds
        assets = {a["asset_id"]: a.get("duration_seconds") for a in AgentAudioStore(self.projects, self.project_id).public_assets()} if film.music else {}
        songs = {name: long for m in film.music if (long := assets.get(self.song_ids.get(name := m.get("song"))) or (there[name].seconds if name in there else None))}
        return songs | {one.file: there[one.file].seconds for one in film.sounds if one.file in there}

    def _pictures(self, film):
        """{clip: what its file is called} of the photos, logos and animations that layers show: the timeline calls them so."""
        clips = Job(self.folder).clips
        layers = [*(l for s in film.shots for l in s.layers), *film.over]
        shown = {clip for layer in layers if "<footage" in layer.html.lower() for clip, *_ in paper.footage_in(layer.html)}
        return {name: Path(clips[name].file).stem for name in sorted(shown) if name in clips and (clips[name].still or clips[name].origin or clips[name].clear)}

    def _handed_over(self):
        """How it was handed over, for whoever makes the same film again: layers that stand before somebody after all, and whether
        there was a cutout model when it was last looked at."""
        told = _read_dict(self.folder / "handed.json")
        return {"front": told.get("front") or [], "cutter": bool(told.get("cutter", True))} if told else {}

    def _became_different(self, film):
        """What is different from the film the AI was given (onefilm/plainly.py): read from the documents, not from what it says."""
        from clipen.onefilm import placing, plainly

        if not self.request:
            return None
        try:
            job = Job(self.folder)
            was, now = (self.folder / "before.html").read_text(encoding="utf-8"), job.read("good.html")
            before = elements.read(was)

            def box(which, layer):
                try:
                    return placing.stands(job.maker(), was if which is before else now, layer.at)
                except Exception as error:  # noqa: BLE001 - it is then not told where it stood
                    errorlog.note("where something moved by hand stands", error)
                    return None

            return plainly.of_the_person(plainly.compared(before, film), before, film, self.by_hand, box)
        except (OSError, ValueError, KeyError) as error:
            errorlog.note("what became different in a film", error)
            return None

    def _steadying(self, film):
        """Which way its shots are steadied, where that is told: a film without it was made the way it was before."""
        from clipen.onefilm.making import steadied_as

        try:
            maker = Job(self.folder).maker()
        except (OSError, ValueError, KeyError):
            return {}
        if maker.steadied_before is None:
            return {}
        still = lambda name: {name: left} if (left := [one for s in film.shots if (one := steadied_as(s)) in (getattr(maker, name) or ())]) else {}
        return {"steadying": 2 if maker.untrembled is None else as_shown.NOW, **still("steadied_before"), **still("untrembled")}

    def _still_by_hand(self, film, base):
        """What the person had moved in the film this one was made from, as far as it still stands there."""
        if (known := self._film_of(base.timeline)) is None or not known.get("by_hand"):
            return []
        same, _ = kept.pairs(elements.read(known["html"].read_text(encoding="utf-8")), film)
        now = {(shot, one.name): (there, one, two) for shot, one, there, two in same}
        found = []
        for hand in known["by_hand"]:
            if hand.get("sound"):
                if hand.get("gone") or hand.get("when") and any(s.name == hand["name"] for s in film.sounds) or any(s.name == hand["name"] and (s.gain == hand.get("gain", s.gain)) for s in film.sounds) or any(m.get("song") == hand["name"] for m in film.music):
                    found.append(hand)
                continue
            begins = lambda name: next(((s.at, s.seconds) for s in film.shots if s.name == name), (0.0, film.seconds))

            def frames(layer, shot):
                at, long = begins(shot)
                first, count = paper.frames_of(layer, at, long, film.fps)
                return round(first * RATE / film.fps), max(1, round(min(count, (at + long) * film.fps - first) * RATE / film.fps))

            if (left := by_hand.still(hand, film, now, frames)) is not None:
                found.append(left)
        return found

    def _spoken(self, film):
        """The captions as they stand in the film: [(from, to, words)]."""
        from clipen.onefilm import captions

        try:
            book = Job(self.folder).book
            return [(l.start, l.start + l.seconds, elements.words(l.html)) for l in captions.lines(film, book)[0]]
        except (OSError, ValueError, KeyError):
            return []

    def _first_cut(self, job, base):
        """The bare cut as the AI has set it down so far, to watch while it goes on."""
        from clipen.onefilm.rough import SHORT, rough

        began, text, maker = time.monotonic(), job.read("cut.html"), job.maker(self.cancel)
        film, file = maker.read(text), self.folder / f"rough-{secrets.token_hex(8)}.mp4"
        rough(maker, film, file)
        share = SHORT / min(film.width, film.height)
        self._show_so_far(film, file, text, base, [s.name for s in film.shots], tuple(round(v * share / 2) * 2 for v in (film.width, film.height)))
        self.reached("first_cut")
        if "first_cut" not in self.told["seconds"]:
            self.told["seconds"]["first_cut"] = round(time.monotonic() - self.began)
            self.told["seconds"]["first_cut_made_in"] = round(time.monotonic() - began)

    def _as_it_comes(self, job, base):
        """The film the AI handed over, to watch at once: the shots that are made as they will be in the end, and the others
        bare; again when many more of them are there, until all are."""
        from clipen.onefilm.rough import rough

        maker, ready = turn.last(job, self.cancel)
        places, shown = [path for path, _ in maker._places(ready)], 0
        while not self.whole and not self.cancel.is_set():
            made = [path if path.is_file() else None for path in places]
            there = sum(path is not None for path in made)
            first = "made_when_handed_over" not in self.told
            if first:
                self.told["made_when_handed_over"] = f"{there} of {len(made)}"
            if there == len(made):
                return
            if there and (first or there - shown >= (max(3, len(made) / 3) if shown else len(made) / 4)):
                file = self.folder / f"rough-{secrets.token_hex(8)}.mp4"
                rough(maker, ready.film, file, made)
                self._show_so_far(ready.film, file, job.read("good.html"), base, [s.name for s, path in zip(ready.film.shots, made) if path is None], more=True)
                self.reached("to_watch")
                shown = there
            self.cancel.wait(1)

    def _show_so_far(self, film, file, text, base, bare, size=None, more=False):
        from .production_preview import first_cut_preview

        with self.putting:
            if self.whole or self.cancel.is_set():
                file.unlink(missing_ok=True)
                return
            said = tr("還在製作：先看順序和長度。", "Still being made: the order and the lengths.")
            if more:
                said = tr("剪好了：算好的鏡頭已經是最後的樣子，其他的還是粗剪，算好就換上。", "The cut is done: shots that are made look as they will in the end; the others are bare until they are.")
            revision, _ = self._put(film, file, text, base, said, size, bare=bare)
            self.shown = [s.name for s in film.shots]
            # What goes on after a stop is known by the version it stood at.
            begun = self.folder / "round.json"
            atomic_json(begun, {**json.loads(begun.read_text(encoding="utf-8")), "revision_id": revision.revision_id})
            first_cut_preview(self.repository, *self.key)

    @contextmanager
    def _doing(self, step):
        """What Clipen does by itself just now and how far it is, for the page; the AI is not at work then."""

        began, first = time.monotonic(), None

        def told(done, of):
            nonlocal first
            passed = time.monotonic() - began
            if of and first is None:
                first = done, passed  # What was there before is no measure of how fast it goes.
            done_since, since = (done - first[0], passed - first[1]) if first else (0, 0)
            left = {"left_seconds": round(since * (of - done) / done_since)} if done_since > 0.05 * of and since > 3 else {}
            OWN_WORK[self.run_id] = {"step": step, "done": done, "of": of, "at": utc_now(), **left}

        told(0, 0)
        try:
            yield told
        finally:
            OWN_WORK.pop(self.run_id, None)

    def _preview(self):
        from .production_preview import render_preview
        from .workbench import tools_for

        try:
            tools = tools_for(self.repository, *self.key)
            render_preview(tools)
            for _, thread in list(getattr(tools, "_preview_jobs", {}).values()):
                thread.join(120)
        except Exception as error:  # noqa: BLE001 - opening the film makes its preview all the same
            errorlog.note("preview of one film", error)

    def _bring(self, name):
        """A song from beside the clips that is under the film goes among the project's music, as one the person chooses there does."""
        from .workbench import import_footage_music

        try:
            self.song_ids[name] = import_footage_music(self.repository, self.project_id, self.sound_ids[name][0])["asset_id"]
            kept = self.folder / "song-names.json"
            atomic_json(kept, {**_read_dict(kept), self.song_ids[name]: name})
        except (OSError, ProjectError) as error:
            errorlog.note("a song from the footage folder", error)
        return self.song_ids.get(name)

    def _used(self, said, film):
        name = said.get("song")
        asset_id = self.song_ids.get(name)
        if asset_id is None and name in self.sound_ids:
            asset_id = self._bring(name)
        if asset_id is None:
            return None
        at = float(said.get("at", 0))
        until = min(film.seconds, float(said.get("to", film.seconds)))
        return {"asset_id": asset_id, "start_seconds": at, "duration_seconds": max(0.0, until - at), "source_offset_seconds": float(said.get("from", 0)), "gain_db": float(said.get("gain", 0))}

    def _register(self, path):
        """The film as a source of its project: only this project's timelines name it, no footage check brings it up."""
        from clipen.media.discovery import DiscoveredAsset
        from clipen.media.models import AssetCandidate, AssetKind, InventoryRoot, ItemStatus, ProbeStatus
        from clipen.media.probe import FFprobeAdapter

        folder = self.projects.added_footage_folder(self.project_id)
        info, stat = folder.stat(), path.stat()
        root = InventoryRoot(DirectoryRole.ADDED, str(folder), info.st_dev, info.st_ino, utc_now())
        asset = DiscoveredAsset(DirectoryRole.ADDED, f"{FILMS}/{path.name}", AssetKind.VIDEO, stat.st_size, stat.st_mtime_ns)
        probed = FFprobeAdapter().probe(root, asset, self.cancel)
        one = AssetCandidate(
            asset.role, asset.relative_path, asset.kind, ItemStatus.USABLE, None, probed.size_bytes, probed.mtime_ns,
            probed.fingerprint, ProbeStatus.READY, probed.summary, probed.streams,
        )  # fmt: skip
        version, video = one.version_id(self.project_id), next(s for s in probed.streams if s.kind == "video")
        base = Fraction(video.details["time_base"])
        row = {
            "version_id": version, "display_name": path.name, "stream_index": video.stream_index, "kind": "video",
            "start_pts": str(int(video.details.get("start_pts", 0))),
            "end_pts": str(int(video.details.get("start_pts", 0)) + int(video.details["duration_ts"])),
            "time_base": {"num": base.numerator, "den": base.denominator},
            "duration_seconds": float(int(video.details["duration_ts"]) * base), "frame_rate": RATE, "made": True,
        }  # fmt: skip
        dump = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self.projects.connect(self.project_id) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO assets (asset_id,project_id,role,relative_path,first_seen_at) VALUES (?,?,?,?,?) ON CONFLICT(asset_id) DO NOTHING",
                (one.asset_id(self.project_id), self.project_id, one.role.value, one.relative_path, utc_now()),
            )
            db.execute(
                "INSERT INTO asset_versions (version_id,asset_id,size_bytes,mtime_ns,fingerprint,probe_status,probe_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (version, one.asset_id(self.project_id), one.size_bytes, one.mtime_ns, one.fingerprint, one.probe_status.value, dump(one.probe), utc_now()),
            )
            for stream in one.streams:
                db.execute(
                    "INSERT INTO media_streams (version_id,stream_index,kind,codec,details_json) VALUES (?,?,?,?,?)",
                    (version, stream.stream_index, stream.kind, stream.codec, dump(stream.details)),
                )
            sources = json.loads(db.execute("SELECT sources_json FROM production_sessions WHERE run_id=?", (self.run_id,)).fetchone()[0])
            db.execute("UPDATE production_sessions SET sources_json=? WHERE run_id=?", (encoded([*sources, row]), self.run_id))
            db.commit()
        return row

    def _timeline(self, before, film, shots, row, size):
        """Every shot of the film as a clip of it, and what the person laid over it by hand, where there is still film below."""
        base = Fraction(row["time_base"]["num"], row["time_base"]["den"])
        starts = [round(s.at * RATE) for s in film.shots] + [round(film.seconds * RATE)]
        first, clips = int(row["start_pts"]), []
        pts = lambda frame: str(first + round(Fraction(frame, RATE) / base))
        for shot, a, b in zip(shots, starts, starts[1:]):
            span = SourceSpan(row["version_id"], row["stream_index"], pts(a), pts(b), Rational(base.numerator, base.denominator))
            clips.append(MediaClip(shot["item_id"], a, b - a, ClipSource(span)))
        kept = tuple(
            Track(t.track_id, t.kind, tuple(i for i in t.items if i.start_frame + i.duration_frames <= starts[-1]))
            for t in before.tracks
            if t.kind is TrackKind.TITLE
        )
        return EditTimeline(
            before.timeline_id, self.project_id, None, None, None, Rational(RATE, 1), *size, starts[-1],
            (Track("video-main", TrackKind.VIDEO, tuple(clips)), *(t for t in kept if t.items)),
            production_session_id=self.run_id,
        )  # fmt: skip

    def _report(self, said, used):
        from .music_pick import not_confirmed, not_confirmed_notice

        assets = {a["asset_id"]: a for a in AgentAudioStore(self.projects, self.project_id).public_assets()} if used else {}
        doubtful = [assets[u["asset_id"]]["name"] for u in used if u["asset_id"] in assets and not_confirmed(assets[u["asset_id"]])]
        notices = [not_confirmed_notice(list(dict.fromkeys(doubtful)))] if doubtful else []
        if left := self.told.get("left"):
            notices.append(tr("程式量到、這一版沒改的：", "Measured by Clipen and left as it is: ") + "；".join(left))
        if gone := self.told.get("gone"):
            why = self.handed.get("why_gone") or {}
            notices.append(tr("這一輪拿掉的元件：", "Taken out of the film this time: ") + "、".join(f"{name}{tr('（', ' (')}{why[name][:60]}{tr('）', ')')}" if why.get(name) else name for name in dict.fromkeys(gone)))
        if self.told.get("cover_gone"):
            notices.append(tr("你選的封面那一格被剪掉了，換了一格。", "The picture you chose for the cover was cut away, so another one is the cover now."))
        notices += guarded(self.told.get("footage_guard"), self.told.get("footage_same"))
        lacks = []
        if undrawn := self.told.get("undrawn"):
            some = tr("、", ", ").join(undrawn[:6]) + (tr(f" 等 {len(undrawn)} 個", f" and {len(undrawn) - 6} more") if len(undrawn) > 6 else "")
            lacks.append(tr(f"沒畫出來，還留在時間軸上：{some}", f"Not drawn, and still on the timeline: {some}"))
        if lacking := self.told.get("lacking"):
            where = list(map(str, lacking))
            lacks.append(tr(f"第 {'、'.join(where)} 顆鏡頭的效果沒做出來，先放原本的畫面。在時間軸點它，可以再做一次。", f"What was drawn in shot {', '.join(where)} could not be made: the bare footage stands there. Press it on the timeline to make it once more."))
        if not used and (looking := getattr(self, "looking", None)) is not None:
            found, _ = getattr(self, "brought", ({}, ""))
            if looking.is_alive():
                lacks.append(tr("配樂還沒找到，這一版先沒有配樂。找到後在「配樂」裡選。", "The music is still being looked for, so this version has none. Choose it under Music once it is there."))
            elif not found:
                lacks.append(tr("沒有找到能用的配樂，這一版沒有配樂。", "No usable music was found, so this version has none."))
            else:
                notices.append(tr(f"找到 {len(found)} 首配樂，AI 沒有用。在「配樂」裡可以選。", f"{len(found)} songs were found and the AI used none. You can choose one under Music."))
        if self.told.get("sound_lacks"):
            lacks.append(tr("聲音沒有全部接上，畫面都在。", "Not all of the sound could be put together; the picture is all there."))
        if self.told.get("out_of_time"):
            lacks.append(tr("AI 沒有在時間內交片，這是它停下時的樣子。", "The AI ran out of time; this is the film as it stood."))
        elif self.told.get("not_handed_over"):
            lacks.append(tr("AI 沒有交片就停了，這是它停下時的樣子。", "The AI stopped without handing over; this is the film as it stood."))
        return {
            "changes": [{"what": said, "why": tr("照你的要求", "As you asked")}] if self.request else [],
            "notes": [],
            "not_done": [{"what": m, "reason": "left", "detail": ""} for m in self.handed.get("missing") or ()],
            **({"edits": changed} if (changed := self.told.get("changed")) is not None else {}),
            **({"notices": notices} if notices else {}),
            **({"lacking": lacks} if lacks else {}),
        }
