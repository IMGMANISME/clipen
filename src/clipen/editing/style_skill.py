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
import shutil
import statistics
import tempfile
from datetime import datetime
from pathlib import Path

from clipen.domain import MediaClip, TextClip, TrackKind
from clipen.projects import ProjectError

FOLDER = "style-skill"
_STATE = ".revision"
# Designs kept as references; a page can be large, so only a few and only modest ones.
_MAX_DESIGNS = 6
_MAX_DESIGN_BYTES = 120 * 1024
_MAX_REQUESTS = 20


def _seconds(frames, timeline):
    return frames * timeline.frame_rate.denominator / timeline.frame_rate.numerator


def _clock(seconds):
    return f"{seconds:.1f} 秒"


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
        f"- 片長約 {_clock(_seconds(timeline.duration_frames, timeline))}，畫面 {timeline.width}×{timeline.height}。",
    ]
    if lengths:
        lines.append(
            f"- {len(lengths)} 個鏡頭：平均 {_clock(statistics.mean(lengths))}、中位數 {_clock(statistics.median(lengths))}，"
            f"最短 {_clock(min(lengths))}、最長 {_clock(max(lengths))}。"
        )
        quick = sum(1 for value in lengths if value < 2)
        if quick:
            lines.append(f"- {quick} 個鏡頭短於 2 秒，用來加快節奏。")
    effects = [e for item in video for e in item.effects]
    transitions = [
        e.parameters
        for e in effects
        if e.effect_id == "video.transition" and e.parameters.get("kind", "none") != "none"
    ]
    cuts = max(0, len(video) - 1)
    if transitions:
        kinds = {"dip_black": "黑場", "dip_white": "白場"}
        used = {}
        for p in transitions:
            used.setdefault(kinds.get(p["kind"], p["kind"]), []).append(p.get("duration_frames", 0))
        described = "、".join(
            f"{name} {len(d)} 次（約 {_clock(_seconds(statistics.mean(d), timeline))}）" for name, d in used.items()
        )
        lines.append(f"- {cuts} 個剪接點裡 {cuts - len(transitions)} 個直接切；轉場用{described}。")
    elif cuts:
        lines.append(f"- {cuts} 個剪接點都是直接切，不用轉場。")
    named = {
        "video.speed_ramp": "變速",
        "video.punch_in": "放大強調（punch-in）",
        "video.slow_push": "慢推",
        "video.fade": "淡入淡出",
        "video.reframe": "重新構圖",
    }
    counted = [(label, sum(1 for e in effects if e.effect_id == key)) for key, label in named.items()]
    counted = [f"{label} {count} 次" for label, count in counted if count]
    if counted:
        lines.append(f"- 畫面效果：{'、'.join(counted)}。")
    return lines


def _colour(video):
    grades = [e.parameters for item in video for e in item.effects if e.effect_id == "video.grade"]
    if not grades:
        return ["- 保留原始色彩，不另外調色。"]
    names = {
        "contrast": "對比",
        "saturation": "飽和",
        "brightness": "亮度",
        "gamma": "Gamma",
        "temperature": "色溫",
        "tint": "色調",
        "shadows": "暗部",
        "highlights": "亮部",
        "vignette": "暗角",
        "grain": "顆粒",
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
    return [f"- {len(grades)} 個鏡頭有調色，平均設定：{'、'.join(values)}。"]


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
        line = f"- 疊了 {len(layers)} 段配樂或音效"
        if gains:
            line += f"，平均音量 {statistics.mean(gains):+.1f} dB"
        if fades:
            line += f"、淡入淡出約 {statistics.mean(fades):.1f} 秒"
        lines.append(line + "。")
        if ducked:
            lines.append(f"- {ducked} 段在有人說話時自動壓低，讓對白清楚。")
    else:
        lines.append("- 只用現場原音，不另外配樂。")
    if muted:
        lines.append(f"- {muted} 個鏡頭關掉原音，只留配樂。")
    return lines


def _text(timeline, styles):
    items = [i for t in timeline.tracks if t.kind is TrackKind.TITLE for i in t.items if isinstance(i, TextClip)]
    captions = [i for i in items if styles.get(i.style_id, {}).get("kind") == "program_subtitle"]
    graphics = [i for i in items if styles.get(i.style_id, {}).get("kind") == "program_component"]
    lines, designs = [], []
    if captions:
        minutes = _seconds(timeline.duration_frames, timeline) / 60
        lengths = [len(i.text) for i in captions]
        lines.append(
            f"- 字幕 {len(captions)} 句（每分鐘約 {len(captions) / minutes:.0f} 句），每句平均 {statistics.mean(lengths):.0f} 字。"
        )
        kinds = {}
        for i in captions:
            delivery = styles[i.style_id].get("delivery", "dialogue")
            kinds[delivery] = kinds.get(delivery, 0) + 1
        if len(kinds) > 1:
            lines.append("- 字幕種類：" + "、".join(f"{k} {v} 句" for k, v in sorted(kinds.items())) + "。")
        design_id = next((styles[i.style_id].get("design") for i in captions if styles[i.style_id].get("design")), None)
        design = styles.get(design_id or "", {})
        if design.get("html"):
            designs.append(("字幕設計", design["html"], design.get("look")))
            lines.append("- 字幕用自訂設計，見 references/designs 裡的「字幕設計」。")
    else:
        lines.append("- 不上字幕。")
    if graphics:
        lines.append(f"- 畫面元件 {len(graphics)} 個，例如：{'、'.join(dict.fromkeys(i.text for i in graphics[:8]))}。")
        seen = set()
        for i in graphics:
            html = styles[i.style_id].get("html")
            if html and html not in seen:
                seen.add(html)
                designs.append((i.text, html, styles[i.style_id].get("look")))
    else:
        lines.append("- 不加畫面元件。")
    return lines, designs


def _looks(designs):
    looks = {}
    for _, _, look in designs:
        if look:
            looks[look["look_id"]] = look
    lines = []
    for look in looks.values():
        fonts = "、".join(f"{f.get('label') or f['key']}：{f['family']}" for f in look.get("fonts", []))
        colours = "、".join(f"{c.get('label') or c['key']} {c['value']}" for c in look.get("colors", []))
        lines.append(
            f"- 「{look.get('name', look['look_id'])}」字型 {fonts}" + (f"；顏色 {colours}" if colours else "") + "。"
        )
    return lines


def _design_file(index, name, html, look):
    fence = "~~~~"
    body = [f"# {name}", "", "這是原片使用的設計，文字只是範例；新影片沿用它的版面、字型、顏色與動態。", ""]
    if look:
        body += ["外觀：", "```json", json.dumps(look, ensure_ascii=False, indent=2), "```", ""]
    body += [f"{fence}html", html, fence, ""]
    return f"references/designs/{index:02d}.md", "\n".join(body)


def _skill_id(project_id):
    return "style-" + hashlib.sha256(project_id.encode()).hexdigest()[:12]


def build(repository, project_id, run_id) -> tuple[str, dict[str, str]]:
    """The revision the style is read from, and the package files by path."""
    from clipen.skills.catalog import builtin_skills, design_library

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
    name = f"{project.name} 剪輯風格"[:64]
    today = datetime.now().strftime("%Y-%m-%d")

    body = [
        f"# {name}",
        "",
        f"這份樣板由 Clipen 從作品「{project.name}」的實際剪輯整理而來（{today}）。製作新影片時沿用下面的剪輯習慣；"
        "內容、地點和人物以新影片的素材為準，不要照抄原片的文字。",
        "",
    ]
    if intent.get("brief"):
        body += ["## 原片的需求", "", *(f"> {line}" for line in str(intent["brief"]).strip().splitlines()), ""]
    if requests:
        body += [
            "## 使用者修改時在意的事",
            "",
            "這些是審片時要求的修改，代表這位使用者的口味；新影片一開始就照這些方向剪。",
            "",
            *(f"- {text}" for text in requests),
            "",
        ]
    body += ["## 節奏與畫面", "", *_pacing(timeline, video), "", "## 調色", "", *_colour(video), ""]
    body += ["## 字幕與元件", "", *text_lines, *_looks(designs), ""]
    body += ["## 聲音", "", *_sound(video), ""]
    if skill.get("name"):
        body += [f"原片以「{skill['name']}」樣板製作，這份樣板延續它的做法。", ""]

    files = {}
    for index, (label, html, look) in enumerate(designs, 1):
        path, text = _design_file(index, label, html, look)
        files[path] = text

    description = (
        f"沿用「{project.name}」的剪輯風格：{len(video)} 個鏡頭的節奏、調色、字幕與元件設計、配樂方式，"
        f"以及使用者 {len(requests)} 次修改要求反映的口味。"
    )[:1024]
    files["SKILL.md"] = (
        "\n".join(["---", f"name: {name}", f"description: {description}", "---", "", *body]).rstrip() + "\n"
    )

    _, builtin = builtin_skills()
    design = design_library()
    binding = {"skill_id": _skill_id(project_id)}
    extends = next(
        (
            e["skill_id"]
            for e in skill.get("skill_chain", [])
            if e.get("source", "builtin") == "builtin" and e["skill_id"] in builtin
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
    target = _unique(destination, f"{name} 剪輯風格")
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(_STATE))
    return target


def add_to_library(repository, project_id, run_id) -> dict:
    """Make the style one of the person's templates; adding it again replaces the earlier copy."""
    from clipen.skills.catalog import skill_library

    refresh(repository, project_id, run_id)
    package = skill_library().import_folder(folder(repository, project_id))
    return {"skill_id": package.skill_id, "name": package.name}
