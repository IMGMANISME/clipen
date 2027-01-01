"""What is drawn over a film stays the same thing from one version to the next: found again by its name, wherever its shot
went, and what a person did to it by hand stays with it."""

from __future__ import annotations

import re

from clipen.post.ways import Unclear

from . import paper
from .captions import BY_HAND


def _all(film):
    """[(the shot it is in or None, layer)] in the order of the document."""
    return [*((s.name, l) for s in film.shots for l in s.layers), *((None, l) for l in film.over)]


def which(film):
    """{where a layer's tag stands: (its shot or "", its name, how many of that name stand before it there)}: what it is told by
    where the document is another. Two things may bear one name, and only one of them may be there to be seen."""
    seen, found = {}, {}
    for shot, layer in _all(film):
        key = (shot or "", layer.name)
        found[layer.at] = (*key, seen.get(key, 0))
        seen[key] = seen.get(key, 0) + 1
    return found


def _plain(text):
    return re.sub(r"\s+", " ", text).strip()


def _frame(text):
    """The tags of a layer without its words: the same tags stand in the same place."""
    return re.sub(r">[^<]*<", "><", f">{_plain(text)}<")


def pairs(before, after):
    """[(shot, layer, shot now, layer now)] of what is the same thing in two films, and what of the first is gone."""
    old, new, found = _all(before), _all(after), []

    def match(same):
        for one in list(old):
            fit = [two for two in new if same(one, two)]
            if len(fit) == 1 and sum(same(three, fit[0]) for three in old) == 1:
                found.append((*one, *fit[0]))
                old.remove(one)
                new.remove(fit[0])

    match(lambda a, b: a[0] == b[0] and a[1].name == b[1].name)
    match(lambda a, b: a[1].name == b[1].name)
    match(lambda a, b: _plain(a[1].html) == _plain(b[1].html))
    # A name that is there more than once is still there: the first goes with the first.
    for same in (lambda a, b: a[0] == b[0] and a[1].name == b[1].name, lambda a, b: a[1].name == b[1].name):
        for one in list(old):
            if (two := next((two for two in new if same(one, two)), None)) is not None:
                found.append((*one, *two))
                old.remove(one)
                new.remove(two)
    return found, old


def missed(before, after, read, but=()):
    """[(shot or None, layer)] of what is in the first film and not in the second, though nobody said why: not what is called as one in
    but, not what was in a shot that is gone, no line a person wrote for what is not said any more (_captions_again), and nothing at whose
    time something new is drawn, which may stand in its place."""
    now = read(after)
    found, gone = pairs(read(before), now)
    there, begins = {id(two) for *_, two in found}, {None: (0.0, now.seconds), **{s.name: (s.at, s.seconds) for s in now.shots}}

    def when(shot, layer):
        at, long = begins[shot]
        first = at + layer.start
        return first, min(at + long, first + layer.seconds) if layer.seconds is not None else at + long

    new = [when(shot, layer) for shot, layer in _all(now) if id(layer) not in there]
    left = [(shot, one) for shot, one in gone if one.name not in but and shot in begins and not one.name.startswith(BY_HAND)]
    return [(shot, one) for shot, one in left if not any(a < when(shot, one)[1] and when(shot, one)[0] < b for a, b in new)]


def put_back(before, after, some, read):
    """The document with these layers of an earlier one in it again, whole as they were, each in its shot or over the film. One that
    hangs on what is not there any more stays out."""
    for shot, one in some:
        tag = f"{paper.attributes(before, one.at)}>{one.html}"
        there = paper.put_in(after, shot, f"<layer{tag}</layer>") if shot else paper.put_over(after, f"<over{tag}</over>")
        try:
            read(there)
        except Unclear:
            continue
        after = there
    return after


def mended(before, after, read):
    """The document after somebody changed it, with what a person had put somewhere by hand back where it was, if only that was
    lost. (the document, names put back, [(shot, name)] of what is gone, [(shot, name)] of what stands elsewhere now)"""
    found, gone = pairs(read(before), read(after))
    back, elsewhere = {}, []
    for shot, one, now, two in found:
        same = _frame(one.html) == _frame(two.html)
        for what in ("move", "type", "scale", "colours", "designed"):
            had = one.said.get(what)
            if not had or two.said.get(what) == had:
                continue
            if not two.said.get(what) and same and not (what in ("move", "scale") and "stick" in two.said):
                # When it is there was put so by hand where it says how long it was designed to be.
                back.setdefault(two.at, {}).update({"designed": had, **({"from": one.start, "seconds": one.seconds} if one.seconds else {})} if what == "designed" else {"by" if what == "move" else what: had})
            elif (now, two.name) not in elsewhere:
                elsewhere.append((now, two.name))
    names = [two.name for _, _, _, two in found if two.at in back]
    text, gone, again = _captions_again(before, paper.changed(after, back) if back else after, gone, read)
    return text, names + again, [(shot, one.name) for shot, one in gone], elsewhere


def sounds_gone(before, after):
    """[(the shot it was in or None, name)] of the sounds of a film that are not in it any more."""
    left = [one.name for one in after.sounds]
    files = [one.file for one in after.sounds]
    gone = []
    for one in before.sounds:
        if one.name in left:
            left.remove(one.name)
        elif files.count(one.file) < sum(other.file == one.file for other in before.sounds):
            gone.append((one.shot, one.name))
    return gone


def _captions_again(before, after, gone, read):
    """What a person wrote where something is said and stood in no caption goes with the sound: it is there again in whichever shot
    still lets that second of the footage be heard. (the document, what of the gone is still gone, the names that are back)"""
    old, still, back = {s.name: s for s in read(before).shots}, [], []
    second = lambda shot: (shot.said.get("clip"), float(shot.said.get("from", 0) or 0), _pace(shot))
    for name, one in gone:
        shot = old.get(name)
        if shot is None or not one.name.startswith(BY_HAND) or not _pace(shot):
            still.append((name, one))
            continue
        clip, start, pace = second(shot)
        at, put = start + one.start * pace, None
        for new in read(after).shots:
            same, begins, now = second(new)
            if same == clip and now and new.said.get("sound") not in (None, "0") and -0.05 <= (at - begins) / now <= new.seconds - 0.3:
                there = max(0.0, (at - begins) / now)
                long = min(new.seconds - there, (one.seconds or shot.seconds - one.start) * pace / now)
                put = paper.put_in(after, new.name, f'<layer name="{one.name}" from="{there:.2f}" seconds="{long:.2f}"{paper.attributes(before, one.at, but=("name", "from", "seconds"))}>{one.html}</layer>')
                break
        if put is None:
            still.append((name, one))
        else:
            after = put
            back.append(one.name)
    return after, still, back


def _pace(shot):
    """How fast the sound of a shot goes: one whose speed changes is heard as it was filmed."""
    try:
        return float(shot.said.get("speed", 1))
    except ValueError:
        return 1.0


def named(text, read):
    """The document with a name on every layer that had none, so that it is found again after others came before it."""
    film, says = read(text), {}
    for _, layer in _all(film):
        says[layer.at] = layer.name
    return paper.with_names(text, says)
