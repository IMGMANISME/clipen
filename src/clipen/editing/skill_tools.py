"""Skill discovery and source-anchored programme graphics exposed via MCP."""

import hashlib
import os
from dataclasses import replace

from clipen import on_disk, post
from clipen.domain import TextClip, Track, TrackKind
from clipen.painting import painted_items
from clipen.painting.lettering import SCALES, is_lettering
from clipen.projects import ProjectError
from clipen.skills.catalog import HEAR, JOIN, SEE, WORDS

from .agent_models import ToolResult

# The colours a person may change on a graphic: its accent, its light and its dark colour.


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

    # What a new film, a stage of one an earlier version began, and a revision (None) read first besides SKILL.md.
    _TURN_REFERENCES = {
        "film": (SEE, HEAR, "references/footage.md", "components/post.md"),
        "screen": (SEE, HEAR, "references/footage.md"),
        "sample": (JOIN, HEAR, WORDS, "references/captions.md"),
        "cut": (JOIN, HEAR, "references/captions.md"),
        "effects": (SEE, WORDS),
        "finish": ("references/delivery.md",),
        None: ("references/delivery.md",),
    }
    # One read has to stay under what an AI may open in one piece, about 25 000 tokens.
    _TURN_CHARACTERS = 18_000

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
        if profile.get("component_id") not in ("custom", post.DRAWN):
            raise ProjectError(
                "component_retired",
                "這個畫面效果是舊版做的，不能再修改，只能拿掉。",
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
        edits = {
            kind: dict((profile.get("edits") or {}).get(kind, {})) for kind in ("texts", "colors", "fonts", "sizes")
        }
        for kind, check_value, problem in (
            ("texts", lambda v: isinstance(v, str) and v.strip() and len(v) <= 120, "文字不能空白，最多 120 個字。"),
            (
                "colors",
                lambda v: (
                    isinstance(v, str)
                    and len(v) == 7
                    and v[0] == "#"
                    and all(c in "0123456789abcdefABCDEF" for c in v[1:])
                ),
                "顏色格式不正確。",
            ),
            # Only what is drawn with the brush keeps its typeface and size apart from the drawing.
            ("fonts", lambda v: v in self._typefaces(), "沒有這個字型。"),
            (
                "sizes",
                lambda v: not isinstance(v, bool) and isinstance(v, (int, float)) and SCALES[0] <= v <= SCALES[1],
                "大小要在原本的 0.4 到 2.5 倍之間。",
            ),
        ):
            given = args.get(kind)
            if given is None:
                continue
            designed = {f["key"]: f["value"] for f in fields.get({"fonts": "faces"}.get(kind, kind)) or ()}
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
            plain = {"texts": str.strip, "colors": str.lower}.get(kind, lambda v: v)
            edits[kind] = {k: plain(v) for k, v in given.items() if plain(v) != designed[k]}
        changed.pop("edits", None)
        if any(edits.values()):
            changed["edits"] = {kind: values for kind, values in edits.items() if values}
        draft = replace(
            item,
            start_frame=shot.start_frame + start,
            duration_frames=duration,
            style_id=(post.STYLE if post.is_drawn(item) else "agent.component.") + digest(changed)[:24],
        )
        if post.is_drawn(item):
            from clipen.post import edited

            self._drawn_by_hand(draft, changed)
            # The timeline calls it by the words it shows.
            words = " ".join(str(edited.settings(changed).get("text") or "").split())
            return replace(draft, text=words[:200] or item.text), changed, item
        if not checked:
            return draft, changed, item
        try:
            custom_components.check(timeline, draft, changed)
        except custom_components.CustomRenderError as error:
            raise ProjectError(error.code, _custom_problem(error), status_code=422) from error
        return draft, changed, item

    def _drawn_by_hand(self, draft, changed):
        """Whether a thing drawn into the picture can be drawn as a person's changes leave it."""
        from clipen.post import drawn, edited
        from clipen.post.recipe import fonts
        from clipen.post.ways import Unclear

        said, rate = edited.settings(changed), float(self._paint_rate())
        try:
            drawn.fonts(fonts())
            one = drawn.Drawn(
                {k: v for k, v in said.items() if v is not None}, draft.duration_frames / rate, rate, "it"
            )
            drawn.layer([(one, one.length / 2, None, (320, 180))], 320, 180)
        except Unclear as error:
            raise ProjectError("component_field_invalid", f"這樣改畫不出來：{error}", status_code=422) from error

    def _typefaces(self):
        from clipen.rendering import fetched_fonts
        from clipen.rendering.custom_components import FONT_CHOICES

        return {*FONT_CHOICES, *fetched_fonts.available()}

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
        from .production_media import keep_text_styles, load_text_styles

        draft, profile = self._caption_draft(args)
        current = next(i for t in self._timeline().tracks for i in t.items if i.item_id == draft.item_id)
        if (draft.text, draft.style_id) == (current.text, current.style_id):
            raise ProjectError("caption_unchanged", "沒有任何變動。", status_code=422)
        if profile is not None:
            styles = load_text_styles(self.repository.projects, self.project_id)
            styles[draft.style_id] = profile
            keep_text_styles(self.repository.projects, self.project_id, styles)
        tracks = tuple(
            replace(t, items=tuple(draft if i.item_id == draft.item_id else i for i in t.items))
            if t.track_id == "agent-subtitles"
            else t
            for t in self._timeline().tracks
        )
        return self._save(replace(self._timeline(), tracks=tracks), args.get("summary") or "使用者修改字幕")

    def _remove_caption(self, args):
        """A person takes one caption out; what is said there stays as it is."""
        return self._taken_out(args, lambda track_id: track_id == "agent-subtitles", "caption_not_found", "找不到這句字幕。")

    def _add_captions(self, args):
        """A person has listened to lines Clipen was not sure of, and says what they are."""
        from .left_out import captions_by_person

        self._require_keys(args, {"lines"}, optional={"summary"})
        return self._save(captions_by_person(self, args["lines"]), "使用者補上字幕")

    def _edit_component(self, args):
        """A person changes one programme graphic: wording, place, look, typeface or timing."""
        from .production_media import keep_text_styles, load_text_styles

        draft, profile, item = self._component_draft(args)
        if profile.get("holds") and (draft.start_frame, draft.duration_frames) != (
            item.start_frame,
            item.duration_frames,
        ):
            from clipen.finishing.models import digest

            profile = {
                **profile,
                "holds": self._component_holds(None, profile["holds"], draft.start_frame, draft.duration_frames),
            }
            draft = replace(draft, style_id="agent.component." + digest(profile)[:24])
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
        keep_text_styles(self.repository.projects, self.project_id, styles)
        return self._save(replace(self._timeline(), tracks=tracks), args.get("summary") or "使用者修改畫面效果")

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
        from .production_media import keep_text_styles, load_text_styles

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
        keep_text_styles(self.repository.projects, self.project_id, styles)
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
        earliest = 0
        if post.is_drawn(item):
            from .post_tools import _early

            earliest = -min(shot.start_frame, _early(shot, self._paint_rate()))
        if (
            any(isinstance(v, bool) or not isinstance(v, int) for v in (start, duration))
            or not earliest <= start < shot.duration_frames
            or duration < 6
            or shot.start_frame + start + duration > self._timeline().duration_frames
        ):
            raise ProjectError(
                "component_time_out_of_bounds",
                "畫面效果要從這個鏡頭裡開始、在影片結束前結束，至少顯示 0.2 秒。",
                status_code=422,
            )
        return shot, start, duration

    def _component_tracks(self, timeline=None):
        return [
            t
            for t in (timeline or self._timeline()).tracks
            if t.track_id == "program-components" or t.track_id.startswith("program-components-")
        ]

    def _component_lanes(self, item, lane=None, timeline=None):
        """The timeline's tracks with item placed. Graphics keep their lanes; ones that overlap in time sit on
        separate lanes, and a later lane is drawn on top. lane asks for a particular lane (0 is the lowest)."""
        timeline = timeline or self._timeline()
        components = lambda track: (
            track.track_id == "program-components" or track.track_id.startswith("program-components-")
        )
        tracks = tuple(t for t in timeline.tracks if not components(t))
        placed = self._component_tracks(timeline)
        lanes = [[i for i in t.items if i.item_id != item.item_id] for t in placed]
        here = next((n for n, t in enumerate(placed) if any(i.item_id == item.item_id for i in t.items)), None)
        free = lambda n: (
            n < len(lanes)
            and all(
                i.start_frame + i.duration_frames <= item.start_frame
                or item.start_frame + item.duration_frames <= i.start_frame
                for i in lanes[n]
            )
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
        timeline = self._timeline()
        shots = {i.item_id: i for i in self._video().items}
        result = {}
        for track in self._component_tracks():
            for item in track.items:
                profile = styles.get(item.style_id, {})
                shot = shots.get(profile.get("anchor_item_id"))
                if (
                    profile.get("kind") != "program_component"
                    or profile.get("component_id") not in ("custom", post.DRAWN)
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
                    # Drawn with the brush: its typeface and size can be changed too, and Clipen draws it again.
                    "drawn": is_lettering(profile) or post.is_drawn(item),
                    # Part of the picture itself: shown a frame at a time while it is changed, as the film has it.
                    "in_picture": post.is_drawn(item),
                    "shot_start_frame": shot.start_frame,
                    "shot_duration_frames": shot.duration_frames,
                }
        from clipen.rendering import fetched_fonts

        fetched = {family: f"{family}（Google Fonts）" for family in fetched_fonts.available()}
        return {
            "looks": component_looks.listing(self),
            "font_choices": [{"family": f, "label": l} for f, l in {**FONT_CHOICES, **fetched}.items()],
            "components": result,
            # Painted into the picture itself: shown on the timeline, changed only by asking the AI.
            "paintings": [i.item_id for i in painted_items(timeline)],
        }

    def _component_holds(self, wanted, kept, start_frame, duration_frames):
        """The places a graphic holds on to, over the frames it shows; kept ones are followed again when the
        graphic or the shot changed. A place whose shot is gone goes with it."""
        from .holds import component_holds, specs

        shots = {i.item_id: i for i in self._video().items}
        if wanted is None:
            wanted = [spec for spec in specs(kept) if spec["item_id"] in shots]
        return component_holds(self, wanted, shots.get, start_frame, duration_frames) if wanted else {}

    @staticmethod
    def _keep_still(data, suffix=".png"):
        from clipen.rendering.custom_components import still_root

        folder = still_root()
        on_disk.folder(folder, mode=0o700)
        file = hashlib.sha256(data).hexdigest()[:24] + suffix
        if not (folder / file).is_file():
            partial = folder / f".{file}.part"
            partial.write_bytes(data)
            os.replace(partial, folder / file)
        return file

    def _remove_component(self, args):
        own = lambda track_id: track_id == "program-components" or track_id.startswith("program-components-")
        return self._taken_out(args, own, "component_not_found", "找不到這個畫面效果。")

    def _taken_out(self, args, own, code, lacking):
        self._require_keys(args, {"element_id", "summary"})
        timeline = self._timeline()
        if not any(i.item_id == args["element_id"] for t in timeline.tracks if own(t.track_id) for i in t.items):
            raise ProjectError(code, lacking, status_code=404)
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


def _custom_problem(error):
    """What went wrong with an Agent's page, in words it can act on."""
    detail = f"（{error.detail}）" if getattr(error, "detail", "") else ""
    return {
        "custom_component_letters_missing": "這個字型沒有這幾個字："
        + str(getattr(error, "detail", "")).replace("\n", "，缺 ")
        + "。請換一個字型，或改用別的字。",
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
