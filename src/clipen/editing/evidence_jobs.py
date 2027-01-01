"""On-demand local source speech jobs, independent of the legacy preparation stage."""

import json
import math
import threading
from fractions import Fraction

from clipen.domain import TrackKind
from clipen.projects import ProjectError
from clipen.projects.storage import utc_now
from clipen.rendering.pace import is_retimed

from .agent_models import ToolResult, encoded, make_id
from .revision_scope import in_scope


class EvidenceTools:
    """Setting up the models that run on this computer, as a job a film waits for or goes on beside."""

    def prepare_local_speech(self):
        return self._start_setup({"target": "transcription", "release": "clipen-local-speech-v1"})

    def prepare_local_cutout(self):
        return self._start_setup({"target": "cutout", "release": "clipen-local-cutout-v1"})

    def _evidence_job(self, job_id):
        with self.repository.projects.connect(self.project_id) as db:
            row = db.execute(
                "SELECT * FROM production_evidence_jobs WHERE job_id=? AND run_id=?", (job_id, self.run_id)
            ).fetchone()
        if row is None:
            raise ProjectError("evidence_job_not_found", "證據工作不屬於這次製作。", status_code=404)
        return {
            "job_id": row["job_id"],
            "kind": row["kind"],
            "state": row["state"],
            "request": json.loads(row["request_json"]),
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error_code": row["error_code"],
        }

    def _start_setup(self, request):
        if not self._session_value()["intent"].get("allow_local_model_downloads"):
            raise ProjectError("local_model_grant_required", "這次製作尚未授權準備本機模型。", status_code=409)
        key = make_id("evidence_", ["setup", request])
        identifier = make_id("speech_", [self.run_id, key])
        with self.repository.projects.connect(self.project_id) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT job_id FROM production_evidence_jobs WHERE run_id=? AND cache_key=?", (self.run_id, key)
            ).fetchone()
            if existing:
                db.rollback()
                return ToolResult({"job": self._evidence_job(existing["job_id"]), "reused": True})
            if db.execute(
                "SELECT 1 FROM production_evidence_jobs WHERE run_id=? AND state='running'", (self.run_id,)
            ).fetchone():
                raise ProjectError("evidence_busy", "已有本機語音工作執行中，請先讀取或取消。", status_code=409)
            db.execute(
                "INSERT INTO production_evidence_jobs VALUES(?,?,?,?,?,?,?,?,?)",
                (identifier, self.run_id, key, "setup", "running", encoded(request), None, None, utc_now()),
            )
            db.commit()
        cancel = threading.Event()
        if not hasattr(self, "_evidence_jobs"):
            self._evidence_jobs = {}
        worker = threading.Thread(
            target=self._run_setup, args=(identifier, request["target"], cancel), daemon=True, name="clipen-model-setup"
        )
        self._evidence_jobs[identifier] = (cancel, worker)
        worker.start()
        return ToolResult({"job": self._evidence_job(identifier), "reused": False})

    def _run_setup(self, identifier, target, cancel):
        def progress(value):
            with self.repository.projects.connect(self.project_id) as db:
                db.execute(
                    "UPDATE production_evidence_jobs SET result_json=? WHERE job_id=? AND state='running'",
                    (encoded(value), identifier),
                )

        try:
            if target == "cutout":
                from .cutout_setup import install_runtime

                result = install_runtime(getattr(self, "local_data_root", None), cancel, progress)
            else:
                setup = getattr(self, "asr_setup_manager", None)
                if setup is None:
                    raise ProjectError("asr_unavailable", "語音環境尚未設定。", status_code=409)
                from clipen.asr_release import NOTICE_VERSION

                setup.start_install(NOTICE_VERSION)
                while setup.status().state.value == "installing":
                    if cancel.wait(0.5):
                        setup.cancel_install()
                        raise ProjectError("user_cancelled", "已取消本機語音環境準備。", status_code=409)
                if setup.status().state.value != "ready":
                    raise ProjectError("asr_setup_failed", "本機語音環境準備失敗。", status_code=409)
                result = {"ready": True, "target": "transcription"}
            with self.repository.projects.connect(self.project_id) as db:
                db.execute(
                    "UPDATE production_evidence_jobs SET state='succeeded',result_json=? WHERE job_id=? AND state='running'",
                    (encoded(result), identifier),
                )
        except Exception as error:
            with self.repository.projects.connect(self.project_id) as db:
                db.execute(
                    "UPDATE production_evidence_jobs SET state=?,error_code=? WHERE job_id=? AND state='running'",
                    (
                        "cancelled" if cancel.is_set() or self._cancel_event().is_set() else "failed",
                        getattr(error, "code", "source_evidence_failed"),
                        identifier,
                    ),
                )


def _round_scope(tools, timeline):
    """The parts of the film this round is limited to, and when it was asked for; (None, None) for a whole film."""
    if any(track.track_id == "source-inspection" for track in timeline.tracks):
        return None, None
    try:
        request = tools._session_value()["intent"].get("latest_revision_request") or {}
    except (AttributeError, KeyError, TypeError, ProjectError):
        return None, None
    if not request.get("scope") or not request.get("created_at"):
        return None, None
    return request["scope"], request["created_at"]


def _captioned_cues(tools, timeline):
    """The cue IDs each shot's captions were made from, by shot."""
    from .production_media import load_text_styles

    styles = load_text_styles(tools.repository.projects, tools.project_id)
    captioned = {}
    for track in timeline.tracks:
        if track.track_id != "agent-subtitles":
            continue
        for caption in track.items:
            profile = styles.get(caption.style_id, {})
            if profile.get("anchor_item_id") and profile.get("cue_id"):
                captioned.setdefault(profile["anchor_item_id"], set()).add(profile["cue_id"])
    return captioned


def _heard(word, origin, cut_left, cut_right, fps):
    """Whether a shot keeps enough of a word to hear it. A cut that shaves a few hundredths off the first 我 has
    not removed it, and its caption must not lose it."""
    start, end = origin + word["start_seconds"], origin + word["end_seconds"]
    slack = max(0.5 / float(fps), min(0.15, (end - start) / 2))
    return start >= cut_left - slack and end <= cut_right + slack


def local_cues(tools, timeline, *, include_drafts):
    """Map exact source word evidence into the selected cut, not ASR window fractions."""
    from .production_media import digest

    with tools.repository.projects.connect(tools.project_id) as db:
        every_row = db.execute(
            "SELECT job_id,result_json,created_at FROM production_evidence_jobs WHERE run_id=? AND state='succeeded' AND kind IN ('transcribe','align') ORDER BY created_at DESC,rowid DESC",
            (tools.run_id,),
        ).fetchall()
    scope, since = _round_scope(tools, timeline)
    captioned = _captioned_cues(tools, timeline) if scope is not None else {}
    cues = []
    limitations = []
    seen = set()
    fps = Fraction(timeline.frame_rate.numerator, timeline.frame_rate.denominator)
    for track in timeline.tracks:
        if track.kind is not TrackKind.VIDEO:
            continue
        for item in track.items:
            if any(e.effect_id == "audio.source" and e.parameters["mode"] == "mute" for e in item.effects):
                continue
            if is_retimed(item):
                limitations.append({"item_id": item.item_id, "reason": "retimed_speech_mapping_unavailable"})
                continue
            rows = every_row
            if scope is not None and not in_scope(item.start_frame, item.duration_frames, scope):
                # This round may not change this shot, so its speech stays mapped from the evidence its captions
                # were made from: speech recognised for another shot, in this round or an earlier one that was
                # since undone, can share its footage and would re-key speech the shot already has captions for.
                made_from = [
                    row
                    for row in every_row
                    if any(
                        digest([item.item_id, row["job_id"], n])[:24] in captioned.get(item.item_id, ())
                        for n in range(len(json.loads(row["result_json"])["segments"]))
                    )
                ]
                rows = made_from or [row for row in every_row if row["created_at"] <= since]
            span = item.source.span
            unit = Fraction(span.time_base.numerator, span.time_base.denominator)
            cut_left = float(int(span.start_pts) * unit)
            cut_right = float(int(span.end_pts) * unit)
            # A fresh, fully covering transcription supersedes older overlapping
            # windows. Combining both produces duplicate/conflicting captions.
            covering = []
            for row in rows:
                value = json.loads(row["result_json"])
                if value["source"]["version_id"] != span.version_id:
                    continue
                origin = value["source_start_seconds"]
                if origin <= cut_left + 0.5 / float(fps) and int(value["source"]["end_pts"]) * value["source"][
                    "time_base"
                ]["num"] / value["source"]["time_base"]["den"] >= cut_right - 0.5 / float(fps):
                    covering.append(row)
            if covering:
                first = json.loads(covering[0]["result_json"])
                corrected = any("wording_authority" in s for s in first["segments"])

                def aligned_for_cut(row):
                    value = json.loads(row["result_json"])
                    origin = value["source_start_seconds"]
                    return all(
                        s.get("words")
                        for s in value["segments"]
                        if origin + s["start_seconds"] < cut_right and cut_left < origin + s["end_seconds"]
                    )

                chosen = covering[0] if corrected else next((r for r in covering if aligned_for_cut(r)), covering[0])
                selected_rows = [chosen]
            else:
                selected_rows = rows
            for row in selected_rows:
                result = json.loads(row["result_json"])
                if result["source"]["version_id"] != span.version_id:
                    continue
                origin = result["source_start_seconds"]
                for n, segment in enumerate(result["segments"]):
                    left = origin + segment["start_seconds"]
                    right = origin + segment["end_seconds"]
                    identity = (item.item_id, round(left, 4), round(right, 4))
                    if identity in seen or right <= cut_left or left >= cut_right:
                        continue
                    partial = left < cut_left - 0.5 / float(fps) or right > cut_right + 0.5 / float(fps)
                    original_text = segment["text"]
                    if partial:
                        selected = [w for w in segment.get("words", []) if _heard(w, origin, cut_left, cut_right, fps)]
                        if not selected:
                            limitations.append(
                                {
                                    "item_id": item.item_id,
                                    "reason": "partial_utterance_requires_alignment",
                                    "text": segment["text"],
                                }
                            )
                            continue
                        first, last = selected[0]["char_start"], selected[-1]["char_end"]
                        # Retain only complete aligned words. Display punctuation
                        # belongs to the source text, never invented speech.
                        from .alignment import significant

                        while last < len(original_text) and not significant(original_text[last]):
                            last += 1
                        segment = {
                            **segment,
                            "text": original_text[first:last],
                            "words": [
                                {**w, "char_start": w["char_start"] - first, "char_end": w["char_end"] - first}
                                for w in selected
                            ],
                        }
                        left = origin + selected[0]["start_seconds"]
                        right = origin + selected[-1]["end_seconds"]
                    seen.add(identity)
                    if not include_drafts:
                        continue
                    begin = item.start_frame + max(0, math.floor((left - cut_left) * fps))
                    end = min(
                        item.start_frame + item.duration_frames, item.start_frame + math.ceil((right - cut_left) * fps)
                    )
                    words = [
                        {
                            **w,
                            "start_frame": item.start_frame
                            + max(0, round((origin + w["start_seconds"] - cut_left) * fps)),
                            "end_frame": min(
                                item.start_frame + item.duration_frames,
                                item.start_frame + round((origin + w["end_seconds"] - cut_left) * fps),
                            ),
                        }
                        for w in segment.get("words", [])
                    ]
                    cues.append(
                        {
                            "cue_id": digest([item.item_id, row["job_id"], n])[:24],
                            "item_id": item.item_id,
                            "start_frame": begin,
                            "duration_frames": end - begin,
                            "text": segment["text"],
                            "verification": "asr_draft",
                            "source_revision_id": row["job_id"],
                            "segment_id": str(n),
                            "source_utterance_partial": partial,
                            "source_utterance_text": original_text,
                            **{
                                key: segment[key]
                                for key in (
                                    "language",
                                    "confidence",
                                    "hesitated_at",
                                    "wording_authority",
                                    "source_asr_text",
                                    "correction_evidence",
                                )
                                if key in segment
                            },
                            "timing_basis": "forced_alignment" if words else "asr_segment",
                            "words": words,
                            "source": {
                                **span.to_storage(),
                                "start_pts": str(round(left / float(unit))),
                                "end_pts": str(round(right / float(unit))),
                            },
                        }
                    )
    return sorted(cues, key=lambda c: c["start_frame"]), limitations
