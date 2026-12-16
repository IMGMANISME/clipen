"""Captions the AI designs: one web page every caption of the film is drawn with.

The page marks where the words go with data-clipen-caption; Clipen fills it with each
caption's words (emphasised words as <em>) and sets data-delivery on the root to
dialogue, punchline or quiet. The page may move only while a caption enters and
leaves (entry_frames, exit_frames); in between it holds still, so a long film's
captions cost a handful of frames each. Like a look, a new design restyles every
caption already on the film, and each caption keeps the design it was saved with.
"""

import json
from dataclasses import replace

from clipen.domain import TextClip
from clipen.projects import ProjectError

from .agent_models import ToolResult

PREFIX = "agent.captions."


def _path(tools):
    return tools.repository.projects.root / tools.project_id / f"caption-design-{tools.run_id}.json"


def current_id(tools):
    """The design new captions are made with, or None before the AI has designed them."""
    path = _path(tools)
    if path.is_symlink():
        raise ProjectError("storage_unsafe", "字幕設計檔案不安全。", status_code=409)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("design_id")


def chosen_id(tools, row):
    """The design a caption asks for by design_id, or the latest one."""
    if row.get("design_id"):
        from .production_media import load_text_styles

        design = load_text_styles(tools.repository.projects, tools.project_id).get(row["design_id"])
        if not design or design.get("kind") != "caption_design":
            raise ProjectError(
                "caption_design_not_found",
                "沒有這個字幕設計；用 set_caption_design 回傳的 design_id。",
                status_code=422,
            )
        return row["design_id"]
    return required_id(tools)


def required_id(tools):
    design_id = current_id(tools)
    if design_id is None:
        raise ProjectError(
            "caption_design_required",
            "先用 set_caption_design 設計字幕的樣子，再建立字幕。",
            status_code=422,
        )
    return design_id


def apply(tools, args):
    """Check and save a caption design, then restyle every caption on the film with it."""
    from clipen.finishing.models import digest
    from clipen.rendering import custom_components

    from . import component_looks
    from .production_media import atomic_json, load_text_styles, text_style_path
    from .skill_tools import _custom_problem

    html = args.get("html")
    if not isinstance(html, str) or "data-clipen-caption" not in html:
        raise ProjectError(
            "caption_design_invalid",
            "字幕頁面要有一個標了 data-clipen-caption 的元素，Clipen 會把每句字幕放進去。",
            status_code=422,
        )
    look = None
    if args.get("look_id"):
        look = component_looks.current(tools).get(args["look_id"])
        if look is None:
            raise ProjectError(
                "component_look_not_found",
                "沒有這個外觀；先用 set_component_look 建立字幕用的外觀，或從 list_program_components 的 looks 選一個。",
                status_code=422,
            )
    design = {
        "kind": "caption_design",
        "html": html,
        "look": look,
        "entry_frames": args.get("entry_frames", 0),
        "exit_frames": args.get("exit_frames", 0),
        **({"throughout": True} if args.get("throughout") else {}),
    }
    design_id = PREFIX + digest(design)[:24]
    timeline = tools._timeline()
    sample = custom_components.SAMPLE_CAPTION
    item = TextClip("caption-sample", 0, 60, sample["text"], design_id)
    page = custom_components.caption_profile(design, sample["text"], sample["emphasis"], sample["delivery"])
    try:
        custom_components.check(timeline, item, page)
    except custom_components.CustomRenderError as error:
        raise ProjectError(error.code, _custom_problem(error), status_code=422) from error
    _shows_its_words(timeline, design)
    styles = load_text_styles(tools.repository.projects, tools.project_id)
    styles[design_id] = design
    tracks, restyled = [], 0
    for track in timeline.tracks:
        items = []
        for clip in track.items:
            profile = styles.get(clip.style_id, {}) if isinstance(clip, TextClip) else {}
            if (
                args.get("apply_to_existing", True)
                and profile.get("kind") == "program_subtitle"
                and profile.get("design") != design_id
            ):
                updated = {**profile, "design": design_id}
                identifier = "agent.text." + digest(updated)[:24]
                styles[identifier] = updated
                clip = replace(clip, style_id=identifier)
                restyled += 1
            items.append(clip)
        tracks.append(replace(track, items=tuple(items)))
    atomic_json(text_style_path(tools.repository.projects, tools.project_id), styles)
    atomic_json(_path(tools), {"design_id": design_id})
    result = {
        "design_id": design_id,
        "captions_restyled": restyled,
        "inspection_required": "Render a preview and watch the captions: legibility over the footage, emphasis, and how they enter and leave.",
    }
    if not restyled:
        return ToolResult(result)
    saved = tools._save(replace(timeline, tracks=tuple(tracks)), args["summary"])
    return ToolResult({**saved.payload, **result})


def _shows_its_words(timeline, design):
    """A caption design shows the words Clipen gives it, not text of its own.

    Checked with a line the page cannot know in advance. A translation goes in replace_subtitles' translation,
    so a design never needs a table of its own lines."""
    import secrets

    from clipen.rendering import custom_components

    from .film_checks import _spoken

    words = "字幕要顯示這一句" + "".join(secrets.choice("零一二三四五六七八九") for _ in range(4))
    probe = TextClip("caption-probe", 0, 60, words, "probe")
    try:
        custom_components.draw_captions(timeline, [(probe, design, {"delivery": "dialogue"})])
    except custom_components.CustomRenderError as error:
        from .skill_tools import _custom_problem

        raise ProjectError(error.code, _custom_problem(error), status_code=422) from error
    shown = custom_components.caption_shown(timeline, probe, design, {"delivery": "dialogue"})
    if shown is not None and _spoken(shown) != _spoken(words):
        raise ProjectError(
            "caption_design_replaces_words",
            "字幕設計要顯示 Clipen 放進 data-clipen-caption 的那句，不能藏起來或換成自己的字。"
            "要翻譯時，在 replace_subtitles 每一列給 translation。",
            status_code=422,
        )
