"""What stands in the document of a film and cannot be seen in it: a layer an AI took out by leaving its tag there with nothing to be
seen in it, a steadying that did nothing, and a thing that was to be drawn and shows nothing. Of a film made now the first two are not in
its document any more, and the last is known from its making. For one made before, it is found out once, beside the page, and kept next to
the film; the film and its document stay as they are.

A layer is told by kept.which: a name alone may be that of another layer, which is there to be seen."""

from __future__ import annotations

import json
import threading
from dataclasses import replace

from clipen import errorlog
from clipen.onefilm import elements, kept, paper, placing

from .production_media import atomic_json

NOW = 3  # one_film._steadying: what a film made by this Clipen says of itself
_FINDING: dict = {}


def _broken(trouble):
    """{name: what its page said} of the layers that could not be drawn."""
    return {name: said for line in trouble for name, _, said in [line.partition(": ")]}


def taken_out(text, unseen, trouble, earlier):
    """Which layers were taken out, of those that show nothing at any moment (placing.unseen): something else was drawn in them in an
    earlier document. What could not be drawn, what a person put out of the picture and what never showed anything are no such: they
    stay, and are seen to be missing. For a film of which nobody said what was taken out."""
    broken, was = _broken(trouble), {}
    some = {tuple(one) for one in unseen if one[1] not in broken}
    if not some:
        return []
    for one in earlier:
        try:
            for _, layer in kept._all(elements.read(one)):
                was.setdefault(layer.name, set()).add(kept._plain(layer.html))
        except ValueError:
            continue
    film = elements.read(text)
    which = kept.which(film)
    return [which[l.at] for _, l in kept._all(film) if which[l.at] in some and was.get(l.name, set()) - {kept._plain(l.html)}]


def meant_to_go(text, unseen, trouble, handed, again=(), before="", hollow=()):
    """Which layers were taken out in a round, of those that show nothing. handed: what the AI left when it handed over: once_gone is what
    it had taken out before it put something with nothing to be seen in its place, or said to have taken out. What it was to draw anew and
    could not is not taken out: it stays, and is seen to be missing. again: what the person asked to have drawn. hollow: which had been
    taken out of the film before already; those nobody touched go with it."""
    broken, once = _broken(trouble), set(handed.get("once_gone") or ()) - set(again)
    old = {name: html for (_, name, _), html in _drawn(before).items()} if before else {}
    now, hollow = _drawn(text), {tuple(one) for one in hollow}
    left = lambda one: one in hollow and one[1] not in again and old.get(one[1]) == now.get(one)
    return [one for one in map(tuple, unseen) if one[1] not in broken and (one[1] in once or left(one))]


def _drawn(text):
    film = elements.read(text)
    which = kept.which(film)
    return {which[l.at]: kept._plain(l.html) for _, l in kept._all(film)}


def cleaned(text, idle=(), out=()):
    """The document without the tags in which nothing is drawn, the layers of out, and the steadying of the shots idle."""
    film = elements.read(text)
    out = {tuple(one) for one in out}
    text = paper.without_layers(text, {*film.blanks, *(at for at, one in kept.which(film).items() if one in out)})
    return paper.without_steady(text, [s.tag for s in elements.read(text).shots if s.name in idle]) if idle else text


def undrawn(unseen, trouble, out=()):
    """[[shot, name, nth, what its page said or None]] of what is to be there and shows nothing, told as in the document without out."""
    broken, out = _broken(trouble), {tuple(one) for one in out}
    before = lambda one: sum(other[:2] == one[:2] and other[2] < one[2] for other in out)
    return [[one[0], one[1], one[2] - before(one), broken.get(one[1])] for one in map(tuple, unseen) if one not in out]


def followed(found, before, after):
    """The same (of) for a document in which something was taken out or put elsewhere by hand: every layer is told as it stands there."""
    old, new = (elements.read(one) for one in (before, after))
    left, to, was, now = kept._all(new), {}, kept.which(old), kept.which(new)
    for _, one in kept._all(old):
        same = [two for _, two in left if two.name == one.name]
        if two := next((two for two in same if two.html == one.html), same[0] if len(same) == 1 else None):
            left = [row for row in left if row[1] is not two]
            to[was[one.at]] = now[two.at]
    rows = lambda some: [[*to[tuple(one[:3])], *one[3:]] for one in some if tuple(one[:3]) in to]
    return {**found, "out": rows(found.get("out") or ()), "undrawn": rows(found.get("undrawn") or ())}


def of(known, made_of):
    """{"out": [which layers], "idle": [names of shots], "undrawn": [which layers, and what their page said]} of the film a version shows,
    {} where there is nothing, None while it is being found out. known: one_film.known_of. made_of: gives whoever can make it again, and
    is only asked beside the page."""
    path = known["html"].with_suffix(".shown.json")
    if "bare" in known:
        return {}
    earlier = known.get("steadying") != NOW
    if path.is_file():
        try:
            if "undrawn" in (found := json.loads(path.read_text(encoding="utf-8"))):
                return found
            earlier = True  # Told by names alone, as it was once.
        except (OSError, ValueError):
            return {}
    if _FINDING.get(path) is None:
        _FINDING[path] = threading.Thread(target=_find, args=(known, made_of, path, earlier), name="clipen-as-shown", daemon=True)
        _FINDING[path].start()
    # Where it could not be found out, which was noted, the film is listed as its document has it until Clipen is started again.
    return None if _FINDING[path].is_alive() else {}


def keep(html, found):
    atomic_json(html.with_suffix(".shown.json"), found)


def _find(known, made_of, path, earlier):
    """earlier: nobody told what was taken out of it, or whether its steadying does anything."""
    try:
        text, moment = known["html"].read_text(encoding="utf-8"), known["html"].stat().st_mtime
        film = elements.read(text)
        steadied = lambda s: earlier and "steady" in s.said.get("camera", "") and "hold" not in s.said.get("camera", "")
        layers = [l for s in film.shots for l in s.layers if _alone(l)] + [l for l in film.over if _alone(l)]
        found = {"out": [], "idle": [], "undrawn": []}
        if layers or any(map(steadied, film.shots)):
            maker = made_of()
            maker.beside = maker.slowly = True
            film = maker.read(text)
            which = kept.which(film)
            only = lambda s: {k: v for k, v in s.said.items() if k != "look" and (k != "camera" or steadied(s))}
            bare = replace(
                film,
                shots=[replace(s, said=only(s), marks={}, join=None, layers=[_by_itself(l) for l in s.layers if _alone(l)]) for s in film.shots],
                over=[l for l in film.over if _alone(l)],
                captions=None,
            )
            made = maker.prepare(bare, True)
            alone = {one: at for at, one in kept.which(bare).items()}
            unseen = [which[alone[one]] for one in placing.unseen(maker, made)]
            trouble = made.trouble or made.sheets.trouble
            if earlier:
                before = [f.read_text(encoding="utf-8") for f in known["html"].parent.glob("*.html") if f != known["html"] and f.stat().st_mtime < moment]
                found["out"], found["idle"] = [list(one) for one in taken_out(text, unseen, trouble, before)], made.idle
            # Told as they stand in this document, which keeps the tags of what was taken out.
            out = {tuple(one) for one in found["out"]}
            found["undrawn"] = undrawn([one for one in unseen if one not in out], trouble)
        atomic_json(path, found)
    except Exception as error:  # noqa: BLE001 - the film is watched all the same
        errorlog.note("what of a film is not to be seen in it", error)


def _alone(layer):
    """Whether a layer can be drawn without what is marked in the footage, and plays none of it: such a one shows something."""
    return "stick" not in layer.said and "<footage" not in layer.html.lower()


def _by_itself(layer):
    return replace(layer, said={k: v for k, v in layer.said.items() if k != "behind"})
