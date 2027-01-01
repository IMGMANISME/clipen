"""What a film is made of besides its shots, read from its own document: words, graphics, joins, what the camera does, songs.

It is all drawn into the picture, so the timeline of a finished film would show nothing but its shots."""

from __future__ import annotations

import html
import re

from . import kept, paper, written
from .captions import BY_HAND, playing


class _Any(dict):
    """Clips of which only the names in the document are known."""

    def __contains__(self, name):
        return True

    def __getitem__(self, name):
        return 1e6


_UNSEEN = re.compile(r"<(style|script|title|defs)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)


# What a person may do by hand to each kind of thing on the timeline, and what they ask the AI for: they arrange what stands on it by
# itself, and how the picture goes from one shot to the next, how it moves and what colours it has is the AI's; that can be taken out.
# gone: out of the film. when: earlier, later, longer or shorter. place: elsewhere in the picture, larger, in other colours.
CAN = {"layer": ["gone", "when", "place"], "held": ["gone", "when"], "caption": ["gone", "when", "words"], "heard": ["gone", "when", "gain"], "join": ["gone"], "shot": ["gone"]}


def _after(lengths, file, until, fps):
    """[how many frames more a file has after this second of it], [] where nobody knows."""
    return [max(0, round((known - until) * fps))] if (known := (lengths or {}).get(file)) else []


def words(text):
    """What a layer has to read, as one line."""
    text = re.sub(r"<(br|p|div|li|h\d|tr)\b[^>]*>", " ", _UNSEEN.sub(" ", text), flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", "", text))).strip()


def read(text):
    """The film of a document whose clips are not at hand: all but the lengths that hang on them."""
    return paper.parse(text, _Any())


def emptied(text):
    """What the layers are called of which only the tags are there, with nothing drawn in them."""
    said = (re.search(r"""(?<![\w-])name\s*=\s*("[^"]*"|'[^']*')""", paper.attributes(text, at)) for at in read(text).blanks)
    return {html.unescape(name[1][1:-1]) for name in said if name}


def listed(text, frames, fps, spoken=None, lengths=None, pictures=None, out=(), idle=(), undrawn=()):
    """[{"id", "kind", "name", "text", "start_frame", "duration_frames", "shot", "held"}] in the order of the document.

    frames: where each shot starts in the film as it was made, and where the last one ends. spoken: [(from, to, words)] in seconds, None where nobody knows. lengths: {file: its seconds} of the sounds.
    pictures: {clip: what its file is called} of those that are no footage, such as a logo: a layer that shows only one of them has its "file".
    out: which layers were taken out though their tags are there; undrawn: which are to be there and show nothing (both as kept.which tells
    them, editing/as_shown.py): those say "undrawn". idle: the names of shots whose steadying does nothing.
    at, of what stands in the picture by itself, is where its tag stands in the document: that can be moved. held says why a thing has no place of its own: it lies on a surface, goes along with something, or fills the picture.
    can: what a person may do to it themselves (CAN). within: the first and the last frame of the shot it cannot leave. room: how many frames more its file has before what is heard of it, and after."""
    from . import hand, plainly

    film = read(text)
    if len(film.shots) + 1 != len(frames):
        return []
    found, last, names = [], frames[-1], {}

    def add(kind, name, start, end, shot=None, **more):
        start, end = max(0, round(start)), min(last, round(end))
        if end > start:
            # The same thing has the same id in every version of the film.
            own = f"in-{kind if not name or kind in ('music', 'voice', 'effect') else 'layer'}/{shot or 'over'}/{name}"
            names[own] = names.get(own, 0) + 1
            found.append({"id": own if names[own] == 1 else f"{own}#{names[own]}", "kind": kind, "name": name, "start_frame": start, "duration_frames": end - start, **({"shot": shot} if shot else {}), **more})

    out, undrawn, which = {tuple(one) for one in out}, {tuple(one[:3]) for one in undrawn}, kept.which(film)

    def lay(layer, begins, ends, shot):
        if which[layer.at] in out:
            return
        # On the frames it is drawn on.
        start, count = paper.frames_of(layer, begins / fps, (ends - begins) / fps, fps)
        end = min(ends, start + count)
        said, held = " ".join(written.texts(layer.html)), None
        if stick := layer.said.get("stick"):
            held = "surface" if layer.said.get("flat") else "follows"
        kind = "words" if said else "footage" if "<footage" in layer.html.lower() else "graphic"
        shows = {clip for clip, *_ in paper.footage_in(layer.html)} if kind == "footage" and pictures else ()
        file = {"file": name} if len(shows) == 1 and (name := pictures.get(next(iter(shows)))) else {}
        lost = {"undrawn": True} if which[layer.at] in undrawn else {}
        move = {k: layer.said[own] for k, own in (("moved", "move"), ("scale", "scale"), ("recoloured", "colours")) if layer.said.get(own)}
        within = {"within": [round(begins), round(ends)]} if shot and hand.stays(layer) else {}
        add(kind, layer.name, start, end, shot, stands=layer.at, can=CAN["held" if held else "layer"], **within, **({"said": True} if layer.name.startswith(BY_HAND) else {}), **({"text": said[:200]} if said else {}), **({"type": layer.said["type"]} if layer.said.get("type") else {}), **({"held": held, "on": str(stick)} if held else {"at": layer.at}), **move, **file, **lost)

    for n, shot in enumerate(film.shots):
        a, b = frames[n], frames[n + 1]
        if shot.join is not None:
            half = float(shot.join.get("seconds", 0.6)) * fps / 2 if isinstance(shot.join.get("seconds", 0.6), (int, float)) else 0.3 * fps
            add("join", "", a - half, a + half, shot.name, can=CAN["join"])
        done = [what for what in ("camera", "speed", "look") if shot.said.get(what)]
        # A camera or a speed that is told to do nothing is no effect: there would be a piece on the timeline with nothing to say.
        if done and (facts := [f for f in plainly.shot(shot) if f["is"] != "steady" or shot.name not in idle]):
            add("shot", "", a, b, shot.name, does=done, facts=facts, can=CAN["shot"])
        for layer in shot.layers:
            lay(layer, a, b, shot.name)
    for layer in film.over:
        lay(layer, 0, last, None)
    if film.look:
        add("shot", "", 0, last, does=["look"], can=CAN["shot"])
    for a, b, said in spoken or ():
        add("caption", "", a * fps, b * fps, text=words(said)[:200], can=CAN["caption"])
    if film.captions and spoken is None:
        add("caption", "", 0, last)
    for song, tag in zip(film.music, paper.tags(text, "music")):
        a = float(song.get("at", 0))
        add("music", song.get("song", ""), a * fps, float(song.get("to", last / fps)) * fps, tag=tag, gain=float(song.get("gain", 0) or 0), can=CAN["heard"], room=[round(float(song.get("from", 0) or 0) * fps), *_after(lengths, song.get("song"), float(song.get("from", 0) or 0) + float(song.get("to", last / fps)) - a, fps)])
    for one, a, b in playing(film, {"sounds": {name: {"seconds": s} for name, s in (lengths or {}).items()}}):
        add("voice" if one.speech else "effect", one.name, a * fps, b * fps, one.shot, tag=one.tag, gain=one.gain, can=CAN["heard"], room=[round(one.start * fps), *_after(lengths, one.file, one.start + b - a, fps)])
    return found
