"""How much every shot of a film moves on the screen, and what of it the footage brings and what the film adds: measured, for
whoever is asked to do something about it. Nothing here is a limit."""

from __future__ import annotations

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor

_WORDS = re.compile(
    "暈|晃|抖|搖|頭昏|不穩|穩定|太動|運鏡|鏡頭.{0,6}(動|移)|防手震|手震|dizz|nause|shak|wobbl|jitter|steady|stabili|camera (move|motion)|moves too much|swim",
    re.I,
)


def asked_of(change):
    """Whether what the person wrote speaks of how the picture moves."""
    return bool(
        change
        and _WORDS.search(
            json.dumps([change.get("instruction"), change.get("references")], ensure_ascii=False, default=str)
        )
    )


def _said(way):
    """(across %, down %, size %, turn in degrees) between the furthest places of a way."""
    import numpy as np

    across, down, size, turn = np.ptp(np.asarray(way), axis=0)
    return {
        "across": round(float(across) * 100, 1),
        "down": round(float(down) * 100, 1),
        "size": round(float(size) * 100, 1),
        "turn": round(math.degrees(float(turn)), 1),
    }


def measured(maker, made, names=None):
    """{shot: {"footage": what the footage does by itself, "film": what is seen, "added": what the film adds, "sure"}}"""
    import numpy as np

    from clipen.post.engine import Film

    def one(n):
        shot, said = made.film.shots[n], made.said[n]
        source, start, used = maker._used(shot)
        hand = made.shelf.hand(source, start, used)
        film = Film(said, made.scale)
        here = next(s for s in film.shots if s.name == shot.name)
        hand_of = here.hand
        here.hand = str(hand)
        here.__dict__.pop("moved", None)
        rows, _, sure = here.moved
        here.hand = hand_of
        here.__dict__.pop("moved", None)
        steps = json.loads(hand.read_text(encoding="utf-8"))["steps"]
        W, H = film.size
        pw, ph = here.fit
        S = np.diag([pw, ph, 1.0])
        size = lambda m: math.log(max(1e-9, abs(np.linalg.det(m[:2, :2])) ** 0.5))
        twist = lambda m: math.atan2(m[1, 0], m[0, 0])
        middle, last = np.array([W / 2, H / 2, 1.0]), len(rows) - 1
        times = [here.seconds * k / last for k in range(last + 1)]
        cameras = [here.camera(t) for t in times]
        seen, own = [np.zeros(4)], [np.zeros(4)]
        for k in range(last):
            dx, dy, ds, da = rows[k + 1] - rows[k]
            c, d = math.cos(da) * math.exp(ds), math.sin(da) * math.exp(ds)
            step = np.array(
                [
                    [c, -d, pw / 2 - c * pw / 2 + d * ph / 2 + dx * pw],
                    [d, c, ph / 2 - d * pw / 2 - c * ph / 2 + dy * pw],
                    [0, 0, 1.0],
                ]
            )
            for into, m in ((seen, np.linalg.inv(S) @ step @ S), (own, np.eye(3))):
                whole = cameras[k + 1] @ m @ np.linalg.inv(cameras[k])
                p = whole @ middle - middle
                into.append(into[-1] + [p[0] / W, p[1] / W, size(whole), twist(whole)])
        still = bool(steps) and not any(any(row[:4]) for row in steps) and bool(steps[0][4])
        near = here.zoom(0) * W / pw  # how large the footage is seen
        return shot.name, {
            "footage": {**_said(rows * [1 / near if near < 1 else 1, 1 / near if near < 1 else 1, 1, 1])}
            if sure
            else None,
            "film": _said(seen),
            "added": _said(own),
            "still": still,
            "calmed": made.steadied.get(shot.name),
            "sure": sure,
        }

    wanted = [
        n
        for n, s in enumerate(made.film.shots)
        if s.said.get("clip")
        and made.said[n]
        and (names is None or s.name in names)
        and not maker.clips[s.said["clip"]].still  # A photo moves only as the document says.
    ]
    with ThreadPoolExecutor(3) as pool:
        return dict(pool.map(one, wanted))


def told(found):
    """The same as lines to read."""
    if not found:
        return ""
    way = lambda v: f"{v['across']:g}% across, {v['down']:g}% down, size {v['size']:g}%, turned {v['turn']:g} deg"
    nothing = lambda v: max(v["across"], v["down"], v["size"]) < 0.3 and v["turn"] < 0.2
    lines = []
    for name, v in found.items():
        footage = (
            "the footage's camera stood still"
            if v["still"]
            else f"the footage's camera goes along with what is before it; of its trembling {v['calmed']:.0%} is taken out"
            if v.get("calmed")
            else "how the footage's camera moved cannot be told apart from what moves before it, as when somebody walks along; steady may still take the hand's trembling out"
            if not v["sure"]
            else f"the footage's own camera moves {way(v['footage'])}"
        )
        film = (
            "the film adds nothing (camera, steady)"
            if nothing(v["added"])
            else f"the film adds {way(v['added'])} (camera x, y, zoom, turn, shake, steady)"
        )
        seen = (
            ""
            if not v["sure"]
            else "; on the screen the place stands still"
            if nothing(v["film"])
            else f"; on the screen the place moves {way(v['film'])}"
        )
        lines.append(f"{name}: {footage}; {film}{seen}")
    return "\n".join(lines)
