"""A film's own editing style, written as a template package a later film can be made with.

Clipen reads it off the film as it stands: the pacing, colour, sound, captions and
graphics of the current version, the request it was made from and every change the
person asked for since. Nothing is sent to an AI; it is rewritten whenever a version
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
_MAX_REQUESTS = 20
_MAX_SECTIONS = 12


def _seconds(frames, timeline):
    return frames * timeline.frame_rate.denominator / timeline.frame_rate.numerator


def _clock(seconds):
    return tr(f"{seconds:.1f} 秒", f"{seconds:.1f} s")


def _requests(repository, project_id, run_id):
    with repository.projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='refinement_requested' ORDER BY sequence",
            (run_id,),
        ).fetchall()
    asked = [" ".join(str(json.loads(r["payload_json"]).get("instruction", "")).split()) for r in rows]
    return [text[:300] for text in asked if text][-_MAX_REQUESTS:]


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
    if transitions:
        kinds = {"dip_black": tr("黑場", "dip to black"), "dip_white": tr("白場", "dip to white")}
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
    elif cuts:
        lines.append(
            tr(f"- {cuts} 個剪接點都是直接切，不用轉場。", f"- All {cuts} cuts are straight cuts, no transitions.")
        )
    named = {
        "video.speed_ramp": tr("變速", "speed ramp"),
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
    else:
        lines.append(tr("- 不加畫面效果。", "- No graphics."))
    return lines, designs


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


def _design_file(index, name, html, look, seconds):
    fence = "~~~~"
    body = [
        f"# {name}",
        "",
        tr(
            "這是原片使用的設計，文字只是範例；新影片沿用它的版面、字型、顏色與動態。",
            "The design the original film used. Its text is only an example; a new film keeps its layout, type, colour and motion.",
        ),
        "",
    ]
    texts, colours = _parameters(html)
    if seconds is not None:
        body += [
            tr(f"- 原片中出現約 {_clock(seconds)}。", f"- Shown for about {_clock(seconds)} in the original film.")
        ]
    if texts:
        body += [tr(f"- 要換的文字：{'、'.join(texts)}。", f"- Words to replace: {', '.join(texts)}.")]
    if colours:
        body += [tr(f"- 可調整的顏色：{'、'.join(colours)}。", f"- Colours that can change: {', '.join(colours)}.")]
    if seconds is not None or texts or colours:
        body += [
            tr(
                "- 用法：用 add_custom_component 放上這段網頁，換掉文字、依新影片的設計系統調整顏色與時長，並依新鏡頭的構圖調整位置。",
                "- How to use: place this page with add_custom_component, replace the words, adjust colours and length to the new film's design system, and its position to the new shot.",
            ),
            "",
        ]
    if look:
        body += [tr("外觀：", "Look:"), "```json", json.dumps(look, ensure_ascii=False, indent=2), "```", ""]
    body += [f"{fence}html", html, fence, ""]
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
                "原片依這個順序安排段落；新影片照同樣的段落用途與處理方式剪，內容換成新素材裡對應的事件。",
                "The original film runs in this order. Cut a new film with the same purpose and treatment for each part, "
                "filled with the matching events from its own footage.",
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
    requests = _requests(repository, project_id, run_id)
    name = _name(project.name)[:64]
    today = datetime.now().strftime("%Y-%m-%d")

    body = [
        f"# {name}",
        "",
        tr(
            f"這份樣板由 Clipen 從作品「{project.name}」的實際剪輯整理而來（{today}）。製作新影片時沿用下面的剪輯習慣；"
            "內容、地點和人物以新影片的素材為準，不要照抄原片的文字。",
            f"Clipen wrote this template from how “{project.name}” was actually edited ({today}). Make a new film "
            "with the habits below; its content, places and people come from the new footage, never copy the "
            "original film's text.",
        ),
        "",
    ]
    if intent.get("brief"):
        body += [
            tr("## 原片的需求", "## What the original film asked for"),
            "",
            *(f"> {line}" for line in str(intent["brief"]).strip().splitlines()),
            "",
        ]
    body += _structure(_plan(repository, project_id, run_id))
    if requests:
        body += [
            tr("## 使用者修改時在意的事", "## What the person cared about in review"),
            "",
            tr(
                "這些是審片時要求的修改，代表這位使用者的口味；新影片一開始就照這些方向剪。",
                "Changes asked for while reviewing. They show this person's taste: cut a new film this way from the start.",
            ),
            "",
            *(f"- {text}" for text in requests),
            "",
        ]
    body += [tr("## 節奏與畫面", "## Pacing and picture"), "", *_pacing(timeline, video), ""]
    body += [tr("## 調色", "## Colour"), "", *_colour(video), ""]
    body += [tr("## 字幕與畫面效果", "## Captions and graphics"), "", *text_lines, *_looks(designs), ""]
    body += [tr("## 聲音", "## Sound"), "", *_sound(video), ""]
    if skill.get("name"):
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
        f"以及使用者 {len(requests)} 次修改要求反映的口味。",
        f"Reuses the editing style of “{project.name}”: the pacing of its {len(video)} shots, colour, caption and "
        f"graphics design, music, and the taste shown in {len(requests)} review requests.",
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
            target.write_text(text, encoding="utf-8")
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
    try:
        if marker.read_text(encoding="utf-8").strip() == revision:
            return summary(repository, project_id)
    except OSError:
        pass
    revision, files = build(repository, project_id, run_id)
    _write(target, {**files, _STATE: revision + "\n"})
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


def add_to_library(repository, project_id, run_id) -> dict:
    """Make the style one of the person's templates; adding it again replaces the earlier copy."""
    from clipen.skills.catalog import skill_library

    refresh(repository, project_id, run_id)
    package = skill_library().import_folder(folder(repository, project_id))
    return {"skill_id": package.skill_id, "name": package.name}
