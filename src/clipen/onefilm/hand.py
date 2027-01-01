"""What a person does by hand to a film made as one file, as a change of its document: taking something out, putting it at another
time, making it longer or shorter, and the shots in another order. Nothing here asks an AI, and none of it touches the footage."""

from __future__ import annotations

import re

from clipen.post.ways import Unclear

from . import elements, kept, paper

SHORTEST = 0.2  # seconds
# What of a shot's camera makes what the timeline names (plainly.shot): taken out, the footage is seen as it was filmed. A picture that is
# seen whole has no room to slide in, so what slides goes with what brought it closer.
_CAMERA = {"zoom": ("zoom", "x", "y"), "closer": ("zoom", "x", "y"), "slide": ("x", "y"), "turn": ("turn",), "shake": ("shake",), "steady": ("steady",), "hold": ("hold", "hold_amount"), "depth": ("depth", "depth_of")}
FACTS = (*_CAMERA, "speed", "still", "look", "camera")


def layer_at(film, key):
    """Where the tag of a layer stands: key as kept.which tells it."""
    return next((at for at, one in kept.which(film).items() if one == key), None)


def _layer(film, at):
    """(its shot or None, the layer)"""
    return next((next((s for s in film.shots if s.name == name), None), one) for name, one in kept._all(film) if one.at == at)


def stays(layer):
    """Whether a layer cannot leave its shot: it lies on something that is there, goes along with it, stands behind somebody, or shows
    the shot's own picture."""
    return bool({"stick", "behind"} & set(layer.said)) or paper.own_picture(layer.html)


def layer_gone(text, film, at):
    """The document without a layer, and without the joins that were made of it."""
    shot, one = _layer(film, at)
    marks = {n: s.marks for n, s in enumerate(film.shots)}
    broken = {n for n, s in enumerate(film.shots) if s.join and n and shot is not None and (
        s.join.get("of") == one.name and film.shots[n - 1] is shot and one.name not in marks[n - 1] or s.join.get("to") == one.name and s is shot and one.name not in marks[n])}  # fmt: skip
    text = paper.without_layers(text, {at})
    return joins_gone(text, {film.shots[n].name for n in broken}) if broken else text


def layer_when(text, film, at, start, seconds):
    """The document with a layer there from this second of the film for so long. One that is put past an end of its shot lies over the
    film from then on; one that cannot leave its shot stays inside it."""
    shot, one = _layer(film, at)
    begins, whole = (shot.at, shot.seconds) if shot else (0.0, film.seconds)
    first, count = paper.frames_of(one, begins, whole, film.fps)
    now, frame = min(count / film.fps, begins + whole - first / film.fps), 1 / film.fps
    seconds = max(SHORTEST, min(seconds, film.seconds))
    if shot and stays(one):
        seconds = min(seconds, whole)
        start = min(max(start, begins), begins + whole - seconds)
    start = min(max(0.0, start), film.seconds - seconds)
    # How long it was designed to be is kept: it comes in and goes out as it did (page.js).
    long = one.said.get("designed") or now
    said = {"seconds": seconds, "designed": long}
    if shot and begins - frame / 2 <= start and start + seconds <= begins + whole + frame / 2:
        return paper.changed(text, {at: {**said, "from": max(0.0, start - begins)}})
    if shot is None:
        return paper.changed(text, {at: {**said, "from": start}})
    tag = paper.attributes(text, at, but=("from", "seconds", "designed"))
    return paper.put_over(paper.without_layers(text, {at}), f'<over from="{paper._short(start)}" seconds="{paper._short(seconds)}" designed="{paper._short(long)}"{tag}>{one.html}</over>')


def heard_when(text, film, at, known, start, seconds):
    """The document with a sound or a song there from this second of the film for so long. known: how long its file is, or None. What is
    taken off its beginning is not heard any more; there is no more of it than its file has."""
    song = next((m for m, tag in zip(film.music, paper.tags(text, "music")) if tag == at), None)
    one = None if song is not None else next(o for o in film.sounds if o.tag == at)
    was = float(song.get("at", 0)) if song is not None else one.at
    of = float(song.get("from", 0)) if song is not None else one.start
    long = min(float(song.get("to", film.seconds)), film.seconds) - was if song is not None else min(film.seconds - was, *(v for v in (one.seconds, known and known - of) if v is not None))
    seconds = max(0.05, seconds)
    new = {}
    ends, wants = was + long, start + seconds
    if abs(seconds - long) > 0.02:
        if abs(wants - ends) < 0.02:
            # Pulled at its beginning: what is heard at any moment stays there.
            start = max(start, was - of, 0.0)
            of += start - was
            seconds = ends - start
        elif known:
            seconds = min(seconds, known - of)
        new["from"] = paper._short(max(0.0, of)) if of > 0.0005 else ""
        new["to" if song is not None else "seconds"] = paper._short(start + seconds if song is not None else seconds)
    elif song is None and one.seconds is None and known and was + known - of > film.seconds:
        pass  # It goes on past the end of the film: put earlier, more of it is heard.
    text = paper.said_anew(text, at, new) if new else text
    if abs(start - was) < 0.0005:
        return text
    if new and song is not None:
        return paper.said_anew(text, at, {"at": paper._short(start)})
    shot = next((s for s in film.shots if one is not None and one.shot == s.name), None)
    return paper.heard(text, at, {"at": (start, shot and (shot.at, shot.at + shot.seconds))})


def joins_gone(text, shots):
    """The document in which these shots come in by a plain cut. The film is as long as it was: a join takes half of itself from each."""
    head, parts = _apart(text)
    return _together(head, [(name, "" if name in shots else join, body, after) for name, join, body, after in parts])


def fact_gone(text, film, name, what, clip=None):
    """The document in which a shot does one thing less with its footage (plainly.shot), or the whole film where name is None.
    clip: (how long its clip is, whether it is a photo), for one whose speed goes. Returns (the document, how long the shot is then)."""
    if name is None:
        return paper.said_anew(text, next(m.start() for m in paper._TAG.finditer(text) if m[2].lower() == "film" and not m[1]), {"look": ""}), None
    shot = next(s for s in film.shots if s.name == name)
    new, long = {}, shot.seconds
    if what in ("speed", "still"):
        new["speed"] = ""
        if clip and not clip[1]:
            # As long as it was, as far as there is footage: from where it began, or as much earlier as it needs.
            long = min(shot.seconds, clip[0])
            new["from"] = paper._short(max(0.0, min(float(shot.said.get("from", 0) or 0), clip[0] - long)))
        new["seconds"] = paper._short(long)
    elif what == "look":
        new["look"] = ""
    elif what == "camera":
        new["camera"] = ""
    else:
        gone = _CAMERA[what]
        new["camera"] = "; ".join(one.strip() for one in shot.said.get("camera", "").split(";") if one.strip() and one.split(":")[0].strip().lower().replace("-", "_") not in gone)
        if what in ("zoom", "closer") and set(re.findall(r"[\w-]+(?=\s*:)", new["camera"])) == set():
            new["camera"] = ""
    return paper.said_anew(text, shot.tag, new), long


def _apart(text):
    """(what stands before the first shot, [(its name, the join before it, the shot, what stands after it)]) of a document."""
    parts, at, open_ = [], 0, None
    names = iter(s.name for s in elements.read(text).shots)
    pieces = []  # (kind, from, to)
    while (m := paper._TAG.search(text, at)) is not None:
        closing, tag, at = m[1], m[2].lower(), m.end()
        alone = m[3].rstrip().endswith("/")
        if tag in ("style", "script", "layer", "over", "captions") and not closing:
            if (end := re.compile(rf"</{tag}\s*>", re.I).search(text, at)) and not alone:
                at = end.end()
        elif tag == "join" and not closing:
            end = at
            if not alone and (shut := re.compile(r"\s*</join\s*>", re.I).match(text, at)):
                end = at = shut.end()
            pieces.append(("join", m.start(), end))
        elif tag == "shot":
            if closing:
                pieces.append(("shot", open_, m.end()))
                open_ = None
            elif alone:
                pieces.append(("shot", m.start(), m.end()))
            else:
                open_ = m.start()
    first = next(a for kind, a, _ in pieces if kind == "shot")
    join, end = "", None
    for kind, a, b in pieces:
        if end is not None:
            parts[-1][3] += text[end:a]
        if kind == "join":
            join = text[a:b]
        else:
            parts.append([next(names), join, text[a:b], ""])
            join = ""
        end = b
    parts[-1][3] += text[end:]
    return text[:first], [tuple(one) for one in parts]


def _together(head, parts):
    return head + "".join(f"{join}{body}{after}" for _, join, body, after in parts)


def arranged(text, film, order, lengths=None):
    """The document with its shots in another order, or some of them gone, or of another length: (the document, what went with it as
    {"joins": how many, "names": [...], "went": [(what it is, its name, its words)]}).

    What stands in a shot goes with it: what is drawn in it, its sounds, and the captions of what is said there. What lies over the film
    and what is heard over it goes with the shots it lies over, as long as those still come one after another; where they do not, it
    stays at its time. A song stays where it is and ends no later than the film. A join is there only between the two it was made for."""
    was = {s.name: s for s in film.shots}
    if not order or len(set(order)) != len(order) or set(order) - set(was):
        raise Unclear("these are not the shots of the film")
    lengths = {**{s.name: s.seconds for s in film.shots}, **(lengths or {})}
    names = [s.name for s in film.shots]
    begins, at = {}, 0.0
    for name in order:
        begins[name] = at
        at += lengths[name]
    whole, before = at, film.seconds
    head, parts = _apart(text)
    slots, by_name = [after for *_, after in parts], {name: (join, body) for name, join, body, _ in parts}
    follows = dict(zip(names[1:], names))  # {shot: the one before it}
    lost, made = {"joins": 0, "names": [], "went": []}, []

    def goes(what, name, words=""):
        lost["names"].append(name)
        lost["went"].append((what, name, words))

    lost["joins"] = sum(1 for name in names if was[name].join and not (name in order and (n := order.index(name)) and order[n - 1] == follows.get(name)))
    # What stands between the shots stays between them: it is no part of any.
    for n, name in enumerate(order):
        join, body = by_name[name]
        kept_ = join if n and order[n - 1] == follows.get(name) else ""
        made.append((name, kept_, body, slots[n] if n < len(order) - 1 else "".join(slots[n:])))
    new = _together(head, made)
    now = elements.read(new)
    # Their tags are the same, in the same order, in both documents: only where they stand is another.
    where = lambda a, b: _where(a, b, film, names, order, begins, lengths, whole)
    changes = {}  # {where a tag stands in the new document: what it says anew, or None: it goes}
    for one, two in zip(film.over, _same(film.over, now.over, lambda o: (o.name, o.html))):
        if one.start <= 1 / film.fps and (one.seconds is None or one.start + one.seconds >= before - 1 / film.fps):
            if one.seconds is not None:
                changes[two.at] = {"seconds": paper._short(whole)}
            continue
        long = one.seconds if one.seconds is not None else before - one.start
        there = where(one.start, one.start + long)
        if there is None:
            changes[two.at] = None
            goes("over", one.name, elements.words(one.html))
        elif abs(there[0] - one.start) > 0.0005 or abs(there[1] - there[0] - long) > 0.0005:
            cut = abs(there[1] - there[0] - long) > 0.02
            changes[two.at] = {"from": paper._short(there[0]) or "0", "seconds": paper._short(there[1] - there[0]), **({"designed": paper._short(one.said.get("designed") or long)} if cut else {})}
    heard = [(one, two) for one, two in zip(film.sounds, _same(film.sounds, now.sounds, lambda o: (o.name, o.file, o.start, o.shot))) if one.shot is None]
    spoken = []
    for one, two in heard:
        long = one.seconds if one.seconds is not None else 0.0
        # A sound belongs to the moment it begins at; somebody who speaks, to all they speak over.
        there = where(one.at, one.at + (long if one.speech and long else 1 / film.fps))
        if one.speech:
            spoken.append((one, two, there and there[0], long))
        elif there is None:
            changes[two.tag] = None
            goes("sound", one.name)
        elif abs(there[0] - one.at) > 0.0005:
            changes[two.tag] = {"at": paper._short(there[0]) or "0"}
    # Nobody speaks over themselves: where that would come of it, all of them keep their times; where shots went, the later one waits.
    gone = [name for name in names if name not in order]
    over = lambda rows: any(b < a + long - 0.02 for (a, long), (b, _) in zip(rows, rows[1:]))
    rows = sorted((at_, long) for _, _, at_, long in spoken if at_ is not None)
    if over(rows) and not over(sorted((one.at, long) for one, *_, long in spoken)):
        if gone:
            free, later = 0.0, {}
            for one, two, at_, long in sorted((r for r in spoken if r[2] is not None), key=lambda r: r[2]):
                later[two.tag] = max(at_, free)
                free = later[two.tag] + long
            spoken = [(one, two, later.get(two.tag), long) for one, two, _, long in spoken]
        else:
            spoken = [(one, two, one.at, long) for one, two, _, long in spoken]
    for one, two, at_, long in spoken:
        if at_ is None or at_ >= whole - 0.05:
            changes[two.tag] = None
            goes("sound", one.name)
        elif abs(at_ - one.at) > 0.0005:
            changes[two.tag] = {"at": paper._short(at_) or "0"}
    for song, tag in zip(film.music, paper.tags(new, "music")):
        a, b = float(song.get("at", 0)), song.get("to")
        if a >= whole - 0.05:
            changes[tag] = None
            goes("music", song.get("song", ""))
        elif b is not None and (float(b) >= before - 0.1 or float(b) > whole) and abs(float(b) - whole) > 0.0005:
            changes[tag] = {"to": paper._short(whole)}
    for tag in sorted(changes, reverse=True):
        kind = paper._TAG.match(new, tag)[2].lower()
        if changes[tag] is not None:
            new = paper.said_anew(new, tag, changes[tag])
        else:
            new = paper.without_layers(new, {tag}) if kind == "over" else paper.heard(new, tag, {"gone": True})
    return new, lost


def _same(was, now, key):
    """The things of one document in the order of the same things in another, of which some may be gone with their shot."""
    left, found = list(now), []
    for one in was:
        two = next((two for two in left if key(two) == key(one)), None)
        if two is not None:
            left.remove(two)
        found.append(two)
    return found


def _where(a, b, film, names, order, begins, lengths, whole):
    """(from, to) of what went from a to b in the film as it was, in the film as it is now; None where all it lay over is gone."""
    frame = 1 / film.fps
    under = [s for s in film.shots if min(b, s.at + s.seconds) - max(a, s.at) > frame / 2] or [max((s for s in film.shots if s.at <= a + frame / 2), key=lambda s: s.at)]
    left = [s for s in under if s.name in order]
    if not left:
        return None
    places = [order.index(s.name) for s in left]
    if places != list(range(places[0], places[0] + len(places))):
        long = min(b - a, whole)
        start = min(a, whole - long)
        return start, start + long
    one, last = left[0], left[-1]
    start = begins[one.name] + min(max(0.0, a - one.at) if one is under[0] else 0.0, lengths[one.name])
    end = begins[last.name] + (min(b - last.at, lengths[last.name]) if last is under[-1] else lengths[last.name])
    return (start, max(end, start + frame)) if start < whole - frame / 2 else None
