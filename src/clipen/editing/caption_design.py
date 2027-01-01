"""Captions the AI designs: one web page every caption of the film is drawn with.

The page marks where the words go with data-clipen-caption; Clipen fills it with each
caption's words (emphasised words as <em>) and sets data-delivery on the root to
dialogue, punchline or quiet. The page may move only while a caption enters and
leaves (entry_frames, exit_frames); in between it holds still, so a long film's
captions cost a handful of frames each. Like a look, a new design restyles every
caption already on the film, and each caption keeps the design it was saved with.
"""

import json

from clipen.projects import ProjectError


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
            "先用 draw（captions: true）定好字幕的樣子，再建立字幕。"
            if "components/post.md" in tools._skill_value()["resources"]
            else "先用 set_caption_design 設計字幕的樣子，再建立字幕。",
            status_code=422,
        )
    return design_id
