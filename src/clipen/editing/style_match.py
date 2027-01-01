"""A film set beside the one its style was learnt from, both read from the finished picture in the same way.

Only what was measured is told, side by side. Whether the two feel like the same hand is for the AI to look at and
for the person to say; nothing here passes or fails a film.
"""

from __future__ import annotations

import json

from clipen.i18n import tr
from clipen.projects import ProjectError


def reference_of(skill) -> dict | None:
    """The numbers of the film this one is to be cut like: from the chosen template, or None."""
    from .style_study import TARGETS

    for entry in reversed(skill.get("skill_chain") or []):
        folder = entry["resource"].rsplit("/", 1)[0] + "/"
        if (raw := skill["resources"].get(folder + TARGETS)) is not None:
            try:
                told = json.loads(raw)
                told["pace"]["shots"], told["shots"], told["film"]["seconds"]
                return told | {"name": entry.get("name") or skill.get("name", "")}
            except (KeyError, TypeError, ValueError, RecursionError):
                return None
    return None


def _measured(tools, rendered) -> dict:
    """This version's film, read as the other was, and kept: the page and the AI ask for the same one."""
    from clipen.analysis.film_traits import measure, without

    from .cut_rhythm import _fps, _shots
    from .production_media import atomic_json

    render_id, path = rendered
    kept = tools._workdir("analysis") / f"film-traits-{render_id}.json"
    if kept.is_file() and not kept.is_symlink():
        return json.loads(kept.read_text(encoding="utf-8"))
    told = measure(path, tools._cancel_event())
    # Its own timeline knows where shots meet; something large passing the lens is no join.
    timeline = tools._timeline()
    cuts = [shot.start_frame / _fps(timeline) for shot in _shots(timeline)[1:]]
    slow = [j["at"] for j in told["joins"] if j["kind"] == "slow"]
    told = without(told, [at for at in slow if not any(abs(at - cut) <= 0.6 for cut in cuts)])
    atomic_json(kept, told)
    return told


def _share(value):
    return f"{value * 100:.0f}%"


def _enters(told):
    come = (told.get("sound") or {}).get("comes_in")
    return max(come, key=lambda c: c["louder_db"])["at"] if come else None


def rows(reference, mine) -> list[dict]:
    """The two films line by line: [{key, what, reference, yours}]."""
    seconds = lambda v: tr(f"{v:g} 秒", f"{v:g} s")
    share = lambda v: f"{v:g}%"
    joins = lambda t: (
        tr(f"{t['pace']['straight_cuts']} 個直接切", f"{t['pace']['straight_cuts']} straight cuts")
        + (
            tr(f"，{t['pace']['slow_joins']} 個慢慢換", f", {t['pace']['slow_joins']} slow")
            if t["pace"]["slow_joins"]
            else ""
        )
    )
    leaning = lambda t: [s for s in t["shots"] if s.get("leans") is not None and abs(s["leans"]) >= 1.5]
    lean = lambda t: (
        tr("、", ", ").join(
            tr(f"第 {s['shot']} 顆 {abs(s['leans']):g} 度", f"#{s['shot']} {abs(s['leans']):g}°") for s in leaning(t)
        )
        or tr("沒有", "none")
    )
    told = [
        ("shots", tr("鏡頭長度，中間值", "Usual shot length"), lambda t: seconds(t["pace"]["usual_seconds"])),
        ("opening", tr("第一顆佔全片", "First shot, of the film"), lambda t: _share(t["pace"]["first_share"])),
        ("joins", tr("怎麼接", "Joins"), joins),
        ("ending", tr("最後一顆", "Last shot"), lambda t: seconds(t["pace"]["last_seconds"])),
        (
            "moves",
            tr("畫面每秒動多少，佔畫面寬", "Movement a second, of the width"),
            lambda t: share(t["camera"]["usual_moves"]),
        ),
        (
            "opening_moves",
            tr("開場每秒動多少", "Movement a second, opening"),
            lambda t: share(t["camera"]["first_moves"]),
        ),
        ("leans", tr("長橫線歪掉的鏡頭", "Shots with a leaning line"), lean),
        ("empty", tr("畫面留白", "Empty picture"), lambda t: _share(t["picture"]["empty"])),
    ]
    said = [{"key": k, "what": what, "reference": how(reference), "yours": how(mine)} for k, what, how in told]
    words = [t.get("held_words") for t in (reference, mine)]
    if words[0]:
        behind = lambda t, w: (
            tr(
                f"{len(t['shots'])} 顆裡 {w['shots_not_clean']} 顆",
                f"{w['shots_not_clean']} of {len(t['shots'])} shots",
            )
            if w
            else tr("沒有固定的字", "no words that stay")
        )
        wide = lambda w: _share(w["w"]) if w else tr("沒有固定的字", "no words that stay")
        said.append(
            {
                "key": "words_wide",
                "what": tr("固定的字，寬度", "Words that stay, width"),
                "reference": wide(words[0]),
                "yours": wide(words[1]),
            }
        )
        said.append(
            {
                "key": "words_clean",
                "what": tr("字後面不乾淨", "Busy behind the words"),
                "reference": behind(reference, words[0]),
                "yours": behind(mine, words[1]),
            }
        )
    enters = [_enters(t) for t in (reference, mine)]
    if enters[0] is not None:
        when = lambda t, at: (
            tr("沒有明顯變大", "no jump")
            if at is None
            else tr(f"全片的 {_share(at / t['film']['seconds'])}", f"{_share(at / t['film']['seconds'])} in")
        )
        said.append(
            {
                "key": "sound_in",
                "what": tr("聲音明顯變大的地方", "Where the sound jumps up"),
                "reference": when(reference, enters[0]),
                "yours": when(mine, enters[1]),
            }
        )
    return said


def _both_films(tools, reference, mine, path):
    """The two films' shots in one picture, the reference above: what the numbers cannot say."""
    import secrets

    from PIL import Image, ImageDraw, ImageFont

    from clipen.analysis.film_sheets import overview
    from clipen.skills.catalog import skill_library

    from .style_study import FOLDER, STUDY_ID

    study, folder = str(reference.get("study_id")), tools._workdir("samples")
    root = getattr(tools, "local_data_root", None) or skill_library().root.parent
    theirs = root / FOLDER / study / "look.jpg"
    ours = overview(path, mine, folder / f"look-{secrets.token_hex(8)}.jpg", tools._cancel_event())
    named = [("THIS FILM", ours)]
    if STUDY_ID.fullmatch(study) and theirs.is_file() and not theirs.is_symlink():
        named.insert(0, ("THE REFERENCE FILM (how it is cut, not what it shows)", theirs))
    pictures = []
    for name, file in named:
        with Image.open(file) as source:
            pictures.append((name, source.convert("RGB")))
    ours.unlink(missing_ok=True)
    wide = max(p.width for _, p in pictures)
    sheet = Image.new("RGB", (wide, sum(p.height + 24 for _, p in pictures)), "white")
    draw, top = ImageDraw.Draw(sheet), 0
    for name, picture in pictures:
        draw.text((3, top + 4), name, fill="black", font=ImageFont.load_default(size=15))
        sheet.paste(picture, (0, top + 24))
        top += picture.height + 24
    # The name lets the page through at a size its pictures can still be read at.
    target = folder / f"survey-like-{secrets.token_hex(12)}.jpg"
    sheet.save(target, quality=86)
    return target


def beside(tools) -> tuple[dict, tuple]:
    """For inspect_pacing: ({like_the_reference: ...}, pictures); empty for a film with no reference."""
    from .film_checks import _current_render

    reference = reference_of(tools._skill_value())
    if reference is None:
        return {}, ()
    if (rendered := _current_render(tools)) is None:
        return {
            "like_the_reference": "This film is to be cut like a reference film. Render this version, then call "
            "inspect_pacing again to have both read the same way and set side by side."
        }, ()
    try:
        mine = _measured(tools, rendered)
        sheets = (_both_films(tools, reference, mine, rendered[1]),)
    except (ProjectError, OSError, ValueError) as error:
        return {"like_the_reference": f"could not be read this time: {type(error).__name__}"}, ()
    told = {
        "how_close": "cut like it" if reference.get("follow") == "close" else "the feel of it, not its numbers",
        "side_by_side": [{k: r[k] for k in ("what", "reference", "yours")} for r in rows(reference, mine)],
        "your_shots": [
            {
                k: s[k]
                for k in ("shot", "from", "seconds", "moves", "leans", "empty", "clean_behind_words")
                if s.get(k) is not None
            }
            | ({"shake": s["camera"]["shake"]} if s.get("camera") else {})
            for s in mine["shots"]
        ],
        "reference_shake": reference["camera"].get("usual_shake"),
        "look": "The last picture shows both films, shot by shot. With the sound off, would someone say the same person "
        "cut them? Which shot gives it away? Replace that one first.",
    }
    return {"like_the_reference": told}, sheets


def for_page(repository, project_id, run_id) -> dict:
    """What the person sees once a version is finished: the two films in plain words, or nothing to show."""
    from .film_checks import _current_render
    from .workbench import tools_for

    tools = tools_for(repository, project_id, run_id)
    try:
        reference = reference_of(tools._skill_value())
        if reference is None:
            return {"reference": None}
        said = {"reference": reference["name"], "follow": reference.get("follow", "close"), "rows": []}
        rendered = _current_render(tools)
        if rendered is None or repository.get(project_id, run_id).state in {"queued", "running"}:
            return said
        mine = _measured(tools, rendered)
        try:
            return said | {"rows": rows(reference, mine)}
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, ZeroDivisionError):
            return {"reference": None}  # The template came from somebody else, and its numbers are none.
    finally:
        tools.close_production()
