"""Whether a film was changed only where the person lets it change: the whole film is compared, not one kind of thing after another.

Every shot that shows in the stretches they chose is free: it may be longer, shorter, gone, another one or several, and what comes after
it moves along. Whatever is seen or heard with any other shot stays what it was."""

from __future__ import annotations

import json
from dataclasses import fields

from . import kept

_BY_ITSELF = {"shots", "over", "music", "sounds", "captions", "blanks", "cover"}  # compared in a way of their own, or of no meaning
_NEAR = 0.05  # seconds; less is only another way to write the same moment


def outside(before, after, scope, lengths=None):
    """[what became different outside of the stretches, a line for each]; [] where nothing did. scope: [{"start_seconds", "end_seconds"}] of
    the film as it was; none at all asks whether the two are the same film. lengths: {file: its seconds} of the sounds."""
    free = [any(s.at < r["end_seconds"] - 1e-3 and s.at + s.seconds > r["start_seconds"] + 1e-3 for r in scope) for s in before.shots]
    place = _placed(before.shots, after.shots, free)
    lines = _about_shots(before.shots, after.shots, free) if place is None else []
    seen = _Seen(before, after, free, place)
    lines += _laid("over", before.over, after.over, seen)
    if place is None or not _heard_alike(before, after, place):
        songs = _laid("music", before.music, after.music, seen)
        lines += songs + ([_LOWER_HERE.format(**scope[0])] if scope and any("goes along" not in line for line in songs) else [])
    if place is None or not _heard_alike(before, after, place, lambda film, second: _sounds_at(film, second, lengths or {}), along=False):
        lines += _of_sounds(before, after, seen, lengths or {})
    lines += _of_captions(before, after, free, seen)
    for one in fields(before):
        if one.name not in _BY_ITSELF and _plain(getattr(before, one.name)) != _plain(getattr(after, one.name)):
            lines.append(_ALL.get(one.name, f"the film's {one.name}"))
    return list(dict.fromkeys(lines))


def free_shots(before, scope):
    """The names of the shots that may change."""
    return [s.name for s in before.shots if any(s.at < r["end_seconds"] - 1e-3 and s.at + s.seconds > r["start_seconds"] + 1e-3 for r in scope)]


_SIZE = "the film's size"
_ALL = {
    "width": _SIZE,
    "height": _SIZE,
    "look": "the look of the whole film; a shot has a look of its own",
    "style": "<style>, which the whole film shares: what only this stretch needs stands in a <style> inside its own layer",
    "script": "<script>, which the whole film shares: what only this stretch needs stands in a <script> inside its own layer",
}


# How it is done for the stretch alone, for whoever was turned back.
_LOWER_HERE = (
    'to have a song softer or louder only here, or gone, write it as parts that follow each other: it goes as it was up to to="{start_seconds:g}" with out="0", again at="{start_seconds:g}" to="{end_seconds:g}" '
    'with a gain of its own, in="0" and out="0", and on from at="{end_seconds:g}" with in="0" and its own gain; from, in each, is the second of the song it has reached'
)
_PART_HERE = '; to have it softer only here, or gone, write it as parts that follow each other, each with its at, from, seconds and gain, and in="0" out="0" where they meet'
_WRITTEN_HERE = "<captions>: they would stand under every shot that is heard. For this stretch only, write each line that is said as a <layer> of its shot, with the words and seconds that listen gives"


def _plain(value):
    """The same for two ways to write the same."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    try:
        return round(float(value), 4)
    except (TypeError, ValueError):
        return kept._plain(str(value))


def _mark(value):
    return json.dumps(_plain(value), sort_keys=True, default=str)


def _shot(shot):
    """What a shot is, wherever it stands. How long it is stands in what is said of it: counted in frames it may be one more or less elsewhere."""
    return _mark([shot.said, shot.marks, [[l.name, l.html, l.start, l.seconds, l.said] for l in shot.layers]])


def _placed(old, new, free):
    """{number of a shot that stays: its number now}, or None where they are not all there in their order, with nothing new between them but
    where something was free."""
    a, b = [_shot(s) for s in old], [_shot(s) for s in new]
    joins = [_mark(s.join) for s in old], [_mark(s.join) for s in new]
    # fits[i][k]: whether the old ones from i on can be laid upon the new ones from k on.
    fits = [[False] * (len(b) + 1) for _ in range(len(a) + 1)]
    same = lambda i, k: a[i] == b[k] and (i == 0 or free[i - 1] or joins[0][i] == joins[1][k])
    for i in range(len(a), -1, -1):
        for k in range(len(b), -1, -1):
            if i == len(a):
                fits[i][k] = k == len(b)
            elif free[i]:  # Any number of shots, or none, stands where this one stood.
                fits[i][k] = fits[i + 1][k] or k < len(b) and fits[i][k + 1]
            else:
                fits[i][k] = k < len(b) and same(i, k) and fits[i + 1][k + 1]
    if not fits[0][0]:
        return None
    place, i, k = {}, 0, 0
    while i < len(a):
        if not free[i]:
            place[i] = k
            i, k = i + 1, k + 1
        elif fits[i + 1][k]:
            i += 1
        else:
            k += 1
    return place


def _about_shots(old, new, free):
    """What is wrong with the shots that were to stay, in words."""
    lines, now = [], {s.name: s for s in new}
    stay = [s for s, f in zip(old, free) if not f]
    for n, shot in enumerate(old):
        if free[n]:
            continue
        if (two := now.get(shot.name)) is None:
            lines.append(f"{shot.name} is gone")
            continue
        parts = [k for k in dict.fromkeys([*shot.said, *two.said]) if k != "name" and _plain(shot.said.get(k)) != _plain(two.said.get(k))]
        had, has = ({l.name: _mark([l.html, l.start, l.seconds, l.said]) for l in s.layers} for s in (shot, two))
        parts += [f'the layer "{k}"' for k in dict.fromkeys([*had, *has]) if had.get(k) != has.get(k)]
        parts += ["its marks"] if _plain(shot.marks) != _plain(two.marks) else []
        if n and not free[n - 1] and _plain(shot.join) != _plain(two.join):
            parts.append("the join before it")
        if parts:
            lines.append(f"{shot.name}: {', '.join(parts)}")
    names = [s.name for s in stay]
    if (order := [s.name for s in new if s.name in names]) != [n for n in names if n in now]:
        lines.append(f"the order of the shots, which was {', '.join(names)}; now {', '.join(order)}")
    beside = {s.name for s, f in zip(old, free) if f}
    for k, shot in enumerate(new):
        if shot.name in names:
            continue
        before, after = (next((s.name for s in some if s.name in names), None) for some in (reversed(new[:k]), new[k + 1 :]))
        a, b = (names.index(before) if before else -1), (names.index(after) if after else len(names))
        # The numbers of its neighbours in the film as it was: something free has to have stood between them.
        at = [n for n, f in enumerate(free) if not f]
        first, last = at[a] if a >= 0 else -1, at[b] if b < len(names) else len(old)
        if not any(free[first + 1 : last]):
            lines.append(f"{shot.name} {'was moved' if shot.name in beside else 'is new and stands'} {_between(before, after)}")
    return lines or ["the shots outside of it are not what they were"]


def _between(before, after):
    return f"between {before} and {after}" if before and after else f"after {before}" if before else f"before {after}"


class _Seen:
    """When something laid over the film is there, told by the shots that stay."""

    def __init__(self, before, after, free, place):
        self.before, self.after, self.free, self.place = before, after, free, place

    def with_what_stays(self, start, end, now=False):
        """Whether a stretch of the film shows any shot that stays."""
        film, stays = (self.after, set((self.place or {}).values())) if now else (self.before, {n for n, f in enumerate(self.free) if not f})
        return any(n in stays and s.at < end - _NEAR and s.at + s.seconds > start + _NEAR for n, s in enumerate(film.shots))

    def moved(self, second):
        """Where a second of the film as it was is now; None where its shot was free."""
        if second >= self.before.seconds - 1e-3:
            return self.after.seconds
        n = next(n for n, s in enumerate(self.before.shots) if second < s.at + s.seconds - 1e-3)
        return None if self.free[n] else self.after.shots[self.place[n]].at + second - self.before.shots[n].at


def _laid(kind, old, new, seen):
    """What is laid over the film, or is heard under it: the same things, as long as they are there with a shot that stays."""
    if kind == "over":
        begins, long = lambda o: o.start, lambda o: o.seconds
        name, is_ = lambda o: f'<over name="{o.name}">', lambda o: _mark([o.name, o.html, o.said])
    else:
        begins, long = lambda o: float(o.get("at") or 0), lambda o: float(o["to"]) - float(o.get("at") or 0) if o.get("to") else None
        name, is_ = lambda o: f'<music song="{o.get("song", "")}">', lambda o: _mark({k: v for k, v in o.items() if k not in ("at", "to")})
    ends = lambda o, film: film.seconds if long(o) is None else begins(o) + long(o)
    lines, left = [], list(new)
    for one in old:
        if not seen.with_what_stays(begins(one), ends(one, seen.before)):
            continue
        if (two := next((o for o in left if is_(o) == is_(one)), None)) is None:
            lines.append(name(one))
            continue
        left.remove(two)
        if seen.place is None:
            continue  # The shots are told of already, and nobody knows where it belongs.
        start, end = seen.moved(begins(one)), None if long(one) is None else seen.moved(ends(one, seen.before))
        near = lambda a, b: a is None or b is not None and abs(a - b) <= _NEAR
        now = None if long(two) is None else ends(two, seen.after)
        if not near(start, begins(two)) or (long(one) is None) != (now is None) or not near(end, now):
            what = [] if start is None else [("from" if kind == "over" else "at") + f'="{start:.2f}"']
            if end is not None:
                what.append(f'seconds="{end - (begins(two) if start is None else start):.2f}"' if kind == "over" else f'to="{end:.2f}"')
            lines.append(f"{name(one)} goes along with the shots it was with: {' '.join(what) or 'when it is there'}")
    if seen.place is not None:
        told = set(lines)
        lines += [f"{name(o)} is {'seen' if kind == 'over' else 'heard'} outside of it" for o in left if name(o) not in told and seen.with_what_stays(begins(o), ends(o, seen.after), now=True)]
    elif left and len(left) > sum(not seen.with_what_stays(begins(o), ends(o, seen.before)) for o in old):
        lines += [f"{name(o)} is new" for o in left]
    return lines


def _songs_at(film, second):
    """What is heard of the songs at a moment: [(song, its second, how loud in dB, how much of a fade, what is said of it besides)]."""
    found = []
    for one in film.music:
        at = float(one.get("at") or 0)
        end = float(one["to"]) if one.get("to") else film.seconds
        if at <= second < end:
            into, out = float(one.get("in", 0.02)), float(one.get("out", 1.0))
            fade = min(1.0, (second - at) / into if into else 1.0) * min(1.0, (end - second) / out if out else 1.0)
            found.append((one.get("song"), float(one.get("from") or 0) + second - at, float(one.get("gain") or 0), fade, _mark(float(one.get("under-speech", 0.35)))))
    return sorted(found)


def _sounds_at(film, second, lengths):
    """The same of everything else that is heard."""
    found = []
    for one in film.sounds:
        end = _end(one, lengths)
        if one.at <= second < end:
            fade = min(1.0, (second - one.at) / one.into if one.into else 1.0) * min(1.0, (end - second) / one.out if one.out else 1.0)
            found.append((one.file, one.start + second - one.at, one.gain, fade, _mark(one.speech)))
    return sorted(found)


def _heard_alike(before, after, place, heard=_songs_at, along=True):
    """Whether the songs, or the other sounds, are heard as they were with every shot that stays, however they are written now: in one part or in several."""
    try:
        for n, k in place.items():
            old, new = before.shots[n], after.shots[k]
            for step in range(int(old.seconds / 0.1) + 1):
                away = min(step * 0.1 + _NEAR, old.seconds - _NEAR)
                a, b = heard(before, old.at + away), heard(after, new.at + away)
                later = new.at - old.at if along else 0  # A song that goes on under the whole film has gone on by as much.
                if len(a) != len(b) or any(
                    x[0] != y[0] or min(abs(y[1] - x[1]), abs(y[1] - x[1] - later)) > 0.02 or abs(x[2] - y[2]) > 0.05 or abs(x[3] - y[3]) > 0.05 or x[4] != y[4] for x, y in zip(a, b)
                ):
                    return False
    except (TypeError, ValueError):
        return False
    return True


def _end(sound, lengths):
    return sound.at + max(sound.seconds if sound.seconds is not None else lengths.get(sound.file, 0) - sound.start, 3 * _NEAR)


def _of_sounds(before, after, seen, lengths):
    """What happens at a moment or is said over the pictures. One that stands in a shot belongs to it; none that is new may be heard with a
    shot that stays."""
    free = {s.name for s, f in zip(before.shots, seen.free) if f}
    stays = {s.name: s for s, f in zip(before.shots, seen.free) if not f}
    name = lambda s: f'<sound name="{s.name}">' + (f" in {s.shot}" if s.shot else "")
    what = lambda s: _mark([s.name, s.file, s.start, s.seconds, s.gain, s.into, s.out, s.speech])
    end = lambda s: _end(s, lengths)
    lines, left = [], list(after.sounds)
    for one in sorted(before.sounds, key=lambda s: s.shot in free):  # Those that have to stay find theirs first.
        same = [s for s in left if what(s) == what(one)]
        if one.shot in free:
            if two := next((s for s in same if s.shot not in stays), None):
                left.remove(two)
            continue
        if not one.shot and not seen.with_what_stays(one.at, end(one)):
            continue
        start = seen.moved(one.at) if seen.place is not None else None
        two = min(same, key=lambda s: (s.shot != one.shot, abs(s.at - (one.at if start is None else start))), default=None)
        if two is None:
            if one.shot is None or seen.place is not None or any(s.name == one.shot for s in after.shots):
                lines.append(name(one) + ("" if one.shot else _PART_HERE))
            continue
        left.remove(two)
        if start is not None and abs(two.at - start) > _NEAR:
            lines.append(f'{name(one)} goes along with the shots it was with: at="{one.at - stays[one.shot].at if one.shot else start:.2f}"')
    if seen.place is None:
        return lines + [f"{name(s)} is new" for s in left if s.shot in stays]
    return lines + [f"{name(s)} is heard outside of it; seconds makes it end sooner" for s in left if not any(line.startswith(name(s)) for line in lines) and seen.with_what_stays(s.at, end(s), now=True)]


def _of_captions(before, after, free, seen):
    old, new = before.captions, after.captions
    if (old is None) != (new is None):
        if old is None and not any(not f and s.said.get("clip") and s.said.get("sound") not in (None, "0") for s, f in zip(before.shots, free)) and not any(s.speech and seen.with_what_stays(s.at, s.at + max(s.seconds or 0, 3 * _NEAR)) for s in before.sounds):
            return []  # Nobody speaks anywhere else: they stand only here.
        return ["<captions>" if new is None else _WRITTEN_HERE]
    if old is None:
        return []
    lines = ["the design in <captions>"] if any(_plain(old[k]) != _plain(new[k]) for k in old if k not in ("fixes", "says")) else []

    def with_what_stays(clip, at):
        for shot, f in zip(before.shots, free):
            start = float(shot.said.get("from", 0) or 0)
            if not f and shot.said.get("clip") == clip and start - 0.3 <= at <= start + shot.seconds * max(kept._pace(shot), 0.01) + 0.3:
                return True
        # What is said over the pictures is heard with whichever shot is there then.
        said = [s.at + at - s.start for s in before.sounds if s.speech and s.file == clip]
        return any(seen.with_what_stays(t - 2 * _NEAR, t + 2 * _NEAR) for t in said)

    for tag, what in (("fix", "fixes"), ("say", "says")):
        a, b = ({(clip, round(at, 2)): words for clip, at, words in some.get(what) or ()} for some in (old, new))
        lines += [f'<{tag} clip="{clip}" at="{at:g}">' for clip, at in dict.fromkeys([*a, *b]) if a.get((clip, at)) != b.get((clip, at)) and with_what_stays(clip, at)]
    return lines
