"""Every number in every tool may stand still or go a way through time. One way of saying it, one way of working it out."""

import json
import math
import re

import numpy as np

EASES = ("smooth", "line", "in", "out", "inout", "hold", "spring")


# What can be wrong with what a caller said, as it is counted. The words that are said of it name shots, clips and the person's own
# text; these say nothing of any film.
WHY = frozenset(
    """not_known not_read not_a_number too_much not_given not_closed wrong_place wrong_kind wrong_size not_together same_name
    nothing_to_see no_such_clip no_such_song no_such_sound no_such_mark no_such_shot past_the_end no_film_yet not_there_once
    outside_the_scope songs_came lines_to_say left_broken not_followed too_close not_drawn too_slow not_ours broke other""".split()
)


class Unclear(ValueError):
    """Something a caller said that cannot be done, with what to do instead. why: the kind of it, one of WHY; of: the tag of a film's
    document it was said in."""

    def __init__(self, text, why="other", of=None):
        super().__init__(text)
        self.faults = list(getattr(text, "faults", None) or [(why, of)])

    @classmethod
    def all(cls, lines, before=""):
        """Several at once, each told once."""
        error = cls(before + "\n".join(lines := list(dict.fromkeys(lines))))
        error.faults = [fault for line in lines for fault in getattr(line, "faults", None) or [("other", None)]]
        return error


class Wrong(str):
    """A line of what is wrong, which keeps the kind of it until all of them are told together."""

    def __new__(cls, text, why="other", of=None):
        line = super().__new__(cls, text)
        faults = getattr(text, "faults", None) or [(why, None)]
        line.faults = [(kind, tag or of) for kind, tag in faults]
        return line

    @classmethod
    def told(cls, error, before="", of=None):
        """What an error says, with something in front of it. of: the tag it was in, where it does not say so itself."""
        line = cls(f"{before}{error}")
        line.faults = [(kind, tag or of) for kind, tag in error.faults]
        return line


def tagged(of, work, *said, **more):
    """work(*said), and where that is unclear, the tag it was in."""
    try:
        return work(*said, **more)
    except Unclear as error:
        error.faults = [(kind, tag or of) for kind, tag in error.faults]
        raise


def ease(name, p):
    p = min(1.0, max(0.0, p))
    if name == "line":
        return p
    if name == "in":
        return p**3
    if name == "out":
        return 1 - (1 - p) ** 3
    if name in ("inout", "smooth"):
        return p * p * p * (p * (6 * p - 15) + 10)
    if name == "hold":
        return 0.0 if p < 1 else 1.0
    if name == "spring":
        return 1 - math.exp(-6.5 * p) * math.cos(9.5 * p) * (1 - p) if p < 1 else 1.0
    raise Unclear(f'ease "{name}" is not one of {", ".join(EASES)}', "not_known")


def moment(value, length, what="time"):
    """A second counted from the start: 0.4, "end" or "end-0.4"."""
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*(end|middle)\s*(?:([+-])\s*([\d.]+))?\s*", str(value))
    if not m:
        raise Unclear(f'{what}: "{value}" is not a second. Give a number, "end", "middle" or "end-0.4"', "not_read")
    base = length if m[1] == "end" else length / 2
    return base + (float(m[3]) * (1 if m[2] == "+" else -1) if m[3] else 0.0)


def colour(text):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(text))
    if not m:
        raise Unclear(f'"{text}" is not a colour. Write it like #f4efe4', "not_read")
    return [int(m[1][k : k + 2], 16) / 255 for k in (0, 2, 4)]


_STEP = re.compile(
    r"\s*((?:end|middle)(?:\s*[+-]\s*[\d.]+)?|-?[\d.]+)\s*:\s*(#[0-9a-fA-F]{6}|-?[\d.]+)(?:\s+([a-z]+))?\s*"
)
_BOTH = re.compile(
    r"\s*(#[0-9a-fA-F]{6}|-?[\d.]+)\s*(?:->|→|=>|\bto\b)\s*(#[0-9a-fA-F]{6}|-?[\d.]+)(?:\s+([a-z]+))?\s*"
)


def read(text, what="value"):
    """A number, a colour or a way as the tools take it, said as text, in the one form that is kept."""
    if not isinstance(text, str):
        return text
    number = lambda v: v if v.startswith("#") else float(v)
    bare = text.strip()
    try:
        if bare.startswith(("[", "{")):
            return json.loads(bare)
        if re.fullmatch(r"#[0-9a-fA-F]{6}", bare) or re.fullmatch(r"-?[\d.]+", bare):
            return number(bare)
        if m := _BOTH.fullmatch(bare):
            return [[0, number(m[1])], ["end", number(m[2]), m[3] or "inout"]]
        found = []
        for part in filter(str.strip, re.split(r"[,;\n]", bare)):
            if (m := _STEP.fullmatch(part)) is None:
                raise ValueError(part)
            when = m[1] if m[1][0] in "em" else float(m[1])
            found.append([when, number(m[2]), *([m[3]] if m[3] else [])])
        if found:
            return found
    except ValueError:
        pass
    raise Unclear(
        f'{what}: "{text[:80]}" cannot be read. Write a number, "1 -> 1.3", or "0: 1, 0.8: 1.4 out, end: 1.1" (second: value how)', "not_read"
    )


def still(value, what="value"):
    """One value, however it was said, for what must not move."""
    said = read(value, what) if isinstance(value, str) else value
    if isinstance(said, list) and len(said) == 1 and isinstance(said[0], list):
        said = said[0][1]
    if isinstance(said, (list, dict)):
        raise Unclear(f"{what}: one value here, not a way through time", "not_read")
    return said


def told(value):
    """The same, as text."""
    if isinstance(value, list):
        one = lambda v: v if isinstance(v, str) else f"{v:g}"
        return ", ".join(f"{one(k[0])}: {one(k[1])}" + (f" {k[2]}" if len(k) > 2 else "") for k in value)
    return value if isinstance(value, str) else json.dumps(value) if isinstance(value, dict) else f"{value:g}"


class Way:
    """A number (or colour) over the seconds of the shot or the drawn thing it belongs to."""

    def __init__(self, said, length, what="value", low=None, high=None):
        self.what = what
        one = (
            colour
            if isinstance(said, str)
            or (isinstance(said, list) and said and isinstance(said[0], list) and isinstance(said[0][1], str))
            else float
        )
        if isinstance(said, dict):
            unknown = set(said) - {"from", "to", "at", "for", "ease"}
            if unknown or "from" not in said or "to" not in said:
                raise Unclear(
                    f'{what}: write {{"from":a,"to":b,"at":second,"for":seconds,"ease":"smooth"}}; {sorted(unknown) or "from/to"} is not right', "not_read"
                )
            t = moment(said.get("at", 0), length, what)
            said = [[t, said["from"]], [t + float(said.get("for", length - t)), said["to"], said.get("ease", "inout")]]
        if isinstance(said, (int, float, str)):
            said = [[0, said]]
        if not isinstance(said, list) or not all(isinstance(k, list) and len(k) in (2, 3) for k in said):
            raise Unclear(f"{what}: give a number, [[second, value], …] or {{from,to,at,for}}", "not_read")
        try:
            self.keys = [
                (moment(k[0], length, what), np.atleast_1d(one(k[1])).astype(float), k[2] if len(k) > 2 else "smooth")
                for k in said
            ]
        except (TypeError, ValueError) as error:
            if isinstance(error, Unclear):
                raise
            raise Unclear(f"{what}: {error}", "not_read") from error
        self.keys.sort(key=lambda k: k[0])
        for a, b in zip(self.keys, self.keys[1:]):
            if b[0] - a[0] < 1e-6:
                raise Unclear(f"{what}: two values at the same second ({a[0]:.2f})", "not_together")
        for _, v, e in self.keys:
            ease(e, 0.5)
            if (low is not None and v.min() < low - 1e-9) or (high is not None and v.max() > high + 1e-9):
                fits = " and ".join(
                    [
                        *([f"at least {low:g}"] if low is not None else []),
                        *([f"at most {high:g}"] if high is not None else []),
                    ]
                )
                raise Unclear(f"{what}: {v[0]:g} does not go; it is {fits}", "too_much")
        self.still = len(self.keys) == 1 or all(np.allclose(k[1], self.keys[0][1]) for k in self.keys)
        self.slopes = self._slopes()

    def _slopes(self):
        """Through several values without stopping at each: how fast it goes at each of them, never past either side."""
        t = [k[0] for k in self.keys]
        v = [k[1] for k in self.keys]
        steps = [(v[i + 1] - v[i]) / (t[i + 1] - t[i]) for i in range(len(t) - 1)]
        slopes = [np.zeros_like(v[0]) for _ in t]
        for i in range(1, len(t) - 1):
            a, b = steps[i - 1], steps[i]
            with np.errstate(divide="ignore", invalid="ignore"):
                h = 2 * a * b / (a + b)
            slopes[i] = np.where(a * b > 0, np.nan_to_num(h), 0.0)
        return slopes

    def many(self, t):
        keys = self.keys
        if t <= keys[0][0]:
            return keys[0][1]
        if t >= keys[-1][0]:
            return keys[-1][1]
        i = next(k for k in range(len(keys) - 1) if t < keys[k + 1][0])
        (a, x, _), (b, y, e) = keys[i], keys[i + 1]
        p, h = (t - a) / (b - a), b - a
        if e == "smooth":
            m, n = self.slopes[i] * h, self.slopes[i + 1] * h
            return (
                (2 * p**3 - 3 * p**2 + 1) * x
                + (p**3 - 2 * p**2 + p) * m
                + (-2 * p**3 + 3 * p**2) * y
                + (p**3 - p**2) * n
            )
        return x + (y - x) * ease(e, p)

    def __call__(self, t):
        return float(self.many(t)[0])
