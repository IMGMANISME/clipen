"""What one round of a film came to, in numbers: how each tool went, and what the film is made of. Counted from what the round leaves in
its folder (used.json, calls.jsonl, film.html), so no AI is asked and nothing is made to wait. Of a refusal its kind is counted and the tag
it was about, never a word of it."""

from __future__ import annotations

from collections import Counter

# Refusals that are no mistake of whoever called: something came while they worked, or the check before the film is handed over.
NO_MISTAKE = frozenset({"songs_came", "lines_to_say", "left_broken", "not_ours"})
_FILM = ("write_film", "change_film")


def tally(used):
    """used: the rows of used.json, one for every call. Of what a refused call was wrong about each thing counts once; a refusal is
    recovered when the same tool did get through later (writing and changing the film are one thing to do)."""
    tools, kinds, mistakes, seen_in = {}, Counter(), Counter(), Counter()
    wrote = looked = None
    right = tried = 0
    warned = None
    for n, row in enumerate(used):
        name, faults = row["tool"], [tuple(f) for f in row.get("faults") or ()]
        one = tools.setdefault(name, {"times": 0, "seconds": 0.0, "refused": 0, "recovered": 0, "broke": 0})
        one["times"] += 1
        one["seconds"] += row.get("seconds") or 0
        broke, refused = "broke" in row, "wrong" in row and "broke" not in row
        one["broke"] += broke
        if refused:
            one["refused"] += 1
            same = _FILM if name in _FILM else (name,)
            one["recovered"] += any(later["tool"] in same and "wrong" not in later for later in used[n + 1 :])
            for why, of in faults or [("other", None)]:
                kinds[why] += 1
                mistakes[(name, of or "request", why)] += 1
            seen_in.update({(of, why) for why, of in faults if why not in NO_MISTAKE})
        theirs = not refused or any(why not in NO_MISTAKE for why, _ in faults or [("other", None)])
        if not broke and theirs:
            tried += 1
            right += not refused
        if warned is None and "warned" in row:
            warned = row["warned"]
        if "wrong" not in row and name in _FILM and not row.get("only_shown"):
            wrote = n
        if "wrong" not in row and name in _FILM and row.get("pictures"):
            looked = n
    return {
        "tools": {name: {**one, "seconds": round(one["seconds"], 1)} for name, one in tools.items()},
        "refused_for": dict(kinds),
        "mistakes": [[*key, count] for key, count in sorted(mistakes.items())],
        "use": {
            "tried": tried,
            "right": right,
            "kinds": len(seen_in),
            "again": sum(count > 1 for count in seen_in.values()),
            **({"looked": looked is not None and looked >= wrote} if wrote is not None else {}),
            **({"warned": warned} if warned is not None else {}),
        },
    }


def changes(rows):
    """rows: the "at" lines of calls.jsonl, which say after each call what of the film became different (plainly.compared). How many calls
    changed it, how many things were changed more than once, and how many that were set down in this round are gone again."""
    times, made, gone, touched = 0, set(), set(), Counter()
    for row in rows:
        if row.get("is") != "at" or not row.get("edits"):
            continue
        times += 1
        now = set()
        for one in row["edits"]:
            for change in one["changes"]:
                what = (one["shot"], change["name"]) if change["what"] == "layer" else (one["shot"], None)
                if change.get("is") == "new":
                    made.add(what)
                    gone.discard(what)
                elif change.get("is") == "gone":
                    if what in made:
                        gone.add(what)
                else:
                    now.add(what)
        touched.update(now)
    return {"changes": times, "changed_again": sum(count > 1 for count in touched.values()), "thrown_away": len(gone)}


_CAMERA = ("camera", "look", "speed")


def made_of(film):
    """What stands in a film's document, by its tags; how its shots are joined; and for how long there is only footage to be seen: nothing
    drawn over it, no camera, look or speed of its own. That is a fact and no fault: a quiet film may want it."""
    kit = Counter(
        mark=sum(len(s.marks) for s in film.shots),
        layer=sum(len(s.layers) for s in film.shots),
        over=len(film.over),
        join=sum(s.join is not None for s in film.shots),
        music=len(film.music),
        sound=len(film.sounds),
        captions=int(bool(film.captions)),
        **{name: sum(bool(s.said.get(name)) for s in film.shots) for name in _CAMERA},
    )
    drawn = [(o.start, film.seconds if o.seconds is None else o.start + o.seconds) for o in film.over]
    bare, longest, run = 0.0, 0.0, 0.0
    for s in film.shots:
        if not s.said.get("clip") or any(s.said.get(name) for name in _CAMERA):
            run = 0.0
            continue
        on = [(s.at + l.start, s.at + (s.seconds if l.seconds is None else min(s.seconds, l.start + l.seconds))) for l in s.layers]
        at = s.at
        for a, b in sorted((max(a, s.at), min(b, s.at + s.seconds)) for a, b in [*on, *drawn] if a < s.at + s.seconds and b > s.at):
            if a > at:
                bare, run = bare + a - at, run + a - at
                longest = max(longest, run)
            run, at = 0.0, max(at, b)
        left = max(0.0, s.at + s.seconds - at)
        bare, run = bare + left, run + left
        longest = max(longest, run)
    return {
        "kit": {k: v for k, v in kit.items() if v},
        "joins": dict(Counter(str(s.join.get("open", "cut")) for s in film.shots if s.join is not None)),
        "seconds_bare": round(bare, 1),
        "longest_bare": round(longest, 1),
    }
