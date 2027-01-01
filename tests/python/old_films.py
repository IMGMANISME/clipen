"""Films as earlier versions of Clipen made them: shot by shot on the timeline, with the AI's tools of that time.

Those tools are gone from Clipen, but the films they made still open, play, are edited by hand and exported. So a test lays
one down here the way it was kept, and what it then checks is Clipen's own."""

import json
import re
from dataclasses import replace
from fractions import Fraction

from clipen.domain import ClipSource, EffectRequest, MediaClip, Rational, SourceSpan, TextClip, Track, TrackKind
from clipen.editing import EditAgentTools
from clipen.editing.agent_models import ToolResult
from clipen.finishing.models import digest

BY_HAND = {
    "restore_revision", "edit_component", "edit_component_look", "remove_program_component", "edit_caption", "remove_caption", "add_captions",
    "slip_clip", "join_shots",
}  # fmt: skip


class OldFilmTools(EditAgentTools):
    """The tools of a film, and what laid it down."""

    def call(self, name, arguments):
        if name in BY_HAND:
            return super().call(name, arguments)
        given = dict(arguments)
        self._expected_revision_id = given.pop("expected_revision_id", None)
        given.pop("mutation_id", None)
        summary = given.pop("summary", "舊的剪法")
        try:
            return getattr(self, "lay_" + name)(summary=summary, **given)
        finally:
            self._expected_revision_id = None

    @property
    def _known(self):
        return self._workdir("analysis") / "ranges.json"

    def lay_list_source_media(self, summary=None):
        return ToolResult({"sources": self._source_rows()})

    def lay_register_source_range(self, ranges, summary=None):
        known = json.loads(self._known.read_text()) if self._known.exists() else {}
        told = []
        for one in ranges:
            row = next(
                r
                for r in self._source_rows()
                if (r["version_id"], r["stream_index"]) == (one["version_id"], one["stream_index"])
            )
            base = Fraction(row["time_base"]["num"], row["time_base"]["den"])
            start = int(row["start_pts"]) + round(Fraction(str(one["start_offset_seconds"])) / base)
            end = min(int(row["end_pts"]), start + round(Fraction(str(one["duration_seconds"])) / base))
            span = SourceSpan(
                row["version_id"], row["stream_index"], str(start), str(end), Rational(base.numerator, base.denominator)
            )
            name = "candidate-" + digest(span.to_storage())[:32]
            known[name] = span.to_storage()
            told.append({"candidate": {"candidate_id": name}, "source": span.to_storage()})
        self._known.write_text(json.dumps(known))
        return ToolResult({"candidates": told})

    def lay_set_canvas(self, width, height, summary):
        return self._save(replace(self._timeline(), width=width, height=height), summary)

    def lay_replace_sequence(self, clips, summary, reprise_reason=None):
        timeline, known, laid, at = self._timeline(), json.loads(self._known.read_text()), [], 0
        fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
        for number, one in enumerate(clips, 1):
            whole = SourceSpan.from_storage(known[one["candidate_id"]])
            unit = Fraction(whole.time_base.numerator, whole.time_base.denominator)
            start = int(whole.start_pts) + round(Fraction(str(one.get("start_offset_seconds", 0))) / unit)
            longest = (int(whole.end_pts) - start) * unit
            seconds = min(longest, Fraction(str(one.get("duration_seconds", float(longest)))))
            span = replace(whole, start_pts=str(start), end_pts=str(start + round(seconds / unit)))
            frames = max(1, round(seconds * fps))
            laid.append(MediaClip(f"agent-video-{number:04d}", at, frames, ClipSource(span)))
            at += frames
        return self._save(
            replace(timeline, tracks=(Track("video-main", TrackKind.VIDEO, tuple(laid)),), duration_frames=at), summary
        )

    def _shots_now(self, shots, summary):
        """The same film with other shots, or other lengths of them; words and graphics go with the shot they were on."""
        from clipen.editing.production_media import load_text_styles

        timeline, before = self._timeline(), {i.item_id: i for i in self._video().items}
        at, laid = 0, []
        for shot in shots:
            laid.append(replace(shot, start_frame=at))
            at += shot.duration_frames
        now, styles = {i.item_id: i for i in laid}, load_text_styles(self.repository.projects, self.project_id)
        tracks = [replace(self._video(), items=tuple(laid))]
        for track in timeline.tracks:
            if track.kind is TrackKind.VIDEO:
                continue
            kept = []
            for item in track.items:
                on = styles.get(item.style_id, {}).get("anchor_item_id") or next(
                    i.item_id
                    for i in before.values()
                    if i.start_frame <= item.start_frame < i.start_frame + i.duration_frames
                )
                if on in now:
                    start = item.start_frame - before[on].start_frame + now[on].start_frame
                    if start < now[on].start_frame + now[on].duration_frames:
                        kept.append(
                            replace(item, start_frame=start, duration_frames=min(item.duration_frames, at - start))
                        )
            if kept:
                tracks.append(replace(track, items=tuple(sorted(kept, key=lambda i: i.start_frame))))
        return self._save(replace(timeline, tracks=tuple(tracks), duration_frames=at), summary)

    def lay_trim_clip(self, item_id, start_offset_frames, duration_frames, summary):
        shot, rate = self._item(item_id), self._timeline().frame_rate
        span, fps = shot.source.span, Fraction(rate.numerator, rate.denominator)
        unit = Fraction(span.time_base.numerator, span.time_base.denominator)
        start = int(span.start_pts) + round(start_offset_frames / fps / unit)
        cut = replace(span, start_pts=str(start), end_pts=str(start + round(duration_frames / fps / unit)))
        shot = replace(shot, duration_frames=duration_frames, source=ClipSource(cut))
        return self._shots_now([shot if i.item_id == item_id else i for i in self._video().items], summary)

    def lay_reorder_clips(self, item_ids, summary):
        shots = {i.item_id: i for i in self._video().items}
        return self._shots_now([shots[i] for i in item_ids], summary)

    def lay_remove_item(self, item_id, summary):
        if item_id not in {i.item_id for i in self._video().items}:
            timeline = self._timeline()
            left = tuple(replace(t, items=tuple(i for i in t.items if i.item_id != item_id)) for t in timeline.tracks)
            return self._save(replace(timeline, tracks=left), summary)
        return self._shots_now([i for i in self._video().items if i.item_id != item_id], summary)

    def _with_effect(self, item_ids, effect_id, parameters, summary):
        """Shots with this done to them, in place of what of its kind was there."""
        timeline = self._timeline()

        def done(item):
            if item.item_id not in item_ids:
                return item
            others = tuple(e for e in item.effects if e.effect_id != effect_id)
            return replace(item, effects=(*others, EffectRequest(effect_id, parameters)))

        tracks = tuple(replace(t, items=tuple(done(i) for i in t.items)) for t in timeline.tracks)
        return self._save(replace(timeline, tracks=tracks), summary)

    def lay_set_color_grade(self, summary, item_id=None, item_ids=(), **grade):
        grade = {"contrast": 1, "saturation": 1, "brightness": 0, **grade}
        return self._with_effect(item_ids or [item_id], "video.grade", grade, summary)

    def lay_set_source_audio(self, summary, mode, gain_db=0, item_id=None, item_ids=()):
        return self._with_effect(item_ids or [item_id], "audio.source", {"mode": mode, "gain_db": gain_db}, summary)

    def lay_set_mosaic(self, summary, item_id, regions):
        return self._with_effect([item_id], "video.mosaic", {"regions": regions}, summary)

    def lay_place_audio(self, summary, item_id, **layer):
        had = [e.parameters["layers"] for e in self._item(item_id).effects if e.effect_id == "audio.layers"]
        layers = [one for one in (had[0] if had else ()) if one["layer_id"] != layer["layer_id"]] + [layer]
        return self._with_effect([item_id], "audio.layers", {"layers": layers}, summary)

    def lay_replace_subtitles(self, summary, captions, allow_asr_draft=False):
        """Lines of what is said, each cut as its row says, in the design of the film."""
        from clipen.editing.caption_lines import held
        from clipen.editing.program_subtitles import make_subtitle_items

        heard = {c["cue_id"]: c for c in self.list_transcripts({"include_drafts": allow_asr_draft}).payload["cues"]}
        laid, timeline = [], self._timeline()
        for number, row in enumerate(captions):
            again = sum(r["cue_id"] == row["cue_id"] for r in captions) > 1
            laid.extend(make_subtitle_items(self, heard[row["cue_id"]], row, number if again else None))
        laid = held(laid, self._video().items, timeline.frame_rate.numerator / timeline.frame_rate.denominator, None)
        others = tuple(t for t in timeline.tracks if t.track_id != "agent-subtitles")
        words = (Track("agent-subtitles", TrackKind.TITLE, tuple(laid)),) if laid else ()
        return self._save(replace(timeline, tracks=others + words), summary)

    def lay_set_component_look(self, summary, **look):
        from clipen.editing import component_looks

        return self._apply_look(component_looks.normalize(look), summary)

    def lay_add_custom_component(self, summary, html, fields=None, look_id=None, stills=None, name="畫面效果", **where):
        """A graphic somebody designed as a page, with what a person may change of it."""
        from free_designs import place

        from clipen.editing import component_looks

        marked = re.findall(r'data-clipen-text="([^"]+)"(?: data-clipen-label="([^"]+)")?[^>]*>([^<]*)<', html)
        texts = [{"key": key, "label": label or key, "value": words.strip()} for key, label, words in marked]
        extra = {
            "html": html,
            "fields": fields or {"texts": texts, "colors": [], "fonts": []},
            **({"look": component_looks.current(self)[look_id]} if look_id else {}),
            **({"stills": self._stills(stills)} if stills else {}),
        }
        where = {
            k: v for k, v in where.items() if k in ("element_id", "item_id", "start_offset_frames", "duration_frames")
        }
        return place(self, text=name, summary=summary, extra=extra, **where)

    def _stills(self, wanted):
        """Freeze frames of the film's own shots, kept where graphics look for them."""
        from clipen.editing.production_media import still_frames

        found = {}
        for one in wanted:
            item = self._item(one["item_id"])
            taken = still_frames(
                self.media, self.project_id, item, self._timeline(), one["offset_frames"], 1, self._cancel_event()
            )
            found[one["key"]] = {"file": taken[0], "item_id": item.item_id, "offset_frames": one["offset_frames"]}
        return found

    def lay_draw(self, summary, name, item_id, from_seconds=0, seconds=None, **settings):
        """Words or a shape drawn on one shot."""
        from clipen import post

        shot, rate = self._post_shot(item_id), float(self._paint_rate())
        start = round(from_seconds * rate)
        length = shot.duration_frames - start if seconds is None else round(seconds * rate)
        words = settings.get("text")
        look = settings.get("colour", "#f6f1e7")
        made = {
            "kind": "program_component",
            "component_id": post.DRAWN,
            "name": name,
            "settings": settings,
            "anchor_item_id": shot.item_id,
            "start_offset_frames": start,
            "category": "text" if words else "picture",
            "x": 0,
            "y": 0,
            "fields": {
                "texts": [{"key": "it", "label": "文字", "value": words}] if words else [],
                "colors": [{"key": "it", "label": "顏色", "value": look}],
                "fonts": [],
                "faces": [],
                "sizes": [{"key": "it", "label": "大小", "value": 1}],
            },
        }
        identifier = "drawn-" + digest(name)[:12]
        item = TextClip(identifier, shot.start_frame + start, length, words or name, post.STYLE + digest(made)[:24])
        return self._placed(item, made, summary)

    def _placed(self, item, made, summary):
        from clipen.editing.production_media import keep_text_styles, load_text_styles

        styles = load_text_styles(self.repository.projects, self.project_id)
        keep_text_styles(self.repository.projects, self.project_id, {**styles, item.style_id: made})
        return self._save(replace(self._timeline(), tracks=self._component_lanes(item)), summary)

    def lay_painting(self, summary, name, start_frame, duration_frames, clips, files):
        """A stretch of the film painted anew from its own footage. clips: the shots it reads, by their numbers."""
        from clipen import painting

        shots = self._video().items
        on = next(i for i in reversed(shots) if i.start_frame <= start_frame)
        painted = {"duration_frames": duration_frames, "clips": {k: shots[n].item_id for k, n in clips.items()}}
        made = {
            **self._as_component(painting.KIND, on, start_frame),
            "category": "transition",
            "painting": {**painted, "materials": {}, "files": files},
        }
        return self._placed(
            TextClip("painted", start_frame, duration_frames, name, painting.STYLE + digest(made)[:24]), made, summary
        )

    def lay_lettering(self, summary, name, start_frame, duration_frames, words, files):
        """Words drawn over the film by a small program of their own."""
        from clipen.rendering import custom_components

        on = next(i for i in reversed(self._video().items) if i.start_frame <= start_frame)
        made = {
            **self._as_component(custom_components.CUSTOM, on, start_frame),
            "category": "text",
            "drawing": {"files": files, "materials": {}, "words": words, "colors": []},
        }
        said = lambda key: [{"key": w["key"], "label": w["label"], "value": w[key]} for w in words]  # noqa: E731
        made["fields"] = {
            "texts": said("text"),
            "colors": said("color"),
            "fonts": [w["font"] for w in words],
            "faces": said("font"),
            "sizes": [{"key": w["key"], "label": w["label"], "value": 1} for w in words],
        }
        item = TextClip("title", start_frame, duration_frames, name, "agent.component." + digest(made)[:24])
        custom_components.check(self._timeline(), item, made)
        return self._placed(item, made, summary)

    def _as_component(self, kind, on, start_frame):
        skill = self._skill_value()
        return {
            "kind": "program_component",
            "component_id": kind,
            "skill_id": skill["skill_id"],
            "skill_version": skill["version"],
            "skill_hash": skill["content_hash"],
            "anchor_item_id": on.item_id,
            "start_offset_frames": start_frame - on.start_frame,
            "x": 0,
            "y": 0,
        }
