"""Executable production tools. The model chooses actions; this layer owns IO and revisions."""

import json
import os
import threading
from dataclasses import replace
from fractions import Fraction

from clipen.domain import ClipSource, MediaClip, TextClip, Track, TrackKind
from clipen.projects import ProjectError

from .agent_models import ToolResult
from .refinement_references import without_notes


def problem(message):
    return ProjectError("agent_input_invalid", message, status_code=422)


class ProductionTools:
    def _timeline(self):
        return self.repository.current_revision(self.project_id, self.run_id).timeline

    def _save(self, timeline, summary, **details):
        revision, created = self.repository.save_revision(
            self.project_id,
            self.run_id,
            timeline,
            summary,
            expected_revision_id=getattr(self, "_expected_revision_id", None),
            allow_user_edit=getattr(self, "_user_edit", False),
        )
        return ToolResult({"revision": revision.to_public(), "created": created, **details})

    def _video(self):
        return next(t for t in self._timeline().tracks if t.kind is TrackKind.VIDEO)

    def _item(self, item_id):
        for t in self._timeline().tracks:
            for item in t.items:
                if item.item_id == item_id:
                    return item
        raise ProjectError(
            "timeline_item_not_found", f"找不到片段 {item_id}；也可以用 #3 指第三顆鏡頭。", status_code=404
        )

    def list_transcripts(self, args):
        from .production_media import transcript_cues

        timeline = self._timeline()
        if args.get("candidate_id"):
            candidate = self._candidate(args["candidate_id"])
            span = candidate.source
            if candidate.media_kind != "video":
                raise problem("候選字幕目前需要影片來源。")
            frames = max(
                1,
                round(
                    span.duration_pts
                    * Fraction(span.time_base.numerator, span.time_base.denominator)
                    * Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
                ),
            )
            timeline = replace(
                timeline,
                duration_frames=frames,
                tracks=(
                    Track(
                        "source-inspection",
                        TrackKind.VIDEO,
                        (MediaClip(candidate.candidate_id, 0, frames, ClipSource(span)),),
                    ),
                ),
            )
        cues, limitations = transcript_cues(
            self.repository.projects,
            self.project_id,
            timeline,
            **({"include_drafts": True} if args.get("include_drafts") else {}),
        )
        from .evidence_jobs import local_cues

        local, local_limits = local_cues(self, timeline, include_drafts=args.get("include_drafts", False))
        if local:
            cues = [
                c
                for c in cues
                if not any(
                    c["item_id"] == l["item_id"]
                    and c["start_frame"] < l["start_frame"] + l["duration_frames"]
                    and l["start_frame"] < c["start_frame"] + c["duration_frames"]
                    for l in local
                )
            ] + local
            cues.sort(key=lambda c: c["start_frame"])
        limitations += local_limits
        return ToolResult(
            {
                "cues": cues,
                "limitations": limitations,
                "policy": "Complete source utterances only. asr_draft is provisional, never human-approved. No fabricated speech.",
            }
        )

    def _asset_store(self):
        from .production_media import AgentAudioStore

        return AgentAudioStore(self.repository.projects, self.project_id)

    def render_issues(self):
        """What keeps this version from being made into a film at all. How it looks and what it lacks is the person's to judge."""
        from clipen.finishing.audio import open_asset

        from .production_media import load_text_styles, validate_production_timeline

        timeline = self._timeline()
        issues = validate_production_timeline(timeline)
        styles = load_text_styles(self.repository.projects, self.project_id)
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        for track in timeline.tracks:
            for item in track.items:
                if (
                    isinstance(item, TextClip)
                    and item.style_id.startswith("agent.text.")
                    and item.style_id not in styles
                ):
                    issues.append({"code": "text_style_missing", "item_id": item.item_id})
                for effect in item.effects if isinstance(item, MediaClip) else ():
                    for layer in effect.parameters["layers"] if effect.effect_id == "audio.layers" else ():
                        try:
                            fd, asset = open_asset(self._asset_store().context(layer["asset_id"]), layer["asset_id"])
                            os.close(fd)
                        except ProjectError as error:
                            issues.append({"code": error.code, "layer_id": layer["layer_id"]})
                            continue
                        ends = item.start_frame + layer["start_frame"] + layer["duration_frames"]
                        heard_to = layer["source_offset_seconds"] + layer["duration_frames"] / fps
                        if ends > timeline.duration_frames or heard_to > asset["duration_seconds"]:
                            issues.append({"code": "audio_out_of_bounds", "layer_id": layer["layer_id"]})
        return issues

    def _restore_revision(self, args):
        self._require_keys(args, {"revision_id", "summary"})
        with self.repository.projects.connect(self.project_id) as db:
            row = db.execute(
                "SELECT payload_json FROM edit_agent_revisions WHERE revision_id=? AND run_id=?",
                (args["revision_id"], self.run_id),
            ).fetchone()
        if row is None:
            raise problem("版本不屬於這次剪輯。")
        from clipen.domain import EditTimeline

        return self._save(EditTimeline.from_payload(json.loads(row["payload_json"])), args["summary"])

    def export_edit(self):
        from .production_media import atomic_json

        revision = self.repository.current_revision(self.project_id, self.run_id)
        assets = self._asset_store().public_assets()
        used = {
            l["asset_id"]
            for t in revision.timeline.tracks
            for i in t.items
            if isinstance(i, MediaClip)
            for e in i.effects
            if e.effect_id == "audio.layers"
            for l in e.parameters["layers"]
        }
        credits = [a["provenance"] for a in assets if a["asset_id"] in used]
        path = self._workdir("exports") / (revision.revision_id + ".json")
        from .production_media import load_text_styles
        from .production_requirements import production_contents
        from .program_story import read_episode
        from .program_subtitles import subtitle_status

        styles = load_text_styles(self.repository.projects, self.project_id)
        used_styles = {i.style_id for t in revision.timeline.tracks if t.kind is TrackKind.TITLE for i in t.items}
        atomic_json(
            path,
            {
                "timeline": revision.timeline.to_payload(),
                "credits": credits,
                "text_styles": {k: v for k, v in styles.items() if k in used_styles},
                "production_contents": production_contents(
                    self.repository.projects, self.project_id, revision.timeline
                ),
                "production_skill": self._skill_value(),
                "production_intent": without_notes(self._session_value()["intent"]),
                "creative_direction": self.repository.creative_direction(self.project_id, self.run_id),
                "episode": read_episode(self.repository.projects, self.project_id, self.run_id, revision.timeline),
                "subtitle_review": subtitle_status(self.repository.projects, self.project_id, revision.timeline),
                "format": "clipen.native.v1",
            },
        )
        return ToolResult(
            {
                "revision_id": revision.revision_id,
                "export_id": revision.revision_id,
                "format": "clipen.native.v1",
                "credits": credits,
                "download_url": f"/api/projects/{self.project_id}/edit-agent/{self.run_id}/exports/{revision.revision_id}",
            }
        )

    def _workdir(self, name):
        base = self.repository.projects.root / self.project_id / "agent-production"
        for p in (base, base / self.run_id, base / self.run_id / name):
            if p.is_symlink():
                raise problem("製作目錄不安全。")
            p.mkdir(mode=0o700, exist_ok=True)
        return base / self.run_id / name

    def _cancel_event(self):
        if not hasattr(self, "_production_cancel"):
            self._production_cancel = threading.Event()
        return self._production_cancel

    def render_preview(self):
        from .production_preview import render_preview

        return render_preview(self)

    def close_production(self):
        self._closing = True
        self._cancel_event().set()
        for cancel, thread in getattr(self, "_evidence_jobs", {}).values():
            cancel.set()
        for cancel, thread in getattr(self, "_preview_jobs", {}).values():
            cancel.set()
        for cancel, thread in getattr(self, "_evidence_jobs", {}).values():
            thread.join(3)
        for cancel, thread in getattr(self, "_preview_jobs", {}).values():
            thread.join(3)
        self._close_post()
