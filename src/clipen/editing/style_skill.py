"""A film's own editing style, written as a template package a later film can be made with.

It says two things apart. What the person wants: what they like, what they took out or never want
again, and what they asked to change or changed themselves, along with what earlier films already
taught. And what this film happened to look like: its pacing, colour, sound, captions and graphics,
as background and never as amounts to reach. Nothing is sent to an AI; it is rewritten whenever a version
is finished, kept with the project, and copied beside the exported film so the
person can add it to their templates.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import statistics
import tempfile
from datetime import datetime
from pathlib import Path

from clipen.domain import MediaClip, TextClip, TrackKind
from clipen.i18n import speaking, tr
from clipen.projects import ProjectError

FOLDER = "style-skill"
_STATE = ".revision"
# Designs kept as references; a page can be large, so only a few and only modest ones.
_MAX_DESIGNS = 6
_MAX_DESIGN_BYTES = 120 * 1024
_MAX_TASTE = 20
_NOTES = "style-notes.json"
NOTE_KEYS = ("likes", "avoid")
_MAX_SECTIONS = 12


def _seconds(frames, timeline):
    return frames * timeline.frame_rate.denominator / timeline.frame_rate.numerator


def _clock(seconds):
    return tr(f"{seconds:.1f} 秒", f"{seconds:.1f} s")


def _line(text, limit=300):
    return " ".join(str(text or "").split())[:limit]


def _events(repository, project_id, run_id, kind):
    with repository.projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type=? ORDER BY sequence",
            (run_id, kind),
        ).fetchall()
    return [json.loads(row["payload_json"]) for row in rows]


def _notes_path(repository, project_id):
    return repository.projects.root / project_id / _NOTES


def saved_notes(repository, project_id) -> dict[str, str]:
    """What the person wrote about their own style when saving it: references they like, and what to avoid."""
    path = _notes_path(repository, project_id)
    try:
        if path.is_symlink() or path.stat().st_size > 16000:
            return dict.fromkeys(NOTE_KEYS, "")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict.fromkeys(NOTE_KEYS, "")
    return {key: str(value.get(key) or "") if isinstance(value, dict) else "" for key in NOTE_KEYS}


def save_notes(repository, project_id, notes) -> None:
    from .agent_models import bounded_text
    from .production_media import atomic_json

    names = {"likes": "喜歡的參考", "avoid": "不想要的"}
    kept = {}
    for key in NOTE_KEYS:
        value = notes.get(key)
        if value is None or isinstance(value, str) and not value.strip():
            kept[key] = ""
        else:
            kept[key] = bounded_text(value, names[key], 1000)
    atomic_json(_notes_path(repository, project_id), kept)


def _own_lines(text):
    return [line for line in (_line(part.lstrip("-•* ")) for part in text.splitlines()) if line]


def _headings():
    """The three lists of the person's taste, as written; a later film's style finds them again by these."""
    return {
        "likes": tr("### 喜歡", "### Likes"),
        "avoid": tr("### 不要", "### Does not want"),
        "changed": tr("### 改過的地方", "### Changed"),
    }


def _taught(skill):
    """The taste an earlier film's style Skill already held, when this film was made with one."""
    found = {"likes": [], "avoid": [], "changed": []}
    names = {}
    for language in ("zh-TW", "en"):
        with speaking(language):
            names.update({heading: key for key, heading in _headings().items()})
    for text in (skill.get("resources") or {}).values():
        if not isinstance(text, str) or not any(f"\n{heading}\n" in text for heading in names):
            continue
        current = None
        for line in text.splitlines():
            if line.startswith("#"):
                current = names.get(line.strip())
            elif current and line.startswith("- "):
                found[current].append(line[2:].strip())
    return found


def _by_hand(repository, project_id, run_id, styles):
    """What the person changed themselves, and what they went back on, in the words History uses."""
    from .versions import versions

    with repository.projects.connect(project_id) as db:
        history = versions(db, run_id, repository.get(project_id, run_id).provider, styles)
    history.reverse()  # Oldest first.
    changed, undone = [], []
    for before, entry in zip([None, *history], history):
        if entry["kind"] == "manual" and entry.get("changes"):
            removal = entry["changes"].startswith(tr("刪除", "Removed"))
            (undone if removal else changed).append(tr(f"自己動手：{entry['changes']}", f"By hand: {entry['changes']}"))
        if entry["kind"] == "restore" and before and before["kind"].startswith("ai_") and before.get("changes"):
            undone.append(tr(f"看過又退回：{before['changes']}", f"Seen and undone: {before['changes']}"))
    return changed, undone


def _taste(repository, project_id, run_id, skill, styles):
    """What this person likes, does not want and changed: this film's first, then what earlier films taught."""
    own = saved_notes(repository, project_id)
    likes, avoid, changed = _own_lines(own["likes"]), _own_lines(own["avoid"]), []
    for reply in repository.person_replies(project_id, run_id):
        if reply.get("change"):
            changed.append(_line(reply["change"]))
        elif reply.get("answer"):
            question = _line(reply.get("question"), 120)
            answer = _line(reply["answer"], 200)
            changed.append(tr(f"問「{question}」，回答：{answer}", f"Asked “{question}”, answered: {answer}"))
    for request in _events(repository, project_id, run_id, "refinement_requested"):
        if _line(request.get("instruction")):
            changed.append(_line(request["instruction"]))
        for note in (request.get("references") or {}).get("items", []):
            said, on = _line(note.get("note")), _line(note.get("element_text"), 40)
            where = tr(f"（「{on}」）", f" (“{on}”)") if on else ""
            if note.get("kind") == "remove":
                if said or on:
                    avoid.append((said or tr("拿掉這個", "take this out")) + where)
            elif note.get("kind") in ("keep", "highlight"):
                if said or on:
                    likes.append((said or tr("這樣就好", "fine as it is")) + where)
            elif note.get("kind") != "location" and said:
                changed.append(said + where)
    hand, undone = _by_hand(repository, project_id, run_id, styles)
    taste = {"likes": likes, "avoid": avoid + undone, "changed": changed + hand}
    taught = _taught(skill)
    # The newest words win a place first; a list holds only what a reader will take in.
    return {
        key: list(dict.fromkeys([*reversed(lines[-_MAX_TASTE:]), *taught[key]]))[:_MAX_TASTE]
        for key, lines in taste.items()
    }


def _pacing(timeline, video):
    lengths = [_seconds(item.duration_frames, timeline) for item in video]
    lines = [
        tr(
            f"- 片長約 {_clock(_seconds(timeline.duration_frames, timeline))}，畫面 {timeline.width}×{timeline.height}。",
            f"- About {_clock(_seconds(timeline.duration_frames, timeline))} long, {timeline.width}×{timeline.height}.",
        ),
    ]
    if lengths:
        average, median = _clock(statistics.mean(lengths)), _clock(statistics.median(lengths))
        shortest, longest = _clock(min(lengths)), _clock(max(lengths))
        lines.append(
            tr(
                f"- {len(lengths)} 個鏡頭：平均 {average}、中位數 {median}，最短 {shortest}、最長 {longest}。",
                f"- {len(lengths)} shots: average {average}, median {median}, shortest {shortest}, longest {longest}.",
            )
        )
        quick = sum(1 for value in lengths if value < 2)
        if quick:
            lines.append(
                tr(f"- {quick} 個鏡頭短於 2 秒，用來加快節奏。", f"- {quick} shots under 2 s keep the pace up.")
            )
    effects = [e for item in video for e in item.effects]
    transitions = [
        e.parameters
        for e in effects
        if e.effect_id == "video.transition" and e.parameters.get("kind", "none") != "none"
    ]
    cuts = max(0, len(video) - 1)
    joined = sum(1 for e in effects if e.effect_id == "video.join")
    if joined:
        lines.append(
            tr(
                f"- {cuts} 個剪接點裡 {joined} 個用鏡頭動作或光把前後兩顆接在一起。",
                f"- {joined} of {cuts} cuts are carried over with movement or light.",
            )
        )
    if transitions:
        kinds = {
            "dip_black": tr("黑場", "dip to black"),
            "dip_white": tr("白場", "dip to white"),
            "dissolve": tr("溶接", "dissolve"),
        }
        used = {}
        for p in transitions:
            used.setdefault(kinds.get(p["kind"], p["kind"]), []).append(p.get("duration_frames", 0))
        described = tr("、", ", ").join(
            tr(
                f"{name} {len(d)} 次（約 {_clock(_seconds(statistics.mean(d), timeline))}）",
                f"{name} {len(d)} times (about {_clock(_seconds(statistics.mean(d), timeline))})",
            )
            for name, d in used.items()
        )
        lines.append(
            tr(
                f"- {cuts} 個剪接點裡 {cuts - len(transitions)} 個直接切；轉場用{described}。",
                f"- {cuts - len(transitions)} of {cuts} cuts are straight cuts; transitions: {described}.",
            )
        )
    elif cuts and not joined:
        lines.append(
            tr(f"- {cuts} 個剪接點都是直接切，不用轉場。", f"- All {cuts} cuts are straight cuts, no transitions.")
        )
    named = {
        "video.speed_ramp": tr("變速", "speed ramp"),
        "video.speed": tr("快慢動作", "speed change"),
        "video.motion": tr("鏡頭移動", "camera move"),
        "video.camera": tr("後製鏡頭運動", "camera move added afterwards"),
        "video.look": tr("單顆鏡頭的光和質感", "light and texture on one shot"),
        "video.punch_in": tr("放大強調（punch-in）", "punch-in"),
        "video.slow_push": tr("慢推", "slow push"),
        "video.fade": tr("淡入淡出", "fade"),
        "video.reframe": tr("重新構圖", "reframe"),
    }
    counted = [(label, sum(1 for e in effects if e.effect_id == key)) for key, label in named.items()]
    counted = [tr(f"{label} {count} 次", f"{label} {count} times") for label, count in counted if count]
    if counted:
        lines.append(tr(f"- 畫面效果：{'、'.join(counted)}。", f"- Effects: {', '.join(counted)}."))
    return lines


def _colour(video):
    grades = [e.parameters for item in video for e in item.effects if e.effect_id == "video.grade"]
    if not grades:
        return [tr("- 保留原始色彩，不另外調色。", "- Original colour, no grade.")]
    names = {
        "contrast": tr("對比", "contrast"),
        "saturation": tr("飽和", "saturation"),
        "brightness": tr("亮度", "brightness"),
        "gamma": "Gamma",
        "white_warm": tr("白平衡冷暖", "white balance warmth"),
        "white_green": tr("白平衡偏綠", "white balance green"),
        "temperature": tr("色溫", "temperature"),
        "tint": tr("色調", "tint"),
        "shadows": tr("暗部", "shadows"),
        "highlights": tr("亮部", "highlights"),
        "vignette": tr("暗角", "vignette"),
        "grain": tr("顆粒", "grain"),
    }
    values = []
    for key, label in names.items():
        found = [g[key] for g in grades if isinstance(g.get(key), (int, float))]
        if found:
            values.append(
                f"{label} {statistics.mean(found):+.2f}"
                if key not in {"contrast", "saturation", "gamma"}
                else f"{label} {statistics.mean(found):.2f}"
            )
    return [
        tr(
            f"- {len(grades)} 個鏡頭有調色，平均設定：{'、'.join(values)}。",
            f"- {len(grades)} shots are graded; average settings: {', '.join(values)}.",
        )
    ]


def _sound(video):
    muted = sum(
        1
        for item in video
        for e in item.effects
        if e.effect_id == "audio.source" and e.parameters.get("mode") == "mute"
    )
    layers = [
        layer
        for item in video
        for e in item.effects
        if e.effect_id == "audio.layers"
        for layer in e.parameters["layers"]
    ]
    lines = []
    if layers:
        ducked = sum(1 for layer in layers if layer.get("duck"))
        gains = [layer["gain_db"] for layer in layers if isinstance(layer.get("gain_db"), (int, float))]
        fades = [layer["fade_seconds"] for layer in layers if isinstance(layer.get("fade_seconds"), (int, float))]
        line = tr(f"- 疊了 {len(layers)} 段配樂或音效", f"- {len(layers)} music or sound layers")
        if gains:
            line += tr(
                f"，平均音量 {statistics.mean(gains):+.1f} dB", f", average level {statistics.mean(gains):+.1f} dB"
            )
        if fades:
            line += tr(
                f"、淡入淡出約 {statistics.mean(fades):.1f} 秒", f", fades of about {statistics.mean(fades):.1f} s"
            )
        lines.append(line + tr("。", "."))
        if ducked:
            lines.append(
                tr(
                    f"- {ducked} 段在有人說話時自動壓低，讓對白清楚。",
                    f"- {ducked} duck under speech so dialogue stays clear.",
                )
            )
    else:
        lines.append(tr("- 只用現場原音，不另外配樂。", "- Camera sound only, no music."))
    if muted:
        lines.append(tr(f"- {muted} 個鏡頭關掉原音，只留配樂。", f"- {muted} shots are muted and carried by music."))
    return lines


def _text(timeline, styles):
    items = [i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items if isinstance(i, TextClip)]
    captions = [i for i in items if styles.get(i.style_id, {}).get("kind") == "program_subtitle"]
    graphics = [i for i in items if styles.get(i.style_id, {}).get("kind") == "program_component"]
    lines, designs = [], []
    if captions:
        minutes = _seconds(timeline.duration_frames, timeline) / 60
        lengths = [len(i.text) for i in captions]
        per_minute, average = len(captions) / minutes, statistics.mean(lengths)
        lines.append(
            tr(
                f"- 字幕 {len(captions)} 句（每分鐘約 {per_minute:.0f} 句），每句平均 {average:.0f} 字。",
                f"- {len(captions)} captions (about {per_minute:.0f} a minute), {average:.0f} characters each on average.",
            )
        )
        kinds = {}
        for i in captions:
            delivery = styles[i.style_id].get("delivery", "dialogue")
            kinds[delivery] = kinds.get(delivery, 0) + 1
        if len(kinds) > 1:
            listed = tr("、", ", ").join(tr(f"{k} {v} 句", f"{k} {v}") for k, v in sorted(kinds.items()))
            lines.append(tr(f"- 字幕種類：{listed}。", f"- Caption kinds: {listed}."))
        design_id = next((styles[i.style_id].get("design") for i in captions if styles[i.style_id].get("design")), None)
        design = styles.get(design_id or "", {})
        if design.get("html"):
            designs.append((tr("字幕設計", "Caption design"), design["html"], design.get("look"), None))
            lines.append(
                tr(
                    "- 字幕用自訂設計，見 references/designs 裡的「字幕設計」。",
                    "- Captions use a custom design: see “Caption design” in references/designs.",
                )
            )
    else:
        lines.append(tr("- 不上字幕。", "- No captions."))
    if graphics:
        examples = dict.fromkeys(i.text for i in graphics[:8])
        lines.append(
            tr(
                f"- 畫面效果 {len(graphics)} 個，例如：{'、'.join(examples)}。",
                f"- {len(graphics)} graphics, for example: {', '.join(examples)}.",
            )
        )
        seen = set()
        for i in graphics:
            html = styles[i.style_id].get("html")
            if html and html not in seen:
                seen.add(html)
                designs.append((i.text, html, styles[i.style_id].get("look"), _seconds(i.duration_frames, timeline)))
            drawing = styles[i.style_id].get("drawing")
            if drawing and (code := _drawn(drawing)) not in seen:
                seen.add(code)
                designs.append((i.text, code, None, _seconds(i.duration_frames, timeline)))
    else:
        lines.append(tr("- 不加畫面效果。", "- No graphics."))
    return lines + _numbers(timeline, styles), designs


def _numbers(timeline, styles):
    """What was done after the cut, in the words of the tools that did it, so that a new film can start from the same
    numbers. What was found in this film's own footage says nothing to another one and stays out."""
    from clipen.post.ways import told

    said = lambda values, without=(): json.dumps(
        {
            k: told(v) if isinstance(v, list) and k not in ("behind", "only", "except") else v
            for k, v in values.items()
            if k not in without and v is not None
        },
        ensure_ascii=False,
    )
    rows = []
    video = [i for t in timeline.tracks if t.kind is TrackKind.VIDEO for i in t.items]
    for name, label in (
        ("video.film_look", tr("整支片的光和質感", "Light and texture of the whole film")),
        ("video.look", tr("單顆鏡頭的光和質感", "Light and texture of one shot")),
        ("video.camera", tr("鏡頭運動", "Camera")),
        ("video.join", tr("接鏡頭", "Join")),
    ):
        found = [
            said(e.parameters, ("of", "to", "hold", "depth_of", "only", "except"))
            for i in video
            for e in i.effects
            if e.effect_id == name
        ]
        rows += [f"- {label}：`{one}`" for one in list(dict.fromkeys(found))[: 1 if name == "video.film_look" else 6]]
    for t in timeline.tracks:
        for i in t.items:
            profile = styles.get(getattr(i, "style_id", ""), {})
            if profile.get("component_id") == "drawn":
                rows.append(
                    f"- {tr('畫的', 'Drawn')}「{profile.get('name')}」：`{said(profile['settings'], ('stick', 'behind', 'fill'))}`"
                )
    captions = next(
        (d["drawn"] for d in styles.values() if d.get("kind") == "caption_design" and d.get("drawn") is not None), None
    )
    if captions is not None and any(
        styles.get(getattr(i, "style_id", ""), {}).get("kind") == "program_subtitle"
        for t in timeline.tracks
        for i in t.items
    ):
        rows.append(f"- {tr('字幕的樣子', 'Captions')}：`{said(captions)}`")
    if not rows:
        return []
    return [
        tr(
            "- 後製工具用的數字在下面。照它的感覺重新調到新的鏡頭上，不要原樣搬：",
            "- The numbers of the tools used after the cut are below. Set them anew for the new shots; do not copy them as they are:",
        ),
        *dict.fromkeys(rows[:40]),
    ]


def _looks(designs):
    looks = {}
    for _, _, look, _ in designs:
        if look:
            looks[look["look_id"]] = look
    lines = []
    for look in looks.values():
        fonts = tr("、", ", ").join(
            tr(f"{f.get('label') or f['key']}：{f['family']}", f"{f.get('label') or f['key']}: {f['family']}")
            for f in look.get("fonts", [])
        )
        colours = tr("、", ", ").join(f"{c.get('label') or c['key']} {c['value']}" for c in look.get("colors", []))
        name = look.get("name", look["look_id"])
        lines.append(
            tr(f"- 「{name}」字型 {fonts}", f"- “{name}” fonts {fonts}")
            + (tr(f"；顏色 {colours}", f"; colours {colours}") if colours else "")
            + tr("。", ".")
        )
    return lines


def _parameters(html):
    """The words and colours the design marked as changeable, so a new film knows what to fill in."""
    texts = []
    for match in re.finditer(r"<[^>]*\bdata-clipen-text=\"([^\"]+)\"[^>]*>", html):
        label = re.search(r"\bdata-clipen-label=\"([^\"]+)\"", match.group(0))
        texts.append(f"`{match.group(1)}`" + (f"（{label.group(1)}）" if label else ""))
    colours = [
        f"`--clipen-{name}: {value.strip()}`" for name, value in re.findall(r"--clipen-([^:\s;]+)\s*:\s*([^;}]+)", html)
    ]
    return list(dict.fromkeys(texts)), list(dict.fromkeys(colours))


_DRAWN = "// piece.mjs"


def _drawn(drawing):
    """A drawing as one text: what it says, where its looks came from, and the two files that draw it."""
    words = [
        {k: w[k] for k in ("key", "label", "text", "font", "size", "x", "y", "color") if k in w}
        for w in drawing["words"]
    ]
    source = (drawing.get("from_footage") or {}).get("what", "")
    return "\n".join(
        (
            _DRAWN,
            f"// words: {json.dumps(words, ensure_ascii=False)}",
            f"// colors: {json.dumps(drawing.get('colors') or [], ensure_ascii=False)}",
            f"// from: {source}",
            *(f"// ---- {name}\n{text}" for name, text in sorted(drawing["files"].items())),
        )
    )


def _design_file(index, name, html, look, seconds):
    fence = "~~~~"
    body = [
        f"# {name}",
        "",
        tr(
            "這是原片為那一顆鏡頭做的設計。新影片可以延續它的字型、顏色和動的方式，"
            "但畫面不一樣，放在哪裡、怎麼和畫面接在一起、要不要有，都看新鏡頭重新決定。",
            "The design made for one shot of the original film. A new film may carry on its type, colour and way of "
            "moving, but its pictures differ: decide from the new shot where it goes, how it sits in the picture, "
            "and whether it is there at all.",
        ),
        "",
    ]
    drawn = html.startswith(_DRAWN)
    texts, colours = ([], []) if drawn else _parameters(html)
    if seconds is not None:
        body += [
            tr(f"- 原片中出現約 {_clock(seconds)}。", f"- Shown for about {_clock(seconds)} in the original film.")
        ]
    if texts:
        body += [tr(f"- 要換的文字：{'、'.join(texts)}。", f"- Words to replace: {', '.join(texts)}.")]
    if colours:
        body += [tr(f"- 可調整的顏色：{'、'.join(colours)}。", f"- Colours that can change: {', '.join(colours)}.")]
    if drawn:
        body += [
            tr(
                "- 這是照著原片的一個地方畫的，留下的是手法。新影片從它自己的毛片重新找靠著什麼、"
                "是什麼做的，再畫自己的，不要原樣放上。",
                "- Drawn from one place in the original film; what carries over is how it was done. In a "
                "new film, find in its own footage what the words lean on and are made of, and draw them anew.",
            ),
            "",
        ]
    elif seconds is not None or texts or colours:
        body += [
            tr(
                "- 合適時才重新畫一個符合新鏡頭的，留它的字型、顏色和動法，不要原樣搬。",
                "- Only when it fits, draw it anew for the new shot, keeping its type, colour and way of moving, never copied as it is.",
            ),
            "",
        ]
    if look:
        body += [tr("外觀：", "Look:"), "```json", json.dumps(look, ensure_ascii=False, indent=2), "```", ""]
    body += [f"{fence}{'js' if drawn else 'html'}", html, fence, ""]
    return f"references/designs/{index:02d}.md", "\n".join(body)


def _plan(repository, project_id, run_id):
    """The story plan the film was cut from, if the run kept a readable one."""
    path = repository.projects.root / project_id / "agent-production" / run_id / "analysis" / "story-plan.json"
    try:
        if path.is_symlink() or path.stat().st_size > 512000:
            return {}
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return plan if isinstance(plan, dict) else {}


def _structure(plan):
    lines = []
    if plan.get("genre"):
        lines += [tr("## 影片類型", "## Kind of video"), "", str(plan["genre"]).strip(), ""]
    if plan.get("style"):
        lines += [tr("## 整體風格", "## Overall style"), "", str(plan["style"]).strip(), ""]
    sections = [s for s in plan.get("sections", []) if isinstance(s, dict) and s.get("purpose")][:_MAX_SECTIONS]
    if sections:
        lines += [
            tr("## 段落結構", "## Structure"),
            "",
            tr(
                "原片這樣說故事。新影片可以延續這個說法；新素材沒有對應內容的段落就不要硬湊。",
                "How the original film told its story. A new film may tell its own this way; leave out a part its "
                "footage has nothing for.",
            ),
            "",
        ]
        for index, section in enumerate(sections, 1):
            treatment = str(section.get("treatment", "")).strip()
            lines.append(f"{index}. {str(section['purpose']).strip()}")
            if treatment:
                lines.append(tr(f"   - 處理方式：{treatment}", f"   - Treatment: {treatment}"))
        lines.append("")
    return lines


def _skill_id(project_id):
    return "style-" + hashlib.sha256(project_id.encode()).hexdigest()[:12]


def _language(repository, project_id, run_id):
    """The language the film was made in, which is the language its style is written in."""
    session = repository.production_session(project_id, run_id) or {}
    return session.get("intent", {}).get("language") or "zh-TW"


def _name(project):
    return tr(f"{project} 剪輯風格", f"{project} editing style")


def build(repository, project_id, run_id) -> tuple[str, dict[str, str]]:
    """The revision the style is read from, and the package files by path."""
    with speaking(_language(repository, project_id, run_id)):
        return _build(repository, project_id, run_id)


def _build(repository, project_id, run_id):
    from clipen.skills.catalog import RENAMED_SKILLS, builtin_skills, design_library

    from .production_media import load_text_styles

    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    project = repository.projects.get_project(project_id)
    session = repository.production_session(project_id, run_id) or {}
    intent, skill = session.get("intent", {}), session.get("skill", {})
    video = next((t for t in timeline.tracks if t.kind is TrackKind.VIDEO), None)
    video = [i for i in (video.items if video else ()) if isinstance(i, MediaClip)]
    styles = load_text_styles(repository.projects, project_id)
    text_lines, designs = _text(timeline, styles)
    designs = [d for d in designs if len(d[1].encode("utf-8")) <= _MAX_DESIGN_BYTES][:_MAX_DESIGNS]
    taste = _taste(repository, project_id, run_id, skill, styles)
    name = _name(project.name)[:64]
    today = datetime.now().strftime("%Y-%m-%d")

    body = [
        f"# {name}",
        "",
        tr(
            f"這份樣板由 Clipen 從作品「{project.name}」整理而來（{today}）。最重要的是「這個人的口味」：先照它剪。"
            "後面是原片剪完的樣子，讓你知道這個口味做出來像什麼；數字只是紀錄，不是要湊的量，"
            "內容、地點和人物都以新影片的素材為準。",
            f"Clipen wrote this template from “{project.name}” ({today}). What matters most is “This person's taste”: "
            "follow it first. The rest is how that film turned out, to show what the taste looks like in practice; its "
            "numbers are a record, not amounts to reach. Content, places and people come from the new footage.",
        ),
        "",
    ]
    if any(taste.values()):
        body += [
            tr("## 這個人的口味", "## This person's taste"),
            "",
            tr(
                "都是這個人看片時說的或自己改的。看出背後在意什麼，新影片一開始就照著剪；"
                "只和原片某一顆鏡頭有關的，不用照做。",
                "All said or changed by the person while watching. Work out what they care about and cut a new film that "
                "way from the start; skip what was only about one shot of that film.",
            ),
            "",
        ]
        for key, heading in _headings().items():
            if taste[key]:
                body += [heading, "", *(f"- {line}" for line in taste[key]), ""]
    if intent.get("brief"):
        body += [
            tr("## 原片的需求", "## What the original film asked for"),
            "",
            *(f"> {line}" for line in str(intent["brief"]).strip().splitlines()),
            "",
        ]
    body += _structure(_plan(repository, project_id, run_id))
    body += [tr("## 節奏與畫面", "## Pacing and picture"), "", *_pacing(timeline, video), ""]
    body += [tr("## 調色", "## Colour"), "", *_colour(video), ""]
    body += [tr("## 字幕與畫面效果", "## Captions and graphics"), "", *text_lines, *_looks(designs), ""]
    body += [tr("## 聲音", "## Sound"), "", *_sound(video), ""]
    if skill.get("name") and skill.get("skill_id") != "clipen-basic":
        body += [
            tr(
                f"原片以「{skill['name']}」樣板製作，這份樣板延續它的做法。",
                f"The original film was made with the “{skill['name']}” template; this one carries its approach on.",
            ),
            "",
        ]

    files = {}
    for index, (label, html, look, seconds) in enumerate(designs, 1):
        path, text = _design_file(index, label, html, look, seconds)
        files[path] = text

    description = tr(
        f"沿用「{project.name}」的剪輯風格：{len(video)} 個鏡頭的節奏、調色、字幕與畫面效果設計、配樂方式，"
        f"以及這個人喜歡、不要和改過的 {sum(map(len, taste.values()))} 件事。",
        f"Reuses the editing style of “{project.name}”: the pacing of its {len(video)} shots, colour, caption and "
        f"graphics design, music, and {sum(map(len, taste.values()))} things this person likes, does not want or changed.",
    )[:1024]
    files["SKILL.md"] = (
        "\n".join(["---", f"name: {name}", f"description: {description}", "---", "", *body]).rstrip() + "\n"
    )

    _, builtin = builtin_skills()
    design = design_library()
    binding = {"skill_id": _skill_id(project_id)}
    extends = next(
        (
            RENAMED_SKILLS.get(e["skill_id"], e["skill_id"])
            for e in skill.get("skill_chain", [])
            if e.get("source", "builtin") == "builtin" and RENAMED_SKILLS.get(e["skill_id"], e["skill_id"]) in builtin
        ),
        None,
    )
    if extends:
        binding["extends"] = extends
    for key, catalog in (("visual_style_id", "visual_styles"), ("font_style_id", "font_styles")):
        selected = skill.get("selected_" + key)
        if selected in design[catalog]:
            binding[key] = selected
    seconds = round(_seconds(timeline.duration_frames, timeline))
    if 30 <= seconds <= 1200:
        binding["default_duration_seconds"] = seconds
    from .speech_role import speech_role

    role = speech_role(repository.projects, project_id, run_id, skill)
    if role:
        binding["speech"] = role
    files["clipen.json"] = json.dumps(binding, ensure_ascii=False, indent=2) + "\n"
    return revision.revision_id, files


def _write(folder: Path, files: dict[str, str]) -> None:
    """Replace the folder with these files in one step, so a reader never sees half of it."""
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".style-", dir=folder.parent))
    try:
        for relative, text in files.items():
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        old = folder.with_name(f".{folder.name}.old")
        shutil.rmtree(old, ignore_errors=True)
        if folder.exists():
            os.replace(folder, old)
        os.replace(staging, folder)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def folder(repository, project_id) -> Path:
    return repository.projects.root / project_id / FOLDER


def refresh(repository, project_id, run_id) -> dict:
    """Rewrite the project's style for its current version, unless it already describes it."""
    revision = repository.current_revision(project_id, run_id).revision_id
    target = folder(repository, project_id)
    marker = target / _STATE
    written = hashlib.sha256(json.dumps(saved_notes(repository, project_id)).encode()).hexdigest()[:12]
    try:
        if marker.read_text(encoding="utf-8").split() == [revision, written]:
            return summary(repository, project_id)
    except OSError:
        pass
    revision, files = build(repository, project_id, run_id)
    _write(target, {**files, _STATE: f"{revision} {written}\n"})
    return summary(repository, project_id)


def summary(repository, project_id) -> dict:
    from clipen.skills.package import parse_frontmatter

    target = folder(repository, project_id)
    try:
        meta, _ = parse_frontmatter((target / "SKILL.md").read_text(encoding="utf-8"))
    except (OSError, ProjectError):
        return {"ready": False}
    from clipen.skills.catalog import skill_library

    try:
        skill_library().load(_skill_id(project_id))
        added = True
    except (OSError, ProjectError):
        added = False
    return {
        "ready": True,
        "name": meta.get("name", ""),
        "description": meta.get("description", ""),
        "in_library": added,
        "notes": saved_notes(repository, project_id),
    }


def export_beside(repository, project_id, run_id, destination: Path, name: str) -> Path:
    """Copy the current style next to an exported film, as a folder 加入樣板 accepts."""
    from .resolve_export import _unique

    refresh(repository, project_id, run_id)
    source = folder(repository, project_id)
    with speaking(_language(repository, project_id, run_id)):
        target = _unique(destination, _name(name))
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(_STATE))
    return target


def add_to_library(repository, project_id, run_id, notes=None) -> dict:
    """Make the style one of the person's templates; adding it again replaces the earlier copy."""
    from clipen.skills.catalog import skill_library

    if notes is not None:
        save_notes(repository, project_id, notes)
    refresh(repository, project_id, run_id)
    package = skill_library().import_folder(folder(repository, project_id))
    return {"skill_id": package.skill_id, "name": package.name}
