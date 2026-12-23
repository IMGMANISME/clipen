"""Measured checks on a new film, against the standards its Skill declares.

The Skill owns the numbers (core manifest `film_checks`): how long a film of this shape runs when the
person did not say, how long the film may go without a designed visual moment, and so on. This module
only measures the timeline and the rendered film against them and lists what falls outside, most
harmful first, so a final turn can fix a few named places instead of re-watching the whole film.
A deviation the story plan declares with a reason is reported as declared, not as a problem.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from clipen.domain import MediaClip, TrackKind

# Which kinds of finding hurt a first cut most; fixes go in this order.
_ORDER = (
    "duration",
    "uncaptioned_speech",
    "muted_speech",
    "caption_repeat",
    "caption_swapped",
    "opening",
    "ending",
    "invisible",
    "gap",
    "black",
    "long_shot",
    "loudness",
)
# Motion the cut itself adds that a viewer reads as a designed moment.
_DESIGNED_MOTION = {"video.punch_in", "video.speed_ramp"}
# A built-in transition marks a moment this long around its cut.
_TRANSITION_SECONDS = 0.5
FIX_AT_MOST = 3
# Measured and listed, but not one of the few fixes.
_RECORDED_ONLY: set[str] = set()
# What the cut turn answers for; graphics, opening and ending design come after it.
_CUT_CHECKS = {"duration", "long_shot"}


def standards(skill: dict) -> dict | None:
    """The Skill's numbers, or None for a film frozen before Skills declared them."""
    value = skill.get("film_checks")
    return value if isinstance(value, dict) else None


def duration_range(standard: dict | None, intent: dict) -> tuple[float, float] | None:
    """Seconds the film should run: the person's own target when they set one, else the Skill's default."""
    target = intent.get("target_duration_seconds")
    if isinstance(target, int) and not isinstance(target, bool):
        return round(target * 0.9, 1), round(target * 1.1, 1)
    if not standard:
        return None
    table = standard.get("duration_seconds") or {}
    pair = table.get(intent.get("aspect_ratio", "16:9")) or table.get("16:9")
    return (float(pair[0]), float(pair[1])) if pair else None


def declared(plan: dict | None) -> dict[str, str]:
    """Defaults the story plan says this film departs from, with the reason given."""
    return {
        d["default"]: d["reason"]
        for d in (plan or {}).get("deviations", ())
        if isinstance(d, dict) and d.get("default") and d.get("reason")
    }


def _floor(standard: dict | None) -> dict:
    """The least a moment must show to count; 0 everywhere when the Skill sets no floor."""
    return (standard or {}).get("visible") or {}


def _is_graphic_track(track) -> bool:
    return track.track_id == "program-components" or track.track_id.startswith("program-components-")


def designed_moments(
    timeline, standard: dict | None = None, faint=frozenset(), transitions=frozenset()
) -> list[tuple[float, float]]:
    """(start, end) seconds of every designed visual moment a viewer can see: graphics, built-in transitions,
    a punch-in that jumps closer within the same take, and speed ramps.

    The Skill's `visible` floor drops what plays too briefly or too subtly to be noticed, and faint names
    graphics a look at the picture found nearly invisible, so hidden graphics cannot fill a gap. transitions
    names graphic transitions measured as clearly visible: like built-in ones, they are short by nature and
    count from min_transition_seconds; the share of the picture they change still has to pass."""
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    floor = _floor(standard)
    shortest = float(floor.get("min_seconds", 0))
    cut = float(floor.get("min_transition_seconds", shortest))
    spans = []
    for track in timeline.tracks:
        if _is_graphic_track(track):
            spans += [
                (i.start_frame / fps, (i.start_frame + i.duration_frames) / fps)
                for i in track.items
                if i.item_id not in faint and i.duration_frames / fps >= (cut if i.item_id in transitions else shortest)
            ]
        if track.kind is not TrackKind.VIDEO:
            continue
        previous = None
        for n, item in enumerate(track.items):
            if not isinstance(item, MediaClip):
                continue
            start, end = item.start_frame / fps, (item.start_frame + item.duration_frames) / fps
            for effect in item.effects:
                p = effect.parameters
                if effect.effect_id == "video.transition" and n > 0 and p.get("kind") != "none":
                    seconds = float(p.get("duration_frames", _TRANSITION_SECONDS * fps)) / fps
                    if seconds >= float(floor.get("min_transition_seconds", 0)):
                        spans.append((start - seconds / 2, start + seconds / 2))
                elif effect.effect_id == "video.punch_in":
                    # A tighter framing reads as a move only as a jump from the same take; on a new shot it is
                    # just how that shot is framed.
                    same_take = previous is not None and previous.source.span.version_id == item.source.span.version_id
                    if same_take and float(p.get("scale", 1.08)) >= float(floor.get("min_punch_scale", 1.0)):
                        spans.append((start, min(end, start + 1.0)))
                elif effect.effect_id == "video.speed_ramp":
                    rate = float(p.get("rate", 1.25))
                    if abs(rate - 1) >= float(floor.get("min_ramp_change", 0)) or rate <= 1 / (
                        1 + float(floor.get("min_ramp_change", 0))
                    ):
                        spans.append((start, end))
            previous = item
    return sorted(spans)


# A graphic's kind as the AI named it, for films made before graphics carried their category.
_NAMED_KINDS = {"轉場": "transition", "文字": "text", "圖像": "picture", "特效": "effect"}


def graphic_kind(profile: dict, name: str) -> str:
    """transition, text, picture or effect: the category the graphic was made with, else its name's kind word."""
    if profile.get("category") in _NAMED_KINDS.values():
        return profile["category"]
    return next((kind for word, kind in _NAMED_KINDS.items() if (name or "").startswith(word)), "effect")


def graphic_visibility(timeline, styles: dict, footage_at, graphic_frames, standard: dict | None) -> dict[str, dict]:
    """How much of the picture each graphic actually changes, looked at a few frames into it.

    footage_at(shot, offset_frames) is the path of the film's own frame there; graphic_frames(item, profile,
    frames) maps each frame of the graphic to its drawn page (transparent where the footage shows). A graphic
    counts as faint when, at every frame looked at, under its kind's share of the picture visibly changes:
    min_changed_ratio for text, whose amount the Skill's word budget governs, and min_effect_changed_ratio
    for transitions, pictures and effects, which exist only to be seen."""
    from PIL import Image, ImageChops

    floor = _floor(standard)
    least = float(floor.get("min_changed_ratio", 0))
    if not least:
        return {}
    bar = {"text": least}
    bar_for_rest = float(floor.get("min_effect_changed_ratio", least))
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    shots = [i for t in timeline.tracks if t.track_id == "video-main" for i in t.items]
    result = {}
    for track in timeline.tracks:
        if not _is_graphic_track(track):
            continue
        for item in track.items:
            profile = styles.get(item.style_id, {})
            if profile.get("component_id") != "custom" or not profile.get("html"):
                continue
            # Past an entrance and before an exit: where a graphic should be fully on screen.
            wanted = sorted({item.duration_frames // 3, item.duration_frames // 2, (2 * item.duration_frames) // 3})
            try:
                drawn = graphic_frames(item, profile, wanted)
            except Exception:  # noqa: BLE001 - a graphic that will not draw is the design checks' to report
                continue
            changed = []
            for n in wanted:
                at = item.start_frame + n
                shot = next((s for s in shots if s.start_frame <= at < s.start_frame + s.duration_frames), None)
                if shot is None:
                    continue
                with Image.open(footage_at(shot, at - shot.start_frame)) as image:
                    under = image.convert("RGBA").resize((360, round(360 * timeline.height / timeline.width)))
                with Image.open(drawn[n]) as image:
                    page = image.convert("RGBA")
                dx, dy = (0, 0) if profile.get("stills") else (profile.get("x") or 0, profile.get("y") or 0)
                over = Image.new("RGBA", under.size, (0, 0, 0, 0))
                over.paste(page.resize(under.size), (round(dx * under.width), round(dy * under.height)))
                shown = Image.alpha_composite(under, over)
                diff = ImageChops.difference(shown.convert("RGB"), under.convert("RGB")).convert("L")
                hits = sum(diff.point(lambda v: 255 if v > 40 else 0).histogram()[255:])
                changed.append(hits / (under.width * under.height))
            if not changed:
                continue
            kind = graphic_kind(profile, item.text)
            result[item.item_id] = {
                "name": item.text,
                "kind": kind,
                "start_seconds": round(item.start_frame / fps, 2),
                "changed_ratio": round(max(changed), 4),
                "faint": max(changed) < bar.get(kind, bar_for_rest),
            }
    return result


def timeline_findings(
    timeline, standard: dict | None, intent: dict, plan: dict | None, seen: dict[str, dict] | None = None
) -> list[dict]:
    """What the cut itself shows against the Skill's standards: length, opening, ending, gaps, long shots.

    seen is graphic_visibility's result when the film has been looked at; graphics found faint do not count
    as moments, and each place they leave empty names them so the fix starts there."""
    if not standard:
        return []
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    film = timeline.duration_frames / fps
    found = []
    bounds = duration_range(standard, intent)
    if bounds and not bounds[0] <= film <= bounds[1]:
        found.append(
            {
                "check": "duration",
                "seconds": round(film, 2),
                "range_seconds": list(bounds),
                "message": f"片長 {film:.1f} 秒，這支片的範圍是 {bounds[0]:g}–{bounds[1]:g} 秒。",
            }
        )
    seen = seen or {}
    faint = {k: v for k, v in seen.items() if v["faint"]}
    # Only a transition measured as visible gets the shorter floor: being short cannot fill a gap by itself.
    shown = frozenset(k for k, v in seen.items() if v.get("kind") == "transition" and not v["faint"])
    moments = designed_moments(timeline, standard, frozenset(faint), shown)

    def hidden_in(a, b):
        found_ = []
        for track in timeline.tracks:
            if not _is_graphic_track(track):
                continue
            for i in track.items:
                start, end = i.start_frame / fps, (i.start_frame + i.duration_frames) / fps
                if i.item_id in faint and start < b and end > a:
                    found_.append(
                        {"item_id": i.item_id, "name": i.text, "changed_ratio": faint[i.item_id]["changed_ratio"]}
                    )
        return found_

    def with_hidden(finding):
        hidden = hidden_in(*finding["range_seconds"])
        if not hidden:
            return finding
        names = "、".join(f"「{h['name']}」（只改變畫面 {h['changed_ratio']:.1%}）" for h in hidden)
        return {
            **finding,
            "faint_graphics": hidden,
            "message": finding["message"] + f"這段的 {names} 幾乎看不見，不算數。",
        }

    opening = float(standard.get("opening_seconds", 3))
    if not any(start < opening for start, _ in moments):
        found.append(
            {
                "check": "opening",
                "range_seconds": [0, opening],
                "message": f"前 {opening:g} 秒沒有設計過的畫面，觀眾看不出這支片在講什麼。",
            }
        )
    ending = float(standard.get("ending_seconds", 3))
    if not any(end > film - ending for _, end in moments):
        found.append(
            {
                "check": "ending",
                "range_seconds": [round(max(0.0, film - ending), 2), round(film, 2)],
                "message": f"最後 {ending:g} 秒沒有設計過的收尾畫面。",
            }
        )
    longest = float(standard.get("max_gap_seconds", 8))
    covered = 0.0
    for start, end in moments + [(film, film)]:
        if start - covered > longest:
            found.append(
                {
                    "check": "gap",
                    "range_seconds": [round(covered, 2), round(start, 2)],
                    "seconds": round(start - covered, 2),
                    "message": f"{covered:.1f}–{start:.1f} 秒有 {start - covered:.1f} 秒沒有設計過的視覺時刻。",
                }
            )
        covered = max(covered, end)
    found = [with_hidden(f) if f["check"] in {"opening", "ending", "gap"} else f for f in found]
    # A graphic that changes next to nothing on screen is broken wherever it sits: fix it or remove it.
    # Listed even when a gap already names it, because cleaning these up is outside the three fixes.
    nothing = float(_floor(standard).get("invisible_ratio", 0))
    for item_id, info in seen.items():
        if info["changed_ratio"] >= nothing:
            continue
        found.append(
            {
                "check": "invisible",
                "item_id": item_id,
                "range_seconds": [info["start_seconds"], info["start_seconds"]],
                "message": f"{info['start_seconds']:.1f} 秒的「{info['name']}」幾乎沒有改變畫面"
                f"（{info['changed_ratio']:.1%}），觀眾看不到；修到看得見，做不到就刪掉。",
            }
        )
    limit = float(standard.get("max_shot_seconds", 6))
    speech = [
        (i.start_frame / fps, (i.start_frame + i.duration_frames) / fps)
        for t in timeline.tracks
        if t.track_id == "agent-subtitles"
        for i in t.items
    ]
    for track in timeline.tracks:
        if track.track_id != "video-main":
            continue
        for item in track.items:
            start, end = item.start_frame / fps, (item.start_frame + item.duration_frames) / fps
            if end - start > limit and not any(a < end and b > start for a, b in speech):
                found.append(
                    {
                        "check": "long_shot",
                        "item_id": item.item_id,
                        "range_seconds": [round(start, 2), round(end, 2)],
                        "seconds": round(end - start, 2),
                        "message": f"{start:.1f} 秒的鏡頭停了 {end - start:.1f} 秒，沒有對話也沒有設計過的變化。",
                    }
                )
    return _with_declared(found, plan)


def render_findings(path: Path, standard: dict | None, film_seconds: float, plan: dict | None) -> list[dict]:
    """What only the rendered film shows: stretches of black, and an ending that sinks into the dark."""
    if not standard:
        return []
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None or not path.is_file():
        return []
    shortest = float(standard.get("black_min_seconds", 0.3))
    run = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-an",
            "-vf",
            f"blackdetect=d={shortest}:pix_th=0.10,fps=4,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    log = run.stdout + run.stderr
    found = []
    for start, end in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log):
        start, end = float(start), float(end)
        found.append(
            {
                "check": "black",
                "range_seconds": [round(start, 2), round(end, 2)],
                "seconds": round(end - start, 2),
                "message": f"{start:.1f}–{end:.1f} 秒是黑畫面。",
            }
        )
    brightness = [float(v) for v in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", log)]
    ending = float(standard.get("ending_seconds", 3))
    tail = brightness[-max(1, int(ending * 4)) :]
    if brightness and tail:
        middle = sorted(brightness)[len(brightness) // 2]
        ratio = (sum(tail) / len(tail)) / middle if middle else 1.0
        if ratio < float(standard.get("dark_ending_ratio", 0.5)):
            found.append(
                {
                    "check": "ending",
                    "range_seconds": [round(max(0.0, film_seconds - ending), 2), round(film_seconds, 2)],
                    "brightness_ratio": round(ratio, 2),
                    "message": f"結尾暗到全片中間亮度的 {ratio:.0%}，收尾沉進黑暗裡，不像落點。",
                }
            )
    floor = (standard.get("loudness") or {}).get("min_lufs")
    if floor is not None:
        from .program_audio import integrated_loudness

        measured = integrated_loudness(path)
        # Rendering already lifts a quiet film; what is still under the floor is what the lift could not reach.
        if measured is not None and measured < float(floor):
            found.append(
                {
                    "check": "loudness",
                    "range_seconds": [0, round(film_seconds, 2)],
                    "loudness_lufs": measured,
                    "min_lufs": float(floor),
                    "message": f"整支片的響度是 {measured:.1f} LUFS，低於下限 {float(floor):g} LUFS，觀眾要把音量轉大才聽得清楚。",
                }
            )
    return _with_declared(found, plan)


def _spoken(text: str) -> str:
    """Words only: case, width, spacing and punctuation do not make two captions different."""
    return "".join(c.casefold() for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c)[0] not in "PZC")


def _merged(spans, slack=0.0):
    out: list[list[float]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if out and start <= out[-1][1] + slack:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


# Uncaptioned pieces of speech closer than this, with no caption between them, are one stretch to a viewer.
_SPEECH_PAUSE_SECONDS = 1.5
# Muted shots of the same footage this close in the footage hold one stretch of what was said.
_SENTENCE_SLACK_SECONDS = 0.3


def caption_findings(
    captions: list[dict], speech: list[tuple[float, float]], standard: dict | None, *, required: bool
) -> list[dict]:
    """Speech the viewer hears with no caption on screen, and caption lines that come back.

    captions: {start, end, shown, spoken, source} per caption on screen, where shown is the line a viewer reads
    and spoken the words it stands for. speech: (start, end) seconds where a kept shot's sound has speech.
    A stretch of speech longer than max_uncaptioned_speech_seconds with no caption counts when the film must
    be captioned. A line counts as repeated when it is shown for different words, or when the same words of
    the same footage are captioned at two places."""
    if not standard:
        return []
    found = []
    shown_spans = _merged([(c["start"], c["end"]) for c in captions])
    limit = standard.get("max_uncaptioned_speech_seconds")
    if required and limit is not None and speech:
        pieces = []
        for start, end in _merged(speech):
            cursor = start
            for a, b in shown_spans:
                if b <= cursor or a >= end:
                    continue
                if a > cursor:
                    pieces.append([cursor, a])
                cursor = max(cursor, b)
            if cursor < end:
                pieces.append([cursor, end])
        stretches: list[list[float]] = []
        for start, end in pieces:
            between = stretches and any(a < start and b > stretches[-1][1] for a, b in shown_spans)
            if stretches and start - stretches[-1][1] < _SPEECH_PAUSE_SECONDS and not between:
                stretches[-1][1] = end
            else:
                stretches.append([start, end])
        for start, end in stretches:
            if end - start > float(limit):
                found.append(
                    {
                        "check": "uncaptioned_speech",
                        "range_seconds": [round(start, 2), round(end, 2)],
                        "seconds": round(end - start, 2),
                        "message": f"{start:.1f}–{end:.1f} 秒有人在講話，連續 {end - start:.1f} 秒沒有字幕。",
                    }
                )
    by_line: dict[str, list[dict]] = {}
    by_words: dict[tuple, list[dict]] = {}
    for caption in sorted(captions, key=lambda c: c["start"]):
        line = _spoken(caption["shown"])
        if line:
            by_line.setdefault(line, []).append(caption)
        if caption.get("source") is not None and _spoken(caption["spoken"]):
            by_words.setdefault((caption["source"], _spoken(caption["spoken"])), []).append(caption)
    repeats = [
        group for group in by_line.values() if len(group) > 1 and len({_spoken(c["spoken"]) for c in group}) > 1
    ] + [group for group in by_words.values() if len(group) > 1]
    if repeats:
        repeats.sort(key=lambda g: g[0]["start"])
        extra = sum(len(g) - 1 for g in repeats)
        named = "；".join(
            f"「{g[0]['shown'].strip()}」在 " + "、".join(f"{c['start']:.1f}" for c in g) + " 秒" for g in repeats[:3]
        )
        found.append(
            {
                "check": "caption_repeat",
                "range_seconds": [round(repeats[0][0]["start"], 2), round(repeats[0][-1]["end"], 2)],
                "places": [[round(c["start"], 2) for c in g] for g in repeats],
                "seconds": round(sum(c["end"] - c["start"] for g in repeats for c in g[1:]), 2),
                "message": f"同一句字幕重複出現 {extra} 次：{named}。每句字幕只對應它那一段話。",
            }
        )
    swapped = [c for c in captions if c.get("given") is not None and _spoken(c["shown"]) != _spoken(c["given"])]
    if swapped:
        found.append(
            {
                "check": "caption_swapped",
                "range_seconds": [round(swapped[0]["start"], 2), round(swapped[0]["end"], 2)],
                "places": [round(c["start"], 2) for c in swapped],
                "seconds": round(sum(c["end"] - c["start"] for c in swapped), 2),
                "message": f"{len(swapped)} 句字幕顯示的不是 Clipen 放進去的字（例如 {swapped[0]['start']:.1f} 秒"
                f"應該是「{swapped[0]['given'].strip()}」，畫面上是「{swapped[0]['shown'].strip()}」）。"
                "字幕設計改成顯示給它的字；要翻譯就在 replace_subtitles 給 translation。",
            }
        )
    return found


def muted_speech_findings(spans: list[tuple[float, float]], standard: dict | None) -> list[dict]:
    """Whole sentences muted for longer than max_muted_speech_seconds in all.

    spans: (start, end) film seconds of whole sentences in muted shots (muted_speech). A film may mute speech
    on purpose (the person asked for music only): the story plan then declares muted_speech with its reason."""
    limit = (standard or {}).get("max_muted_speech_seconds")
    merged = _merged(spans)
    total = sum(end - start for start, end in merged)
    if limit is None or total <= float(limit):
        return []
    start, end = merged[0][0], merged[-1][1]
    return [
        {
            "check": "muted_speech",
            "range_seconds": [round(start, 2), round(end, 2)],
            "seconds": round(total, 2),
            "message": f"{start:.1f}–{end:.1f} 秒之間，有 {total:.1f} 秒是完整的一句句人話，鏡頭原音卻設成靜音。"
            "講的內容和畫面相符就把原音打開、補字幕，配樂讓開；真的要靜音（使用者要只放配樂、背景歌、聽不清楚）"
            "就在 deviations 寫 muted_speech 和理由。",
        }
    ]


def muted_speech_notice(checks: dict) -> str | None:
    """The line shown beside a delivered film whose cut still mutes whole sentences, open or declared."""
    from clipen.i18n import tr

    found = [f for f in (*checks.get("findings", ()), *checks.get("declared", ())) if f["check"] == "muted_speech"]
    if not found:
        return None
    finding = found[0]
    start, end = finding["range_seconds"]
    reason = (finding.get("declared") or "").strip()
    return tr(
        f"這一版有 {finding['seconds']:.0f} 秒有人講話的原音被靜音，那裡只聽得到配樂（{start:.0f}–{end:.0f} 秒之間）。"
        + (f"AI 的理由：{reason}。" if reason else "")
        + "想聽到原聲，可以在那幾個鏡頭記一筆「要修改」的注記，寫「這裡保留原聲」，AI 下次修改時就會打開。",
        f"In this version, {finding['seconds']:.0f} seconds of people speaking are muted, so only the music plays"
        f" there (between {start:.0f} and {end:.0f} s). "
        + (f"The AI's reason: {reason}. " if reason else "")
        + "To hear what they say, leave a Change note on those shots saying \"keep the original sound here\", and the AI turns it back on in the next revision.",
    )


def _with_declared(found, plan):
    reasons = declared(plan)
    return [{**f, "declared": reasons[f["check"]]} if f["check"] in reasons else f for f in found]


def summary(findings: list[dict], standard: dict | None) -> dict:
    """Findings in the order to fix them; the first few are what the final turn fixes.

    Invisible graphics are cleanup rather than one of the few fixes: every one is listed ahead of the
    three, since each is fixed or removed without asking."""
    open_ = sorted(
        (f for f in findings if "declared" not in f), key=lambda f: (_ORDER.index(f["check"]), -f.get("seconds", 0))
    )
    cleanup = [f for f in open_ if f["check"] == "invisible"]
    fixes = [f for f in open_ if f["check"] != "invisible" and f["check"] not in _RECORDED_ONLY]
    return {
        "standards": standard,
        "findings": open_,
        "declared": [f for f in findings if "declared" in f],
        "fix_first": cleanup + fixes[:FIX_AT_MOST],
        "note": "Measured only. Fix fix_first in order, looking only at those ranges; list what you leave in not_done.",
    }


def film_check_summary(tools) -> dict | None:
    """Every finding for the current revision of a new film, or None when the Skill declares no standards."""
    session = tools._session_value()
    standard = standards(tools._skill_value())
    if standard is None:
        return None
    timeline = tools._timeline()
    path = tools._workdir("analysis") / "story-plan.json"
    plan = json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else None
    intent = session["intent"]
    film = timeline.duration_frames * timeline.frame_rate.denominator / timeline.frame_rate.numerator
    rendered = _current_render(tools)
    # Looking at the graphics costs a draw of each; it waits for the render the final turn makes anyway.
    seen = _cached_visibility(tools, timeline, standard) if rendered is not None else None
    findings = timeline_findings(timeline, standard, intent, plan, seen)
    if rendered is not None:
        findings += _cached_render_findings(tools, rendered, standard, film, plan)
    if tools.repository.new_film_stage(tools.project_id, tools.run_id) in {"screen", "cut"}:
        # The graphics come in later turns: while cutting, only length and held shots are the cut's to fix.
        findings = [f for f in findings if f["check"] in _CUT_CHECKS]
    else:
        from .production_requirements import required_deliveries

        findings += _with_declared(
            caption_findings(
                _captions_on_screen(tools, timeline),
                heard_speech(tools.repository.projects, tools.project_id, timeline),
                standard,
                required="captions" in required_deliveries(tools),
            )
            + muted_speech_findings(muted_speech(tools.repository.projects, tools.project_id, timeline), standard),
            plan,
        )
    result = summary(findings, standard)
    result["rendered"] = rendered is not None
    if seen:
        result["faint_graphics"] = [{"item_id": k, **v} for k, v in seen.items() if v["faint"]]
    return result


def heard_speech(projects, project_id, timeline) -> list[tuple[float, float]]:
    """(start, end) seconds of the film where a viewer hears someone speak.

    Two sources, since either can miss words the other caught: the words the cut's own transcription placed,
    and the speech the footage's screening heard, under every shot whose sound is kept. The screening hears
    whole phrases, so a phrase counts where the shot keeps it. A shot whose speed changes is left out: its
    sound no longer lines up with the footage's seconds."""
    from fractions import Fraction

    from .program_audio import dialogue_regions
    from .source_cards import read_speech

    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    spans = list(dialogue_regions(projects, project_id, timeline))
    for track in timeline.tracks:
        if track.kind is not TrackKind.VIDEO:
            continue
        for item in track.items:
            if not isinstance(item, MediaClip) or any(
                (e.effect_id == "audio.source" and e.parameters.get("mode") == "mute")
                or e.effect_id == "video.speed_ramp"
                for e in item.effects
            ):
                continue
            span = item.source.span
            unit = Fraction(span.time_base.numerator, span.time_base.denominator)
            left, right = float(int(span.start_pts) * unit), float(int(span.end_pts) * unit)
            at = item.start_frame / fps
            for start, end, _text, _unsure in (
                read_speech(projects, project_id, span.version_id, span.stream_index) or ()
            ):
                if start < right and end > left:
                    spans.append((max(start, left) - left + at, min(end, right) - left + at))
    return [(a, b) for a, b in _merged(spans)]


def muted_speech(projects, project_id, timeline) -> list[tuple[float, float]]:
    """(start, end) film seconds of whole sentences the footage's screening heard in shots whose sound the cut
    muted. A sentence counts only when the muted shots of that footage hold all of it, across shot boundaries
    too: half a sentence in a fast montage is not something a viewer would have followed."""
    from fractions import Fraction

    from .source_cards import read_speech

    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    by_source: dict[tuple, list[tuple[float, float, float]]] = {}
    for track in timeline.tracks:
        if track.kind is not TrackKind.VIDEO:
            continue
        for item in track.items:
            if not isinstance(item, MediaClip) or not any(
                e.effect_id == "audio.source" and e.parameters.get("mode") == "mute" for e in item.effects
            ):
                continue
            if any(e.effect_id == "video.speed_ramp" for e in item.effects):
                continue
            span = item.source.span
            unit = Fraction(span.time_base.numerator, span.time_base.denominator)
            left, right = float(int(span.start_pts) * unit), float(int(span.end_pts) * unit)
            by_source.setdefault((span.version_id, span.stream_index), []).append((left, right, item.start_frame / fps))
    spans = []
    for (version_id, stream_index), shots in by_source.items():
        covered = _merged([(left, right) for left, right, _ in shots], _SENTENCE_SLACK_SECONDS)
        for start, end, _text, unsure in read_speech(projects, project_id, version_id, stream_index) or ():
            if unsure or not any(a <= start and end <= b for a, b in covered):
                continue
            for left, right, at in shots:
                if start < right and end > left:
                    spans.append((max(start, left) - left + at, min(end, right) - left + at))
    return spans


def _captions_on_screen(tools, timeline) -> list[dict]:
    """Every caption with the line its design actually shows, as caption_findings takes them.

    A design draws the words Clipen gives it, but a page can show other text instead; what the last render
    read off the page is what the viewer saw. Captions not yet drawn count with their own words."""
    from clipen.domain import TextClip
    from clipen.rendering.custom_components import caption_shown

    from .production_media import load_text_styles
    from .program_subtitles import spoken_text

    styles = load_text_styles(tools.repository.projects, tools.project_id)
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    found = []
    for track in timeline.tracks:
        for item in track.items:
            if not isinstance(item, TextClip):
                continue
            profile = styles.get(item.style_id, {})
            if track.track_id != "agent-subtitles" and profile.get("kind") != "program_subtitle":
                continue
            design = styles.get(profile.get("design") or "")
            shown = caption_shown(timeline, item, design, profile) if design else None
            source = profile.get("source")
            found.append(
                {
                    "start": item.start_frame / fps,
                    "end": (item.start_frame + item.duration_frames) / fps,
                    "shown": shown or item.text,
                    "given": item.text,
                    "spoken": spoken_text(item, profile),
                    "source": json.dumps(source, sort_keys=True) if source else None,
                }
            )
    return found


def _cached_visibility(tools, timeline, standard):
    """graphic_visibility for the current revision, kept so asking again costs nothing."""
    from .production_media import atomic_json

    revision = tools.repository.current_revision(tools.project_id, tools.run_id).revision_id
    cache = tools._workdir("analysis") / f"film-visibility-{revision}.json"
    if cache.is_file() and not cache.is_symlink():
        return json.loads(cache.read_text())
    seen = _measured(tools, timeline, standard)
    atomic_json(cache, seen)
    return seen


def visibility_of(tools, item) -> dict | None:
    """One graphic measured as delivery will measure it, so its maker can tell from the sheet whether it
    counts without rendering the film; None when the Skill sets no visibility floor or it cannot be drawn."""
    from dataclasses import replace

    standard = standards(tools._skill_value())
    floor = _floor(standard)
    if not floor.get("min_changed_ratio"):
        return None
    timeline = tools._timeline()
    alone = replace(
        timeline,
        tracks=tuple(
            replace(t, items=tuple(i for i in t.items if i.item_id == item.item_id)) if _is_graphic_track(t) else t
            for t in timeline.tracks
        ),
    )
    try:
        seen = _measured(tools, alone, standard).get(item.item_id)
    except Exception:  # noqa: BLE001 - the measurement is advice; the graphic is saved either way
        return None
    if seen is None:
        return None
    least = float(floor["min_changed_ratio"])
    needed = least if seen["kind"] == "text" else float(floor.get("min_effect_changed_ratio", least))
    return {
        "kind": seen["kind"],
        "changed_share": seen["changed_ratio"],
        "needs": needed,
        "counts": not seen["faint"],
        "note": (
            f"這個{_KIND_WORDS[seen['kind']]}改變了畫面的 {seen['changed_ratio']:.1%}，"
            + (
                "交片時算看得見。"
                if not seen["faint"]
                else f"交片時要 {needed:.0%} 以上才算看得見：現在不算數，加強它，或換一種做法。"
            )
        ),
    }


_KIND_WORDS = {"transition": "轉場", "text": "文字", "picture": "圖像", "effect": "特效"}


def _measured(tools, timeline, standard):
    import threading

    from clipen.media.preview import MediaPreviewRepository
    from clipen.rendering import custom_components

    from .production_media import load_text_styles, restore_missing_stills, still_frame

    media = getattr(tools, "media", None) or MediaPreviewRepository(tools.repository.projects)
    cancel = getattr(tools, "_cancel_event", None)
    cancel = cancel() if cancel else threading.Event()
    styles = load_text_styles(tools.repository.projects, tools.project_id)
    restore_missing_stills(
        tools.repository.projects,
        tools.project_id,
        styles,
        style_ids={i.style_id for t in timeline.tracks for i in t.items if getattr(i, "style_id", None)},
        media=media,
        cancel=cancel,
        data_root=getattr(tools, "local_data_root", None),
    )
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        return graphic_visibility(
            timeline,
            styles,
            lambda shot, offset: folder
            / still_frame(media, tools.project_id, shot, timeline, offset, cancel, folder=folder),
            lambda item, profile, wanted: custom_components.frames(timeline, item, profile, wanted),
            standard,
        )


def _current_render(tools):
    from clipen.rendering import PreviewRenderRepository

    from .production_preview import render_recipe_id

    revision = tools.repository.current_revision(tools.project_id, tools.run_id).revision_id
    store = PreviewRenderRepository(tools.repository.projects)
    with tools.repository.projects.connect(tools.project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' ORDER BY sequence DESC",
            (tools.run_id,),
        ).fetchall()
    for row in rows:
        entry = json.loads(row["payload_json"])
        if entry["revision_id"] != revision or entry.get("recipe_id") != render_recipe_id():
            continue
        saved = store.get(tools.project_id, entry["render_id"])
        if saved["state"] == "succeeded":
            return entry["render_id"], store.output_path(tools.project_id, entry["render_id"], prepare=False)
    return None


def _cached_render_findings(tools, rendered, standard, film, plan):
    render_id, path = rendered
    cache = tools._workdir("analysis") / f"film-checks-{render_id}.json"
    if cache.is_file() and not cache.is_symlink():
        raw = json.loads(cache.read_text())
    else:
        raw = [{k: v for k, v in f.items() if k != "declared"} for f in render_findings(path, standard, film, None)]
        from .production_media import atomic_json

        atomic_json(cache, raw)
    return _with_declared(raw, plan)
