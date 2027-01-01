"""Reads film.html: the shots in order, what joins them, what is marked in them, and the HTML drawn over them."""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field

from clipen.post.ways import Unclear, Wrong, read, still

from . import letters, recolour, written

_ATTRIBUTES = r"""(?:"[^"]*"|'[^']*'|[^>"'])*"""
_TAG = re.compile(rf"<(/?)(film|shot|join|mark|layer|over|music|sound|captions|cover|style|script)\b({_ATTRIBUTES})>", re.I)
_ONE = re.compile(r"""([\w-]+)\s*(?:=\s*("[^"]*"|'[^']*'|[^\s"'>/]+))?""")
_FOOTAGE = re.compile(rf"<footage\b({_ATTRIBUTES})>", re.I)
_SAY = re.compile(rf"<say\b({_ATTRIBUTES})>(.*?)</say\s*>", re.I | re.S)
_FIX = re.compile(rf"<fix\b({_ATTRIBUTES})>(.*?)</fix\s*>", re.I | re.S)

FILM = {"size", "fps", "look", "language"}
SHOT = {"name", "clip", "from", "to", "seconds", "speed", "camera", "look", "sound", "colour"}
JOIN_WORDS = {"seconds", "open", "of", "to", "colour", "x", "y", "zoom", "turn", "angle", "soft", "snap", "follow", "flash"}
JOIN = JOIN_WORDS | {"pieces", "bend"}
MARK = {"name", "kind", "at", "from", "to", "box", "points", "holding", "empty-at", "fine"}
LAYER = {"name", "from", "seconds", "on", "behind", "follow", "takes-light", "gives-light", "glow", "shadow", "box", "move", "scale", "colours", "type", "designed"}
OVER = LAYER - {"on", "behind", "follow"}
MUSIC = {"song", "from", "at", "to", "gain", "in", "out", "under-speech"}
SOUND = {"name", "file", "at", "from", "seconds", "gain", "in", "out", "speech"}
FOOTAGE = {"clip", "from", "speed", "loop", "style", "class", "id"}
COVER = {"shot", "at", "title"}


@dataclass
class Layer:
    name: str
    html: str
    start: float
    seconds: float | None
    said: dict
    line: int
    at: int = -1  # where its tag stands in the document
    of: tuple = ()  # Of a caption of what is said: (its shot or None, the clip, from, to in the clip's seconds).


@dataclass
class Sound:
    """A file that is heard: one that happens at a moment, or somebody who speaks over the pictures."""

    name: str
    file: str
    at: float  # seconds of the film; until the shots stand, of the shot it is in
    start: float
    seconds: float | None  # None: to the end of its file
    gain: float
    into: float
    out: float
    speech: bool
    shot: str | None
    line: int
    tag: int = -1  # where its tag stands in the document


@dataclass
class Shot:
    name: str
    said: dict
    line: int
    seconds: float = 0.0
    at: float = 0.0
    marks: dict = field(default_factory=dict)
    layers: list = field(default_factory=list)
    join: dict | None = None  # how it comes in after the one before it
    tag: int = -1  # where its tag stands in the document


@dataclass
class Film:
    width: int
    height: int
    fps: float
    look: dict
    language: str
    shots: list
    over: list
    music: list
    style: str
    script: str
    blanks: list = field(default_factory=list)  # where the tags of layers stand in which nothing is drawn
    sounds: list = field(default_factory=list)
    captions: dict | None = None  # {"html": one line's design with {words} in it, "fixes": [(clip, second, words)], "says": the same in the other language, "show": which}
    cover: dict | None = None  # {"shot", "at": the second of it, "html": a title, "on": whether that is shown, "wrong"} (cover.py)

    @property
    def seconds(self):
        return self.shots[-1].at + self.shots[-1].seconds


def _said(text, known, what):
    """The attributes of a tag."""
    found = {}
    for name, value in _ONE.findall(text.rstrip().rstrip("/")):
        if value[:1] in "\"'":
            value = value[1:-1]
        found[name.lower()] = html.unescape(value)
    if unknown := sorted(set(found) - known):
        raise Unclear(f"{what} does not know {', '.join(unknown)}. It takes: {', '.join(sorted(known))}", "not_known")
    return found


def settings(text, what):
    """ "zoom: 1 -> 1.1; steady: .5" as {name: value}."""
    found = {}
    for part in filter(str.strip, (text or "").split(";")):
        name, colon, value = part.partition(":")
        name, value = name.strip().replace("-", "_"), value.strip()
        if not colon or not value:
            raise Unclear(f'{what}: "{part.strip()}" cannot be read. Write name: value; name: value', "not_read")
        found[name] = _value(value, f"{what} {name}")
    return found


def _value(text, what):
    """A number, a colour, a way through time, or a plain word (a mark's name, a kind)."""
    if re.fullmatch(r"[A-Za-z_][\w -]*(?:\s*,\s*[A-Za-z_][\w -]*)*", text):
        words = [w.strip() for w in text.split(",")]
        return words if len(words) > 1 else words[0]
    return read(text, what)


def number(text, what, low=None, high=None):
    try:
        value = float(still(text, what))
    except (TypeError, ValueError) as error:
        raise Unclear(f'{what}: "{text}" is not a number', "not_a_number") from error
    if (low is not None and value < low) or (high is not None and value > high):
        raise Unclear(f"{what}: {value:g} does not go; it is {low if low is not None else ''} to {high if high is not None else ''}", "too_much")
    return value


def _numbers(text, what, count=None):
    try:
        found = [float(v) for v in re.split(r"[\s,]+", text.strip())]
    except ValueError as error:
        raise Unclear(f'{what}: "{text}" are not numbers', "not_a_number") from error
    if count and len(found) != count:
        raise Unclear(f"{what}: {count} numbers, not {len(found)}", "not_read")
    return found


def _places(text, what):
    flat = _numbers(text, what)
    if len(flat) % 2:
        raise Unclear(f"{what}: x y pairs", "not_read")
    return [flat[k : k + 2] for k in range(0, len(flat), 2)]


def _mark(said, what):
    kind = said.get("kind", "subject")
    if not said.get("name"):
        raise Unclear(f"{what}: a mark needs a name", "not_given")
    made = {"kind": kind}
    for key in ("at", "from", "to", "fine"):
        if key in said:
            made[key] = number(said[key], f"{what} {key}", 0)
    if "empty-at" in said:
        made["empty_at"] = number(said["empty-at"], f"{what} empty-at", 0)
    if "box" in said:
        x, y, w, h = _numbers(said["box"], f"{what} box", 4)
        made["points"] = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
    if "points" in said:
        made["points"] = _places(said["points"], f"{what} points")
    if "holding" in said:
        made["holding"] = [_places(one, f"{what} holding") for one in said["holding"].split(";") if one.strip()]
    for x, y in made.get("points") or ():
        if not (-0.5 <= x <= 1.5 and -0.5 <= y <= 1.5):
            raise Unclear(f"{what}: places are shares of the picture, 0 to 1; {x:g} {y:g} is far outside", "too_much")
    return made


def _layer(said, inner, line, count, over, at=-1):
    name = said.get("name") or f"{'over' if over else 'layer'}{count}"
    what = f'line {line}, "{name}"'
    made = {}
    for key, own in (("takes-light", "blend"), ("gives-light", "light"), ("glow", "glow"), ("shadow", "shadow")):
        if key in said:
            made[own] = read(said[key], f"{what} {key}")
    if "on" in said and "follow" in said:
        raise Unclear(f"{what}: on lays it on a surface, follow has it go along with a thing. One of the two", "not_together")
    if stick := said.get("on") or said.get("follow"):
        made["stick"] = stick
        made["flat"] = "on" in said
    if "behind" in said:
        made["behind"] = [n.strip() for n in said["behind"].split(",") if n.strip()]
    if "box" in said:
        made["box"] = [int(v) for v in _numbers(said["box"].lower().replace("x", " "), f"{what} box", 2)]
    if "move" in said:
        if "stick" in made:
            raise Unclear(f"{what}: move is for what stands in the picture by itself, not for what lies on something or goes along with it", "not_together")
        made["move"] = _numbers(said["move"], f"{what} move", 2)
    if "scale" in said:
        if "stick" in made:
            raise Unclear(f"{what}: scale is for what stands in the picture by itself, not for what lies on something or goes along with it", "not_together")
        size = _numbers(said["scale"], f"{what} scale")
        if len(size) not in (1, 3) or not SMALLEST <= size[0] <= LARGEST:
            raise Unclear(f'{what} scale: how many times as large, {SMALLEST:g} to {LARGEST:g}, and the place that stays where it is: "1.3 960 540"', "wrong_size")
        made["scale"] = size
    if "colours" in said and (colours := recolour.read(said["colours"], f"{what} colours")):
        made["colours"] = colours
    if "designed" in said:
        made["designed"] = number(said["designed"], f"{what} designed", 0.04)
    if "type" in said and (type_ := letters.read(said["type"], f"{what} type")):
        made["type"] = type_
    start = number(said.get("from", 0), f"{what} from")
    seconds = number(said["seconds"], f"{what} seconds", 0.04) if "seconds" in said else None
    return Layer(name, inner, start, seconds, made, line, at)


def _sound(said, line, shot, tag):
    what = f'line {line}, sound "{said.get("name") or said.get("file", "")}"'
    if not said.get("file"):
        raise Unclear(f"line {line}, sound: give file, the name of one of the sounds there are", "not_given")
    value = lambda key, usual, low=0.0: number(said.get(key, usual), f"{what} {key}", low)
    seconds = value("seconds", None, 0.02) if "seconds" in said else None
    return Sound(said.get("name") or said["file"], said["file"], value("at", 0), value("from", 0), seconds, value("gain", 0, None), value("in", 0.01), value("out", 0.05), said.get("speech", "0") not in ("0", "false", "no"), shot, line, tag)


def _captions(inner, line):
    """The design of a line that is said, and what is written in place of what was heard."""
    fixes = []
    for m in _FIX.finditer(inner):
        said = _said(m[1], {"clip", "at"}, f"line {line}, captions fix")
        if set(said) != {"clip", "at"}:
            raise Unclear(f"line {line}, captions fix: give clip and at, a second of the clip while the line is said", "not_given")
        fixes.append((said["clip"], number(said["at"], f"line {line}, captions fix at", 0), m[2].strip()))
    design = _SAY.sub("", _FIX.sub("", inner)).strip()
    if "{words}" not in design:
        raise Unclear(f"line {line}, captions: write the HTML of one line, with {{words}} where what is said goes", "not_given")
    return {"html": design, "fixes": fixes}


def says(text):
    """[(clip, second, words)] of what is said, in the other language (tongues.py), wherever it stands in the document."""
    found = []
    for m in _SAY.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        said = _said(m[1], {"clip", "at"}, f"line {line}, say")
        if set(said) != {"clip", "at"}:
            raise Unclear(f"line {line}, say: give clip and at, a second of the clip while the line is said", "not_given", "say")
        found.append((said["clip"], number(said["at"], f"line {line}, say at", 0), m[2].strip()))
    return found


SMALLEST, LARGEST = 0.05, 20.0


def _cover(attributes, inner, line):
    """The picture that stands for the film. It is no part of it: what is wrong with it is told and keeps nothing from being made."""
    try:
        said = _said(attributes, COVER, f"line {line}, cover")
        if not said.get("shot"):
            raise Unclear(f"line {line}, cover: give shot, the name of the one it is taken from, and at, the second of that shot")
        return {"shot": said["shot"], "at": number(said.get("at", 0), f"line {line}, cover at", 0), "html": inner.strip(), "on": said.get("title", "").lower() == "on", "wrong": None}
    except Unclear as error:
        return {"shot": None, "at": 0.0, "html": "", "on": False, "wrong": str(error)}


_CAPTIONS = re.compile(rf"<captions\b({_ATTRIBUTES})>", re.I)


def shown(text):
    """What <captions show="…"> says; None where it says nothing."""
    m = _CAPTIONS.search(text)
    return next((value.strip("\"'") for name, value in _ONE.findall(m[1]) if name.lower() == "show"), None) if m else None


def in_captions(text, gone, more):
    """The document with other fixes in its captions: without those of which gone(clip, second) holds, and with more."""
    m = _CAPTIONS.search(text)
    end = re.compile(r"</captions\s*>", re.I).search(text, m.end())

    def left(one):
        said = _said(one[1], {"clip", "at"}, "captions fix")
        return "" if gone(said["clip"], float(said["at"])) else one[0]

    return f"{text[: m.end()]}{_FIX.sub(left, text[m.end() : end.start()])}{more}{text[end.start() :]}"


def show(text, which):
    """The document with the one of the two languages shown."""
    m = _CAPTIONS.search(text)
    if m is None:
        raise Unclear("the film has no captions", "not_given", "captions")
    rest = re.sub(r"""\s*\bshow\s*=\s*("[^"]*"|'[^']*'|[^\s"'>/]+)""", "", m[1], flags=re.I).rstrip()
    return f'{text[: m.start()]}<captions{rest} show="{which}">{text[m.end() :]}'


def footage_in(text):
    """The clips played inside a layer: [(clip, from, speed, whether it begins again when it is over)], in the order they stand there.
    The shot's own picture, a footage without a clip, is not among them (own_picture)."""
    found = []
    for said in _footage(text):
        if not said.get("clip"):
            continue
        found.append((said["clip"], number(said.get("from", 0), "footage from", 0), number(said.get("speed", 1), "footage speed", 0, 20), said.get("loop", "0") not in ("0", "false", "no")))
    return found


def _footage(text):
    return [_said(m[1], FOOTAGE | {k for k, _ in _ONE.findall(m[1]) if k.startswith("data-")}, "footage") for m in _FOOTAGE.finditer(text)]


def own_picture(text):
    """Whether a layer shows, somewhere in it, the very picture its shot shows at that moment."""
    return any(not said.get("clip") for said in _footage(text))


def moved(text, by):
    """The document with some of its layers elsewhere: by hand, of nothing but where they stand."""
    return changed(text, {at: {"by": pair} for at, pair in by.items()})


def changed(text, by):
    """The document with some of its layers changed by hand. by: {where a layer's tag stands: {"by": (right, down) in the film's own
    pixels, added to what it was moved by before; "scale": [how many times as large, and the place that stays where it is], [] as it was;
    "colours": {one of the design: the one in its place}, {} for the design as it was; "from", "seconds", "designed": when it is there;
    "type": what its words are set in, for all it had, {} for the design as it was;
    "words": {what it says: what it is to say}}}. Nothing else of the document is touched."""
    for at in sorted(by, reverse=True):
        m = _TAG.match(text, at)
        if m is None or m[1] or m[2].lower() not in ("layer", "over"):
            raise Unclear("no layer stands there")
        said, had = by[at], _said(m[3], LAYER, "layer")
        tag, end = m[3], re.compile(rf"</{m[2]}\s*>", re.I).search(text, m.end())
        inner = text[m.end() : end.start()] if end else ""
        if said.get("words"):
            inner = letters.rewritten(inner, said["words"])
        new = {}
        if "by" in said:
            x, y = (a + b for a, b in zip(_numbers(had["move"], "move", 2) if had.get("move") else (0, 0), said["by"]))
            new["move"] = f"{x:g} {y:g}" if round(x, 2) or round(y, 2) else ""
        if "type" in said:
            new["type"] = letters.written(letters.checked(said["type"]))
        if "scale" in said:
            new["scale"] = " ".join(f"{round(v, 4):g}" for v in said["scale"]) if said["scale"] and abs(said["scale"][0] - 1) > 0.0005 else ""
        if "colours" in said:
            new["colours"] = recolour.written(recolour.checked(said["colours"]))
        for name in ("from", "seconds", "designed"):
            if name in said:
                new[name] = _short(said[name])
        text = f"{text[: m.start()]}{_tag_with(m[2], tag, new)}{inner}{text[end.start() if end else m.end() :]}"
    return text


def _short(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _tag_with(kind, says, new):
    """A tag that says something else of some of its attributes, "" for none, and all the rest as it was written."""
    for name in new:
        says = re.sub(rf"""\s*\b(?<![\w-]){name}(?![\w-])\s*=\s*("[^"]*"|'[^']*'|[^\s"'>/]+)""", "", says)
    return f"<{kind}{''.join(f' {name}={chr(34)}{value}{chr(34)}' for name, value in new.items() if value)}{says}>"


def said_anew(text, at, new):
    """The document in which the tag that stands there says something else: {attribute: what it is to say, "" for nothing}."""
    m = _TAG.match(text, at)
    return f"{text[:at]}{_tag_with(m[2], m[3], new)}{text[m.end() :]}"


def tags(text, what):
    """Where the tags of one kind stand in the document, in their order."""
    found, at = [], 0
    while (m := _TAG.search(text, at)) is not None:
        at = m.end()
        if m[1]:
            continue
        if m[2].lower() == what:
            found.append(m.start())
        if m[2].lower() in ("style", "script", "layer", "over", "captions") and (end := re.compile(rf"</{m[2]}\s*>", re.I).search(text, at)):
            at = end.end()
    return found


def heard(text, at, by):
    """The document with one of its sounds or songs changed by hand. at: where its tag stands. by: {"gone": True}, or "gain" in dB and
    "at": (the film's second it is to begin at, the shot it stands in as (from, to) in the film's seconds, or None). A sound that is taken
    out of its shot stands in the film by itself from then on. Nothing else of the document is touched."""
    m = _TAG.match(text, at)
    if m is None or m[1] or m[2].lower() not in ("sound", "music"):
        raise Unclear("no sound stands there")
    rest = text[m.end() :]
    if not m[3].rstrip().endswith("/"):
        rest = re.sub(rf"^\s*</{m[2]}\s*>", "", rest, count=1, flags=re.I)
    if by.get("gone"):
        return text[: m.start()].rstrip(" \t") + (rest[1:] if rest.startswith("\n") and text[: m.start()].rstrip(" \t").endswith("\n") else rest)
    known = MUSIC if m[2].lower() == "music" else SOUND
    had, new, away = _said(m[3], known, "sound"), {}, False
    if "gain" in by:
        new["gain"] = f"{by['gain']:g}"
    if "at" in by:
        second, shot = by["at"]
        away = shot is not None and not shot[0] <= second < shot[1]
        new["at"] = f"{second - (0 if away or shot is None else shot[0]):.3f}".rstrip("0").rstrip(".")
        if had.get("to"):
            new["to"] = f"{float(had['to']) + second - float(had.get('at', 0)):.3f}".rstrip("0").rstrip(".")
    tag = m[3].rstrip().rstrip("/")
    for name in new:
        tag = re.sub(rf"""\s*\b(?<![\w-]){name}(?![\w-])\s*=\s*("[^"]*"|'[^']*'|[^\s"'>/]+)""", "", tag)
    tag = f"<{m[2]}{tag.rstrip()}" + "".join(f' {name}="{value}"' for name, value in new.items()) + "/>"
    if not away:
        return text[: m.start()] + tag + rest
    text = text[: m.start()] + rest
    end = text.rfind("</film>")
    return f"{text[:end].rstrip()}\n{tag}\n{text[end:]}"


def with_names(text, names):
    """names: {where a layer's tag stands: its name}; written into those that have none."""
    for at in sorted(names, reverse=True):
        m = _TAG.match(text, at)
        if m and "name" not in _said(m[3], LAYER, "layer"):
            text = f'{text[: m.start()]}<{m[2]} name="{html.escape(names[at])}"{m[3]}>{text[m.end() :]}'
    return text


def parse(text, clips):
    """film.html as a Film. clips: {name: its seconds}."""
    line_of = lambda at: text.count("\n", 0, at) + 1
    film, shots, over, music, sounds, style, script, captions, cover = None, [], [], [], [], [], [], None, None
    join, at, wrong = None, 0, []
    open_shot = None
    while (m := _TAG.search(text, at)) is not None:
        closing, tag, attributes, at = m[1], m[2].lower(), m[3], m.end()
        line = line_of(m.start())
        alone = attributes.rstrip().endswith("/")
        inner = ""
        if tag == "cover" and not closing:
            end = None if alone else re.compile(r"</cover\s*>", re.I).search(text, at)
            cover = _cover(attributes, text[m.end() : end.start()] if end else "", line)
            at = end.end() if end else at
            continue
        if tag in ("style", "script", "layer", "over", "captions") and not closing:
            end = re.compile(rf"</{tag}\s*>", re.I).search(text, at)
            if alone or end is None:
                wrong.append(Wrong(f"line {line}: <{tag}> has no </{tag}>", "not_closed", tag))
                continue
            inner, at = text[m.end() : end.start()], end.end()
        try:
            if closing:
                if tag == "shot":
                    open_shot = None
            elif tag == "film":
                film = _said(attributes, FILM, "film")
            elif tag == "style":
                style.append(inner)
            elif tag == "script":
                script.append(inner)
            elif tag == "captions":
                captions = {**_captions(inner, line), "says": says(text), "show": shown(text)}
            elif tag == "music":
                music.append(_said(attributes, MUSIC, f"line {line}, music"))
            elif tag == "sound":
                sounds.append(_sound(_said(attributes, SOUND, f"line {line}, sound"), line, open_shot and open_shot.name, m.start()))
            elif tag == "join":
                said = _said(attributes, JOIN, f"line {line}, join")
                join = {k: _value(v, f"line {line}, join {k}") for k, v in said.items() if k in JOIN_WORDS}
                join |= {k: settings(said[k], f"line {line}, join {k}") for k in ("pieces", "bend") if k in said}
                if not shots:
                    raise Unclear(f"line {line}: a join stands between two shots", "wrong_place")
            elif tag == "shot":
                said = _said(attributes, SHOT, f"line {line}, shot")
                one = Shot(said.get("name") or f"shot{len(shots) + 1}", said, line, join=join, tag=m.start())
                join, open_shot = None, None if alone else one
                shots.append(one)
                _length(one, clips)
            elif tag == "mark":
                if open_shot is None:
                    raise Unclear(f"line {line}: a mark stands inside its shot", "wrong_place")
                said = _said(attributes, MARK, f"line {line}, mark")
                open_shot.marks[said.get("name")] = _mark(said, f"line {line}, mark {said.get('name', '')}".rstrip())
            elif tag == "layer":
                if open_shot is None:
                    raise Unclear(f"line {line}: a layer stands inside its shot; <over> is for what lies over several", "wrong_place")
                said = _said(attributes, LAYER, f"line {line}, layer")
                open_shot.layers.append(_layer(said, inner, line, sum(len(s.layers) for s in shots) + 1, False, m.start()))
            elif tag == "over":
                over.append(_layer(_said(attributes, OVER, f"line {line}, over"), inner, line, len(over) + 1, True, m.start()))
        except Unclear as error:
            wrong.append(Wrong.told(error, of=tag))
    if not shots and not wrong:
        wrong.append(Wrong("there is no <shot> in it", "not_given", "shot"))
    if join:
        wrong.append(Wrong("the last <join> has no shot after it", "wrong_place", "join"))
    film = film or {}
    size = re.fullmatch(r"\s*(\d+)\s*[x×]\s*(\d+)\s*", film.get("size", "1920x1080"))
    if size is None:
        wrong.append(Wrong('film size: write "1920x1080"', "not_read", "film"))
    begins = 0.0
    names = set()
    # A layer in which nothing is drawn is none: whoever takes a thing out may leave its tag behind.
    look, does = "\n".join(style), "\n".join(script)
    blanks = [layer.at for layer in (*over, *(l for s in shots for l in s.layers)) if written.blank(layer.html, look, does)]
    over = [layer for layer in over if layer.at not in blanks]
    for shot in shots:
        shot.layers = [layer for layer in shot.layers if layer.at not in blanks]
    for layer in over:
        if own_picture(layer.html):
            wrong.append(Wrong(f'line {layer.line}, "{layer.name}": footage needs a clip here; without one it is the picture of the shot a layer is in', "not_given", "over"))
    for shot in shots:
        shot.at = begins
        begins += shot.seconds
        wrong += _checked(shot, clips, names)
    if wrong:
        raise Unclear.all(wrong)
    if cover and cover["shot"] and cover["shot"] not in {s.name for s in shots}:
        cover["wrong"] = f'cover: there is no shot "{cover["shot"]}"'
    fps = number(film.get("fps", 30), "film fps", 10, 60)
    # Every shot begins on a frame of the film.
    frame = 0
    for shot in shots:
        count = max(1, round((shot.at + shot.seconds) * fps) - frame)
        shot.at, shot.seconds = frame / fps, count / fps
        frame += count
    begins = {shot.name: shot.at for shot in shots}
    for sound in sounds:
        # One that stands in a shot goes where its shot goes.
        sound.at += begins.get(sound.shot, 0.0)
    return Film(
        *(int(v) // 2 * 2 for v in size.groups()),
        fps,
        settings(film.get("look"), "film look"),
        film.get("language", ""),
        shots,
        over,
        music,
        "\n".join(style),
        "\n".join(script),
        blanks,
        sounds,
        captions,
        cover,
    )


def frames_of(layer, begins, whole, fps):
    """(the first frame of the film a layer is there, how many there are of it): as it is drawn and as it is listed. begins, whole: when
    the shot it is in begins and how long that is, in seconds, or 0 and the whole film."""
    seconds = layer.seconds if layer.seconds is not None else max(1 / fps, whole - layer.start)
    return round((begins + layer.start) * fps), max(1, round(seconds * fps))


def _length(shot, clips):
    said, what = shot.said, f"line {shot.line}, {shot.name}"
    if "seconds" in said:
        shot.seconds = number(said["seconds"], f"{what} seconds", 0.1)
    elif "to" in said and "speed" not in said:
        shot.seconds = number(said["to"], f"{what} to") - number(said.get("from", 0), f"{what} from")
    elif said.get("clip") in clips:
        shot.seconds = clips[said["clip"]] - number(said.get("from", 0), f"{what} from")
    if not 0.1 <= shot.seconds < math.inf:
        raise Unclear(f"{what}: give seconds, how long it is in the film", "not_given")


def _checked(shot, clips, names):
    """What cannot be in a shot, in words."""
    wrong, what = [], f"line {shot.line}, {shot.name}"
    clip = shot.said.get("clip")
    if clip and clip not in clips:
        wrong.append(Wrong(f'{what}: there is no clip "{clip}"', "no_such_clip", "shot"))
    if not clip and "colour" not in shot.said:
        wrong.append(Wrong(f"{what}: give clip, or colour for a shot that is only drawn", "not_given", "shot"))
    if clip in clips and "from" in shot.said and float(shot.said["from"]) >= clips[clip]:
        wrong.append(Wrong(f"{what}: from {shot.said['from']} is past the end of {clip}, which has {clips[clip]:.1f} s", "past_the_end", "shot"))
    for layer in shot.layers:
        there = ", ".join(shot.marks) or "none"
        for name in (layer.said.get("stick"), *(layer.said.get("behind") or ())):
            if name and name not in shot.marks and name not in (("footage", "scene") if not layer.said["flat"] and name == layer.said.get("stick") and clip else ()):
                wrong.append(Wrong(f'line {layer.line}, "{layer.name}": there is no mark "{name}" in this shot; its marks: {there}', "no_such_mark", "layer"))
        for name in layer.said.get("behind") or ():
            if (kind := shot.marks.get(name, {}).get("kind", "subject")) not in ("subject", "passing"):
                wrong.append(Wrong(f'line {layer.line}, "{layer.name}": behind takes one lead (subject) or what comes through (passing); "{name}" is a {kind}', "wrong_kind", "layer"))
        if layer.name in names:
            wrong.append(Wrong(f'line {layer.line}: two layers are called "{layer.name}"', "same_name", "layer"))
        names.add(layer.name)
    for layer in shot.layers:
        for name, *_ in footage_in(layer.html):
            if name not in clips:
                wrong.append(Wrong(f'line {layer.line}, "{layer.name}": there is no clip "{name}"', "no_such_clip", "layer"))
        if own_picture(layer.html) and not clip:
            wrong.append(Wrong(f'line {layer.line}, "{layer.name}": footage without clip is the picture of the shot, and this shot has none', "not_given", "layer"))
    return wrong


def without_steady(text, places):
    """The document without the steadying of the shots whose tags stand there: of what does nothing, nothing is said."""
    for at in sorted(places, reverse=True):
        m = _TAG.match(text, at)
        camera = re.search(r"""\s*(?<![\w-])camera\s*=\s*("[^"]*"|'[^']*')""", m[0], re.I)
        if camera is None:
            continue
        left = "; ".join(one.strip() for one in camera[1][1:-1].split(";") if one.strip() and one.split(":")[0].strip().lower() != "steady")
        put = f" camera={camera[1][0]}{left}{camera[1][0]}" if left else ""
        text = f"{text[: at + camera.start()]}{put}{text[at + camera.end() :]}"
    return text


def without_layers(text, places):
    """The document without the layers whose tags stand there."""
    for at in sorted(places, reverse=True):
        m = _TAG.match(text, at)
        end = re.compile(rf"</{m[2]}\s*>", re.I).search(text, m.end())
        before, after = text[:at], text[end.end() :]
        # A line it had to itself goes with it.
        text = before.rstrip(" \t") + after.lstrip(" \t").removeprefix("\n") if before.rstrip(" \t").endswith("\n") and after.lstrip(" \t").startswith("\n") else before + after
    return text


def attributes(text, at, but=()):
    """What the tag of a layer says, without some of it, as it is written."""
    tag = _TAG.match(text, at)[3]
    for name in but:
        tag = re.sub(rf"""\s*\b(?<![\w-]){name}(?![\w-])\s*=\s*("[^"]*"|'[^']*'|[^\s"'>/]+)""", "", tag)
    return f" {tag.strip().rstrip('/').strip()}".rstrip()


def put_over(text, inner):
    """The document with something more that lies over it."""
    at = text.rfind("</film>")
    return f"{text[:at].rstrip()}\n{inner}\n{text[at:]}"


def put_in(text, shot, inner):
    """The document with something more at the end of one of its shots."""
    for n, m in enumerate(m for m in _TAG.finditer(text) if m[2].lower() == "shot" and not m[1]):
        if (_said(m[3], SHOT, "shot").get("name") or f"shot{n + 1}") != shot:
            continue
        if m[3].rstrip().endswith("/"):
            return f"{text[: m.start()]}<{m[2]}{m[3].rstrip()[:-1].rstrip()}>{inner}</{m[2]}>{text[m.end() :]}"
        end = re.compile(rf"</{m[2]}\s*>", re.I).search(text, m.end())
        return f"{text[: end.start()]}{inner}{text[end.start() :]}"
    raise Unclear(f'there is no shot "{shot}"', "no_such_shot")


def with_cover(text, said):
    """The document with another cover, or with none. said: {"shot", "at", "html", "on"} or None."""
    while m := next((m for m in _TAG.finditer(text) if m[2].lower() == "cover" and not m[1]), None):
        end = None if m[3].rstrip().endswith("/") else re.compile(r"</cover\s*>", re.I).search(text, m.end())
        before, after = text[: m.start()], text[end.end() if end else m.end() :]
        text = before.rstrip(" \t") + after.lstrip(" \t").removeprefix("\n") if before.rstrip(" \t").endswith("\n") else before + after
    if said is None:
        return text
    on = ' title="on"' if said.get("on") else ""
    tag = f'<cover shot="{html.escape(said["shot"])}" at="{said["at"]:g}"{on}'
    tag += f">{said['html']}</cover>" if said.get("html") else "/>"
    at = text.rfind("</film>")
    return f"{text[:at].rstrip()}\n{tag}\n{text[at:]}" if at >= 0 else f"{text.rstrip()}\n{tag}\n"
