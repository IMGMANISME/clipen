"""What a person moves by hand in a film made as one file: where a thing stands, and the film with it elsewhere, without an AI."""

from __future__ import annotations

import base64
import math
import secrets
import threading
import time
from types import SimpleNamespace

from clipen import errorlog, usage_data
from clipen.i18n import tr
from clipen.onefilm import captions, elements, letters, paper, recolour, turn
from clipen.onefilm.job import Job
from clipen.post.ways import Unclear
from clipen.projects import ProjectError
from clipen.projects.models import validate_request_id

from . import as_shown, one_film, other_language
from .by_hand import ByHand, said_at_once, said_of, together

TOOL = "move_elements"
# What a person can do to a film by hand, as it is counted.
KINDS = ("place", "words", "type", "sound", "caption", "caption_language", "shots_again", "restore")
MOST = 60
_guard = threading.Lock()
_editing = threading.RLock()  # One thing after the other is done by hand.
# {run: {"state": running | done | failed | cancelled, "done", "of", "error", "revision_id", "_cancel"}}
_moving: dict = {}


def _under_way(run_id):
    """Whether something is being changed just now. One whose work ended without a word is over, not busy for good."""
    job = _moving.get(run_id) or {}
    if job.get("state") == "running" and (thread := job.get("_thread")) is not None and thread.ident is not None and not thread.is_alive():
        job.update(state="failed", error=tr("元件沒有改成功，影片還是原來的樣子。", "It was not changed; the film is as it was."))
    return job.get("state") == "running"


def busy(run_id):
    with _guard:
        return _under_way(run_id)


def anything_under_way():
    with _guard:
        return any(_under_way(run_id) for run_id in list(_moving))


def state(run_id):
    with _guard:
        _under_way(run_id)
        return {k: v for k, v in (_moving.get(run_id) or {"state": "none"}).items() if not k.startswith("_")}


def cancel(run_id):
    with _guard:
        if job := _moving.get(run_id):
            job["_cancel"].set()
    return state(run_id)


def end(run_ids, wait_seconds=10):
    """Their films go with their project: what is being changed in one by hand ends, and is over when this returns."""
    with _guard:
        jobs = [job for run_id in run_ids if (job := _moving.get(run_id)) and _under_way(run_id)]
        for job in jobs:
            job["_cancel"].set()
    until = time.monotonic() + wait_seconds
    for job in jobs:
        job["_thread"].join(max(0.0, until - time.monotonic()))


def _film(repository, project_id, run_id, expected, only_looked_at=False):
    """(the version, what is known of its film, what is in it by its id, its document). only_looked_at: nothing is changed, which can
    be done while an AI works on the next version."""
    from .workbench import idle

    run = repository.get(project_id, run_id) if only_looked_at else idle(repository, project_id, run_id)
    if run.current_revision_id != expected:
        raise ProjectError("revision_conflict", "影片已更新，請重新讀取。", status_code=409)
    revision = repository.current_revision(project_id, run_id)
    known = one_film.known_of(repository.projects, project_id, revision.timeline)
    if known is None or not (_folder(repository, project_id, run_id) / "job.json").is_file():
        raise ProjectError("film_not_whole", "這一版的元件不能在這裡移動。", status_code=409)
    inside = {one["id"]: one for one in one_film.inside(repository.projects, project_id, revision.timeline)}
    return revision, known, inside, known["html"].read_text(encoding="utf-8")


def folder_of(repository, project_id, run_id):
    return repository.projects.root / project_id / "agent-production" / run_id / "onefilm"


_folder = folder_of


def _one(inside, element_id):
    one = inside.get(element_id) if isinstance(element_id, str) else None
    if one is None:
        raise ProjectError("element_not_found", "找不到這個元件，請重新讀取影片。", status_code=404)
    if "at" not in one:
        raise ProjectError("element_held", "這個元件沒有固定的位置，不能直接移動。請記一筆注記交給 AI。", status_code=422)
    return one


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and abs(value) <= 20_000


def _with_html(one, text):
    """What it is, with its own HTML."""
    film = elements.read(text)
    return {**one, "html": next(l.html for l in [*(l for s in film.shots for l in s.layers), *film.over] if l.at == one["at"])}


def _style(one, said):
    """{"type", "words", "scale", "colours"} of how somebody wants it to look, or {}. type: all that is laid over the design of its words,
    {} for the design as it was; scale: [how many times as large, and the place in the picture that stays where it is], [] as it was;
    colours: {one of the design: the one in its place}."""
    if said is None:
        return {}
    if not isinstance(said, dict) or not said or set(said) - {"type", "words", "scale", "colours"} or one["kind"] != "words" and "words" in said:
        raise ProjectError("command_invalid", "字的樣式格式不正確。", status_code=422)
    made = {}
    if "scale" in said:
        size = said["scale"]
        if not isinstance(size, list) or size and (len(size) != 3 or not all(map(_number, size)) or not paper.SMALLEST <= size[0] <= paper.LARGEST):
            raise ProjectError("command_invalid", "元件的大小格式不正確。", status_code=422)
        made["scale"] = size
    if "colours" in said:
        try:
            made["colours"] = recolour.checked(said["colours"])
        except Unclear as error:
            raise ProjectError("command_invalid", "顏色的格式不正確。", status_code=422) from error
    if "type" in said:
        try:
            made["type"] = letters.checked(said["type"] if isinstance(said["type"], dict) else {"type": 0})
        except Unclear as error:
            raise ProjectError("command_invalid", "字的樣式格式不正確。", status_code=422) from error
    if words := said.get("words"):
        if not isinstance(words, dict) or any(not isinstance(v, str) or not v.strip() or len(v) > 200 for v in words.values()):
            raise ProjectError("command_invalid", "文字不能空白，也不能太長。", status_code=422)
        known = letters.fields(one["html"]) or ()
        if set(words) - set(known):
            raise ProjectError("command_invalid", "這個元件的字不能在這裡改內容。", status_code=422)
        made["words"] = {k: v.strip() for k, v in words.items()}
    return made


def look(repository, project_id, run_id, expected, element_id, frame=None, style=None):
    """Where a thing stands and what it looks like (onefilm/placing.py), for the page to move it over the picture.
    style: how its words would be instead; then only itself is drawn."""
    from clipen.onefilm import placing

    _, _, inside, text = _film(repository, project_id, run_id, expected, only_looked_at=True)
    one = _one(inside, element_id)
    if frame is not None and (isinstance(frame, bool) or not isinstance(frame, int)):
        raise ProjectError("command_invalid", "時間點格式不正確。", status_code=422)
    one = _with_html(one, text)
    wants = _style(one, style)
    if wants:
        text = paper.changed(text, {one["at"]: wants})
    found = placing.look(Job(_folder(repository, project_id, run_id)).maker(), text, one["at"], frame, alone=bool(wants))
    names = {e["at"]: e["id"] for e in inside.values() if "at" in e}
    said, seen = letters.fields(one["html"]) if one["kind"] == "words" else None, one.get("type") or {}
    url = lambda kind, data: f"data:image/{kind};base64,{base64.b64encode(data).decode()}"
    return {
        "element": element_id,
        **{k: found[k] for k in ("frame", "box", "fills", "why", "colours") if k in found},
        "recoloured": one.get("recoloured") or {},
        # Where it was moved to, and how large it is in this picture of it.
        "moved": one.get("moved") or [0, 0],
        **({"scale": size} if (size := wants.get("scale", one.get("scale"))) else {}),
        **({"picture": url("png", found["picture"]), "picture_box": found["picture_box"]} if found["box"] else {}),
        **({"without": url("jpeg", found["without"])} if "without" in found else {}),
        **({"letters": {**found["letters"], "type": seen, "texts": said}, "reach": found["reach"]} if one["kind"] == "words" and found.get("letters") else {}),
        # Words a script draws letter by letter: what they say can be changed, what they are set in is the script's.
        **({"type": seen} if one["kind"] == "words" else {}),
        **({"texts": said} if said and not found.get("letters") else {}),
        **(
            {
                "parts": [{**{k: part[k] for k in ("n", "kind", "texts", "box", "picture_box")}, "picture": url("png", part["picture"]), **({"letters": part["letters"], "reach": part["reach"]} if part.get("letters") else {})} for part in found["parts"]],
                **({"rest": {"picture": url("png", found["rest"]["picture"]), "picture_box": found["rest"]["picture_box"]}} if "rest" in found else {}),
            }
            if found.get("parts")
            else {}
        ),
        "others": [{"id": names[at], "box": box} for at, box in found["others"].items() if at in names],
    }


def move(repository, project_id, run_id, expected, request_id, moves, wait=False):
    """moves: {element: {"by": [right, down], "from": [x, y] as the page showed it, "style": how it is to look (_style)}}. The film is made again beside the page:
    only the shots with something moved in them, and nothing is asked of an AI."""
    if not isinstance(moves, dict) or not 1 <= len(moves) <= MOST:
        validate_request_id(request_id)
        raise ProjectError("command_invalid", "沒有要移動的元件。", status_code=422)
    wrong = {"by": None, "from": None}
    return edit(repository, project_id, run_id, expected, request_id, [{**(said if isinstance(said, dict) and set(said) <= {"by", "from", "style"} else {}), **{k: v for k, v in wrong.items() if not isinstance(said, dict) or k not in said}, "id": element} for element, said in moves.items()], wait)


def sound(repository, project_id, run_id, expected, request_id, element_id, said, wait=False):
    """What a person does to one thing that is heard: said is {"start_frame": where it is to begin}, {"gain": dB} or both, or {"gone": True}.
    Its picture is not made again, and nothing is asked of an AI."""
    validate_request_id(request_id)
    if not isinstance(said, dict) or not said or set(said) - {"gone", "start_frame", "gain"}:
        raise ProjectError("command_invalid", "聲音的設定格式不正確。", status_code=422)
    _, _, inside, _ = _film(repository, project_id, run_id, expected)
    if "tag" not in (inside.get(element_id) or {}):
        raise ProjectError("element_not_found", "找不到這個聲音，請重新讀取影片。", status_code=404)
    return edit(repository, project_id, run_id, expected, request_id, [{**said, "id": element_id}], wait)


def edit(repository, project_id, run_id, expected, request_id, changes, wait=False):
    """What a person does by hand to what is on the timeline, all of it at once, without an AI. changes: a list of
    {"id": an element, "gone": True}, or for what a shot does with its footage "gone": which (onefilm/hand.py, FACTS);
    {"id", "start_frame", "duration_frames"}: when it is there; {"id", "gain"}: how loud; {"id", "words"}: what a caption says;
    {"id", "by", "from", "style"}: where and how it stands (move); {"shot": the item of one, "gone": True}; {"order": [the items of all shots]}."""
    validate_request_id(request_id)
    if not isinstance(changes, list) or not 1 <= len(changes) <= MOST or not all(isinstance(one, dict) for one in changes):
        raise ProjectError("command_invalid", "沒有要改的東西。", status_code=422)
    with _editing:
        with _guard:
            job = _moving.get(run_id) or {}
            going_on = _under_way(run_id) and bool(job.get("_line")) and expected in job["_since"]
            if not going_on and expected in job.get("_since", ()) and repository.get(project_id, run_id).current_revision_id == job.get("revision_id"):
                expected = job["revision_id"]  # Made a moment ago, and the page has not heard of it yet.
            last = job["_line"][-1] if going_on else None
        # Nobody waits for the film to be made: what is done next is done to it as it will be.
        now = last or _as_it_is(repository, project_id, run_id, expected)
        by = ByHand(now["text"], now["known"], now["inside"], now["frames"], Job(_folder(repository, project_id, run_id)))
        try:
            by.do(changes)
        except Unclear as error:
            raise ProjectError("command_invalid", str(error), status_code=422) from error
        if not by.told:
            raise ProjectError("command_invalid", "和原來一樣，沒有東西要改。", status_code=422)
        step = _step(now, by)
        with _guard:
            joined = going_on and _under_way(run_id) and _moving.get(run_id) is job
            if joined:
                job["_line"].append(step)
        if not joined:
            _begin(repository, project_id, run_id, [step], wait=False)
            job = _moving[run_id]
    if wait and (thread := job.get("_thread")):
        thread.join()
    return {**state(run_id), "ahead": step["ahead"], "along": said_at_once(by.told)}


def back(run_id):
    """What was done last by hand and is not in the film yet is taken back: what is being made is stopped, or what waits for it goes."""
    with _guard:
        job = _moving.get(run_id) or {}
        if _under_way(run_id) and len(job.get("_line") or ()) > job.get("_at", 0) + 1:
            job["_line"].pop()
            ahead = job["_line"][-1]["ahead"]
        else:
            ahead = None
            if job:
                job["_cancel"].set()
    return {**state(run_id), "ahead": ahead}


def _as_it_is(repository, project_id, run_id, expected):
    """The film a person begins to change, as _step has it."""
    revision, known, inside, text = _film(repository, project_id, run_id, expected)
    shown = one_film.shown_of(repository.projects, project_id, known) or {}
    return {"text": text, "known": known, "inside": inside, "frames": revision.timeline.duration_frames, "shown": shown}


def _step(now, by):
    """The film with one more thing done to it: its document, what was done, and what the timeline shows of it already."""
    film, known = by.film, now["known"]
    frames = [round(s.at * one_film.RATE) for s in film.shots] + [round(film.seconds * one_film.RATE)]
    shown = as_shown.followed(now["shown"], now["text"], by.text)
    try:
        spoken = [(l.start, l.start + l.seconds, elements.words(l.html)) for l in captions.lines(film, by.job.book)[0]]
    except (OSError, ValueError, KeyError):
        spoken = None
    found = elements.listed(by.text, frames, one_film.RATE, spoken, known.get("sounds"), known.get("pictures"), **shown)
    for one in found:
        if one["kind"] == "music" and (was := now["inside"].get(one["id"])):
            one["text"] = was.get("text")
        if one.get("shot") in (known.get("lacking") or ()):
            one["lacking"] = True
    shots = [{"name": s.name, "start_frame": a, "duration_frames": b - a} for s, a, b in zip(film.shots, frames, frames[1:])]
    known = {**known, "shots": [one for one in known["shots"] if one["name"] in {s["name"] for s in shots}]}
    return {"text": by.text, "told": by.told, "known": known, "inside": {one["id"]: one for one in found}, "frames": frames[-1], "shown": shown, "ahead": {"elements": found, "shots": shots, "duration_frames": frames[-1]}}


def caption(repository, project_id, run_id, expected, request_id, place, words, wait=False):
    """What a person writes for a place where something is said and stood in no caption (one_film.unsaid()): in the design of the film's
    own captions, without an AI; only the shot it is in is made again."""
    validate_request_id(request_id)
    revision, known, _, text = _film(repository, project_id, run_id, expected)
    if not isinstance(words, str) or not words.strip() or len(words) > 600:
        raise ProjectError("command_invalid", "字幕不能空白，也不能太長。", status_code=422)
    one = next((o for o in one_film.unsaid(repository.projects, project_id, run_id, revision.timeline) or () if o["id"] == place), None)
    if one is None:
        raise ProjectError("element_not_found", "這裡已經有字幕了。", status_code=404)
    film, a = elements.read(text), one["start_frame"] / one_film.RATE
    try:
        changed = captions.written(text, film, Job(_folder(repository, project_id, run_id)).book, {**one, "at": a, "to": a + one["duration_frames"] / one_film.RATE}, words)
    except Unclear as error:
        raise ProjectError("command_invalid", "這支片沒有字幕樣式可以沿用，請記一筆注記交給 AI。", status_code=422) from error
    told = [{"id": place, "name": "", "text": words.strip(), "shot": one["shot"], "caption": True}]
    return _begin(repository, project_id, run_id, [{"text": changed, "told": told}], wait)


def caption_language(repository, project_id, run_id, expected, request_id, show, wait=False):
    """The captions of what is said, all of them, as it was spoken or in the language of the request (onefilm/tongues.py): both are in
    the film, so nothing is asked of an AI and only the shots somebody speaks in are made again."""
    from clipen.onefilm import tongues

    validate_request_id(request_id)
    revision, known, _, text = _film(repository, project_id, run_id, expected)
    if show not in ("said", tongues.SPOKEN):
        raise ProjectError("command_invalid", "字幕的語言格式不正確。", status_code=422)
    now = tongues.state(elements.read(text), Job(_folder(repository, project_id, run_id)))
    if now is None or not now["both"]:
        raise ProjectError("captions_in_one_language", "這支片只有一種語言的字幕，請 AI 翻譯之後才能切換。", status_code=409)
    if now["shown"] == show:
        raise ProjectError("command_invalid", "字幕已經是這個語言了。", status_code=409)
    name = tr("說的原文", "as it was spoken") if show == tongues.SPOKEN else tr("翻譯", "translated")
    return _begin(repository, project_id, run_id, [{"text": paper.show(text, show), "told": [{"id": "captions", "name": "", "text": name, "shot": None, "caption": True, "language": True}]}], wait)


def again(repository, project_id, run_id, expected, request_id, wait=False):
    """The shots whose drawing could not be made are made once more, from the film as it stands; nothing is asked of an AI."""
    validate_request_id(request_id)
    revision, known, _, text = _film(repository, project_id, run_id, expected)
    if not known.get("lacking"):
        raise ProjectError("command_invalid", "這一版的鏡頭都做好了。", status_code=409)
    told = [{"id": name, "name": name, "text": "", "shot": name, "caption": True, "again": True} for name in known["lacking"]]
    return _begin(repository, project_id, run_id, [{"text": text, "told": told}], wait)


def _begin(repository, project_id, run_id, line, wait):
    """line: [{"text", "told"}], what is done to the film one after the other, each a version of its own; more may be put behind it."""
    with _guard:
        if _under_way(run_id):
            raise ProjectError("edit_agent_busy", "元件的位置還在更新，請稍後再試。", status_code=409)
        now = repository.get(project_id, run_id).current_revision_id
        job = _moving[run_id] = {"state": "running", "done": 0, "of": 0, "error": None, "revision_id": None, "_cancel": threading.Event(), "_line": line if "ahead" in line[0] else [], "_at": 0, "_since": {now}}
        thread = job["_thread"] = threading.Thread(target=_through, args=(repository, project_id, run_id, line, job), name="clipen-move-elements", daemon=True)
        thread.start()
    if wait:
        thread.join()
    return state(run_id)


def _through(repository, project_id, run_id, line, job):
    """Makes all that is in the line, and what comes to stand in it meanwhile."""
    while True:
        try:
            revision = _make(repository, project_id, run_id, line[job["_at"]]["text"], line[job["_at"]]["told"], job)
        except Exception as error:  # noqa: BLE001 - told to the page
            with _guard:
                if job["_cancel"].is_set():
                    job.update(state="cancelled")
                    return
                errorlog.note("something moved in a film", error)
                job.update(state="failed", error=getattr(error, "message", None) or tr("沒有改成功，影片還是原來的樣子。", "It was not changed; the film is as it was."))
            return
        with _guard:
            job["_since"].add(revision.revision_id)
            job.update(revision_id=revision.revision_id, _at=job["_at"] + 1)
            if job["_at"] >= len(line):
                job["state"] = "done"
                return
            job.update(done=0, of=0)
        # What is made once more goes on from here: only the last of them is shown.


def _make(repository, project_id, run_id, text, told, job):
    from .workbench import tools_for

    stop, folder = job["_cancel"], _folder(repository, project_id, run_id)
    before, part = Job(folder).read("good.html"), None
    base = repository.current_revision(project_id, run_id)
    known = one_film.known_of(repository.projects, project_id, base.timeline)
    try:
        other_language.give_way(run_id)
        made = one_film._Round(SimpleNamespace(repository=repository, projects=repository.projects, name="", attempt_root=None, provider_id=None), project_id, run_id, stop)
        made.session = repository.production_session(project_id, run_id)
        made.intent, made.request = made.session["intent"], None
        made._songs()
        # It may be an earlier version that was brought back: what nobody touched is steadied as it was in that one.
        made._steadied_before(known)
        work = Job(folder)
        work.keep("good.html", text)
        part = folder / f"film-{secrets.token_hex(8)}.mp4"

        def told_of(done, of):
            job.update(done=done, of=of)

        if (heard := _only_heard(repository, project_id, base, known, work, text, told)) is not None:
            maker, film, picture = heard
            maker.sounded(film.film, picture, part)
            if maker.quiet:
                raise RuntimeError("a part of the sound is missing")
            maker.bare = list(known.get("lacking") or ())
        else:
            maker, film = turn.last(work, stop)
            maker.beside = film.sheets.beside = False
            maker.before = _made_before(repository, project_id, base, known, maker)
            maker.film(film, part, told_of)
        again = [one["shot"] for one in told if one.get("again")]
        if heard:
            pass
        elif again:
            if set(again) <= set(maker.bare):
                raise ProjectError("not_drawn", "這幾顆鏡頭的效果還是沒做出來，影片還是原來的樣子。可以寫一筆給 AI，請它換一種畫法。", status_code=409)
        elif (lost := _not_drawn(set(maker.bare), set(known.get("lacking") or ()), told)):
            # What was changed by hand could not be drawn: the film stays as it was before.
            raise RuntimeError(f"not drawn: {', '.join(sorted(lost))}")
        if stop.is_set():
            raise ProjectError("user_cancelled", "已取消。", status_code=409)
        if again:
            said = tr("沒做出來的鏡頭再做了一次", "Shots that had not come out were made once more")
        elif any(one.get("language") for one in told):
            said = tr(f"講話字幕換成{told[0]['text']}", f"Captions of what is said: {told[0]['text']}")
        elif any(one.get("caption") for one in told):
            said = tr(f"補上字幕：「{told[0]['text'][:20]}」", f"Caption written: “{told[0]['text'][:20]}”")
        else:
            said = said_of(told)
        revision = made.put_by_hand(film.film, part, text, base, said, together(known.get("by_hand") or [], [one for one in told if not one.get("caption")]), maker.bare)
        repository.record_run_event(project_id, run_id, "tool_completed", {"tool": TOOL, "authority": "user", "said": said, "kinds": (did := kinds(told))})
        usage_data.by_hand(run_id, did)
        one_film.follow_notes(repository, project_id, run_id, base.timeline, revision.timeline)
        # The film is there already: showing it is a matter of putting the file in its place. Not where the next one is made at once.
        try:
            if job["_at"] + 1 < len(job["_line"]):
                return revision
            tools = tools_for(repository, project_id, run_id)
            from .production_preview import render_preview

            render_preview(tools)
        except Exception as error:  # noqa: BLE001 - the page asks for the preview itself
            errorlog.note("preview of a film with something moved", error)
        return revision
    except Exception:
        if part is not None:
            part.unlink(missing_ok=True)
        if before:
            Job(folder).keep("good.html", before)
        raise


def _not_drawn(bare, before, told):
    """The shots whose drawing did not come out because of what was changed by hand. One that had not come out before is no reason to
    refuse that something is taken out of it, or put elsewhere in time; what lies over the film may show in any of them."""
    placed = {one["shot"] for one in told if one.get("from")}
    lost = bare - before | bare & (placed - {None})
    return bare if None in placed and bare else lost


def _made_before(repository, project_id, base, known, maker):
    """(the film the person changed, its file), or None where that is not to be had."""
    from .whole_file import film_file

    picture = film_file(repository.projects, project_id, base.timeline)
    return (maker.read(known["html"].read_text(encoding="utf-8")), picture) if picture is not None and picture.is_file() else None


def _only_heard(repository, project_id, base, known, work, text, told):
    """(whoever makes it, the film, the file its picture is taken from) where only what is heard became different; None where its
    captions follow a sound that did, or the finished film is not there."""
    from .whole_file import film_file

    if not all(one.get("sound") for one in told):
        return None
    maker = work.maker()
    film = maker.read(text)
    said = lambda of: [(one.file, one.at, one.start, one.seconds) for one in of.sounds if one.speech]
    if film.captions and said(film) != said(maker.read(known["html"].read_text(encoding="utf-8"))):
        return None
    picture = film_file(repository.projects, project_id, base.timeline)
    return (maker, SimpleNamespace(film=film), picture) if picture is not None and picture.is_file() else None


def kinds(told):
    """{one of KINDS: how many} of what a person did by hand at once, as it is counted: never what of it, or what it says."""
    found = dict.fromkeys(KINDS, 0)
    for one in told:
        style = one.get("style") or {}
        found["sound"] += bool(one.get("sound"))
        found["shots_again"] += bool(one.get("again"))
        found["caption_language"] += bool(one.get("language"))
        found["caption"] += bool(one.get("caption") and not one.get("again") and not one.get("language"))
        found["words"] += bool(style.get("words"))
        found["type"] += "type" in style
        found["place"] += "from" in one and one["from"] != one.get("to", one["from"])
    return {k: v for k, v in found.items() if v}
