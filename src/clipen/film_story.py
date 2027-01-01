"""What the AI did to a film and what it was told, one after another: its plan, the guidance it read, every change with the
shot it was made on and what the tool said of it, what the viewer said, and how it was handed over.

All of it is in the project already; it is only brought together for the log a person can send with a report, so that one
can see whether what was said was also done. Reading it costs the film nothing."""

from __future__ import annotations

import json
import re
from collections import defaultdict

_CHANGES, _LINE, _LONG = 220, 420, 2600
# Of a tool's answer, what says that something is not right yet, or that nothing was gained.
_SAID = (
    "torn", "edge_jumps", "lost", "almost_nothing", "told_by_colour_only", "hidden", "hard_to_read", "outline_lost",
    "passes_over_it", "cut_ragged", "cut_off", "small", "words_need", "nothing_to_see", "hardly_any_difference", "gone_before_the_cut",
    "never_passes", "holds_still", "over_since", "out_of_footage", "behind_it_now",
    "words_cannot_go_behind", "cutout_model", "issues", "warnings", "fix_first",
)  # fmt: skip
_HIDDEN = {"expected_revision_id", "mutation_id", "summary"}


_LONG_ID = re.compile(r"[0-9a-f]{20,}")  # the first six tell one from another
_PAGES = {"html", "files", "drawing"}  # written out elsewhere in the log, or too long for one line


def _clock(seconds):
    return f"{int(seconds) // 60:02d}:{int(seconds) % 60:02d}"


def _plain(value, longest):
    """A value in one line. The report takes out whatever looks like a path: a division sign keeps the rest whole."""
    said = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    said = _LONG_ID.sub(lambda m: m[0][:6], " ".join(said.split())).replace("/", "÷")
    return said if len(said) <= longest else said[: longest - 1] + "…"


def _short(value):
    """Settings with their long lists of numbers rounded."""
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, dict):
        return {k: f"({len(json.dumps(v))} characters)" if k in _PAGES else _short(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_short(v) for v in value[:24]]
    return value


def _places(revision):
    """{item id: "#3 4.1–6.0 s"} of the shots, and the seconds of whatever is laid over them, in one kept timeline."""
    if revision is None:
        return {}
    rate = revision.get("frame_rate") or {}
    fps = (rate.get("num") or 30) / (rate.get("den") or 1)
    found = {}
    for track in revision.get("tracks") or ():
        for n, item in enumerate(track.get("items") or (), 1):
            a = item.get("start_frame", 0) / fps
            where = f"{a:.1f}–{a + item.get('duration_frames', 0) / fps:.1f} s"
            if track.get("kind") == "video":
                found[item.get("item_id")] = f"#{n} {where}"
                found[f"#{n}"] = f"#{n} {where}"
            else:
                found[item.get("item_id")] = where
    return found


def _named(arguments):
    """The items a call was about, as it named them."""
    found = []
    for key in ("item_id", "after_item_id", "element_id", "footage_of"):
        if isinstance(arguments.get(key), str):
            found.append(arguments[key])
    for key in ("item_ids", "shots", "changes", "order"):
        for one in arguments.get(key) or () if isinstance(arguments.get(key), list) else ():
            one = one.get("item_id") if isinstance(one, dict) else one
            if isinstance(one, str):
                found.append(one)
    return list(dict.fromkeys(found))


def _warned(answer):
    said = []
    for key in _SAID:
        if value := answer.get(key):
            if key == "behind_it_now":
                value = {n: v["torn"] for n, v in value.items() if isinstance(v, dict) and v.get("torn")}
                if not value:
                    continue
            said.append(f"{key}: {_plain(value, 160)}")
    return said


def _changes(started, events, answers, revisions):
    lines, shown = [], 0
    for kind, payload, when in events:
        tool, sent = payload.get("tool"), payload.get("arguments") or {}
        if kind != "tool_completed" or tool not in answers or tool in ("finish_edit", "record_story_plan"):
            continue
        answer = answers[tool].pop(0) if answers[tool] else {}
        shown += 1
        if shown > _CHANGES:
            continue
        now = next((r for at, r in reversed(revisions) if at <= when), revisions[0][1] if revisions else None)
        places = _places(now)
        where = ", ".join(places.get(i) or _plain(i, 24) for i in _named(sent)[:6])
        drawn = answer.get("element_id") or answer.get("item_id")
        if not where and drawn in places:
            where = places[drawn]
        given = _short({k: v for k, v in sent.items() if k not in _HIDDEN | {"item_id", "element_id"}})
        line = f"    {_clock((when - started).total_seconds())} {tool} {where}: {_plain(given, _LINE)}"
        for said in _warned(answer) or ():
            line += f"\n          the tool said {said}"
        lines.append(line)
    if shown > _CHANGES:
        lines.append(f"    and {shown - _CHANGES} more")
    return lines


# Of these a value is a choice among a few, and says more than that the field was used.
_CHOICES = {"kind", "open", "stick"}
_POST = ("mark", "set_speed", "set_camera", "join_shots", "set_look", "draw", "see")


def _used(events):
    """Which sides of each post tool a film made use of, and how often: [(tool, {field: times})]."""
    found = {tool: defaultdict(int) for tool in _POST}
    for kind, payload, _ in events:
        if kind == "tool_completed" and payload.get("tool") in found:
            for field, value in (payload.get("arguments") or {}).items():
                if field in _HIDDEN | {"item_id", "name", "at", "points", "box", "take_off", "remove"} or value is None:
                    continue
                chosen = field in _CHOICES and isinstance(value, str) and (field != "stick" or value == "scene")
                found[payload["tool"]][f"{field} {value}" if chosen else field] += 1
    return [(tool, fields) for tool, fields in found.items() if fields]


def _row(r):
    at = r.get("from_seconds", r.get("at_seconds"))
    end = r.get("to_seconds")
    where = "" if at is None else f"{at:g}" + (f"–{end:g}" if end is not None else "") + " s "
    return where + _plain(r.get("why") or r.get("what") or "", 160)


def _viewer(payload):
    """What one showing came to, in the viewer's own words, with the seconds it spoke of."""
    lines = []
    if payload.get("problem"):
        return [f"      nobody could be asked: {payload['problem']}"]
    checked = payload.get("checked")
    looked_up = (
        ["      handed everything at once, without tools of its own"]
        if checked is None
        else [
            f"      looked up: {_plain([{k: v for k, v in c.items()} for c in checked if c.get('tool') in ('check_film', 'look_closer')], 500)}"
        ]
    )
    named = [
        f"      {'broken by the mending' if p.get('broken_by_the_mending') else 'lacking'}: {_row({**p, 'why': p.get('said')})}"
        + (f" | asked: {_plain(p['their_words'], 120)}" if p.get("their_words") else "")
        + (f" | measured: {_plain(p['measured'], 160)}" if p.get("measured") else "")
        + (f" | now: {_plain(p['why'], 160)}" if p.get("why") else "")
        for p in payload.get("points") or ()
    ]
    if payload.get("again"):
        lines.append(f"      only what was named or changed, at {_plain(payload.get('places') or [], 200)}")
        for r in payload.get("settled") or ():
            kept = f" (left: {_plain(r['kept_because'], 160)})" if r.get("kept_because") else ""
            lines.append(
                f"      settled: {_plain(r.get('said') or '', 120)}{kept} -> {_plain(r.get('why') or '', 160)}"
            )
        return lines + looked_up + named
    seen = payload.get("seen") or {}
    lines.append(f"      it saw: {_plain(seen.get('story') or '', 300)}")
    lines.append(f"      it felt: {_plain(seen.get('feels') or '', 120)}")
    if seen.get("made_why"):
        lines.append(f"      {seen.get('made')}: {_plain(seen['made_why'], 200)}")
    if peak := seen.get("peak"):
        lines.append(f"      the peak: {_row(peak)}")
    for key in ("lost", "dull", "bare", "unfinished", "torn", "works"):
        lines += [f"      {key}: {_row(r)}" for r in seen.get(key) or ()]
    for card in seen.get("cards") or ():
        if card.get("wrong"):
            at = f"{card['at_seconds']:g} s " if "at_seconds" in card else ""
            lines.append(
                f"      words: {at}{_plain(card.get('says') or '', 40)}: {', '.join(card['wrong'])}. {_plain(card.get('why') or '', 140)}"
            )
    lines += [f"      the request, as it read it: {_plain(payload.get('asked') or '', 300)}", *looked_up]
    for r in payload.get("evidence") or ():
        asked = f" | asked: {_plain(r['their_words'], 120)}" if r.get("their_words") else ""
        lines.append(f"      {r.get('holds')}: {_row({**r, 'why': r.get('evidence')})}{asked}")
    return lines + named


def told(rounds, answers=(), revisions=()):
    """The lines of it. rounds: [(name, started, ended, events)]; answers: [(tool, its answer)] in order, of the tools that
    change the film; revisions: [(time, timeline)]."""
    left, revisions = defaultdict(list), list(revisions)
    for tool, answer in answers:
        left[tool].append(answer if isinstance(answer, dict) else {})
    lines = []
    for name, started, _, events in rounds:
        at = lambda when: _clock((when - started).total_seconds())  # noqa: B023 - used within its round
        plans, read, handed, shown, passed = [], [], [], [], []
        for kind, payload, when in events:
            tool, sent = payload.get("tool"), payload.get("arguments") or {}
            if kind == "tool_completed" and tool == "record_story_plan":
                plans.append((when, sent))
            elif kind == "tool_completed" and tool == "read_production_skill":
                asked = sent.get("resources") or sent.get("resource") or sent.get("skill_id") or "SKILL.md"
                read.append(f"{at(when)} {_plain(asked, 160)}")
            elif kind in ("tool_completed", "tool_failed") and tool == "finish_edit":
                given = {k: v for k, v in sent.items() if k not in _HIDDEN - {"summary"}}
                refused = (
                    f" sent back: {_plain(payload.get('message') or payload.get('error_code') or '', 400)}"
                    if kind == "tool_failed"
                    else ""
                )
                handed.append(f"    {at(when)} {_plain(given, _LONG)}{refused}")
            elif kind == "tool_completed" and tool == "keep_on_purpose":
                passed += [
                    f"    {at(when)} {field}: {_plain(_short(row), 500)}"
                    for field in ("deviations", "cut_reasons", "holds")
                    for row in sent.get(field) or ()
                ]
            elif kind == "report_corrected":
                handed.append(f"    {at(when)} put right by Clipen: {_plain(payload.get('rows') or [], 600)}")
            elif kind == "film_held_back":
                shown.append(
                    f"    {at(when)} asked to be delivered and held back: {_plain(payload.get('why') or '', 400)}"
                )
            elif kind == "cut_shown":
                shown.append(
                    f"    {at(when)} the bare cut: {_plain(payload.get('seems_to_be') or payload.get('problem') or '', 300)}"
                )
                shown += [
                    f"      {', '.join(p.get('shots') or ())} {p.get('about')}: {_plain(p.get('why') or '', 300)} | {_plain(p.get('instead') or '', 200)}"
                    for p in payload.get("points") or ()
                ]
            elif kind == "film_shown":
                shown += [
                    f"    {at(when)} {'does not pass' if payload.get('goes_back') else 'passes'}",
                    *_viewer(payload),
                ]
        if plans:
            lines.append(f"  the plan, {name} (kept {len(plans)} times; the last, {at(plans[-1][0])}):")
            lines += [
                f"    {k}: {_plain(v, _LONG if k in ('about', 'made', 'sections') else 700)}"
                for k, v in plans[-1][1].items()
                if k not in _HIDDEN
            ]
        if read:
            lines.append(f"  guidance it opened, {name}: " + "; ".join(read[:40]))
        if used := _used(events):
            lines.append(f"  what of each tool was used, {name}:")
            lines += [
                f"    {tool}: " + ", ".join(f"{k} {n}" for k, n in sorted(fields.items(), key=lambda f: -f[1]))
                for tool, fields in used
            ]
        if changes := _changes(started, events, left, revisions):
            lines += [
                f"  every change, {name} (minute, tool, shot and seconds in the film, what was given, what the tool said):",
                *changes,
            ]
        if shown:
            lines += [f"  what the AI that had no part in it said, {name}:", *shown]
        if passed:
            lines += [f"  kept on purpose, {name} (what was let through, and why):", *passed[-20:]]
        if handed:
            lines += [f"  handed over, {name}:", *handed[-6:]]
    return lines
