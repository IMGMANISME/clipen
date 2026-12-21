"""Crash-safe persistence for bounded AI editing sessions."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Mapping

from clipen.domain import EditTimeline
from clipen.i18n import english
from clipen.projects import ProjectError, ProjectRepository
from clipen.projects.models import validate_project_id, validate_request_id
from clipen.projects.storage import command_digest, utc_now

from .agent_models import (
    REVISION_ID_PATTERN,
    RUN_ID_PATTERN,
    AgentRevision,
    AgentRun,
    bounded_text,
    encoded,
    make_id,
)


def _has_cjk(text: object) -> bool:
    return isinstance(text, str) and any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _core_ref(skill: dict) -> dict:
    """The built-in core version and hash a frozen skill carries, for the revision's audit trail."""
    core = skill.get("core") or {}
    return {"version": core.get("version"), "content_hash": core.get("content_hash")}


def _closing_message(value: str | None) -> str | None:
    """Keep the provider's last words to the user short enough to show on the status panel."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return text if len(text) <= 2000 else text[:1999].rstrip() + "…"


# Film renders one revision request may make: one after the change, and one more for a real problem it shows.
# Each takes minutes and a full re-check; graphics are checked on their own sheets while being made.
REVISION_RENDERS = 2


class EditAgentRepository:
    """Persist every agent mutation as an immutable revision and append-only event."""

    def __init__(self, projects: ProjectRepository) -> None:
        self.projects = projects

    def create_run(
        self,
        project_id: str,
        request_id: object,
        *,
        provider: str = "codex",
        max_tool_calls: int = 80,
        max_preview_renders: int = 4,
        production: dict,
    ) -> tuple[AgentRun, bool]:
        """Start an AI production session; there are no runs without one."""
        validate_project_id(project_id)
        request = validate_request_id(request_id)
        from .program_direction import FULL_PRODUCTION_REQUIREMENTS, PROGRAM_DIRECTION, validate_direction

        if not isinstance(production, dict) or (
            not {"skill_id", "intent"} <= set(production)
            or not set(production)
            <= {
                "skill_id",
                "intent",
                "visual_style_id",
                "font_style_id",
                "target_duration_seconds",
                "music_asset_id",
                "template_id",
                "aspect_ratio",
                "editing_skill_ids",
            }
        ):
            raise ProjectError("production_input_invalid", "請選擇剪輯樣板並填寫影片需求。", status_code=422)
        from clipen.skills import get_skill

        skill = get_skill(production["skill_id"])
        from clipen.skills.visual_styles import chosen_font_style, chosen_visual_style

        template = None
        template_supplied = "template_id" in production
        font_supplied = "font_style_id" in production or template_supplied
        if "template_id" not in production:
            inferred = next(
                (t for t in skill.get("templates", []) if t["visual_style_id"] == production.get("visual_style_id")),
                None,
            )
            if inferred is not None:
                production = {**production, "template_id": inferred["template_id"]}
        if "template_id" in production:
            template = next(
                (t for t in skill.get("templates", []) if t["template_id"] == production["template_id"]), None
            )
            if template is None:
                raise ProjectError("template_unavailable", "找不到這套影片模板。", status_code=422)
            if production.get("visual_style_id", template["visual_style_id"]) != template["visual_style_id"]:
                raise ProjectError("template_conflict", "畫面風格與選擇的模板不一致，請重新選擇。", status_code=422)
            production = {
                **production,
                "visual_style_id": template["visual_style_id"],
                "font_style_id": production.get("font_style_id", template["font_style_id"]),
            }
            # A template is its own skill over the production core.
            skill = get_skill(template["skill"]["skill_id"])
            skill["selected_template_id"] = template["template_id"]
        elif skill.get("template"):
            # The template skill was chosen directly; keep its design brief in the intent.
            template = skill["template"]
            skill["selected_template_id"] = template["template_id"]
        if production.get("editing_skill_ids"):
            from clipen.skills.catalog import with_editing_skills

            if not isinstance(production["editing_skill_ids"], list):
                raise ProjectError("editing_skills_invalid", "剪輯 Skill 要以清單指定。", status_code=422)
            skill = with_editing_skills(skill, production["editing_skill_ids"])
        from .aspect import DEFAULT_ASPECT, canvas, checked

        # The shape is chosen with the film; a template suggests one (short-form is vertical).
        aspect = checked(production.get("aspect_ratio", (template or {}).get("aspect_ratio", DEFAULT_ASPECT)))
        # No length from the person or the template leaves the film's length to the Skill's default range.
        target = production.get("target_duration_seconds", skill.get("default_duration_seconds"))
        if target is not None and (isinstance(target, bool) or not isinstance(target, int) or not 30 <= target <= 1200):
            raise ProjectError("production_input_invalid", "預計片長必須為 30 到 1200 秒。", status_code=422)
        from .workbench import music_choice

        selected_music = music_choice(self, project_id, production.get("music_asset_id"))
        supplied_style = "visual_style_id" in production
        selected = chosen_visual_style(skill, production.get("visual_style_id"))["visual_style_id"]
        skill["selected_visual_style_id"] = selected
        selected_font = chosen_font_style(skill, production.get("font_style_id"))["font_style_id"]
        skill["selected_font_style_id"] = selected_font
        production = {
            **({"template_id": template["template_id"]} if template_supplied else {}),
            "skill_id": skill["skill_id"],
            "intent": bounded_text(production["intent"], "影片需求", 8000),
            **({"visual_style_id": selected} if supplied_style else {}),
            **({"font_style_id": selected_font} if font_supplied else {}),
            **({"target_duration_seconds": target} if "target_duration_seconds" in production else {}),
            **({"music_asset_id": production["music_asset_id"]} if "music_asset_id" in production else {}),
            **({"aspect_ratio": aspect} if "aspect_ratio" in production else {}),
            **({"editing_skill_ids": production["editing_skill_ids"]} if production.get("editing_skill_ids") else {}),
        }
        creative_direction = {**PROGRAM_DIRECTION, "production_requirements": FULL_PRODUCTION_REQUIREMENTS}
        creative_direction = validate_direction(creative_direction)
        if isinstance(max_tool_calls, bool) or not 1 <= max_tool_calls <= 500:
            raise ValueError("max_tool_calls is invalid")
        if isinstance(max_preview_renders, bool) or not 0 <= max_preview_renders <= 20:
            raise ValueError("max_preview_renders is invalid")
        request_hash = command_digest(
            {
                "provider": provider,
                "max_tool_calls": max_tool_calls,
                "max_preview_renders": max_preview_renders,
                "creative_direction": creative_direction,
                "production": production,
            }
        )
        from clipen.provider_registry import PROVIDERS

        if provider not in PROVIDERS:
            raise ValueError("provider is invalid")
        run_id = make_id("editrun_", [project_id, request])
        now = utc_now()
        with self.projects.connect(project_id) as database:
            try:
                database.execute("BEGIN IMMEDIATE")
                receipt = database.execute(
                    "SELECT command_type,request_hash,response_json "
                    "FROM edit_agent_command_receipts WHERE request_id=?",
                    (request,),
                ).fetchone()
                if receipt is not None:
                    if receipt["command_type"] != "start" or receipt["request_hash"] != request_hash:
                        raise ProjectError(
                            "request_reused",
                            "這次操作的識別資訊已用於不同內容。",
                            status_code=409,
                        )
                    replay_id = json.loads(receipt["response_json"])["run_id"]
                    result = self._read_run(database, replay_id)
                    database.rollback()
                    return result, False
                busy = database.execute(
                    "SELECT run_id FROM edit_agent_runs WHERE state IN ('queued','running') LIMIT 1"
                ).fetchone()
                if busy is not None:
                    raise ProjectError(
                        "edit_agent_busy",
                        "已有一個 AI 剪輯工作正在進行。",
                        status_code=409,
                    )
                from clipen.domain import Rational, Track, TrackKind

                from .production_media import source_rows

                sources = source_rows(self.projects, project_id)
                inventory = database.execute("SELECT run_id FROM current_inventory WHERE slot=1").fetchone()
                if inventory is None or not any(s["kind"] == "video" for s in sources):
                    raise ProjectError("inventory_required", "請先檢查素材，至少需要一段可用影片。", status_code=409)
                timeline = EditTimeline(
                    make_id("production_", run_id),
                    project_id,
                    None,
                    None,
                    None,
                    Rational(30, 1),
                    *canvas(aspect),
                    0,
                    (Track("video-main", TrackKind.VIDEO, ()),),
                    production_session_id=run_id,
                )
                payload = timeline.to_payload()
                digest = hashlib.sha256(encoded(payload).encode("utf-8")).hexdigest()
                revision_id = make_id("editrev_", [run_id, 0, digest])
                database.execute(
                    "INSERT INTO edit_agent_runs "
                    "(run_id,project_id,request_id,base_timeline_id,state,phase,"
                    "max_tool_calls,max_preview_renders,current_revision_id,provider,created_at) "
                    "VALUES(?,?,?,?,'queued','ready',?,?,?,?,?)",
                    (
                        run_id,
                        project_id,
                        request,
                        None,
                        max_tool_calls,
                        max_preview_renders,
                        revision_id,
                        provider,
                        now,
                    ),
                )
                database.execute(
                    "INSERT INTO edit_agent_revisions "
                    "(revision_id,run_id,ordinal,parent_revision_id,payload_digest,"
                    "payload_json,summary,created_at) VALUES(?,?,0,NULL,?,?,?,?)",
                    (revision_id, run_id, digest, encoded(payload), "空白製作草稿", now),
                )
                database.execute(
                    "INSERT INTO production_sessions VALUES(?,?,?,?,?,?)",
                    (
                        run_id,
                        encoded(
                            {
                                **({"template": template} if template else {}),
                                "authority": "user",
                                "brief": production["intent"],
                                "first_cut_review_required": True,
                                "first_cut_comparison_required": True,
                                "source_survey_required": True,
                                "allow_local_model_downloads": True,
                                "visual_style_id": selected,
                                "font_style_id": selected_font,
                                **({"target_duration_seconds": target} if target is not None else {}),
                                "aspect_ratio": aspect,
                                "music_choice": selected_music,
                                # The AI writes in the language of the person who asked; a Chinese brief stays
                                # Traditional Chinese even when the Mac UI is set to English (e.g. en-TW).
                                **({"language": "en"} if english() and not _has_cjk(production["intent"]) else {}),
                            }
                        ),
                        encoded(skill),
                        encoded(sources),
                        inventory["run_id"],
                        now,
                    ),
                )
                self._append_event(
                    database,
                    run_id,
                    "run_created",
                    {"revision_id": revision_id, "creative_direction": creative_direction},
                    now,
                )
                database.execute(
                    "INSERT INTO edit_agent_command_receipts VALUES(?,?,?,?,?)",
                    (request, "start", request_hash, encoded({"run_id": run_id}), now),
                )
                result = self._read_run(database, run_id)
                database.commit()
                return result, True
            except ProjectError:
                database.rollback()
                raise
            except (json.JSONDecodeError, KeyError, TypeError, ValueError, sqlite3.Error) as error:
                database.rollback()
                raise ProjectError(
                    "edit_agent_storage_failed",
                    "Clipen 無法建立 AI 剪輯工作。",
                    status_code=500,
                ) from error

    def production_session(self, project_id: str, run_id: str) -> dict | None:
        self._validate_run_id(run_id)
        with self.projects.connect(project_id) as db:
            row = db.execute("SELECT * FROM production_sessions WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return None
        return {
            "run_id": run_id,
            "intent": json.loads(row["intent_json"]),
            "skill": json.loads(row["skill_json"]),
            "sources": json.loads(row["sources_json"]),
            "inventory_run_id": row["inventory_run_id"],
        }

    def creative_direction(self, project_id: str, run_id: str) -> dict:
        self._validate_run_id(run_id)
        with self.projects.connect(project_id) as db:
            row = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='run_created' ORDER BY sequence LIMIT 1",
                (run_id,),
            ).fetchone()
        return {} if row is None else json.loads(row["payload_json"]).get("creative_direction", {})

    def set_target_duration(
        self, project_id, run_id, expected_revision_id, *, target_duration_seconds, request_excerpt, summary
    ):
        """Reconcile a later user duration request without rewriting the film."""
        normalized = self._validate_run_id(run_id)
        if (
            isinstance(target_duration_seconds, bool)
            or not isinstance(target_duration_seconds, int)
            or not 30 <= target_duration_seconds <= 1200
        ):
            raise ProjectError("production_input_invalid", "預計片長必須為 30 到 1200 秒。", status_code=422)
        excerpt = bounded_text(request_excerpt, "使用者要求引文", 500)
        summary = bounded_text(summary, "修改說明", 500)
        with self.projects.connect(project_id) as db:
            db.execute("BEGIN IMMEDIATE")
            run = self._read_run(db, normalized)
            if run.current_revision_id != expected_revision_id:
                raise ProjectError("revision_conflict", "影片已更新，請重新讀取後修改。", status_code=409)
            if run.state != "running":
                raise ProjectError("edit_agent_not_running", "AI 製作目前未在執行。", status_code=409)
            row = db.execute("SELECT intent_json FROM production_sessions WHERE run_id=?", (normalized,)).fetchone()
            if row is None:
                raise ProjectError("production_required", "這個版本不支援持續修訂。", status_code=422)
            intent = json.loads(row["intent_json"])
            request = intent.get("latest_revision_request", {})
            if request.get("authority") != "user" or excerpt not in request.get("instruction", ""):
                raise ProjectError(
                    "duration_request_required",
                    "請引用使用者本輪修改片長的原文；不能自行降低交付目標。",
                    status_code=422,
                )
            previous = intent.get("target_duration_seconds", 60)
            intent["target_duration_seconds"] = target_duration_seconds
            db.execute("UPDATE production_sessions SET intent_json=? WHERE run_id=?", (encoded(intent), normalized))
            result = {
                "revision_id": run.current_revision_id,
                "previous_target_duration_seconds": previous,
                "target_duration_seconds": target_duration_seconds,
                "request_excerpt": excerpt,
            }
            self._append_event(
                db,
                normalized,
                "production_duration_updated",
                {
                    **result,
                    "authority": "model",
                    "instruction": request["instruction"],
                    "request_created_at": request.get("created_at"),
                    "summary": summary,
                },
                utc_now(),
            )
            db.commit()
            return result

    def request_refinement(
        self,
        project_id,
        run_id,
        request_id,
        expected_revision_id,
        instruction,
        music_asset_id=None,
        expected_references_version=None,
        provider=None,
        editing_skill_ids=None,
        scope=None,
    ):
        from .production_media import source_rows
        from .refinement_references import for_ai, hand_over, references
        from .workbench import music_choice

        normalized = self._validate_run_id(run_id)
        request = validate_request_id(request_id)
        instruction = bounded_text(instruction, "修改需求", 8000)
        choice = music_choice(self, project_id, music_asset_id)
        if provider is not None:
            from clipen.provider_registry import get_provider

            get_provider(provider)
        request_hash = command_digest(
            {
                "run_id": normalized,
                "expected_revision_id": expected_revision_id,
                "instruction": instruction,
                "music_asset_id": music_asset_id,
                "expected_references_version": expected_references_version,
                **({"provider": provider} if provider is not None else {}),
                **({"editing_skill_ids": editing_skill_ids} if editing_skill_ids is not None else {}),
                **({"scope": scope} if scope is not None else {}),
            }
        )
        # Footage checked since the film began (added later, or new in the footage folder) joins it now.
        checked = source_rows(self.projects, project_id)
        with self.projects.connect(project_id) as db:
            db.execute("BEGIN IMMEDIATE")
            receipt = db.execute("SELECT * FROM edit_agent_command_receipts WHERE request_id=?", (request,)).fetchone()
            if receipt:
                if receipt["command_type"] != "refine" or receipt["request_hash"] != request_hash:
                    raise ProjectError("request_reused", "操作識別已用於其他修改。", status_code=409)
                return self._read_run(db, normalized), False
            run = self._read_run(db, normalized)
            latest = db.execute("SELECT run_id FROM edit_agent_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            if (
                latest["run_id"] != normalized
                or db.execute("SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running')").fetchone()
            ):
                raise ProjectError("edit_agent_busy", "請先停止目前的 AI 製作。", status_code=409)
            if run.current_revision_id != expected_revision_id:
                raise ProjectError("revision_conflict", "影片已更新，請重新讀取後提出修改。", status_code=409)
            session = db.execute(
                "SELECT intent_json, sources_json, skill_json FROM production_sessions WHERE run_id=?", (normalized,)
            ).fetchone()
            if session is None:
                raise ProjectError("production_required", "這個版本不支援持續修訂。", status_code=422)
            intent = json.loads(session["intent_json"])
            if expected_references_version is not None and (
                isinstance(expected_references_version, bool)
                or not isinstance(expected_references_version, int)
                or references(intent)["version"] != expected_references_version
            ):
                raise ProjectError("reference_conflict", "參考註記已更新，請重新讀取並確認後再送出。", status_code=409)
            base_timeline = self._read_revision(db, run.current_revision_id).timeline
            reference_snapshot, places = for_ai(intent, base_timeline)
            intent["latest_revision_request"] = {
                "authority": "user",
                "instruction": instruction,
                "base_revision_id": expected_revision_id,
                "created_at": utc_now(),
                "references": reference_snapshot,
            }
            if scope is not None:
                from .revision_scope import normalize_scope

                fps = base_timeline.frame_rate.numerator / base_timeline.frame_rate.denominator
                # Only these parts of the film may change this round; saves that reach outside them are refused.
                intent["latest_revision_request"]["scope"] = normalize_scope(scope, base_timeline.duration_frames, fps)
            if places:
                intent["latest_revision_request"]["known_places"] = places
            # Footage the film has not had yet is granted, kept beside every source it already uses,
            # and named for the AI so it decides whether and where it belongs.
            granted = json.loads(session["sources_json"])
            held = {(s["version_id"], s["stream_index"]) for s in granted}
            arrived = [s for s in checked if (s["version_id"], s["stream_index"]) not in held]
            if arrived:
                inventory = db.execute("SELECT run_id FROM current_inventory WHERE slot=1").fetchone()
                db.execute(
                    "UPDATE production_sessions SET sources_json=?, inventory_run_id=? WHERE run_id=?",
                    (encoded(granted + arrived), inventory["run_id"], normalized),
                )
                intent["latest_revision_request"]["new_sources"] = [
                    {k: s[k] for k in ("version_id", "stream_index", "display_name", "kind", "duration_seconds")}
                    for s in arrived
                ]
            # What the last change left for the person goes with the next request, so it is not lost.
            from .change_report import carried

            last = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='run_finished' ORDER BY sequence DESC LIMIT 1",
                (normalized,),
            ).fetchone()
            left = carried(json.loads(last["payload_json"]).get("report") or {}) if last else []
            if left:
                intent["latest_revision_request"]["left_last_time"] = left
            # Graphics the person moved, retimed or rewrote by hand since the AI's last version are named for
            # the AI, so it keeps what they set and fixes the design around it (motion direction, layout).
            touched = self._hand_edits(db, project_id, normalized, run.current_revision_id)
            if touched:
                intent["latest_revision_request"]["hand_edits"] = touched
            # The AI gets this round's notes; keep a retry copy in case this round fails before changing the draft.
            hand_over(intent, preserve_for_retry=True)
            if choice is not None:
                intent["music_choice"] = choice
            # A revision is written in the language of whoever asked for it; Chinese instructions or notes stay zh-TW.
            note_texts = [
                item.get("note", "") for item in (reference_snapshot.get("items") or ()) if isinstance(item, dict)
            ]
            asked = " ".join(part for part in (instruction, *note_texts) if isinstance(part, str)).strip()
            chinese_request = _has_cjk(asked) if asked else _has_cjk(intent.get("brief"))
            if english() and not chinese_request:
                intent["language"] = "en"
            else:
                intent.pop("language", None)
            db.execute("UPDATE production_sessions SET intent_json=? WHERE run_id=?", (encoded(intent), normalized))
            # Each revision follows Clipen's current rules; the Skills chosen for the film stay frozen.
            from clipen.skills.catalog import with_current_core

            frozen = json.loads(session["skill_json"])
            current = with_current_core(frozen)
            if editing_skill_ids is not None:
                # The person may add or take off editing Skills with a revision.
                from clipen.skills.catalog import with_editing_skills

                if not isinstance(editing_skill_ids, list):
                    raise ProjectError("editing_skills_invalid", "剪輯 Skill 要以清單指定。", status_code=422)
                current = with_editing_skills(current, editing_skill_ids)
                from clipen.skills.catalog import editing_skills

                before = {e["skill_id"] for e in editing_skills(frozen)}
                intent["latest_revision_request"]["editing_skills"] = [
                    {**e, "added": e["skill_id"] not in before} for e in editing_skills(current)
                ]
                intent["latest_revision_request"]["editing_skills_removed"] = sorted(
                    before - {e["skill_id"] for e in editing_skills(current)}
                )
                db.execute("UPDATE production_sessions SET intent_json=? WHERE run_id=?", (encoded(intent), normalized))
            if current is not frozen:
                db.execute("UPDATE production_sessions SET skill_json=? WHERE run_id=?", (encoded(current), normalized))
            self._append_event(
                db,
                normalized,
                "refinement_requested",
                {
                    "instruction": instruction,
                    "references": reference_snapshot,
                    "base_revision_id": expected_revision_id,
                    "previous_budget": run.to_public()["budget"],
                    "previous_attempt_id": run.provider_attempt_id,
                    "music_choice": intent.get("music_choice"),
                    # Which built-in core this round ran on; equal before/after means it did not change.
                    "core_versions": {
                        "before": _core_ref(frozen),
                        "after": _core_ref(current),
                        "changed": _core_ref(frozen) != _core_ref(current),
                    },
                    **({"editing_skill_ids": editing_skill_ids} if editing_skill_ids is not None else {}),
                },
                utc_now(),
            )
            # A revision is a new request from the user, so the AI Clipen runs with
            # now may take over the draft; it spends its own quota from a fresh budget.
            # Resuming an interrupted attempt never switches (see resume_stopped).
            if provider is not None and provider != run.provider:
                self._append_event(
                    db, normalized, "provider_switched", {"from": run.provider, "to": provider}, utc_now()
                )
                db.execute("UPDATE edit_agent_runs SET provider=? WHERE run_id=?", (provider, normalized))
            db.execute(
                "UPDATE edit_agent_runs SET state='queued',phase='ready',tool_calls=0,preview_renders=0,max_tool_calls=500,max_preview_renders=?,error_code=NULL,provider_attempt_id=NULL,usage_json=NULL,completed_at=NULL WHERE run_id=?",
                (REVISION_RENDERS, normalized),
            )
            db.execute(
                "INSERT INTO edit_agent_command_receipts VALUES(?,?,?,?,?)",
                (request, "refine", request_hash, encoded({"run_id": normalized}), utc_now()),
            )
            result = self._read_run(db, normalized)
            db.commit()
            return result, True

    _AI_ENDS = ("run_finished", "provider_failed", "run_cancelled", "run_interrupted", "budget_exhausted")

    def _hand_edits(self, db, project_id, run_id, current_revision_id):
        """Graphics the person edited themselves after the AI last stopped, compared with the version it left."""
        from .history_changes import by_hand
        from .production_media import load_text_styles

        rows = db.execute(
            "SELECT event_type, payload_json FROM edit_agent_events WHERE run_id=? ORDER BY sequence", (run_id,)
        ).fetchall()
        latest = left = None
        touched = set()
        for row in rows:
            kind, payload = row["event_type"], json.loads(row["payload_json"])
            if kind in ("revision_created", "revision_selected"):
                latest = payload.get("revision_id", latest)
            elif kind in self._AI_ENDS:
                # The picture the AI stopped on; only the person's changes after it count.
                left, touched = latest, set()
            elif (
                kind == "tool_completed"
                and payload.get("authority") == "user"
                and payload.get("tool") == "edit_component"
                and isinstance((payload.get("arguments") or {}).get("element_id"), str)
            ):
                touched.add(payload["arguments"]["element_id"])
        if not touched or left is None or left == current_revision_id:
            return []
        stored = {
            r["revision_id"]: json.loads(r["payload_json"])
            for r in db.execute(
                "SELECT revision_id, payload_json FROM edit_agent_revisions WHERE run_id=? AND revision_id IN (?,?)",
                (run_id, left, current_revision_id),
            )
        }
        if len(stored) < 2:
            return []
        return by_hand(stored[left], stored[current_revision_id], load_text_styles(self.projects, project_id), touched)

    # Stops that leave a valid draft and say nothing about the draft itself: the
    # wall clock ran out, the provider account hit its usage limit, or the
    # provider ended its turn early. Resuming continues the same revision and
    # budget once the user asks again. A draft blocked by delivery checks needs
    # a revision request instead, since the same instructions hit the same checks.
    # A login that expired mid-run is the same: sign in again, then continue.
    RESUMABLE_ERRORS = frozenset(
        {"provider_timed_out", "provider_usage_limit", "provider_stopped_early", "provider_authentication_required"}
    )

    def resume_stopped(self, project_id: str, run_id: object) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as db:
            db.execute("BEGIN IMMEDIATE")
            run = self._read_run(db, normalized)
            latest = db.execute("SELECT run_id FROM edit_agent_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            if latest is None or latest["run_id"] != normalized:
                raise ProjectError("edit_agent_resume_invalid", "已有較新的製作工作，請使用最新工作。", status_code=409)
            if db.execute("SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running')").fetchone():
                raise ProjectError("edit_agent_busy", "目前已有 AI 製作工作。", status_code=409)
            # Closing Clipen mid-run keeps the draft; it continues like any other stopped attempt.
            stopped = run.state == "failed" and run.error_code in self.RESUMABLE_ERRORS
            closed = run.state == "interrupted" and run.error_code == "controller_stopped"
            if not (stopped or closed):
                raise ProjectError(
                    "edit_agent_resume_invalid",
                    "只能接續因 AI 逾時、額度不足、登入過期、提早結束或 Clipen 關閉而停止的工作。",
                    status_code=409,
                )
            if not db.execute("SELECT 1 FROM production_sessions WHERE run_id=?", (normalized,)).fetchone():
                raise ProjectError("edit_agent_resume_invalid", "這份工作不支援接續製作。", status_code=409)
            if run.tool_calls >= run.max_tool_calls or run.preview_renders >= run.max_preview_renders:
                raise ProjectError("edit_agent_budget_exhausted", "這份工作的操作或預覽次數已用完。", status_code=409)
            # The run row only keeps the latest attempt's usage; keep what the
            # stopped attempt already spent in the append-only event log.
            previous_usage = db.execute(
                "SELECT usage_json FROM edit_agent_runs WHERE run_id=?", (normalized,)
            ).fetchone()["usage_json"]
            self._append_event(
                db,
                normalized,
                "run_resumed",
                {
                    "previous_attempt_id": run.provider_attempt_id,
                    "previous_error_code": run.error_code,
                    "previous_usage": None if previous_usage is None else json.loads(previous_usage),
                },
                utc_now(),
            )
            db.execute(
                "UPDATE edit_agent_runs SET state='queued',phase='queued',error_code=NULL,provider_attempt_id=NULL,usage_json=NULL,completed_at=NULL WHERE run_id=?",
                (normalized,),
            )
            result = self._read_run(db, normalized)
            db.commit()
            return result

    def first_cut_turn_completed(self, project_id: str, run_id: str) -> bool:
        with self.projects.connect(project_id) as db:
            return (
                db.execute(
                    "SELECT 1 FROM edit_agent_events WHERE run_id=? AND event_type='first_cut_turn_completed' LIMIT 1",
                    (run_id,),
                ).fetchone()
                is not None
            )

    def record_run_event(self, project_id: str, run_id: str, event_type: str, payload: object = None) -> None:
        with self.projects.connect(project_id) as db:
            self._append_event(db, run_id, event_type, payload or {}, utc_now())

    def run_event(self, project_id: str, run_id: str, event_type: str) -> dict | None:
        """The latest payload of one event type in this run, or None when it never happened."""
        with self.projects.connect(project_id) as db:
            row = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type=? ORDER BY sequence DESC LIMIT 1",
                (run_id, event_type),
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def record_cut_turn_started(self, project_id: str, run_id: str) -> None:
        with self.projects.connect(project_id) as db:
            self._append_event(db, run_id, "cut_turn_started", {}, utc_now())

    def in_cut_turn(self, project_id: str, run_id: str) -> bool:
        """True while the provider screens the footage or cuts a new film."""
        return self.new_film_stage(project_id, run_id) in {"screen", "cut"}

    def new_film_stage(self, project_id: str, run_id: str) -> str | None:
        """Where a new film's turns are: "screen", "cut", "effects" (plan and designers) or "finish"; None for
        other runs."""
        with self.projects.connect(project_id) as db:
            kinds = {
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT event_type FROM edit_agent_events WHERE run_id=? "
                    "AND event_type IN ('cut_turn_started','footage_screened','first_cut_turn_completed',"
                    "'design_turns_finished')",
                    (run_id,),
                )
            }
        if "cut_turn_started" not in kinds:
            return None
        if "first_cut_turn_completed" not in kinds:
            return "cut" if "footage_screened" in kinds else "screen"
        return "finish" if "design_turns_finished" in kinds else "effects"

    def record_first_cut_turn(self, project_id: str, run_id: str) -> None:
        with self.projects.connect(project_id) as db:
            self._append_event(db, run_id, "first_cut_turn_completed", {}, utc_now())

    def record_machine_sleep(self, project_id: str, run_id: object, periods) -> None:
        """Note each time the Mac slept during an attempt, so a stall is not blamed on the AI."""
        from datetime import datetime, timezone

        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as db:
            for start, end in periods:
                stamp = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat()
                self._append_event(
                    db,
                    normalized,
                    "machine_slept",
                    {"from": stamp(start), "to": stamp(end), "seconds": round(end - start)},
                    stamp(end),
                )
            db.commit()

    def delivery_blockers(self, project_id: str, run_id: object) -> tuple[str, ...] | None:
        """Issue codes from the latest delivery check of the current revision; None when it was never checked."""
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as db:
            run = self._read_run(db, normalized)
            rows = db.execute(
                "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='sequence_validation' ORDER BY sequence DESC LIMIT 30",
                (normalized,),
            ).fetchall()
        for row in rows:
            value = json.loads(row["payload_json"])
            if value["revision_id"] == run.current_revision_id:
                if value["valid"]:
                    return ()
                codes = [issue["code"] for issue in value.get("issues", []) + value.get("delivery_issues", [])]
                return tuple(dict.fromkeys(codes)) or ("sequence_invalid",)
        return None

    def activate(self, project_id: str, run_id: object) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if run.state == "queued":
                now = utc_now()
                database.execute(
                    "UPDATE edit_agent_runs SET state='running',phase='editing',started_at=? WHERE run_id=?",
                    (now, normalized),
                )
                self._append_event(database, normalized, "run_started", {}, now)
            elif run.state != "running":
                database.rollback()
                raise ProjectError(
                    "edit_agent_finished",
                    "這次 AI 剪輯工作已經結束。",
                    status_code=409,
                )
            result = self._read_run(database, normalized)
            database.commit()
            return result

    def consume_tool_call(self, project_id: str, run_id: object, tool_name: str) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        bounded_text(tool_name, "工具名稱", 80)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if run.state != "running":
                database.rollback()
                raise ProjectError("edit_agent_not_running", "AI 剪輯工作並未執行。", status_code=409)
            if run.tool_calls >= run.max_tool_calls:
                now = utc_now()
                database.execute(
                    "UPDATE edit_agent_runs SET state='interrupted',phase='budget_exhausted',"
                    "error_code='tool_budget_exhausted',completed_at=? WHERE run_id=?",
                    (now, normalized),
                )
                self._append_event(database, normalized, "budget_exhausted", {}, now)
                database.commit()
                raise ProjectError(
                    "tool_budget_exhausted",
                    "這次 AI 剪輯已達工具呼叫上限。",
                    status_code=409,
                )
            database.execute(
                "UPDATE edit_agent_runs SET tool_calls=tool_calls+1 WHERE run_id=?",
                (normalized,),
            )
            now = utc_now()
            self._append_event(database, normalized, "tool_called", {"tool": tool_name}, now)
            result = self._read_run(database, normalized)
            database.commit()
            return result

    def current_revision(self, project_id: str, run_id: object) -> AgentRevision:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            run = self._read_run(database, normalized)
            return self._read_revision(database, run.current_revision_id)

    def _check_request_scope(self, database, run_id, timeline):
        """An AI change round the person limited to parts of the film may not change anything outside them."""
        row = database.execute("SELECT intent_json FROM production_sessions WHERE run_id=?", (run_id,)).fetchone()
        request = (json.loads(row["intent_json"]).get("latest_revision_request") or {}) if row else {}
        if not request.get("scope") or not request.get("base_revision_id"):
            return
        from .revision_scope import check_scope

        check_scope(self._read_revision(database, request["base_revision_id"]).timeline, timeline, request["scope"])

    def save_revision(
        self,
        project_id: str,
        run_id: object,
        timeline: EditTimeline,
        summary: object,
        *,
        expected_revision_id: str | None = None,
        allow_user_edit: bool = False,
    ) -> tuple[AgentRevision, bool]:
        normalized = self._validate_run_id(run_id)
        normalized_summary = bounded_text(summary, "修改摘要", 500)
        payload = timeline.to_payload()
        digest = hashlib.sha256(encoded(payload).encode("utf-8")).hexdigest()
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if expected_revision_id is not None and expected_revision_id != run.current_revision_id:
                raise ProjectError("revision_conflict", "作品版本已更新，請重新讀取目前版本後再修改。", status_code=409)
            if timeline.project_id != project_id or timeline.production_session_id != (
                normalized if run.base_timeline_id is None else None
            ):
                raise ProjectError("revision_owner_mismatch", "剪輯版本不屬於這次製作。", status_code=409)
            if run.state != "running" and not (allow_user_edit and run.state not in {"queued", "running"}):
                database.rollback()
                raise ProjectError("edit_agent_not_running", "AI 剪輯工作並未執行。", status_code=409)
            if (
                allow_user_edit
                and database.execute("SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running')").fetchone()
            ):
                raise ProjectError("edit_agent_busy", "AI 正在修改作品，請稍後再編輯。", status_code=409)
            if not allow_user_edit:
                self._check_request_scope(database, normalized, timeline)
            existing = database.execute(
                "SELECT revision_id FROM edit_agent_revisions WHERE run_id=? AND payload_digest=?",
                (normalized, digest),
            ).fetchone()
            if existing is not None:
                database.execute(
                    "UPDATE edit_agent_runs SET current_revision_id=?,phase=? WHERE run_id=?",
                    (existing["revision_id"], "user_edit" if allow_user_edit else run.phase, normalized),
                )
                if existing["revision_id"] != run.current_revision_id:
                    # Arriving at an earlier picture again is still a step forward in the history people see.
                    self._append_event(
                        database, normalized, "revision_selected", {"revision_id": existing["revision_id"]}, utc_now()
                    )
                result = self._read_revision(database, existing["revision_id"])
                database.commit()
                return result, False
            ordinal = database.execute(
                "SELECT COALESCE(MAX(ordinal),-1)+1 value FROM edit_agent_revisions WHERE run_id=?",
                (normalized,),
            ).fetchone()["value"]
            revision_id = make_id("editrev_", [normalized, ordinal, digest])
            now = utc_now()
            database.execute(
                "INSERT INTO edit_agent_revisions VALUES(?,?,?,?,?,?,?,?)",
                (
                    revision_id,
                    normalized,
                    ordinal,
                    run.current_revision_id,
                    digest,
                    encoded(payload),
                    normalized_summary,
                    now,
                ),
            )
            database.execute(
                "UPDATE edit_agent_runs SET current_revision_id=?,phase=? WHERE run_id=?",
                (revision_id, "user_edit" if allow_user_edit else "editing", normalized),
            )
            self._append_event(
                database,
                normalized,
                "revision_created",
                {"revision_id": revision_id, "summary": normalized_summary},
                now,
            )
            result = self._read_revision(database, revision_id)
            database.commit()
            return result, True

    def undo(self, project_id: str, run_id: object, *, expected_revision_id: str | None = None) -> AgentRevision:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if expected_revision_id is not None and expected_revision_id != run.current_revision_id:
                raise ProjectError("revision_conflict", "作品版本已更新，請重新讀取。", status_code=409)
            current = self._read_revision(database, run.current_revision_id)
            if current.parent_revision_id is None:
                database.rollback()
                raise ProjectError("undo_unavailable", "目前已是最初版本。", status_code=409)
            parent = self._read_revision(database, current.parent_revision_id)
            database.execute(
                "UPDATE edit_agent_runs SET current_revision_id=? WHERE run_id=?",
                (parent.revision_id, normalized),
            )
            self._append_event(
                database,
                normalized,
                "revision_selected",
                {"revision_id": parent.revision_id},
                utc_now(),
            )
            database.commit()
            return parent

    def finish(
        self,
        project_id: str,
        run_id: object,
        summary: object,
        *,
        expected_revision_id: str | None = None,
        report: dict | None = None,
    ) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        normalized_summary = bounded_text(summary, "完成摘要", 1_000)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if expected_revision_id is not None and expected_revision_id != run.current_revision_id:
                raise ProjectError("revision_conflict", "作品版本已更新，請重新檢視。", status_code=409)
            if run.state != "running":
                database.rollback()
                raise ProjectError("edit_agent_not_running", "AI 剪輯工作並未執行。", status_code=409)
            now = utc_now()
            database.execute(
                "UPDATE edit_agent_runs SET state='succeeded',phase='completed',"
                "final_revision_id=current_revision_id,completed_at=? WHERE run_id=?",
                (now, normalized),
            )
            self._append_event(
                database,
                normalized,
                "run_finished",
                {"summary": normalized_summary, **({"report": report} if report else {})},
                now,
            )
            result = self._read_run(database, normalized)
            database.commit()
            return result

    def record_provider_outcome(
        self,
        project_id: str,
        run_id: object,
        attempt_id: str,
        *,
        usage: Mapping[str, int] | None,
        error_code: str | None = None,
        error_reason: str | None = None,
        message: str | None = None,
    ) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        bounded_text(attempt_id, "Provider attempt", 128)
        if error_code is not None:
            bounded_text(error_code, "Provider 錯誤", 128)
        usage_json = None
        if usage is not None:
            expected = {"input_tokens", "cached_input_tokens", "output_tokens"}
            if set(usage) != expected or any(
                isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in usage.values()
            ):
                raise ValueError("provider usage is invalid")
            if usage["cached_input_tokens"] > usage["input_tokens"]:
                raise ValueError("provider cached usage exceeds input usage")
            usage_json = encoded(dict(usage))
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            now = utc_now()
            if error_code is not None and run.state in {"queued", "running"}:
                database.execute(
                    "UPDATE edit_agent_runs SET state='failed',phase='failed',error_code=?,"
                    "provider_attempt_id=?,usage_json=?,completed_at=? WHERE run_id=?",
                    (error_code, attempt_id, usage_json, now, normalized),
                )
            else:
                database.execute(
                    "UPDATE edit_agent_runs SET provider_attempt_id=?,usage_json=? WHERE run_id=?",
                    (attempt_id, usage_json, normalized),
                )
            self._append_event(
                database,
                normalized,
                "provider_finished" if error_code is None else "provider_failed",
                {
                    "attempt_id": attempt_id,
                    "usage": usage,
                    "error_code": error_code,
                    **(
                        {"error_reason": " ".join(error_reason.split())[:300]}
                        if error_reason and error_reason.strip()
                        else {}
                    ),
                    "message": _closing_message(message),
                },
                now,
            )
            session = database.execute(
                "SELECT intent_json FROM production_sessions WHERE run_id=?", (normalized,)
            ).fetchone()
            if session is not None:
                from .refinement_references import clear_pending_round, restore_round

                intent = json.loads(session["intent_json"])
                request = intent.get("latest_revision_request") or {}
                changed = False
                if error_code is None:
                    changed = clear_pending_round(intent)
                elif request.get("base_revision_id") == run.current_revision_id:
                    changed = restore_round(intent)
                if changed:
                    database.execute(
                        "UPDATE production_sessions SET intent_json=? WHERE run_id=?",
                        (encoded(intent), normalized),
                    )
            result = self._read_run(database, normalized)
            database.commit()
            return result

    def get(self, project_id: str, run_id: object) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            return self._read_run(database, normalized)

    def latest(self, project_id: str) -> AgentRun | None:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as database:
            row = database.execute(
                "SELECT run_id FROM edit_agent_runs ORDER BY created_at DESC,rowid DESC LIMIT 1"
            ).fetchone()
            return None if row is None else self._read_run(database, row["run_id"])

    def latest_successful(self, project_id: str) -> AgentRun | None:
        """Return the newest published result, preserving it across failed retries."""

        validate_project_id(project_id)
        with self.projects.connect(project_id) as database:
            row = database.execute(
                "SELECT run_id FROM edit_agent_runs "
                "WHERE state='succeeded' AND final_revision_id IS NOT NULL "
                "ORDER BY completed_at DESC,rowid DESC LIMIT 1"
            ).fetchone()
            return None if row is None else self._read_run(database, row["run_id"])

    def final_revision(self, project_id: str, run_id: object) -> AgentRevision:
        """Return the immutable result only after the run finished successfully."""

        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            run = self._read_run(database, normalized)
            if run.state != "succeeded" or run.final_revision_id is None:
                raise ProjectError(
                    "edit_agent_result_not_ready",
                    "AI 剪輯版本尚未完成。",
                    status_code=409,
                )
            return self._read_revision(database, run.final_revision_id)

    def cancel(self, project_id: str, run_id: object) -> AgentRun:
        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            if run.state in {"succeeded", "failed", "cancelled", "interrupted"}:
                database.rollback()
                return run
            now = utc_now()
            database.execute(
                "UPDATE edit_agent_runs SET state='cancelled',phase='cancelled',"
                "error_code='user_cancelled',completed_at=? WHERE run_id=?",
                (now, normalized),
            )
            self._append_event(database, normalized, "run_cancelled", {}, now)
            result = self._read_run(database, normalized)
            database.commit()
            return result

    def interrupt_incomplete(self, project_id: str) -> int:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            rows = database.execute("SELECT run_id FROM edit_agent_runs WHERE state IN ('queued','running')").fetchall()
            now = utc_now()
            for row in rows:
                database.execute(
                    "UPDATE edit_agent_runs SET state='interrupted',phase='interrupted',"
                    "error_code='controller_stopped',completed_at=? WHERE run_id=?",
                    (now, row["run_id"]),
                )
                self._append_event(database, row["run_id"], "run_interrupted", {}, now)
            database.commit()
            return len(rows)

    def interrupt_for_shutdown(self, project_id: str, run_id: object) -> AgentRun:
        """Record Controller shutdown after its provider process has been stopped."""

        normalized = self._validate_run_id(run_id)
        with self.projects.connect(project_id) as database:
            database.execute("BEGIN IMMEDIATE")
            run = self._read_run(database, normalized)
            may_interrupt = run.state in {"queued", "running"} or (
                run.state == "failed" and run.error_code == "provider_cancelled"
            )
            if not may_interrupt:
                database.rollback()
                return run
            now = utc_now()
            database.execute(
                "UPDATE edit_agent_runs SET state='interrupted',phase='interrupted',"
                "error_code='controller_stopped',completed_at=? WHERE run_id=?",
                (now, normalized),
            )
            self._append_event(database, normalized, "run_interrupted", {}, now)
            result = self._read_run(database, normalized)
            database.commit()
            return result

    @staticmethod
    def _validate_run_id(value: object) -> str:
        if not isinstance(value, str) or RUN_ID_PATTERN.fullmatch(value) is None:
            raise ProjectError("edit_agent_not_found", "找不到 AI 剪輯工作。", status_code=404)
        return value

    @staticmethod
    def _append_event(database, run_id: str, event_type: str, payload: object, now: str) -> None:
        # Background preview completion can race a foreground tool call. Keep
        # sequence allocation and insertion in one write statement, including
        # callers that intentionally use SQLite autocommit.
        database.execute(
            "INSERT INTO edit_agent_events(run_id,sequence,event_type,payload_json,created_at) "
            "SELECT ?,COALESCE(MAX(sequence),0)+1,?,?,? FROM edit_agent_events WHERE run_id=?",
            (run_id, event_type, encoded(payload), now, run_id),
        )

    @staticmethod
    def _read_run(database, run_id: str) -> AgentRun:
        row = database.execute("SELECT * FROM edit_agent_runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            raise ProjectError("edit_agent_not_found", "找不到 AI 剪輯工作。", status_code=404)
        try:
            usage = None if row["usage_json"] is None else json.loads(row["usage_json"])
        except (json.JSONDecodeError, TypeError) as error:
            raise ProjectError("storage_corrupt", "Clipen 無法讀取 AI 用量紀錄。", status_code=500) from error
        return AgentRun(
            row["run_id"],
            row["project_id"],
            row["base_timeline_id"],
            row["state"],
            row["phase"],
            row["max_tool_calls"],
            row["tool_calls"],
            row["max_preview_renders"],
            row["preview_renders"],
            row["current_revision_id"],
            row["final_revision_id"],
            row["provider"],
            row["provider_attempt_id"],
            usage,
            row["error_code"],
            row["created_at"],
            row["started_at"],
            row["completed_at"],
        )

    @staticmethod
    def _read_revision(database, revision_id: str) -> AgentRevision:
        if not isinstance(revision_id, str) or REVISION_ID_PATTERN.fullmatch(revision_id) is None:
            raise ProjectError("edit_revision_not_found", "找不到剪輯修改版本。", status_code=404)
        row = database.execute("SELECT * FROM edit_agent_revisions WHERE revision_id=?", (revision_id,)).fetchone()
        if row is None:
            raise ProjectError("edit_revision_not_found", "找不到剪輯修改版本。", status_code=404)
        try:
            payload = json.loads(row["payload_json"])
            if hashlib.sha256(encoded(payload).encode("utf-8")).hexdigest() != row["payload_digest"]:
                raise ValueError("revision content digest mismatch")
            timeline = EditTimeline.from_payload(payload)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ProjectError("storage_corrupt", "Clipen 無法讀取剪輯修改版本。", status_code=500) from error
        return AgentRevision(
            row["revision_id"],
            row["run_id"],
            row["ordinal"],
            row["parent_revision_id"],
            timeline,
            row["summary"],
            row["created_at"],
        )
