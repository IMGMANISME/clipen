"""Skill discovery and source-anchored programme graphics exposed via MCP."""

import base64
import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

from clipen.domain import TextClip, Track, TrackKind
from clipen.projects import ProjectError
from clipen.skills import list_skills

from .agent_models import ToolResult
from .effect_review import EFFECT_CHECKLIST

# The longest one graphic may stay on screen. A title, a place or a reaction is one moment; a page
# that runs for most of the film is several graphics in one, which a person cannot move or edit apart.
LONGEST_COMPONENT_SECONDS = 20

# The colours a person may change on a graphic: its accent, its light and its dark colour.


@dataclass(frozen=True)
class SourceContext:
    """An actual user brief with unknown evidence, not a synthetic confirmed plan."""

    brief: str
    candidates: tuple = ()
    limitations: tuple = ("素材尚未分析的範圍是未知；請用來源工具按需取證。",)

    def candidate_map(self):
        return {candidate.candidate_id: candidate for candidate in self.candidates}


class SkillTools:
    def _session_value(self):
        """Every run is an AI production session; there is no session-less path."""
        if getattr(self, "_session_cache", None) is None:
            session = self.repository.production_session(self.project_id, self.run_id)
            if session is None:
                raise ProjectError("production_required", "這個版本需要 AI 節目製作工作。", status_code=422)
            self._session_cache = session
        return self._session_cache

    def _skill_value(self):
        return self._session_value()["skill"]

    def _source_rows(self):
        from .production_media import source_rows

        rows = source_rows(self.repository.projects, self.project_id)
        session = self._session_value()
        granted = {(r["version_id"], r["stream_index"]) for r in session["sources"]}
        return [r for r in rows if (r["version_id"], r["stream_index"]) in granted]

    def _production_list_production_skills(self, args):
        return ToolResult({"skills": list_skills(), "selected": self._skill_summary()})

    def _skill_summary(self):
        value = self._skill_value()
        return {
            **{key: value[key] for key in ("skill_id", "version", "name", "content_hash", "limitations")},
            **({"core": value["core"], "skill_chain": value["skill_chain"]} if value.get("skill_chain") else {}),
            **({"template_skill": value["selected_template_skill"]} if value.get("selected_template_skill") else {}),
        }

    def _production_read_production_skill(self, args):
        skill = self._skill_value()
        resource = args.get("resource", "SKILL.md")
        if resource in skill.get("assets", {}):
            asset = skill["assets"][resource]
            data = base64.b64decode(asset["data"], validate=True)
            if len(data) > 512 * 1024 or hashlib.sha256(data).hexdigest() != asset["sha256"]:
                raise ProjectError("skill_asset_invalid", "Skill 範例資產未通過校驗。", status_code=409)
            path = self._workdir("skill-assets") / (asset["sha256"] + ".png")
            if path.is_symlink():
                raise ProjectError("storage_unsafe", "Skill 資產路徑不安全。", status_code=409)
            if not path.exists():
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(descriptor, "wb") as output:
                    output.write(data)
            elif hashlib.sha256(path.read_bytes()).hexdigest() != asset["sha256"]:
                raise ProjectError("skill_asset_invalid", "Skill 範例資產內容已改變。", status_code=409)
            return ToolResult(
                {
                    "skill": self._skill_summary(),
                    "resource": resource,
                    "authority": "style_example_not_source_evidence",
                    "instruction": "Use as a visual style reference only; never copy sample speech/facts into the film.",
                },
                (path,),
            )
        if resource not in skill["resources"]:
            # A Skill names its own files by their path inside it (references/story.md); the newest Skill first.
            folders = [
                e["resource"].rsplit("/", 1)[0] + "/"
                for e in reversed(skill.get("skill_chain") or [])
                if "/" in e["resource"]
            ]
            resource = next((f + resource for f in folders if f + resource in skill["resources"]), resource)
        if resource not in skill["resources"]:
            raise ProjectError(
                "skill_resource_not_found",
                "Skill 沒有這份資源；可讀的檔案列在 SKILL.md 讀取結果的 available_resources。",
                status_code=404,
            )
        content = skill["resources"][resource]
        # The default read must actually deliver the selected instructions,
        # even if the director has not discovered the nested resources yet.
        # Sessions frozen before the core/skill split carry one selected skill.
        applied = skill.get("skill_chain") or (
            [skill["selected_template_skill"]] if skill.get("selected_template_skill") else []
        )
        if resource == "SKILL.md":
            # A chosen technique a newer Clipen no longer ships is left out rather than failing the read.
            applied = [selected for selected in applied if selected["resource"] in skill["resources"]]
            for selected in applied:
                kind = (
                    "editing"
                    if selected.get("kind") == "editing"
                    else {"custom": "custom"}.get(
                        selected.get("source"), "template" if "skill_chain" not in skill else "built-in"
                    )
                )
                content += (
                    "\n\n---\n\n"
                    + f"Selected {kind} Skill: {selected['skill_id']} v{selected['version']}\nResource: {selected['resource']}\n\n"
                    + skill["resources"][selected["resource"]]
                )
            # Sessions frozen before Skills were chained read exactly what they were made with.
            if skill.get("skill_chain"):
                # Every turn, a new film's or a revision's, reads a cited Skill in full only when it uses it:
                # SKILL.md is read again and again, and most turns need only what each technique does.
                content += self._editing_skills_text(skill, applied)
        else:
            # Every turn opens with SKILL.md, which lists the files; repeating the list on each later read
            # was most of what those reads cost.
            return ToolResult({"resource": resource, "content": content})
        return ToolResult(
            {
                "skill": self._skill_summary(),
                "resource": resource,
                "content": content,
                "applied_template_skills": applied,
                "available_resources": list(skill["resources"]) + list(skill.get("assets", {})),
            }
        )

    @staticmethod
    def _editing_skills_text(skill, applied):
        """The editing Skills the selected style Skills cite, then the rest of the arsenal, each by name."""
        arsenal = {e["skill_id"]: e for e in skill.get("editing_arsenal") or []}
        cited = {}
        for selected in applied:
            for skill_id in selected.get("editing_skills", ()):
                if skill_id in arsenal and skill["resources"].get(arsenal[skill_id]["resource"]):
                    cited.setdefault(skill_id, selected["skill_id"])

        def listed(heading, entries):
            if not entries:
                return ""
            return f"\n\n---\n\n{heading} (read one in full before using it):\n" + "".join(
                f"\n- {e['skill_id']}（{e['name']}）: {e['description']} Resource: {e['resource']}" for e in entries
            )

        # A technique the person chose is already above in full.
        chosen = {selected["skill_id"] for selected in applied if selected.get("kind") == "editing"}
        others = [e for e in arsenal.values() if e["skill_id"] not in cited and e["skill_id"] not in chosen]
        return listed(
            "Editing Skills the selected Skills cite", [arsenal[i] for i in cited if i not in chosen]
        ) + listed("Other editing Skills in the arsenal", others)

    def _production_list_program_components(self, args):
        """How graphics are made now, the looks they share, and the ones already in the film."""
        from clipen.rendering import fetched_fonts
        from clipen.rendering.custom_components import FONT_CHOICES

        from . import component_looks
        from .production_catalog import CUSTOM_COMPONENT_HELP
        from .production_media import load_text_styles

        styles = load_text_styles(self.repository.projects, self.project_id)
        timeline = self._timeline()
        existing = [
            {
                "element_id": item.item_id,
                "start_frame": item.start_frame,
                "duration_frames": item.duration_frames,
                "text": item.text,
                "designed_freely": styles.get(item.style_id, {}).get("component_id") == "custom",
                "look_id": (styles.get(item.style_id, {}).get("look") or {}).get("look_id"),
            }
            for track in timeline.tracks
            if track.track_id == "program-components" or track.track_id.startswith("program-components-")
            for item in track.items
        ]
        return ToolResult(
            {
                "skill": self._skill_summary(),
                "how": "free_design_only",
                "tool": "add_custom_component",
                "guidance": CUSTOM_COMPONENT_HELP,
                "canvas": {"width": timeline.width, "height": timeline.height},
                "existing_graphics": existing,
                "looks": component_looks.listing(self),
                "font_choices": [{"family": family, "label": label} for family, label in FONT_CHOICES.items()],
                "fonts": {
                    "carried_and_suggested": "font_choices above",
                    "fetched": sorted(fetched_fonts.available()),
                    "anything_else": "any font installed on this Mac by name, or any open Google Fonts family after get_font",
                },
                "older_graphics": "Graphics not designed_freely use retired built-in templates; they are no longer drawn and cannot be "
                "changed. Remove them with remove_program_component, and design a new one with add_custom_component where the film needs it.",
            }
        )

    def _component_draft(self, args, *, checked=True):
        """A programme graphic as a person's changes would leave it, checked but not saved.

        args holds element_id plus any of texts, colors, x, y, look_id, start_offset_frames and
        duration_frames; anything left out keeps its current value. frames are more frames of a free design to draw
        in the same Chrome run as its check, for a preview that will want them; checked=False skips
        that Chrome run, for the page that plays the design live in the person's own browser.
        Returns the changed clip, its style profile and the clip as it is now."""
        from .production_media import load_text_styles

        if not isinstance(args, dict) or not isinstance(args.get("element_id"), str):
            raise ProjectError("agent_input_invalid", "畫面效果設定格式不正確。", status_code=422)
        timeline = self._timeline()
        item = next(
            (
                i
                for t in timeline.tracks
                if t.track_id == "program-components" or t.track_id.startswith("program-components-")
                for i in t.items
                if i.item_id == args["element_id"]
            ),
            None,
        )
        profile = (
            load_text_styles(self.repository.projects, self.project_id).get(item.style_id, {})
            if isinstance(item, TextClip)
            else {}
        )
        if profile.get("kind") != "program_component":
            raise ProjectError(
                "component_not_found", "找不到這個畫面效果，影片可能已經更新，請重新讀取。", status_code=404
            )
        if profile.get("component_id") != "custom":
            raise ProjectError(
                "component_retired",
                "這個畫面效果用的是已停用的內建模板，不能再修改；刪掉它，或請 AI 重新設計一個。",
                status_code=422,
            )
        return self._custom_draft(args, timeline, item, profile, checked)

    def _custom_draft(self, args, timeline, item, profile, checked=True):
        """A free design as a person's move or retime would leave it: x, y shift the whole page."""
        from clipen.finishing.models import digest
        from clipen.rendering import custom_components

        def shift(key):
            value = args.get(key, profile.get(key, 0))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1 < value < 1:
                raise ProjectError("component_unsafe_position", "畫面效果要留在畫面裡。", status_code=422)
            return round(float(value), 4)

        shot, start, duration = self._component_time(args, item, profile)
        changed = {
            **profile,
            "x": shift("x"),
            "y": shift("y"),
            "anchor_item_id": shot.item_id,
            "start_offset_frames": start,
        }
        if args.get("look_id") is not None and args["look_id"] != (profile.get("look") or {}).get("look_id"):
            from . import component_looks

            look = component_looks.current(self).get(args["look_id"])
            if look is None:
                raise ProjectError("component_look_not_found", "沒有這個外觀，請重新讀取。", status_code=422)
            changed["look"] = look
        fields = profile.get("fields") or {"texts": [], "colors": []}
        edits = {kind: dict((profile.get("edits") or {}).get(kind, {})) for kind in ("texts", "colors")}
        for kind, check_value, problem in (
            ("texts", lambda v: isinstance(v, str) and v.strip() and len(v) <= 120, "文字不能空白，最多 120 個字。"),
            (
                "colors",
                lambda v: isinstance(v, str)
                and len(v) == 7
                and v[0] == "#"
                and all(c in "0123456789abcdefABCDEF" for c in v[1:]),
                "顏色格式不正確。",
            ),
        ):
            given = args.get(kind)
            if given is None:
                continue
            designed = {f["key"]: f["value"] for f in fields[kind]}
            if (
                not isinstance(given, dict)
                or not set(given) <= set(designed)
                or not all(check_value(v) for v in given.values())
            ):
                raise ProjectError(
                    "component_field_invalid",
                    problem
                    if isinstance(given, dict) and set(given) <= set(designed)
                    else "這個畫面效果沒有這個可編輯欄位。",
                    status_code=422,
                )
            # Only what differs from the design is kept, so an untouched field follows a redesign.
            edits[kind] = {
                k: (v.strip() if kind == "texts" else v.lower())
                for k, v in given.items()
                if (v.strip() if kind == "texts" else v.lower()) != designed[k]
            }
        changed.pop("edits", None)
        if any(edits.values()):
            changed["edits"] = {kind: values for kind, values in edits.items() if values}
        draft = replace(
            item,
            start_frame=shot.start_frame + start,
            duration_frames=duration,
            style_id="agent.component." + digest(changed)[:24],
        )
        if not checked:
            return draft, changed, item
        try:
            custom_components.check(timeline, draft, changed)
        except custom_components.CustomRenderError as error:
            raise ProjectError(error.code, _custom_problem(error), status_code=422) from error
        return draft, changed, item

    def _caption_draft(self, args):
        """A caption as a person's correction would leave it: its words, delivery and emphasis."""
        from clipen.finishing.models import digest

        from .production_media import load_text_styles

        item = next(
            (
                i
                for t in self._timeline().tracks
                if t.track_id == "agent-subtitles"
                for i in t.items
                if i.item_id == args.get("element_id")
            ),
            None,
        )
        if item is None:
            raise ProjectError("caption_not_found", "找不到這句字幕，影片可能已經更新，請重新讀取。", status_code=404)
        text = args.get("text", item.text)
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 80 or "\n" in text:
            raise ProjectError("caption_text_invalid", "字幕要是一行、1–80 個字。", status_code=422)
        text = text.strip()
        profile = load_text_styles(self.repository.projects, self.project_id).get(item.style_id, {})
        if profile.get("kind") != "program_subtitle":
            return replace(item, text=text), None
        delivery = args.get("delivery", profile.get("delivery", "dialogue"))
        if delivery not in {"dialogue", "punchline", "quiet"}:
            raise ProjectError("caption_delivery_invalid", "語氣只能是一般對話、重點句或小聲帶過。", status_code=422)
        emphasis = args.get("emphasis", profile.get("emphasis", []))
        if not isinstance(emphasis, list) or not all(isinstance(w, str) for w in emphasis):
            raise ProjectError("caption_emphasis_invalid", "強調的字要是字串清單。", status_code=422)
        emphasis = [w.strip() for w in emphasis if w.strip() and w.strip() in text][:4]
        changed = {**profile, "delivery": delivery, "emphasis": emphasis}
        if text != item.text and profile.get("translation") is not None:
            # A person rewording a translated line changes the translation; the original words stay as heard.
            changed.update({"translation": text, "translation_authority": "user"})
        elif text != item.text:
            # A person's own wording: what they heard, taking over from the draft transcript.
            changed.update({"caption_text_edited": True, "wording_authority": "user", "verification": "user_corrected"})
        return replace(item, text=text, style_id="agent.text." + digest(changed)[:24]), changed

    def _slip_clip(self, args):
        """A person slips one shot: same place and length in the film, an earlier or later stretch of its footage."""
        self._require_keys(args, {"item_id", "frames"}, optional={"summary"})
        from .slip import slipped

        timeline, details = slipped(self, args["item_id"], args["frames"])
        return self._save(timeline, "微調鏡頭片段", **details)

    def _edit_caption(self, args):
        """A person corrects one caption: its words, how it is delivered, which words stand out."""
        from .production_media import atomic_json, load_text_styles, text_style_path

        draft, profile = self._caption_draft(args)
        current = next(i for t in self._timeline().tracks for i in t.items if i.item_id == draft.item_id)
        if (draft.text, draft.style_id) == (current.text, current.style_id):
            raise ProjectError("caption_unchanged", "沒有任何變動。", status_code=422)
        if profile is not None:
            styles = load_text_styles(self.repository.projects, self.project_id)
            styles[draft.style_id] = profile
            atomic_json(text_style_path(self.repository.projects, self.project_id), styles)
        tracks = tuple(
            replace(t, items=tuple(draft if i.item_id == draft.item_id else i for i in t.items))
            if t.track_id == "agent-subtitles"
            else t
            for t in self._timeline().tracks
        )
        return self._save(replace(self._timeline(), tracks=tracks), args.get("summary") or "使用者修改字幕")

    def _edit_component(self, args):
        """A person changes one programme graphic: wording, place, look, typeface or timing."""
        from .production_media import atomic_json, load_text_styles, text_style_path

        draft, profile, item = self._component_draft(args)
        lane = args.get("lane")
        if lane is not None and (isinstance(lane, bool) or not isinstance(lane, int) or not 0 <= lane < 12):
            raise ProjectError("component_lane_invalid", "沒有這一軌。", status_code=422)
        current = next(
            n for n, t in enumerate(self._component_tracks()) if any(i.item_id == item.item_id for i in t.items)
        )
        if (draft.text, draft.start_frame, draft.duration_frames, draft.style_id) == (
            item.text,
            item.start_frame,
            item.duration_frames,
            item.style_id,
        ) and lane in (None, current):
            raise ProjectError("component_unchanged", "沒有任何變動。", status_code=422)
        tracks = self._component_lanes(draft, lane)
        styles = load_text_styles(self.repository.projects, self.project_id)
        styles[draft.style_id] = profile
        atomic_json(text_style_path(self.repository.projects, self.project_id), styles)
        return self._save(replace(self._timeline(), tracks=tracks), args.get("summary") or "使用者修改畫面效果")

    def _production_get_font(self, args):
        """Fetch an open font from Google Fonts so pages can use it by name."""
        from clipen.rendering import fetched_fonts

        try:
            entry = fetched_fonts.fetch(args["family"])
        except fetched_fonts.FontUnavailable as error:
            raise ProjectError("font_unavailable", str(error), status_code=422) from error
        return ToolResult(
            {
                "family": entry["family"],
                "license": entry["license"],
                "source": entry["source"],
                "use": f"font-family: '{entry['family']}'",
                "note": "Check that it has every character your text needs; a missing character falls back to another face.",
            }
        )

    def _production_set_caption_design(self, args):
        from . import caption_design

        return caption_design.apply(self, args)

    def _production_set_component_look(self, args):
        """The Agent creates or changes a look; graphics already using it follow."""
        from . import component_looks

        return self._apply_look(
            component_looks.normalize({k: v for k, v in args.items() if k != "summary"}), args["summary"]
        )

    def _edit_component_look(self, args):
        """A person picks other typefaces or colours for a look; its keys stay as the Agent named them."""
        from . import component_looks

        base = component_looks.current(self).get(args.get("look_id"))
        if base is None:
            raise ProjectError("component_look_not_found", "找不到這個外觀，請重新讀取。", status_code=404)
        fonts, colors = args.get("fonts") or {}, args.get("colors") or {}
        if (
            not isinstance(fonts, dict)
            or not isinstance(colors, dict)
            or not set(fonts) <= {f["key"] for f in base["fonts"]}
            or not set(colors) <= {c["key"] for c in base["colors"]}
        ):
            raise ProjectError("component_look_invalid", "這個外觀沒有這個字型或顏色。", status_code=422)
        look = component_looks.normalize(
            {
                **base,
                "fonts": [{**f, "family": fonts.get(f["key"], f["family"])} for f in base["fonts"]],
                "colors": [{**c, "value": colors.get(c["key"], c["value"])} for c in base["colors"]],
            }
        )
        if look == base:
            raise ProjectError("component_unchanged", "沒有任何變動。", status_code=422)
        return self._apply_look(look, args.get("summary") or "使用者修改外觀")

    def _apply_look(self, look, summary):
        """Save a look and redraw every graphic that uses it; refused if one would then need a typeface the look lacks."""
        from clipen.finishing.models import digest

        from . import component_looks
        from .production_media import atomic_json, load_text_styles, text_style_path

        looks = component_looks.current(self)
        if look["look_id"] not in looks and len(looks) >= component_looks.MAX_LOOKS:
            raise ProjectError(
                "component_look_limit",
                f"外觀最多 {component_looks.MAX_LOOKS} 套；請沿用或修改既有的外觀。",
                status_code=422,
            )
        timeline = self._timeline()
        changed = {}
        for item, profile in component_looks.on_film(self, timeline):
            if (profile.get("look") or {}).get("look_id") != look["look_id"] or profile["look"] == look:
                continue
            updated = {**profile, "look": look}
            changed[item.item_id] = (replace(item, style_id="agent.component." + digest(updated)[:24]), updated)
        looks[look["look_id"]] = look
        component_looks.store(self, looks)
        public = component_looks.public(look, len(changed))
        if not changed:
            return ToolResult({"look": public, "updated_components": []})
        styles = load_text_styles(self.repository.projects, self.project_id)
        for draft, updated in changed.values():
            styles[draft.style_id] = updated
        atomic_json(text_style_path(self.repository.projects, self.project_id), styles)
        tracks = tuple(
            replace(t, items=tuple(changed[i.item_id][0] if i.item_id in changed else i for i in t.items))
            for t in timeline.tracks
        )
        return self._save(replace(timeline, tracks=tracks), summary, look=public, updated_components=sorted(changed))

    def _component_time(self, args, item, profile):
        """Where a graphic sits in time: the shot it belongs to, its offset in that shot and its length.

        item_id moves it onto another shot. It starts within that shot, so a recut keeps it on its footage, and may run on past the cut."""
        shot_id = args.get("item_id", profile.get("anchor_item_id"))
        shot = next((i for i in self._video().items if i.item_id == shot_id), None)
        if shot is None:
            raise ProjectError("component_anchor_missing", "這個畫面效果所在的鏡頭已經不在影片裡。", status_code=409)
        moved = shot_id != profile.get("anchor_item_id")
        start = args.get("start_offset_frames", 0 if moved else item.start_frame - shot.start_frame)
        duration = args.get("duration_frames", item.duration_frames)
        if (
            any(isinstance(v, bool) or not isinstance(v, int) for v in (start, duration))
            or not 0 <= start < shot.duration_frames
            or duration < 6
            or shot.start_frame + start + duration > self._timeline().duration_frames
        ):
            raise ProjectError(
                "component_time_out_of_bounds",
                "畫面效果要從這個鏡頭裡開始、在影片結束前結束，至少顯示 0.2 秒。",
                status_code=422,
            )
        return shot, start, duration

    def _component_tracks(self):
        return [
            t
            for t in self._timeline().tracks
            if t.track_id == "program-components" or t.track_id.startswith("program-components-")
        ]

    def _component_lanes(self, item, lane=None):
        """The timeline's tracks with item placed. Graphics keep their lanes; ones that overlap in time sit on
        separate lanes, and a later lane is drawn on top. lane asks for a particular lane (0 is the lowest)."""
        timeline = self._timeline()
        components = lambda track: track.track_id == "program-components" or track.track_id.startswith(
            "program-components-"
        )
        tracks = tuple(t for t in timeline.tracks if not components(t))
        lanes = [[i for i in t.items if i.item_id != item.item_id] for t in self._component_tracks()]
        here = next(
            (n for n, t in enumerate(self._component_tracks()) if any(i.item_id == item.item_id for i in t.items)), None
        )
        free = lambda n: n < len(lanes) and all(
            i.start_frame + i.duration_frames <= item.start_frame
            or item.start_frame + item.duration_frames <= i.start_frame
            for i in lanes[n]
        )
        if lane is not None:
            if lane > len(lanes):
                raise ProjectError("component_lane_invalid", "沒有這一軌。", status_code=422)
            if lane < len(lanes) and not free(lane):
                raise ProjectError("component_lane_busy", "那一軌在這段時間已經有畫面效果了。", status_code=422)
            target = lane
        else:
            target = (
                here if here is not None and free(here) else next((n for n in range(len(lanes)) if free(n)), len(lanes))
            )
        if target == len(lanes):
            lanes.append([])
        lanes[target].append(item)
        lanes = [sorted(l, key=lambda i: (i.start_frame, i.item_id)) for l in lanes if l]
        return tracks + tuple(
            Track("program-components" if n == 0 else f"program-components-{n + 1}", TrackKind.TITLE, tuple(l))
            for n, l in enumerate(lanes)
        )

    def _component_editing(self):
        """What the review page needs to edit graphics: each free design's settings and the run's looks.

        Graphics left from the retired built-in templates are not listed; they are no longer drawn."""
        from clipen.rendering.custom_components import FONT_CHOICES

        from . import component_looks
        from .production_media import load_text_styles

        styles = load_text_styles(self.repository.projects, self.project_id)
        shots = {i.item_id: i for i in self._video().items}
        result = {}
        for track in self._component_tracks():
            for item in track.items:
                profile = styles.get(item.style_id, {})
                shot = shots.get(profile.get("anchor_item_id"))
                if (
                    profile.get("kind") != "program_component"
                    or profile.get("component_id") != "custom"
                    or shot is None
                ):
                    continue
                result[item.item_id] = {
                    "name": item.text,
                    "x": profile.get("x"),
                    "y": profile.get("y"),
                    "fields": profile.get("fields") or {"texts": [], "colors": []},
                    "edits": profile.get("edits") or {},
                    "look_id": (profile.get("look") or {}).get("look_id"),
                    "shot_start_frame": shot.start_frame,
                    "shot_duration_frames": shot.duration_frames,
                }
        from clipen.rendering import fetched_fonts

        fetched = {family: f"{family}（Google Fonts）" for family in fetched_fonts.available()}
        return {
            "looks": component_looks.listing(self),
            "font_choices": [{"family": f, "label": l} for f, l in {**FONT_CHOICES, **fetched}.items()],
            "components": result,
        }

    def _component_issues(self):
        from PIL import Image, ImageDraw

        from clipen.rendering.program_components import component_bounds
        from clipen.rendering.titles import TitleCardRenderer, TitleRenderError

        from .production_media import load_text_styles, restore_missing_stills

        timeline = self._timeline()
        styles = load_text_styles(self.repository.projects, self.project_id)
        restore_missing_stills(
            self.repository.projects,
            self.project_id,
            styles,
            style_ids={i.style_id for t in timeline.tracks for i in t.items if getattr(i, "style_id", None)},
            media=getattr(self, "media", None),
            cancel=self._cancel_event(),
            data_root=getattr(self, "local_data_root", None),
        )
        shots = {i.item_id: i for i in self._video().items}
        elements = [
            i
            for t in timeline.tracks
            if (t.track_id == "program-components" or t.track_id.startswith("program-components-"))
            for i in t.items
        ]
        font = TitleCardRenderer._font_path()
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        issues = []
        boxes = []
        from .component_review import SHORTEST_GRAPHIC_SECONDS

        for element in elements:
            if element.duration_frames < SHORTEST_GRAPHIC_SECONDS * fps:
                issues.append(
                    {
                        "code": "component_too_short",
                        "item_id": element.item_id,
                        "message": f"這個畫面效果不到 {SHORTEST_GRAPHIC_SECONDS} 秒，播放時看不到，還可能留下黑畫面；"
                        "可能是重剪時鏡頭變短了。請把它放回足夠長的鏡頭上，或刪掉。",
                    }
                )
            if element.duration_frames > LONGEST_COMPONENT_SECONDS * fps:
                issues.append(
                    {
                        "code": "component_too_long",
                        "item_id": element.item_id,
                        "message": f"這個畫面效果超過 {LONGEST_COMPONENT_SECONDS} 秒，像是把好幾次出現寫在同一個頁面；"
                        "拆成每次出現各一個畫面效果，放在各自的鏡頭上，再刪掉這個。",
                    }
                )
            profile = styles.get(element.style_id, {})
            anchor = shots.get(profile.get("anchor_item_id"))
            if profile.get("kind") != "program_component" or anchor is None:
                issues.append({"code": "component_anchor_missing", "item_id": element.item_id})
                continue
            if profile.get("component_id") != "custom":
                issues.append(
                    {
                        "code": "component_retired",
                        "item_id": element.item_id,
                        "advisory": True,
                        "message": "這個畫面效果用的是已停用的內建模板，不會出現在影片裡；用 remove_program_component 刪掉，需要的話重新設計一個。",
                    }
                )
                continue
            if (
                not anchor.start_frame <= element.start_frame < anchor.start_frame + anchor.duration_frames
                or element.start_frame + element.duration_frames > timeline.duration_frames
            ):
                issues.append({"code": "component_anchor_out_of_bounds", "item_id": element.item_id})
                continue
            if font is None:
                issues.append({"code": "preview_title_font_missing", "item_id": element.item_id})
                continue
            try:
                box, _, _ = component_bounds(
                    ImageDraw.Draw(Image.new("RGBA", (1, 1))), font, timeline, element, profile
                )
                boxes.append((element, box))
            except TitleRenderError as error:
                issue = {"code": error.code, "item_id": element.item_id}
                if error.code == "component_still_missing":
                    # Which pictures, and why they could not be taken again (e.g. the frames a cutout lost).
                    issue["message"] = _custom_problem(error)
                issues.append(issue)
        for n, (a, left) in enumerate(boxes):
            for b, right in boxes[n + 1 :]:
                if (
                    a.start_frame < b.start_frame + b.duration_frames
                    and b.start_frame < a.start_frame + a.duration_frames
                    and left[0] < right[2]
                    and right[0] < left[2]
                    and left[1] < right[3]
                    and right[1] < left[3]
                ):
                    issues.append({"code": "program_component_collision", "item_ids": [a.item_id, b.item_id]})
        return issues

    def _graphic_elements(self):
        return [
            i
            for t in self._timeline().tracks
            if (t.track_id == "program-components" or t.track_id.startswith("program-components-"))
            for i in t.items
        ]

    def _graphics_timing(self):
        from .component_review import graphics_timing

        return graphics_timing(self._timeline(), self._graphic_elements())

    def _component_design_notes(self):
        from .component_review import design_notes
        from .production_media import load_text_styles

        timeline = self._timeline()
        elements = [
            i
            for t in timeline.tracks
            if (t.track_id == "program-components" or t.track_id.startswith("program-components-"))
            for i in t.items
        ]
        return design_notes(timeline, elements, load_text_styles(self.repository.projects, self.project_id))

    def _production_add_custom_component(self, args):
        return self._write_custom_component(args, updating=False)

    def _production_update_custom_component(self, args):
        return self._write_custom_component(args, updating=True)

    def _component_stills(self, wanted):
        """Freeze frames of the film's shots for a graphic to show, each named by the page's key; a followed
        cutout also keeps the object in each of the frames after it."""
        import tempfile

        from clipen.media import MediaPreviewRepository

        from .production_media import still_frame, still_frames

        timeline = self._timeline()
        shots = {i.item_id: i for i in self._video().items}
        media = getattr(self, "media", None) or MediaPreviewRepository(self.repository.projects)
        stills = {}
        for still in wanted:
            shot = shots.get(still["item_id"])
            if shot is None or still["offset_frames"] >= shot.duration_frames:
                raise ProjectError(
                    "component_still_out_of_bounds",
                    "定格畫面要取自目前剪輯裡的鏡頭，offset_frames 要在這個鏡頭的長度內。",
                    status_code=422,
                )
            if still["key"] in stills:
                raise ProjectError("component_still_duplicate", "每張定格畫面的 key 不能重複。", status_code=422)
            follow = (still.get("cutout") or {}).get("follow_frames", 1)
            if still["offset_frames"] + follow > shot.duration_frames:
                raise ProjectError(
                    "component_still_out_of_bounds",
                    f"跟著物件去背的格數要留在這個鏡頭裡（這個鏡頭長 {shot.duration_frames} 格）。",
                    status_code=422,
                )
            if follow > 1:
                with tempfile.TemporaryDirectory() as temporary:
                    source_dir = Path(temporary)
                    names = still_frames(
                        media,
                        self.project_id,
                        shot,
                        timeline,
                        still["offset_frames"],
                        follow,
                        self._cancel_event(),
                        folder=source_dir,
                    )
                    cut = still["cutout"]
                    stills[still["key"]] = {
                        "item_id": shot.item_id,
                        "offset_frames": still["offset_frames"],
                        **self._follow(
                            [source_dir / name for name in names],
                            cut["box"],
                            cut.get("include") or (),
                            cut.get("exclude") or (),
                        ),
                    }
                continue
            if "cutout" in still:
                with tempfile.TemporaryDirectory() as temporary:
                    source_dir = Path(temporary)
                    name = still_frame(
                        media,
                        self.project_id,
                        shot,
                        timeline,
                        still["offset_frames"],
                        self._cancel_event(),
                        folder=source_dir,
                    )
                    cut = still["cutout"]
                    stills[still["key"]] = {
                        "item_id": shot.item_id,
                        "offset_frames": still["offset_frames"],
                        **self._cutout(
                            source_dir / name,
                            cut["box"],
                            cut.get("include") or (),
                            cut.get("exclude") or (),
                        ),
                    }
                continue
            name = still_frame(media, self.project_id, shot, timeline, still["offset_frames"], self._cancel_event())
            stills[still["key"]] = {"file": name, "item_id": shot.item_id, "offset_frames": still["offset_frames"]}
        return stills

    def _follow(self, sources, box, include=(), exclude=()):
        """The object inside box followed through consecutive stills, each frame kept by its content."""
        import tempfile

        from .cutout import run_follow

        self._check_box(box)
        self._check_points(include)
        self._check_points(exclude)
        points = {
            **({"include": [list(p) for p in include]} if include else {}),
            **({"exclude": [list(p) for p in exclude]} if exclude else {}),
        }
        # The same frames, box and points follow the same way: a redesign that keeps its cutout (the
        # usual case) reuses it instead of following the object again for a minute or more.
        from clipen.rendering.custom_components import still_root

        material = hashlib.sha256(json.dumps([list(box), points], sort_keys=True).encode())
        for source in sources:
            material.update(hashlib.sha256(Path(source).read_bytes()).digest())
        kept = still_root() / "follows" / (material.hexdigest()[:32] + ".json")
        try:
            found = json.loads(kept.read_text(encoding="utf-8"))
            if all((still_root() / file).is_file() for file in found["follow"]["files"]):
                return found
        except (OSError, ValueError, KeyError, TypeError):
            pass
        with tempfile.TemporaryDirectory() as temporary:
            # WebP: a frame of a followed cutout is about a ninth of the same frame as PNG.
            outputs = [Path(temporary) / f"follow-{n:04d}.webp" for n in range(len(sources))]
            reports = run_follow(
                getattr(self, "local_data_root", None),
                sources,
                box,
                outputs,
                self._cancel_event(),
                **points,
            )
            files = [self._keep_still(output.read_bytes(), ".webp") for output in outputs]
        scores = [r["score"] for r in reports]
        lost = [n for n, r in enumerate(reports) if not r["bbox"]]
        cutout = {**reports[0], "lowest_score": min(scores), "lost_frames": lost[:20]}
        result = {
            "file": files[0],
            "cutout": {"box": list(box), **points, **cutout, **_cutout_warnings(box, cutout, len(sources))},
            # Where the object is in each frame, so a graphic can stay with it.
            "follow": {"files": files, "bboxes": [r["bbox"] for r in reports]},
        }
        kept.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = kept.with_name(f".{kept.name}.part")
        partial.write_text(json.dumps(result), encoding="utf-8")
        os.replace(partial, kept)
        return result

    @staticmethod
    def _check_box(box):
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ProjectError(
                "component_cutout_box_invalid",
                "去背的框要在畫面內：x0 < x1、y0 < y1，數值介於 0 到 1。",
                status_code=422,
            )

    @staticmethod
    def _check_points(points):
        for point in points:
            if len(point) != 2 or not (0 <= point[0] <= 1 and 0 <= point[1] <= 1):
                raise ProjectError(
                    "component_cutout_points_invalid",
                    "去背的指定點要在畫面內：[x, y] 數值介於 0 到 1。",
                    status_code=422,
                )

    @staticmethod
    def _keep_still(data, suffix=".png"):
        from clipen.rendering.custom_components import still_root

        folder = still_root()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        file = hashlib.sha256(data).hexdigest()[:24] + suffix
        if not (folder / file).is_file():
            partial = folder / f".{file}.part"
            partial.write_bytes(data)
            os.replace(partial, folder / file)
        return file

    def _cutout(self, source, box, include=(), exclude=()):
        """The object inside box lifted out of a still, kept by its content beside the stills."""
        import tempfile

        from .cutout import run_cutout

        self._check_box(box)
        self._check_points(include)
        self._check_points(exclude)
        points = {
            **({"include": [list(p) for p in include]} if include else {}),
            **({"exclude": [list(p) for p in exclude]} if exclude else {}),
        }
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "cutout.png"
            report = run_cutout(
                getattr(self, "local_data_root", None), source, box, output, self._cancel_event(), **points
            )
            return {
                "file": self._keep_still(output.read_bytes()),
                "cutout": {"box": list(box), **points, **report, **_cutout_warnings(box, report, 1)},
            }

    def _save_component(self, item, shot, args, editable, look_id, cutouts):
        """Place one effect on the newest timeline; the caller holds the timeline lock."""
        return self._save(
            replace(self._timeline(), tracks=self._component_lanes(item)),
            args["summary"],
            element_id=item.item_id,
            anchor_item_id=shot.item_id,
            editable_by_people=editable,
            look_id=look_id,
            **({"cutouts": cutouts} if cutouts else {}),
            inspection_required="Use the frame sheet to compare the surrounding footage with the effect's entry, overlap and exit. The sheet steps through the whole effect. Ask these questions of this sheet and fix any that fails now; the final turn only sees the rendered film: "
            + EFFECT_CHECKLIST
            + ". Hold it to the look the template or the person's request asks for; without either, the look is your choice."
            + (
                " The last image shows each cutout on grey with a 0.2-step coordinate grid: check for missing limbs or clinging background blobs, and use cutout.include / cutout.exclude coordinates to fix them instead of shrinking the box through the subject."
                if cutouts
                else ""
            ),
            **(
                {}
                if any(editable.values())
                else {
                    "notes": [
                        "沒有標出可編輯的文字或顏色，使用者只能請你重做。用 data-clipen-text 與 --clipen-* 顏色變數標出主要文字和顏色。"
                    ]
                }
            ),
        )

    def _write_custom_component(self, args, *, updating):
        """A graphic the Agent designs itself as a web page; only technical checks apply."""
        from clipen.finishing.models import digest
        from clipen.rendering import custom_components

        from .production_media import atomic_json, load_text_styles, text_style_path

        timeline = self._timeline()
        styles = load_text_styles(self.repository.projects, self.project_id)
        current = next((i for t in timeline.tracks for i in t.items if i.item_id == args["element_id"]), None)
        previous = styles.get(current.style_id, {}) if isinstance(current, TextClip) else {}
        if updating and not custom_components.is_custom(previous):
            raise ProjectError("component_not_found", "找不到要更新的畫面效果。", status_code=404)
        if not updating and current is not None:
            raise ProjectError("component_identity_conflict", "這個 element_id 已經被使用。", status_code=409)
        settings = {
            **(
                {
                    "item_id": previous["anchor_item_id"],
                    "start_offset_frames": previous["start_offset_frames"],
                    "duration_frames": current.duration_frames,
                    "name": current.text,
                    "html": previous["html"],
                    "evidence": previous.get("evidence", ""),
                }
                if updating
                else {}
            ),
            **args,
        }
        # Checked before the film's bounds: a page holding several appearances is the thing to fix first.
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        if settings["duration_frames"] > LONGEST_COMPONENT_SECONDS * fps:
            raise ProjectError(
                "component_too_long",
                f"一個畫面效果最多顯示 {LONGEST_COMPONENT_SECONDS} 秒。每個標題、地點、資訊或反應字各做一個畫面效果，"
                "放在它出現的鏡頭上；不要把好幾次出現寫進同一個頁面再用動畫控制時間，使用者才能在時間軸上單獨移動、修改或刪除。",
                status_code=422,
            )
        shot = next((i for i in self._video().items if i.item_id == settings["item_id"]), None)
        if shot is None:
            raise ProjectError("component_anchor_missing", "畫面效果需要有效的鏡頭錨點。", status_code=422)
        if (
            settings["start_offset_frames"] >= shot.duration_frames
            or shot.start_frame + settings["start_offset_frames"] + settings["duration_frames"]
            > self._timeline().duration_frames
        ):
            raise ProjectError(
                "component_time_out_of_bounds",
                f"畫面效果要從這個鏡頭裡開始（這個鏡頭長 {shot.duration_frames} 格），並在影片結束前結束。",
                status_code=422,
            )
        skill = self._skill_value()
        profile = {
            "kind": "program_component",
            "component_id": custom_components.CUSTOM,
            "skill_id": skill["skill_id"],
            "skill_version": skill["version"],
            "skill_hash": skill["content_hash"],
            "html": settings["html"],
            "anchor_item_id": shot.item_id,
            "start_offset_frames": settings["start_offset_frames"],
            "evidence": settings.get("evidence", ""),
            "x": previous.get("x", 0) if updating else 0,
            "y": previous.get("y", 0) if updating else 0,
        }
        category = args.get("category") or previous.get("category")
        if category:
            profile["category"] = category
        stills = self._component_stills(args["stills"]) if "stills" in args else previous.get("stills")
        if stills:
            profile["stills"] = stills
        from . import component_looks

        # A look is optional: graphics of one kind may share one, or a page may set its own type and colour.
        look_id = args.get("look_id") or (previous.get("look") or {}).get("look_id")
        if look_id:
            look = component_looks.current(self).get(look_id)
            if look is None:
                raise ProjectError(
                    "component_look_not_found",
                    "沒有這個外觀；先用 set_component_look 建立，或從 list_program_components 的 looks 選一個。",
                    status_code=422,
                )
            profile["look"] = look
        item = TextClip(
            args["element_id"],
            shot.start_frame + settings["start_offset_frames"],
            settings["duration_frames"],
            settings["name"].strip() or "畫面效果",
            "pending",
        )
        try:
            profile["fields"] = custom_components.fields(timeline, item, profile)
            # A person's word and colour changes survive a redesign wherever the new page keeps that field.
            keep = (
                {
                    kind: {
                        k: v
                        for k, v in (previous.get("edits") or {}).get(kind, {}).items()
                        if k in {f["key"] for f in profile["fields"][kind]}
                    }
                    for kind in ("texts", "colors")
                }
                if updating
                else {}
            )
            if any(keep.values()):
                profile["edits"] = {kind: values for kind, values in keep.items() if values}
            item = replace(item, style_id="agent.component." + digest(profile)[:24])
            # The check and the sheet shown afterwards share one Chrome run.
            moments, _ = self._sheet_moments(timeline, item)
            last = item.duration_frames - 1
            custom_components.frames(
                timeline, item, profile, [m for m in {0, last, item.duration_frames // 2, *moments} if 0 <= m <= last]
            )
            custom_components.check(timeline, item, profile)
        except custom_components.CustomRenderError as error:
            raise ProjectError(error.code, _custom_problem(error), status_code=422) from error
        editable = {kind: [f["label"] for f in profile["fields"][kind]] for kind in ("texts", "colors")}
        cutouts = {key: still["cutout"] for key, still in (stills or {}).items() if "cutout" in still}
        with self._timeline_lock():
            # Re-read both: another designer may have saved its own effect while this one was drawn.
            styles = load_text_styles(self.repository.projects, self.project_id)
            styles[item.style_id] = profile
            atomic_json(text_style_path(self.repository.projects, self.project_id), styles)
            result = self._save_component(item, shot, args, editable, look_id, cutouts)
        try:
            images, preview = self._custom_still(result.payload["revision"]["revision_id"], item)
        except custom_components.CustomRenderError as error:
            # Saved, but its frames could not be drawn for the check: say so instead of failing the call.
            return ToolResult(
                {
                    **result.payload,
                    "local_preview": {
                        "unavailable": error.code,
                        "message": _custom_problem(error),
                        "next": "Fix it with update_custom_component, or remove it, before relying on it.",
                    },
                }
            )
        if cutouts:
            images += (self._cutout_sheet(item, stills),)
        from .editorial_review import text_fingerprints
        from .film_checks import visibility_of

        # The AI has now seen this graphic as it stands: the workbench need not mark it unseen.
        seen = text_fingerprints(self._timeline()).get(item.item_id)
        if seen is not None:
            self.repository.record_run_event(
                self.project_id, self.run_id, "graphic_sheet_seen", {"item_id": item.item_id, "fingerprint": seen}
            )

        # The sheet is small; the share of the picture it changes says what the eye may miss there.
        visible = visibility_of(self, item)
        if visible is not None:
            preview = {**preview, "visible": visible}
        return ToolResult({**result.payload, "local_preview": preview}, images)

    def _cutout_sheet(self, item, stills):
        """Each object lifted out of its still, on grey with a subtle 0.2-step coordinate grid so the Agent can
        judge the edges and read off include/exclude coordinates directly."""
        from PIL import Image, ImageDraw, ImageFont

        from clipen.rendering.custom_components import still_root

        tiles = []
        tick_font = ImageFont.load_default(size=10)
        for key, still in stills.items():
            if "cutout" not in still:
                continue
            # A followed cutout shows its first, middle and last frame, to judge whether it stayed on the object.
            files = (still.get("follow") or {}).get("files") or [still["file"]]
            for n in sorted({0, len(files) // 2, len(files) - 1}):
                with Image.open(still_root() / files[n]) as cut:
                    tile = Image.new("RGBA", cut.size, (128, 128, 128, 255))
                    tile.alpha_composite(cut.convert("RGBA"))
                tile = tile.convert("RGB")
                tile.thumbnail((360, 360))
                # Faint 0.2-step grid so the Agent can pick exact include/exclude points without guessing.
                overlay = Image.new("RGBA", tile.size, (0, 0, 0, 0))
                od = ImageDraw.Draw(overlay)
                tw, th = tile.size
                for step in (0.2, 0.4, 0.6, 0.8):
                    gx, gy = round(step * tw), round(step * th)
                    od.line([(gx, 0), (gx, th)], fill=(255, 255, 255, 55), width=1)
                    od.line([(0, gy), (tw, gy)], fill=(255, 255, 255, 55), width=1)
                    od.text((gx + 2, 2), f"{step:.1f}", fill=(255, 255, 255, 170), font=tick_font)
                    od.text((2, gy + 2), f"{step:.1f}", fill=(255, 255, 255, 170), font=tick_font)
                tile = Image.alpha_composite(tile.convert("RGBA"), overlay).convert("RGB")
                tiles.append((key if len(files) == 1 else f"{key}/{n}", key, tile))
        width = max(tile.width for *_, tile in tiles)
        height = max(tile.height for *_, tile in tiles)
        sheet = Image.new("RGB", (len(tiles) * width, height + 22), (16, 16, 18))
        draw = ImageDraw.Draw(sheet)
        label = ImageFont.load_default(size=15)
        for index, (name, key, tile) in enumerate(tiles):
            sheet.paste(tile, (index * width, 22))
            draw.text(
                (index * width + 6, 3),
                f"{name}  score {stills[key]['cutout']['score']}",
                fill=(230, 230, 230),
                font=label,
            )
        path = self._workdir("custom-components") / f"{item.item_id}-cutouts.jpg"
        sheet.save(path, "JPEG", quality=85)
        return path

    def _sheet_moments(self, timeline, item):
        """The frames of an effect's check sheet, relative to its start, and the cut it crosses, if any."""
        last = item.duration_frames - 1
        # Spend the local frame samples on the effect's boundaries and the cut it carries.
        cut = next(
            (
                clip.start_frame - item.start_frame
                for clip in self._video().items
                if item.start_frame < clip.start_frame <= item.start_frame + last
            ),
            None,
        )
        moments = [
            offset
            for offset in sheet_offsets(item.duration_frames, cut)
            if 0 <= item.start_frame + offset < timeline.duration_frames
        ]
        return moments, cut

    def _custom_still(self, revision_id, item):
        """What the Agent looks at after saving: the graphic at rest over the actual footage, large enough
        to judge legibility, and a sheet of frames from entry to exit, so it can judge the motion too."""
        import base64
        from io import BytesIO

        from PIL import Image, ImageDraw, ImageFont

        from clipen.rendering import custom_components

        from .visual_preview import frame

        timeline = self._timeline()
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        last = item.duration_frames - 1
        moments, cut = self._sheet_moments(timeline, item)
        middle = item.duration_frames // 2
        # Every frame of the design the sheet shows, drawn in one Chrome run rather than one run each.
        custom_components.frames(
            timeline, item, load_style(self, item.style_id), [m for m in {*moments, middle} if 0 <= m <= last]
        )
        footage_frames = set()

        def picture(relative):
            try:
                still = frame(self.repository, self.project_id, self.run_id, revision_id, item.start_frame + relative)
                with Image.open(BytesIO(base64.b64decode(still["image_data_url"].split(",", 1)[1]))) as image:
                    footage_frames.add(relative)
                    return image.convert("RGB")
            except ProjectError:
                # A gap or unavailable source affects only this sample.
                pass
            image = Image.new("RGBA", (timeline.width, timeline.height), (128, 128, 128, 255))
            if 0 <= relative <= last:
                custom_components.draw(ImageDraw.Draw(image), timeline, item, load_style(self, item.style_id), relative)
            image = image.convert("RGB")
            image.thumbnail((960, 960))
            return image

        folder = self._workdir("custom-components")
        name = f"{item.item_id}-{revision_id[-12:]}"
        # Each sample decodes its own footage frame; a few at once keep the sheet from waiting on each in turn.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            drawn = dict(zip([middle, *moments], pool.map(picture, [middle, *moments])))
        resting = drawn[middle]
        tiles = [(relative, drawn[relative]) for relative in moments]
        still = folder / f"{name}.jpg"
        resting.save(still, "JPEG", quality=88)
        width = 240
        height = round(width * tiles[0][1].height / tiles[0][1].width)
        columns = 5
        rows = (len(tiles) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * width, rows * (height + 22)), (16, 16, 18))
        label = ImageFont.load_default(size=15)
        draw = ImageDraw.Draw(sheet)
        for index, (relative, image) in enumerate(tiles):
            x, y = index % columns * width, index // columns * (height + 22)
            sheet.paste(image.resize((width, height)), (x, y + 22))
            background = "footage" if relative in footage_frames else "design only"
            draw.text(
                (x + 6, y + 3),
                f"{(item.start_frame + relative) / fps:.2f}s  {background}",
                fill=(230, 230, 230),
                font=label,
            )
        frames = folder / f"{name}-motion.jpg"
        sheet.save(frames, "JPEG", quality=80)
        return (still, frames), {
            "samples": [
                {"frame": item.start_frame + relative, "has_footage": relative in footage_frames}
                for relative in moments
            ],
            "crossed_cut_frame": None if cut is None else item.start_frame + cut,
            "coverage": "local composited stills; check the final render separately for playback and audio",
        }

    def _production_remove_program_component(self, args):
        with self._timeline_lock():
            return self._remove_component(args)

    def _remove_component(self, args):
        timeline = self._timeline()
        if not any(
            i.item_id == args["element_id"]
            for t in timeline.tracks
            if (t.track_id == "program-components" or t.track_id.startswith("program-components-"))
            for i in t.items
        ):
            raise ProjectError("component_not_found", "找不到這個畫面效果。", status_code=404)
        return self._save(
            replace(
                timeline,
                tracks=tuple(
                    replace(t, items=tuple(i for i in t.items if i.item_id != args["element_id"]))
                    for t in timeline.tracks
                ),
            ),
            args["summary"],
        )


SHEET_STEPS = 10


def sheet_offsets(duration_frames, cut=None):
    """Frames for an effect's check sheet, relative to its start: the footage either side, evenly spaced
    frames through the whole effect so a mask or wipe is seen mid-move, and both sides of a crossed cut."""
    last = duration_frames - 1
    steps = min(duration_frames, SHEET_STEPS)
    through = {round(last * i / (steps - 1)) for i in range(steps)} if steps > 1 else {0}
    around = {cut - 1, cut} if cut is not None else set()
    return sorted({-1, last + 1} | through | around)


def _custom_problem(error):
    """What went wrong with an Agent's page, in words it can act on."""
    detail = f"（{error.detail}）" if getattr(error, "detail", "") else ""
    return {
        "custom_component_html_missing": "請提供畫面效果的 HTML。",
        "custom_component_html_too_large": "畫面效果頁面超過 200 KB，請精簡或改用向量繪製。",
        "custom_component_empty": "頁面在開頭、中間和結尾都沒有畫出任何東西；請確認元素可見，背景以外的地方保持透明。",
        "custom_component_load_timeout": "頁面在 10 秒內沒有載入完成，可能有無窮迴圈或等待網路。",
        "custom_component_load_failed": "頁面載入失敗" + detail + "。",
        "custom_component_script_error": "頁面的程式出錯" + detail + "。",
        "component_still_missing": "這個畫面效果用到的定格畫面檔不見了"
        + detail
        + "，也無法從素材重新擷取（素材可能已移動或變更，或重新去背跟丟了物件）。頁面本身沒有問題：請重新擷取定格畫面"
        "（update_custom_component 帶入同樣的 stills），不要改寫頁面。",
        "custom_component_frame_timeout": "有一格超過 10 秒還沒畫完；clipenFrame 要能直接畫出指定的那一格。",
        "custom_component_too_slow": "整個畫面效果平均每格要畫超過 5 秒。效果可以保留，但請讓濾鏡的範圍貼著畫面，"
        "雜訊、扭曲與模糊只作用在需要的區域，或降低層數與模糊強度。",
        "custom_component_renderer_missing": "這台電腦沒有可用的 Chrome，無法繪製畫面效果" + detail + "。",
    }.get(error.code, "畫面效果繪製失敗" + detail + "。")


def load_style(tools, style_id):
    from .production_media import load_text_styles

    return load_text_styles(tools.repository.projects, tools.project_id)[style_id]


def _cutout_warnings(box, report, frames):
    """What in a cutout's result usually means the wrong thing was lifted, said so the Agent fixes it first."""
    warnings = []
    x0, y0, x1, y1 = box
    if (x1 - x0) * (y1 - y0) > 0.5:
        warnings.append("框住了大半個畫面，模型容易選到背景或好幾樣東西；只框住要取出的那一個物件再取一次。")
    if report.get("coverage", 0) > 0.4:
        warnings.append(
            "取出的範圍佔畫面四成以上，可能多帶了背景；看去背檢查圖的座標網格，用 exclude 點掉背景雜塊，不要為了避開雜塊把手臂或身體切掉。"
        )
    if report.get("pieces", 1) > 1:
        warnings.append(
            "取出的物件分成好幾塊，可能混進了旁邊的背景；從去背檢查圖讀出雜塊座標加到 exclude，或確認每一塊都屬於這個物件。"
        )
    lost = report.get("lost_frames") or []
    if lost and lost[0] < frames * 2 / 3:
        warnings.append(
            f"第 {lost[0]} 格之後就跟丟了（共 {frames} 格）：換一段物件比較完整、沒被擋住的時間，"
            "或把框縮小到只有物件，或縮短 follow_frames。"
        )
    return {"warnings": warnings} if warnings else {}
