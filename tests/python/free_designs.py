"""Free-design graphics for tests, placed directly, and a stand-in for the Chrome that draws them.

Tests about recutting, lanes, history, review or export need graphics but not Chrome, so a graphic is
stored the way add_custom_component stores one, and frames are drawn as a box that slides with time.
Tests of the real page drawing use Chrome itself (test_custom_components)."""

import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from clipen.domain import TextClip
from clipen.editing.production_media import atomic_json, load_text_styles, text_style_path
from clipen.finishing.models import digest
from clipen.rendering import custom_components

PAGE = '<p data-clipen-text="title">{text}</p>'
# Where the stand-in draws a graphic at frame 0; it slides one pixel right per frame.
BOX = (20, 20, 140, 60)


# The real Chrome run, for a test that needs a page actually read.
REAL_RUN = custom_components._run


def _draw(job, timeout, cancel=None):
    if job.get("pages"):
        # Captions: each page draws its frames and, like an honest design, shows the words it was given.
        import re

        for page in job["pages"]:
            _draw({**job, **page, "pages": None}, timeout, cancel)
            words = re.sub(r"<[^>]+>", "", ((page.get("edits") or {}).get("caption") or {}).get("html", ""))
            (Path(page["out"]) / custom_components.SHOWN_FILE).write_text(
                json.dumps({"text": words}, ensure_ascii=False), encoding="utf-8"
            )
        return
    out = Path(job["out"])
    if job.get("describe"):
        (out / "fields.json").write_text(json.dumps({"texts": [], "colors": [], "fonts": []}), encoding="utf-8")
    for frame in job["frames"]:
        image = Image.new("RGBA", (job["width"], job["height"]), (0, 0, 0, 0))
        left, top, right, bottom = BOX
        ImageDraw.Draw(image).rectangle((left + frame, top, right + frame, bottom), fill=(233, 180, 76, 255))
        image.save(out / f"f{int(frame):05d}.png")


@contextmanager
def drawn_without_chrome():
    with patch.object(custom_components, "_run", _draw):
        yield


def place(
    tools,
    *,
    element_id,
    item_id,
    start_offset_frames,
    duration_frames,
    text="畫面效果",
    x=0.0,
    y=0.0,
    evidence="",
    summary="畫面效果",
    **_older,
):
    """A graphic the AI designed, with its title marked so people can change it."""
    skill = tools._skill_value()
    shot = next(i for i in tools._video().items if i.item_id == item_id)
    profile = {
        "kind": "program_component",
        "component_id": custom_components.CUSTOM,
        "skill_id": skill["skill_id"],
        "skill_version": skill["version"],
        "skill_hash": skill["content_hash"],
        "html": PAGE.format(text=text),
        "anchor_item_id": shot.item_id,
        "start_offset_frames": start_offset_frames,
        "evidence": evidence,
        "x": x,
        "y": y,
        "fields": {"texts": [{"key": "title", "label": "標題", "value": text}], "colors": []},
    }
    return _store(tools, profile, element_id, shot, start_offset_frames, duration_frames, text, summary)


def retired(tools, *, element_id, item_id, start_offset_frames, duration_frames, text="舊樣板效果"):
    """A graphic older films carry from the retired built-in templates: kept in the film, never drawn."""
    shot = next(i for i in tools._video().items if i.item_id == item_id)
    profile = {
        "kind": "program_component",
        "component_id": "fact",
        "anchor_item_id": shot.item_id,
        "start_offset_frames": start_offset_frames,
        "x": 0.06,
        "y": 0.12,
    }
    return _store(tools, profile, element_id, shot, start_offset_frames, duration_frames, text, "舊樣板效果")


def _store(tools, profile, element_id, shot, start_offset_frames, duration_frames, text, summary):
    item = TextClip(
        element_id,
        shot.start_frame + start_offset_frames,
        duration_frames,
        text,
        "agent.component." + digest(profile)[:24],
    )
    styles = load_text_styles(tools.repository.projects, tools.project_id)
    styles[item.style_id] = profile
    atomic_json(text_style_path(tools.repository.projects, tools.project_id), styles)
    tools._expected_revision_id = None
    return tools._save(replace(tools._timeline(), tracks=tools._component_lanes(item)), summary, element_id=element_id)


CAPTION_PAGE = '<p class="caption" data-clipen-caption></p>'


def design_captions(tools, html=CAPTION_PAGE, entry_frames=4, exit_frames=3):
    """A caption design stored the way set_caption_design stores one, without Chrome checking it."""
    from clipen.editing.caption_design import PREFIX, _path

    design = {
        "kind": "caption_design",
        "html": html,
        "look": None,
        "entry_frames": entry_frames,
        "exit_frames": exit_frames,
    }
    design_id = PREFIX + digest(design)[:24]
    styles = load_text_styles(tools.repository.projects, tools.project_id)
    styles[design_id] = design
    atomic_json(text_style_path(tools.repository.projects, tools.project_id), styles)
    atomic_json(_path(tools), {"design_id": design_id})
    return design_id
