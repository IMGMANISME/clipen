"""Where the time of the newest films went, kept in logs/film-times.log beside the other logs.

When the person says a film took too long, the problem report carries this along: how long each tool ran, how long the
AI was at work between them, what it planned, changed and was told, and what it wrote for the painted passages. Nothing is
sent from here.

That is a test version (clipen/trial.py). The page a report goes to is public, so in a Clipen that is out the log holds what
failed and how long everything took, and nothing of what is in a film: not the plan, not the words on it or said in it, not
what an AI that watched it said, not the drawing code, not the request.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from clipen import film_story, trial, usage_data
from clipen.i18n import tr

RUNS = 3
# How the log of a Clipen that is out begins. desktop/app/report.cjs puts no other one into such a Clipen's report: one that
# a test version left there holds all of it.
WITHOUT_FILMS = "(what failed and how long it took; nothing of what is in the films)"
_EVERY_SECONDS = 60
_LINES, _CODE = 260, 12_000
_STOPS = (
    "run_finished",
    "provider_failed",
    "run_cancelled",
    "run_interrupted",
    "budget_exhausted",
    "waiting_for_person",
)
_READ = (
    "tool_called",
    "tool_completed",
    "tool_failed",
    "run_started",
    "refinement_requested",
    "footage_waited",
    "machine_slept",
    "music_search_ended",
    "music_scouted",
    "one_film_told",
    "film_shown",
    "cut_shown",
    "film_made",
    "footage_watched",
    "pacing_seen",
    "cut_changed",
    "cut_not_seen",
    "film_held_back",
    "report_corrected",
    "check_broken",
    *_STOPS,
)


def _model(said) -> str:
    """The model as it was chosen, and the version that ran where the name does not say it."""
    chosen, ran = said.get("model"), said.get("ran")
    if ran and chosen and ran != chosen:
        return f"{chosen}{tr('，實際用的是 ', ', which was ')}{ran}"
    return str(ran or chosen or tr("不知道", "not known"))


def _at(text):
    return datetime.fromisoformat(text)


def _clock(seconds):
    return f"{int(seconds) // 60:02d}:{int(seconds) % 60:02d}"


def _whole(seconds):
    return seconds if seconds is None else round(seconds)


def _calls(events, unfinished=None):
    """[(tool, started, ended, failure or None, [the calls that ran inside it])] of the calls the AI made itself. unfinished:
    a list that takes (tool, started) of those that did not come back."""
    open_, made = [], []
    for kind, payload, when in events:
        if kind == "tool_called":
            open_.append((payload.get("tool"), when, []))
        elif kind in ("tool_completed", "tool_failed"):
            for n in range(len(open_) - 1, -1, -1):
                if open_[n][0] == payload.get("tool"):
                    tool, began, inside = open_[n]
                    del open_[n:]
                    call = (tool, began, when, payload if kind == "tool_failed" else None, inside)
                    (open_[-1][2] if open_ else made).append(call)
                    break
    if unfinished is not None:
        unfinished += [(tool, began) for tool, began, _ in open_]
    return made


def _rounds(run, events):
    """[(name, started, ended, events)]: from each start of the AI to its stop. A film changed later has several."""
    rounds, name = [], "new film"
    for kind, payload, when in events:
        if kind == "refinement_requested":
            name = "change"
        elif kind == "run_started":
            rounds.append([name, when, None, []])
            name = "carried on"
        elif kind in _STOPS:
            if rounds and rounds[-1][2] is None:
                rounds[-1][2] = when
        elif rounds:
            rounds[-1][3].append((kind, payload, when))
    if not rounds:
        rounds = [["new film", _at(run["started_at"]), _at(run["completed_at"]) if run["completed_at"] else datetime.now(timezone.utc), list(events)]]
    going = datetime.now(timezone.utc) if run["completed_at"] is None else None
    return [(n, a, b or going or (inside[-1][2] if inside else a), inside) for n, a, b, inside in rounds]


def _seconds(call):
    return (call[2] - call[1]).total_seconds()


def _refused(failure):
    """Why a call was refused, in Clipen's own words, and what had arrived without its text."""
    from clipen.editing.sent_shapes import shape

    said = f" refused: {failure.get('error_code')}"
    if not trial.TRIAL:
        return said  # What the AI is told of a refusal may name the words or the drawing it is about.
    if failure.get("message"):
        said += f" ({failure['message'][:300]})"
    return said + f" sent {shape(failure.get('arguments') or {}, 3)[:400]}"


def _round(name, started, ended, events) -> list[str]:
    calls = _calls(events, left := [])
    total, busy = (ended - started).total_seconds(), sum(map(_seconds, calls))
    away = {
        kind: sum(p.get("seconds") or 0 for k, p, _ in events if k == kind)
        for kind in ("footage_waited", "machine_slept")
    }
    # A wait for the person happens inside a tool, so it is taken out of the tools' time.
    waited = min(busy, away["footage_waited"])
    between = max(0, total - busy - away["machine_slept"])
    lines = [
        f"  {name} {started.isoformat()[:16]}: {_clock(total)} in all: tools {_clock(busy - waited)}, "
        f"the AI between them {_clock(between)}, {len(calls)} calls"
        + (f", waited for the person to allow the footage {_clock(waited)}" if waited else "")
        + (f", asleep {_clock(away['machine_slept'])}" if away["machine_slept"] else "")
    ]
    by = defaultdict(lambda: [0, 0.0, 0])
    for tool, *rest in calls:
        by[tool][0] += 1
        by[tool][1] += _seconds((tool, *rest))
        by[tool][2] += rest[2] is not None
    for tool, (count, seconds, failed) in sorted(by.items(), key=lambda row: -row[1][1]):
        lines.append(f"    {tool}: {count} times, {seconds:.0f} s" + (f", {failed} refused" if failed else ""))
    lines.append("    one after another (minute, tool, its seconds, the AI's seconds before it; what ran inside):")
    past = started
    for call in calls[-_LINES:]:
        tool, a, b, failure, inside = call
        lines.append(
            f"      {_clock((a - started).total_seconds())} {tool} {_seconds(call):.0f} {(a - past).total_seconds():.0f}"
            + (_refused(failure) if failure else "")
        )
        # Quick steps are only named: the slow and the refused ones are what the log is read for.
        quick = [c[0] for c in inside if _seconds(c) < 1 and not c[3]]
        for one in inside:
            if one[0] not in quick or _seconds(one) >= 1 or one[3]:
                lines.append(f"        {one[0]} {_seconds(one):.0f}" + (_refused(one[3]) if one[3] else ""))
        if quick:
            lines.append("        quick: " + ", ".join(quick))
        past = b
    for tool, a in left:
        lines.append(f"      {_clock((a - started).total_seconds())} {tool}: not over after {(ended - a).total_seconds():.0f} s")
    return lines


# The tools that show footage as it was filmed.
_FOOTAGE = frozenset(
    {
        "survey_source_media",
        "sample_source",
        "inspect_candidates",
        "find_other_views",
        "watch_footage",
        "look_at_footage",
        "inspect_cut",
    }
)
_DRAWN = frozenset({"write_painting", "place_painting", "add_custom_component", "draw"})
# The post-production tools, each counted by the times it was used.
_POST = ("mark", "set_speed", "set_camera", "join_shots", "set_look", "draw", "see")


def _looked(rounds) -> list[str]:
    """How the cut came to be: whether the footage was looked at again before each change, what changed, and when the
    first word or picture was drawn."""
    lines = []
    for name, started, _, events in rounds:
        looks, moving, drawn = [], 0, None
        at = lambda when: _clock((when - started).total_seconds())
        for kind, payload, when in events:
            tool = payload.get("tool")
            if kind == "footage_watched":
                moving += 1
            elif kind == "tool_completed" and tool in _FOOTAGE:
                looks.append(when)
            elif kind in ("tool_completed", "tool_failed") and tool in _DRAWN and drawn is None:
                drawn = when
            elif kind == "cut_changed":
                first = payload["new"] == payload["shots"] and not payload["gone"]
                what = (
                    f"{payload['shots']} shots"
                    if first
                    else f"{payload['new']} new, {payload['gone']} gone, {payload['moved']} moved, "
                    f"{payload['trimmed']} longer or shorter, of {payload['shots']}"
                )
                lines.append(
                    f"    {at(when)} {tool}: {what}; footage looked at since the last change: "
                    + (f"{len(looks)} times, last {at(looks[-1])}" if looks else "no")
                    + (f", {moving} stretches of it moving" if moving else "")
                )
                looks, moving = [], 0
            elif kind == "pacing_seen":
                lines.append(f"    {at(when)} the whole cut seen side by side")
            elif kind == "cut_not_seen":
                lines.append(f"    {at(when)} sent to look first: {payload.get('kind')}")
            elif kind == "check_broken":
                lines.append(f"    {at(when)} a check broke: {tool}" + (f" ({payload.get('error')})" if trial.TRIAL else ""))
        if lines or drawn:
            lines.insert(0, f"  the cut, {name} (minute, what changed it):")
            lines.append(f"    first word, picture or passage drawn: {at(drawn) if drawn else 'none'}")
    return lines


def _quota(quota):
    names = {"five_hour": tr("五小時", "five hours"), "weekly": tr("每週", "a week")}
    windows = [w for w in (quota or {}).get("windows") or () if isinstance(w, dict) and w.get("used_percent") is not None]
    # Some AIs tell what is left in rows of their own; those stand further down as they came.
    return tr("、", ", ").join(f"{names.get(w.get('kind'), w.get('kind'))} {w['used_percent']}%" for w in windows) or tr("讀不到", "not known")


def _at_a_glance(said) -> list[str]:
    """What the person waited for, counted from the press of Start, and what it took of their quota."""
    at, usage, made = said.get("at") or {}, said.get("usage") or {}, said.get("made_when_handed_over")
    if not at:
        return []
    names = {
        "ai_began": tr("AI 動手", "the AI began"),
        "first_cut": tr("第一次看得到粗剪", "first rough cut to watch"),
        "ai_done": tr("AI 交片", "the AI handed over"),
        "to_watch": tr("剪完可以看", "the cut film to watch"),
        "all_made": tr("全部算好", "all of it made"),
    }
    if "ai_began" not in at and "all_made" in at:
        return [tr("  接著算完，沒有再叫 AI：從按下到全部算好 ", "  gone on with, without asking the AI again: all of it made ") + _clock(_whole(at["all_made"]))]
    # Where everything was made already there was nothing to watch in between.
    known = {**at, "to_watch": at.get("to_watch", at.get("all_made"))}
    steps = tr("，", ", ").join(f"{name} {_clock(_whole(known[k])) if known.get(k) is not None else tr('沒有到', 'not reached')}" for k, name in names.items())
    tokens = (
        tr(
            f"讀入 {usage.get('input_tokens', 0)}（快取 {usage.get('cached_input_tokens', 0)}）、寫出 {usage.get('output_tokens', 0)}",
            f"read {usage.get('input_tokens', 0)} (from the cache {usage.get('cached_input_tokens', 0)}), written {usage.get('output_tokens', 0)}",
        )
        if usage
        else tr("AI 沒有說", "the AI did not say")
    )
    return [
        tr("  從按開始算（分:秒）：", "  from the press of Start (minutes:seconds): ") + steps,
        tr("  交片時算好的鏡頭：", "  shots made when it was handed over: ") + (made.replace(" of ", tr("，全部 ", " of ")) if made else tr("不知道", "not known")),
        tr("  模型：", "  model: ") + _model(said) + tr("；強度：", "; effort: ") + {None: tr("不知道", "not known"), "the AI's own setting": tr("照 AI 自己的設定", "the AI's own setting")}.get(said.get("effort"), str(said.get("effort"))) + "; token: " + tokens,
        tr("  額度用掉：開始前 ", "  quota used: before ") + _quota(said.get("quota_before")) + tr("；剪完 ", "; after ") + _quota(said.get("quota_after")),
    ]


def _captions_left(found) -> list[str]:
    """How much of what is heard stands in no caption, when and why; never what was said."""
    if not found:
        return []
    left = found.get("left") or []
    why = {
        "unsure": tr("聽不準", "not heard clearly"),
        "voice": tr("有人聲但聽寫沒有聽到話", "a voice, but no words were caught"),
        "unheard": tr("這段毛片沒有聽寫", "that clip was not listened to"),
        "unwritten": tr("AI 沒有寫", "the AI did not write it"),
        "room": tr("和別句撞在一起，放不下", "no room beside another line"),
    }
    tongue = found.get("language")
    if tongue:
        spoken = tongue["shown"] == "spoken"
        of = tr(f"原文；翻成要求的語言（{tongue['request']}）的有 {tongue['said']} 句", f"as spoken; {tongue['said']} lines are there in the request's language ({tongue['request']})") if spoken else tr(f"翻譯（{tongue['request']}）；翻好 {tongue['said']} 句，沒翻 {tongue['not_yet']} 句", f"translated ({tongue['request']}); {tongue['said']} lines translated, {tongue['not_yet']} not")
    else:
        of = tr("照原話，和要求是同一種語言", "as spoken, the language of the request")
    places = tr("、", ", ").join(f"{_clock(a)}-{_clock(b)} {why.get(w, w)}" for a, b, w in left[:20])
    return [tr("    講話字幕的語言：", "    language of the captions: ") + of, tr(f"    字幕：放上 {found.get('shown', 0)} 句，有講話沒上字幕 {len(left)} 段", f"    captions: {found.get('shown', 0)} shown, {len(left)} places where something is said have none") + (tr("：", ": ") + places if left else "")]


def _signs(signs) -> list[str]:
    """What the AI's program said of itself while it worked: when last, how long it was silent at most, how often it was turned away."""
    if not signs:
        return ["    signs of the AI: none were read"]
    asked = signs.get("asked") or {}
    return [
        f"    signs of the AI: the last at {signs.get('last_sign')} ({signs.get('was')}); at most {signs.get('longest_without_a_sign')} s without one; "
        f"tried again {signs.get('retries')} times, {signs.get('turned_away_for_the_limit')} of them for the limit"
        + (f"; model {signs.get('ran')}" if signs.get("ran") else "")
        + (f"; asked for {json.dumps(asked)}" if asked else "")
        + (f"; so far {json.dumps(signs['usage'])}" if asked and signs.get("usage") else "")
    ]


def _one_film(said) -> list[str]:
    """What one round of a film made in one conversation took: whose time it was, the tokens, the calls."""
    usage, seconds = said.get("usage") or {}, said.get("seconds") or {}
    read, cached = usage.get("input_tokens", 0), usage.get("cached_input_tokens", 0)
    other = said.get("second_look") or {}
    why, beside = other.get("why") or "", list(said.get("in_the_background") or ())
    if not trial.TRIAL:  # Of an error its kind, of the work beside it the counts: the rest names shots.
        why, beside = why.partition("(")[0], [line.partition(";")[0] for line in beside]
    return [
        *_at_a_glance(said),
        f"  made in one conversation: {said.get('provider')}, model {_model(said)}, effort {said.get('effort') or 'not known'}, "
        f"{said.get('ended')}",
        "    seconds: "
        + ", ".join(f"{k} {_whole(v)}" for k, v in seconds.items())
        + f"; of what was asked, the AI by itself {_whole(said.get('ai_alone'))}, waiting for tools {_whole(said.get('ai_waited_for_tools'))} {json.dumps(said.get('waited_by_tool') or {})}",
        f"    calls: {said.get('calls')}, of them with pictures {said.get('calls_that_showed_pictures')}, refused {said.get('refused')}",
        f"    tokens: read {read} (from the cache {cached}, not from it {read - cached}), written {usage.get('output_tokens', 0)}"
        + ("" if usage else " (the AI did not say)"),
        f"    a second look at the first cut: {other.get('seconds')} s, {len(other.get('says') or ())} things said, {json.dumps(other.get('usage'))}{' ' + why if why else ''}"
        if other
        else "    no second look",
        *_signs(said.get("signs")),
        f"    songs looked for: {json.dumps(said.get('song_search_usage'))}",
        f"    quota before: {json.dumps(said.get('quota_before'))}",
        f"    quota after: {json.dumps(said.get('quota_after'))}",
        f"    made when it was handed over: {said.get('made_when_handed_over') or 'not known'} shots",
        f"    the render: {json.dumps(said.get('render_took') or {})}; in the background: {' | '.join(beside)}",
        *_captions_left(said.get("captions")),
        *(f"    left in it: {line}" for line in (said.get("left") or () if trial.TRIAL else ())),
    ]


def told(run, events, answers=(), revisions=()) -> str:
    """One film's times as text. run: its row; events: [(type, payload, time)] in order; answers: [(tool, its answer)] of
    the tools that changed the film; revisions: [(time, the timeline as it is kept)] after each change."""
    rounds = _rounds(run, events)
    lines = [
        f"film {run['created_at'][:16]}  {run['provider'] or '-'}  {run['state']} {run['error_code'] or ''}".rstrip(),
        f"  {len(rounds)} round{'s' if len(rounds) > 1 else ''}, {run['preview_renders']} previews, "
        f"usage {run['usage_json'] or '-'}",
    ]
    made = [p.get("tool") for k, p, _ in events if k == "tool_completed"]
    lines.append(
        f"  drawn from the footage: {made.count('place_painting')} passages placed "
        f"({made.count('write_painting')} times written); pages laid on it: {made.count('add_custom_component')}"
    )
    if any(tool in _POST for tool in made):
        refused = sum(k == "tool_failed" and p.get("tool") in _POST for k, p, _ in events)
        lines.append(
            "  post-production: "
            + ", ".join(f"{tool} {made.count(tool)}" for tool in _POST if tool in made)
            + f"; refused {refused} times"
        )
    if whole := sum(k == "film_made" for k, _, _ in events):
        lines.append(f"  the whole film handed back in one answer: {whole} times")
    for kind, payload, _ in events:
        if kind == "music_search_ended":
            lines.append(
                f"  songs looked for beside the work: {payload.get('seconds')} s, {payload.get('found')} found"
            )
        elif kind == "one_film_told":
            lines += _one_film(payload)
        elif kind == "music_scouted":
            lines.append(f"  an AI looked on the web for songs: {json.dumps(payload.get('usage'))}")
        elif kind == "cut_shown":
            said = payload.get("problem") or f"{len(payload.get('points') or ())} things said"
            lines.append(
                f"  the bare cut shown to a fresh AI: {said}, {payload.get('seconds')} s, {json.dumps(payload.get('usage'))}"
            )
        elif kind == "film_shown":
            said = payload.get("problem") or ("does not pass" if payload.get("goes_back") else "passes")
            lines.append(
                f"  shown to a fresh AI: {said}, {payload.get('seconds')} s, {json.dumps(payload.get('usage'))}"
                + ("" if payload.get("checked") is not None or payload.get("problem") else ", without tools of its own")
                + (", out of time before it had judged" if payload.get("not_finished") else "")
            )
    lines += _looked(rounds)
    if trial.TRIAL:
        lines += film_story.told(rounds, answers, revisions)
    for one in rounds:
        lines += _round(*one)
    written = {}
    for kind, payload, _ in events:
        if kind == "tool_completed" and payload.get("tool") == "write_painting":
            arguments = _painting(payload.get("arguments") or {})
            piece = written.setdefault(str(arguments.get("painting_id")), {"times": 0})
            piece["times"] += 1
            piece.update({k: arguments[k] for k in ("start_frame", "duration_frames") if k in arguments})
            code = (arguments.get("files") or {}).get("piece.mjs")
            if isinstance(code, str):
                piece["code"], piece["edits"] = code, []
            piece.setdefault("edits", []).extend(arguments.get("edits") or [])
    for n, (name, piece) in enumerate(written.items(), 1):
        if not trial.TRIAL:
            lines.append(f"  painting {n}: written {piece['times']} times")
            continue
        lines.append(
            f"  painting {name}: written {piece['times']} times, frames {piece.get('start_frame')} "
            f"+{piece.get('duration_frames')}"
        )
        # The report takes out whatever looks like a path: a division sign keeps the arithmetic whole.
        lines.append((piece.get("code") or "")[:_CODE].replace("/", "÷"))
        if piece["edits"]:
            lines.append("  then changed: " + json.dumps(piece["edits"], ensure_ascii=False)[:_CODE].replace("/", "÷"))
    return "\n".join(lines)


def _painting(arguments):
    from clipen.editing.sent_shapes import painting

    try:
        return painting(arguments)
    except Exception:  # noqa: BLE001 - the log is written whatever was sent
        return arguments


def _kept(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8")) if not path.is_symlink() and path.stat().st_size < 64 * 1024 else {}
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def newest(projects: Path, count=RUNS):
    """[(when, text)] of the newest films any project here is making, finished or stopped at."""
    found = []
    for path in projects.glob("prj_*/project.sqlite3"):
        try:
            database = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
            try:
                database.row_factory = sqlite3.Row
                rows = database.execute(
                    "SELECT * FROM edit_agent_runs WHERE started_at IS NOT NULL ORDER BY COALESCE(completed_at,'9') DESC LIMIT ?",
                    (count,),
                ).fetchall()
                found += [(row["completed_at"] or "9", path, row["run_id"]) for row in rows]
            finally:
                database.close()
        except sqlite3.Error:
            continue
    texts = []
    for finished, path, run_id in sorted(found, reverse=True)[:count]:
        try:
            database = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
            try:
                database.row_factory = sqlite3.Row
                run = database.execute("SELECT * FROM edit_agent_runs WHERE run_id=?", (run_id,)).fetchone()
                events = [
                    (row["event_type"], json.loads(row["payload_json"]), _at(row["created_at"]))
                    for row in database.execute(
                        "SELECT event_type,payload_json,created_at FROM edit_agent_events WHERE run_id=? AND "
                        f"event_type IN ({','.join('?' * len(_READ))}) ORDER BY sequence",
                        (run_id, *_READ),
                    )
                ]
                answers = [
                    (row["tool_name"], json.loads(row["result_json"] or "{}"))
                    for row in database.execute(
                        "SELECT tool_name,result_json FROM production_tool_receipts WHERE run_id=? AND state='completed' "
                        "ORDER BY created_at",
                        (run_id,),
                    )
                ]
                revisions = [
                    (_at(row["created_at"]), json.loads(row["payload_json"]))
                    for row in database.execute(
                        "SELECT payload_json,created_at FROM edit_agent_revisions WHERE run_id=? ORDER BY ordinal",
                        (run_id,),
                    )
                ]
            finally:
                database.close()
            text = told(run, events, answers, revisions)
            if run["state"] in ("queued", "running"):
                text += "\n" + "\n".join(["  the round that is going on:", *_signs(_kept(path.parent / "agent-production" / run_id / "onefilm" / "signals.json"))])
            texts.append((finished, text))
        except (sqlite3.Error, ValueError, KeyError, TypeError):
            continue
    return texts


def keep(projects: Path, log: Path) -> None:
    """Keeps the log up to date while Clipen is open."""

    def watch():
        seen, resting = None, threading.Event()
        asked = log.with_name(log.name + ".now")  # desktop/app/report.cjs: somebody waits for it
        while True:
            try:
                wanted = asked.is_file()
                now = sorted((str(p), p.stat().st_mtime_ns) for p in projects.glob("prj_*/project.sqlite3*"))
                if now != seen or wanted:
                    texts = newest(projects)
                    if texts:
                        log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        log.write_text("\n\n".join([*(() if trial.TRIAL else (WITHOUT_FILMS,)), *(text for _, text in texts)]) + "\n", encoding="utf-8")
                    seen = now
                if wanted:
                    asked.unlink(missing_ok=True)
                    usage_data.used("report")
            except OSError:
                pass
            for _ in range(2 * _EVERY_SECONDS):
                if asked.is_file() or resting.wait(0.5):
                    break

    threading.Thread(target=watch, name="film-times", daemon=True).start()
