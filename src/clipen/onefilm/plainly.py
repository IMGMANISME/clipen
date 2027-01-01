"""What a shot does with its footage, and what became different between two versions of a film, as facts read from the document:
for a person who looks at the timeline, whatever anybody says was done."""

from __future__ import annotations

import json
import math

from clipen.post.ways import Unclear, Way

from . import captions, elements, kept, letters
from .paper import settings

_STANDS = {"zoom": 1.0, "x": 0.5, "y": 0.5, "turn": 0.0, "shake": 0.0, "steady": 0.0, "depth": 0.0, "speed": 1.0}


_BY_HAND = ("move", "type", "scale", "colours", "designed")


def _way(value, seconds, usual):
    """(where it begins, where it ends, the least, the most) of a value that may go a way through time."""
    if value is None:
        return (usual,) * 4
    if isinstance(value, str):
        value = settings(f"v: {value}", "value")["v"]
    way = Way(value, seconds)
    seen = [float(way(seconds * k / 60)) for k in range(61)]
    return tuple(round(v, 3) for v in (seen[0], seen[-1], min(seen), max(seen)))


def shot(one):
    """[{"is", ...}] of what a shot does with its footage: zoom, slide, frame, turn, shake, steady, hold, depth, speed, look."""
    found = []
    try:
        camera = settings(one.said.get("camera"), "camera") if isinstance(one.said.get("camera"), str) else one.said.get("camera") or {}
        way = {k: _way(camera.get(k), one.seconds, v) for k, v in _STANDS.items() if k != "speed"}
        speed = _way(one.said.get("speed"), one.seconds, 1.0)
    except (Unclear, TypeError, ValueError):
        return [{"is": what} for what in ("camera", "speed", "look") if one.said.get(what)]
    moves = lambda k, much: way[k][3] - way[k][2] > much
    said = lambda k: {"from": way[k][0], "to": way[k][1], "least": way[k][2], "most": way[k][3]}
    if moves("zoom", 0.002):
        found.append({"is": "zoom", **said("zoom")})
    if moves("x", 0.001) or moves("y", 0.001):
        found.append({"is": "slide", "x": list(way["x"][:2]), "y": list(way["y"][:2])})
    if not moves("zoom", 0.002) and way["zoom"][0] > 1.002:
        found.append({"is": "closer", "by": way["zoom"][0]})
    if moves("turn", 0.05) or abs(way["turn"][0]) > 0.05:
        found.append({"is": "turn", **said("turn")})
    if way["shake"][3] > 0:
        found.append({"is": "shake", "by": way["shake"][3]})
    if way["steady"][3] > 0:
        found.append({"is": "steady", "by": way["steady"][3]})
    if camera.get("hold"):
        found.append({"is": "hold", "of": str(camera["hold"])})
    if way["depth"][3] > 0:
        found.append({"is": "depth", "by": way["depth"][3]})
    if speed[3] == 0:
        found.append({"is": "still"})
    elif speed != (1.0,) * 4:
        found.append({"is": "speed", "from": speed[0], "to": speed[1], "least": speed[2], "most": speed[3]})
    if one.said.get("look"):
        try:
            found.append({"is": "look", "of": sorted(settings(one.said["look"], "look") if isinstance(one.said["look"], str) else one.said["look"])})
        except Unclear:
            found.append({"is": "look", "of": []})
    return found


def alike(film):
    """What each shot is made of, by its name: the same text for the same shot, wherever it stands in the film."""
    return {s.name: json.dumps([s.said, s.seconds, s.marks, [(o.name, o.html, o.start, o.seconds, o.said) for o in s.layers]], default=str, sort_keys=True) for s in film.shots}


def showing(film, clip, start, end):
    """The names of the shots that show footage of this clip between these seconds of it."""
    found = []
    for one in film.shots:
        if one.said.get("clip") == clip:
            a = _number(one.said.get("from")) or 0.0
            b = a + one.seconds * _way(one.said.get("speed"), one.seconds, 1.0)[3] if isinstance(a, float) else a
            if isinstance(a, float) and a < end and b > start:
                found.append(one.name)
    return found


def _drawn(layer):
    """What a drawn thing is, for who compares it with what it was."""
    return {"words": elements.words(layer.html), "from": layer.start, "seconds": layer.seconds, "said": {k: v for k, v in layer.said.items() if k not in _BY_HAND}, "by_hand": [layer.said.get(k) for k in _BY_HAND], "html": kept._plain(layer.html)}


def compared(before, after):
    """[{"shot": its name, "n": its number now, or was for one that is gone, "changes": [...]}] of the shots that became different, and
    {"shot": None} for what goes on over all of them. A change is {"what", "was", "now"}, or for a drawn thing {"what": "layer",
    "name", "text", "is": "new"/"gone"/"changed", "of": [...]}. What is not here is as it was."""
    old, new = {s.name: (n, s) for n, s in enumerate(before.shots, 1)}, {s.name: (n, s) for n, s in enumerate(after.shots, 1)}
    rows = {}
    add = lambda name, change: rows.setdefault(name, []).append(change)
    for name, (_, s) in new.items():
        if name not in old:
            add(name, {"what": "shot", "is": "new"})
            continue
        was = old[name][1]
        if was.said.get("clip") != s.said.get("clip") or _number(was.said.get("from")) != _number(s.said.get("from")):
            add(name, {"what": "footage", "was": [was.said.get("clip"), _number(was.said.get("from"))], "now": [s.said.get("clip"), _number(s.said.get("from"))]})
        if not math.isclose(was.seconds, s.seconds, abs_tol=0.005):
            add(name, {"what": "seconds", "was": round(was.seconds, 2), "now": round(s.seconds, 2)})
        one, two = ({e["is"]: e for e in shot(v)} for v in (was, s))
        for what in dict.fromkeys([*one, *two]):
            a, b = one.get(what), two.get(what)
            if what == "look":
                if was.said.get("look") != s.said.get("look"):
                    add(name, {"what": "look", "was": bool(a), "now": bool(b)})
            elif a != b:
                add(name, {"what": what, "was": a, "now": b})
        if (_number(was.said.get("sound")) or 0) != (_number(s.said.get("sound")) or 0):
            add(name, {"what": "sound", "was": _number(was.said.get("sound")) or 0, "now": _number(s.said.get("sound")) or 0})
        if json.dumps(was.join, sort_keys=True, default=str) != json.dumps(s.join, sort_keys=True, default=str):
            add(name, {"what": "join", "was": was.join is not None, "now": s.join is not None})
    for name in old:
        if name not in new:
            add(name, {"what": "shot", "is": "gone"})
    same, gone = kept.pairs(before, after)
    known = {id(two) for _, _, _, two in same}
    for there, one, now, two in same:
        a, b = _drawn(one), _drawn(two)
        of = [k for k in ("words", "from", "seconds", "by_hand") if a[k] != b[k]] + (["place"] if a["said"] != b["said"] or there != now else [])
        if a["html"] != b["html"] and "words" not in of:
            of.append("drawing")
        if of:
            add(now, {"what": "layer", "is": "changed", "name": two.name, "text": b["words"][:120], "of": of, **({"was": a["words"][:120]} if "words" in of else {})})
    for where, one in gone:
        if where is None or where in new:
            add(where, {"what": "layer", "is": "gone", "name": one.name, "text": elements.words(one.html)[:120]})
    for where, two in kept._all(after):
        if id(two) not in known and (where is None or where in old):
            add(where, {"what": "layer", "is": "new", "name": two.name, "text": elements.words(two.html)[:120]})
    if [m for m in before.music] != [m for m in after.music]:
        add(None, {"what": "music"})
    heard = lambda film: [(s.file, s.name, round(s.at, 2), s.start, s.seconds, s.gain, s.into, s.out, s.speech) for s in film.sounds]
    if heard(before) != heard(after):
        add(None, {"what": "sounds"})
    if before.captions != after.captions:
        add(None, {"what": "captions"})
    if (before.style, before.script) != (after.style, after.script):
        add(None, {"what": "style"})
    if before.look != after.look:
        add(None, {"what": "film_look"})
    if [n for n in old if n in new] != [n for n in new if n in old]:
        add(None, {"what": "order"})
    number = lambda name: None if name is None else (new.get(name) or old[name])[0]
    out = [{"shot": name, "n": number(name), **({"gone": True} if name is not None and name not in new else {}), "changes": changes} for name, changes in rows.items()]
    return sorted(out, key=lambda r: (r["n"] is None, r["n"] or 0, "gone" in r))


_NEAR = 8  # pixels: what stands no farther from where it stood has not been moved


def _elsewhere(one, two):
    """Whether something stands elsewhere: words that are longer or larger now still begin, end or are centred where they were."""
    lines = lambda box: [(box[k], box[k] + box[k + 2] / 2, box[k] + box[k + 2]) for k in (0, 1)]
    return any(all(abs(a - b) > _NEAR for a, b in zip(was, now)) for was, now in zip(lines(one), lines(two)))


def of_the_person(rows, before, after, by_hand, box=lambda film, layer: None):
    """The same (compared), where what became different is something the person had changed by hand: "yours" says what of theirs is
    another now, and back, where all of it is known, what makes it theirs again. It may be what they asked for: it is told and nothing
    else. box: [x, y, wide, high] of a layer of one of the two films as it is seen, or None; a design may put elsewhere what the
    person had placed, though their own mark on it is as it was."""
    placed = {(one.get("shot"), one["name"]): one for one in by_hand}

    def hand_of(shot, layer):
        # A caption that the person wrote is theirs, every word of it.
        return placed.get((shot, layer.name)) or ({"style": {"words": {w: w for w in letters.fields(layer.html) or []}}} if layer.name.startswith(captions.BY_HAND) else None)

    find = lambda shot, name, is_: next((c for r in rows if r["shot"] == shot for c in r["changes"] if c["what"] == "layer" and c["is"] == is_ and c["name"] == name), None)

    def told(shot, layer):
        if change := find(shot, layer.name, "changed"):
            return change
        # Only the style of the whole film is another, and with it where this stands.
        change = {"what": "layer", "is": "changed", "name": layer.name, "text": elements.words(layer.html)[:120], "of": ["place"]}
        if row := next((r for r in rows if r["shot"] == shot), None):
            row["changes"].append(change)
        else:
            rows.append({"shot": shot, "n": next((n for n, s in enumerate(after.shots, 1) if s.name == shot), None), "changes": [change]})
        return change

    same, gone = kept.pairs(before, after)
    for shot, one, now, two in same:
        if (hand := hand_of(shot, one)) is None:
            continue
        style, change = hand.get("style") or {}, find(now, two.name, "changed")
        was, there = letters.fields(one.html) or [], letters.fields(two.html) or []
        mine = set((style.get("words") or {}).values())
        back = {}
        if [w for w in was if w in mine and w not in there]:
            back["words"] = {b: a for a, b in zip(was, there) if a in mine and a != b} if len(was) == len(there) else None
        if one.said.get("type") and one.said.get("type") != two.said.get("type"):
            back["type"] = one.said["type"]
        moved = hand.get("from") != hand.get("to")
        if moved or any(p.get("by") for p in ((one.said.get("type") or {}).get("parts") or {}).values()):
            stood, stands = box(before, one), box(after, two)
            if stood and stands:
                if _elsewhere(stood, stands):
                    # As the page showed it when they put it there, unless it was moved since.
                    to = hand.get("to") or stood
                    back["place"] = [round(v) for v in (to if moved and all(abs(a - b) <= _NEAR for a, b in zip(to, stood)) else stood)[:2]]
            elif moved and (one.said.get("move") != two.said.get("move") or change and "place" in change["of"]):
                back["place"] = None
        if back:
            (change or told(now, two))["yours"] = {"of": [k for k in ("words", "place", "type") if k in back], **({"back": back} if all(back.values()) else {})}
    for shot, one in gone:
        if hand_of(shot, one) and (change := find(shot, one.name, "gone")):
            change["yours"] = {"of": ["gone"]}
    return sorted(rows, key=lambda r: (r["n"] is None, r["n"] or 0, "gone" in r))


def _number(value):
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return value
