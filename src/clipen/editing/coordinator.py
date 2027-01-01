"""What asks an AI for a film or a change to one, one at a time, and what the page is told of it."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path

from clipen import errorlog, trouble, usage_data
from clipen.i18n import tr
from clipen.media import whence
from clipen.projects import ProjectError
from clipen.providers.codex import ProviderCancelled

from . import one_film
from .agent import AgentRun, EditAgentRepository
from .production_limits import timeline_stats
from .said_again import again


class EditAgentCoordinator:
    """Serialize provider jobs while the MCP server owns all timeline mutations."""

    def __init__(
        self,
        repository: EditAgentRepository,
        attempt_root: Path,
        *,
        queue_capacity: int = 4,
        local_runtime: tuple[Path, Path] | None = None,
        provider_id: str = "codex",
        films=None,
    ) -> None:
        """films(provider): what makes a film, or a change to one, in one conversation (one_film.py)."""
        root = Path(attempt_root).resolve(strict=True)
        if not root.is_dir() or attempt_root.is_symlink():
            raise ValueError("editing attempt root must be a safe directory")
        if not 1 <= queue_capacity <= 16:
            raise ValueError("editing queue capacity is invalid")
        from clipen.provider_registry import get_provider

        self.provider = get_provider(provider_id)
        self.repository = repository
        self.local_runtime = local_runtime
        self.attempt_root = root
        self.films = films or self._one_film
        self._queue: queue.Queue[tuple[str, str] | None] = queue.Queue(queue_capacity)
        self._cancel: dict[tuple[str, str], threading.Event] = {}
        self._projects: set[str] = set()
        self._worker: threading.Thread | None = None
        self._closed = False
        self._lock = threading.RLock()
        self._user_previews = {}
        # Set by the Controller: carries on a draft by itself once the plan's usage is back.
        self.auto_resume = None
        # Set by the Controller too: called right before the AI is asked for something, and says why when it cannot be.
        self.need_ai = lambda: None

    def use(self, provider_id: str) -> None:
        """Edit with another AI from now on. Not while one works or waits its turn: that run was asked of the AI it
        began with. The caller holds the model lock, so none begins meanwhile."""
        from clipen.provider_registry import get_provider

        provider = get_provider(provider_id)
        with self._lock:
            if self._cancel:
                raise BlockingIOError("an AI is editing")
            self.provider = provider

    def recover(self) -> int:
        recovered = 0
        for project in self.repository.projects.list_projects():
            recovered += self.repository.interrupt_incomplete(project.project_id)
            with self.repository.projects.connect(project.project_id) as db:
                db.execute(
                    "UPDATE production_evidence_jobs SET state='interrupted',error_code='controller_stopped' WHERE state='running'"
                )
            latest = self.repository.latest(project.project_id)
            if latest is not None and latest.state == "succeeded" and latest.provider_attempt_id is None:
                # finish_edit is durable before the provider process reports its
                # usage. A Controller shutdown in that narrow window must not
                # leave the UI waiting forever for a process that no longer
                # exists. Preserve the successful revision and mark the usage
                # handoff as unavailable.
                self.repository.record_provider_outcome(
                    project.project_id,
                    latest.run_id,
                    "recovered-" + latest.run_id.removeprefix("editrun_"),
                    usage=None,
                )
                recovered += 1
        return recovered

    def status(self, project_id: str) -> dict[str, object]:
        from .production_requirements import production_contents
        from .round_cost import rounds

        latest = self.repository.latest(project_id)
        published = self.repository.latest_successful(project_id)
        result = None
        if published is not None:
            revision = self.repository.final_revision(project_id, published.run_id)
            stats = timeline_stats(revision.timeline)
            with self.repository.projects.connect(project_id) as db:
                rows = db.execute(
                    "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='editorial_review' ORDER BY sequence DESC",
                    (published.run_id,),
                ).fetchall()
                completed_preview = db.execute(
                    "SELECT render_id FROM preview_renders WHERE timeline_id=? AND state='succeeded' ORDER BY created_at DESC LIMIT 1",
                    (revision.revision_id,),
                ).fetchone()
            assessment = next(
                (v for v in (json.loads(r["payload_json"]) for r in rows) if v["revision_id"] == revision.revision_id),
                None,
            )
            from .production_requirements import production_contents
            from .program_story import read_episode
            from .program_subtitles import subtitle_status
            from .whole_file import or_else

            result = {
                **revision.to_public(include_timeline=True),
                "run_id": published.run_id,
                "editorial_review": assessment,
                "creative_direction": self.repository.creative_direction(project_id, published.run_id),
                "episode": or_else(None, read_episode, self.repository.projects, project_id, published.run_id, revision.timeline),
                "subtitle_review": or_else(None, subtitle_status, self.repository.projects, project_id, revision.timeline),
                "production_contents": production_contents(self.repository.projects, project_id, revision.timeline),
                "export_url": self._export_url(project_id, published.run_id, revision.revision_id),
                "preview_url": f"/api/projects/{project_id}/preview/{completed_preview['render_id']}/media"
                if completed_preview
                else None,
                "proof_stats": {
                    "duration_seconds": stats.duration_seconds,
                    "clip_count": stats.clip_count,
                    "longest_clip_seconds": stats.longest_clip_seconds,
                    "title_count": stats.title_count,
                    "effect_count": stats.effect_count,
                },
            }
        production = None
        if latest is not None:
            session = self.repository.production_session(project_id, latest.run_id)
            if session is not None:
                draft = self.repository.current_revision(project_id, latest.run_id)
                from clipen.rendering import PreviewRenderRepository

                with self.repository.projects.connect(project_id) as db:
                    previews = db.execute(
                        "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='production_preview' ORDER BY sequence DESC LIMIT 1",
                        (latest.run_id,),
                    ).fetchone()
                    successful_preview = db.execute(
                        "SELECT e.payload_json FROM edit_agent_events e JOIN preview_renders p ON p.render_id=json_extract(e.payload_json,'$.render_id') AND p.project_id=? WHERE e.run_id=? AND e.event_type='production_preview' AND p.state='succeeded' ORDER BY e.sequence DESC LIMIT 1",
                        (project_id, latest.run_id),
                    ).fetchone()
                    checks = db.execute(
                        "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='sequence_validation' ORDER BY sequence DESC LIMIT 30",
                        (latest.run_id,),
                    ).fetchall()
                    jobs = db.execute(
                        "SELECT job_id,kind,state,error_code,result_json FROM production_evidence_jobs WHERE run_id=? ORDER BY rowid DESC LIMIT 10",
                        (latest.run_id,),
                    ).fetchall()
                    from .production_progress import production_activity

                    progress = production_activity(db, latest.run_id)
                from clipen.providers import liveness

                progress["ai_output_at"] = liveness.last_output(latest.run_id)
                from .one_film import OWN_WORK

                progress["own_work"] = OWN_WORK.get(latest.run_id)
                from clipen.media.waiting import is_waiting

                progress["footage_waiting"] = is_waiting(self.repository.projects.root / project_id)
                validation = next(
                    (
                        value
                        for row in checks
                        if (value := json.loads(row["payload_json"]))["revision_id"] == draft.revision_id
                    ),
                    None,
                )
                from .versions import versions

                with self.repository.projects.connect(project_id) as db:
                    film_versions = versions(db, latest.run_id, latest.provider)
                    succeeded = db.execute(
                        "SELECT e.payload_json FROM edit_agent_events e JOIN preview_renders p ON p.render_id=json_extract(e.payload_json,'$.render_id') AND p.project_id=? WHERE e.run_id=? AND e.event_type='production_preview' AND p.state='succeeded' ORDER BY e.sequence DESC LIMIT 200",
                        (project_id, latest.run_id),
                    ).fetchall()
                # A finished film is a preview of a version people chose to keep (an AI request that
                # finished, a manual edit or a restore); a newer preview of anything else is a draft.
                complete = {v["revision_id"]: v for v in film_versions if v["kind"] != "ai_partial"}
                finished_row = next(
                    (row for row in succeeded if json.loads(row["payload_json"])["revision_id"] in complete), None
                )
                draft_row = succeeded[0] if succeeded and succeeded[0] is not finished_row else None
                local_jobs = []
                for row in jobs:
                    value = json.loads(row["result_json"]) if row["result_json"] else {}
                    local_jobs.append(
                        {k: row[k] for k in ("job_id", "kind", "state", "error_code")}
                        | {k: value[k] for k in ("phase", "completed_bytes", "total_bytes") if k in value}
                    )
                from .production_preview import render_recipe_id

                recipe_id = render_recipe_id()
                projects = self.repository.projects
                draft_contents = production_contents(projects, project_id, draft.timeline)
                film_info = {}

                def preview_film_info(revision_id):
                    if revision_id not in film_info:
                        revision = draft
                        contents = draft_contents
                        if revision_id != draft.revision_id:
                            with projects.connect(project_id) as db:
                                revision = self.repository._read_revision(db, revision_id)
                            contents = production_contents(projects, project_id, revision.timeline)
                        timeline = revision.timeline
                        film_info[revision_id] = {
                            "duration_seconds": timeline_stats(timeline).duration_seconds,
                            "width": timeline.width,
                            "height": timeline.height,
                            "caption_count": sum(
                                len(t.items) for t in timeline.tracks if t.track_id == "agent-subtitles"
                            ),
                            "component_count": sum(
                                len(t.items)
                                for t in timeline.tracks
                                if t.track_id == "program-components" or t.track_id.startswith("program-components-")
                            ),
                            "summary": again(revision.summary),
                            "music": contents["music"],
                            "export_url": self._export_url(project_id, latest.run_id, revision_id),
                        }
                    return film_info[revision_id]

                from clipen.rendering.program_components import not_drawn_told

                from .one_film import sound_left

                def preview_value(row):
                    if row is None:
                        return None
                    entry = json.loads(row["payload_json"])
                    store = PreviewRenderRepository(self.repository.projects)
                    render = store.get(project_id, entry["render_id"])
                    if render["state"] == "running":
                        from clipen.rendering.stage import read_stage

                        render["stage"] = read_stage(store.output_path(project_id, entry["render_id"], prepare=False))
                        if render["stage"]:
                            render["stage"] = tr(render["stage"])
                    return {
                        **render,
                        "revision_id": entry["revision_id"],
                        "stale": entry["revision_id"] != draft.revision_id or entry.get("recipe_id") != recipe_id,
                        "media_url": f"/api/projects/{project_id}/preview/{entry['render_id']}/media",
                        # Of a film whose sound an earlier Clipen put together: "waits" for it to be done again, or "failed".
                        **(
                            {"sound": left}
                            if render["state"] == "succeeded"
                            and entry["revision_id"] == draft.revision_id
                            and (left := sound_left(self.repository.projects, project_id, draft.timeline, store.output_path(project_id, entry["render_id"], prepare=False)))
                            else {}
                        ),
                        # Rendered by Clipen when the first cut was done, before any effects.
                        **({"first_cut": True} if entry.get("first_cut") else {}),
                        **({"not_drawn": not_drawn_told(entry["not_drawn"])} if entry.get("not_drawn") else {}),
                        **(
                            {"film_info": preview_film_info(entry["revision_id"])}
                            if render["state"] == "succeeded"
                            else {}
                        ),
                    }

                preview = preview_value(previews)
                last_successful_preview = preview_value(successful_preview)
                finished_preview = preview_value(finished_row)
                draft_preview = preview_value(draft_row)
                by_revision = {v["revision_id"]: v for v in reversed(film_versions)}
                film = self._film_itself(project_id, draft, (preview, last_successful_preview, finished_preview, draft_preview))
                if film:
                    film["film_info"] = preview_film_info(draft.revision_id)
                if finished_preview:
                    finished_preview["version"] = by_revision.get(finished_preview["revision_id"])
                if draft_preview:
                    draft_preview["version"] = by_revision.get(draft_preview["revision_id"])
                from clipen.skills.catalog import editing_skills

                from .one_film import goes_on_alone, left_of_a_change

                production = {
                    # The AI is through and the person stopped the making of the film: it can be made without the AI.
                    "only_to_be_made": latest.state in ("cancelled", "failed", "interrupted") and goes_on_alone(self.repository, project_id, latest.run_id),
                    # What a change that was stopped had done already: it can be gone on with.
                    "left_of_a_change": left_of_a_change(self.repository.projects, project_id, latest.run_id, draft.revision_id) if latest.state in ("cancelled", "failed", "interrupted") else 0,
                    "intent": session["intent"],
                    "skill": {
                        k: session["skill"][k]
                        for k in (
                            "skill_id",
                            "name",
                            "version",
                            "content_hash",
                            "limitations",
                            "selected_visual_style_id",
                            "selected_font_style_id",
                        )
                        if k in session["skill"]
                    }
                    | {"editing_skills": editing_skills(session["skill"])},
                    "draft": draft.to_public(include_timeline=True),
                    "preview": preview,
                    "last_successful_preview": last_successful_preview,
                    "finished_preview": finished_preview,
                    "draft_preview": draft_preview,
                    # What a film made whole is played from while no preview of this version is there: its own file.
                    "film": film,
                    "validation": validation,
                    "local_jobs": local_jobs,
                    "production_contents": draft_contents,
                    "export_url": self._export_url(project_id, latest.run_id, draft.revision_id),
                    "progress": progress,
                }
        return {
            "latest_run": None if latest is None else latest.to_public(),
            "result": result,
            "production": production,
            "auto_resume": None if self.auto_resume is None else self.auto_resume.plan(project_id),
            # What the last films took here, for what the next one may take.
            "rounds": rounds(self.repository.projects),
        }

    def _film_itself(self, project_id, draft, previews):
        """The finished file of the version that is shown, as a preview of it, or None where a preview of it plays, or there is no such
        file. Whatever became of its preview, the person never sees an earlier cut in the place of the film."""
        from .one_film import SOUND, sound_left
        from .whole_file import film_file, version_of

        if any(p and p["state"] == "succeeded" and p["revision_id"] == draft.revision_id for p in previews):
            return None
        projects = self.repository.projects
        try:
            if (path := film_file(projects, project_id, draft.timeline)) is None:
                return None
            left = sound_left(projects, project_id, draft.timeline)
            return {
                "render_id": f"film-{draft.revision_id}-{path.stat().st_mtime_ns}",
                "state": "succeeded", "progress": 1.0, "error_code": None, "stale": False, "whole": True, "revision_id": draft.revision_id,
                "media_url": f"/api/projects/{project_id}/media/{version_of(draft.timeline)}?v={SOUND}{path.stat().st_mtime_ns}",
                **({"sound": left} if left else {}),
            }  # fmt: skip
        except Exception as error:  # noqa: BLE001 - the page then plays what previews there are
            errorlog.note("the finished film itself", error)
            return None

    def _export_url(self, project_id, run_id, revision_id):
        try:
            self.export_path(project_id, run_id, revision_id)
        except ProjectError:
            return None
        return f"/api/projects/{project_id}/edit-agent/{run_id}/exports/{revision_id}"

    def export_path(self, project_id, run_id, revision_id):
        """The film's data as a file. Nothing but its makers' own tools reads it, so only a test version hands it out."""
        from clipen import trial

        from .agent_models import REVISION_ID_PATTERN

        if not trial.TRIAL:
            raise ProjectError("agent_export_not_found", "找不到匯出的剪輯版本。", status_code=404)
        self.repository.get(project_id, run_id)
        if not isinstance(revision_id, str) or REVISION_ID_PATTERN.fullmatch(revision_id) is None:
            raise ProjectError("agent_export_not_found", "找不到匯出的剪輯版本。", status_code=404)
        with self.repository.projects.connect(project_id) as db:
            if (
                db.execute(
                    "SELECT 1 FROM edit_agent_revisions WHERE revision_id=? AND run_id=?", (revision_id, run_id)
                ).fetchone()
                is None
            ):
                raise ProjectError("agent_export_not_found", "匯出不屬於這次剪輯。", status_code=404)
        root = self.repository.projects.root / project_id / "agent-production"
        path = root / run_id / "exports" / (revision_id + ".json")
        if (
            any(p.is_symlink() for p in (root, root / run_id, root / run_id / "exports", path))
            or not path.is_file()
            or path.stat().st_size > 8 * 1024 * 1024
        ):
            raise ProjectError("agent_export_not_found", "匯出檔案遺失或不安全。", status_code=404)
        return path

    def start(
        self,
        project_id: str,
        request_id: object,
        consent: object,
        *,
        max_tool_calls: int = 96,
        max_preview_renders: int = 4,
        production: dict,
    ) -> AgentRun:
        if consent is not True:
            raise ProjectError(
                "edit_agent_consent_required",
                f"請先同意使用 {self.provider.display_name} 額度執行這次 AI 剪輯。",
                status_code=422,
            )
        self.need_ai()
        whence.needed(self.repository.projects, project_id)
        with self._lock:
            if self._closed or self._queue.full():
                raise ProjectError("edit_agent_busy", "AI 剪輯佇列目前已滿。", status_code=409)
            run, created = self.repository.create_run(
                project_id,
                request_id,
                provider=self.provider.provider_id,
                max_tool_calls=max_tool_calls,
                max_preview_renders=max_preview_renders,
                production=production,
            )
            if not created:
                return run
            key = (project_id, run.run_id)
            self.repository.record_run_event(*key, one_film.EVENT, {"version": 1})
            self._projects.add(project_id)
            self._cancel[key] = threading.Event()
            self._queue.put_nowait(key)
            usage_data.pressed(*key, self.attempt_root)
            if self._worker is None:
                self._worker = threading.Thread(
                    target=self._loop,
                    name="clipen-edit-agent",
                    daemon=True,
                )
                self._worker.start()
        return run

    def refine(
        self,
        project_id,
        run_id,
        request_id,
        expected_revision_id,
        instruction,
        consent,
        music_asset_id=None,
        expected_references_version=None,
        editing_skill_ids=None,
        scope=None,
        draw_again=False,
    ):
        """draw_again: what is on the timeline and shows nothing is to be drawn, all of it in this one round."""
        self._made_whole(project_id, run_id)
        if consent is not True:
            raise ProjectError(
                "edit_agent_consent_required",
                f"請同意使用 {self.provider.display_name} 額度修改影片。",
                status_code=422,
            )
        self.need_ai()
        self._need_footage(project_id, run_id)
        with self._lock:
            key = (project_id, run_id)
            if self._closed or self._queue.full() or key in self._cancel:
                raise ProjectError("edit_agent_busy", "AI 製作仍在執行，請稍後再試。", status_code=409)
            from .film_elements import busy

            if busy(run_id):
                raise ProjectError("edit_agent_busy", "元件的位置還在更新，請稍後再試。", status_code=409)
            again = None
            if draw_again:
                from .one_film import not_drawn

                if not (what := not_drawn(self.repository.projects, project_id, self.repository.current_revision(project_id, run_id).timeline)):
                    raise ProjectError("nothing_to_draw", "沒有要重畫的元件。", status_code=409)
                again = {"names": list(dict.fromkeys(one["name"] for one in what)), "what": what}
            run, created = self.repository.request_refinement(
                project_id,
                run_id,
                request_id,
                expected_revision_id,
                instruction,
                music_asset_id,
                expected_references_version,
                provider=self.provider.provider_id,
                editing_skill_ids=editing_skill_ids,
                scope=scope,
                draw_again=again,
            )
            if not created:
                return run
            self._projects.add(project_id)
            self._cancel[key] = threading.Event()
            self._queue.put_nowait(key)
            usage_data.pressed(*key, self.attempt_root)
            if self._worker is None:
                self._worker = threading.Thread(target=self._loop, name="clipen-edit-agent", daemon=True)
                self._worker.start()
            return run

    def workbench_edit(self, project_id, run_id, tool, arguments, expected_revision_id, mutation_id):
        from .workbench import edit

        with self._lock:
            return edit(self.repository, project_id, run_id, tool, arguments, expected_revision_id, mutation_id)

    def workbench_render(self, project_id, run_id, expected_revision_id):
        from .workbench import idle, tools_for

        # A person tuning a graphic saves again and again; the newest version replaces a render still under way.
        earlier = self._user_previews.get((project_id, run_id))
        if earlier is not None:
            self._stop_user_renders(project_id, earlier)
        with self._lock:
            run = idle(self.repository, project_id, run_id)
            if run.current_revision_id != expected_revision_id:
                raise ProjectError("revision_conflict", "影片已更新，請重新讀取。", status_code=409)
            key = (project_id, run_id)
            tools = self._user_previews.get(key)
            if tools is None:
                tools = tools_for(self.repository, project_id, run_id)
                self._user_previews[key] = tools
            if hasattr(tools, "_session_cache"):
                del tools._session_cache
            return tools.render_preview().payload

    def _stop_user_renders(self, project_id, tools):
        from clipen.rendering import PreviewRenderRepository

        store = PreviewRenderRepository(self.repository.projects)
        for render_id, (cancel, thread) in list(getattr(tools, "_preview_jobs", {}).items()):
            if thread.is_alive():
                store.request_cancel(project_id, render_id)
                cancel.set()
                thread.join(timeout=30)

    def resume(self, project_id: str, run_id: str, consent: object, provider: object = None) -> AgentRun:
        """provider: the AI whose usage the person agreed to on the button. Without it, as where a draft goes on by itself, only the
        AI that was at it goes on with it."""
        self._made_whole(project_id, run_id)
        if consent is not True:
            raise ProjectError(
                "edit_agent_consent_required", f"請同意接續使用 {self.provider.display_name} 額度。", status_code=422
            )
        # What is left of such a film is Clipen's own work, whichever AI is in use now.
        alone = one_film.goes_on_alone(self.repository, project_id, run_id)
        if not alone:
            self.need_ai()
            self._who_goes_on(project_id, run_id, provider)
        self._need_footage(project_id, run_id)
        with self._lock:
            key = (project_id, run_id)
            if self._closed or self._queue.full() or key in self._cancel:
                raise ProjectError("edit_agent_busy", "製作工作仍在結束或佇列已滿，請稍後再試。", status_code=409)
            if not alone:
                self._who_goes_on(project_id, run_id, provider)  # Another may have been picked meanwhile.
            run = self.repository.resume_stopped(project_id, run_id, provider=None if alone else provider)
            self._projects.add(project_id)
            self._cancel[key] = threading.Event()
            self._queue.put_nowait(key)
            usage_data.pressed(*key, self.attempt_root)
            if self._worker is None:
                self._worker = threading.Thread(target=self._loop, name="clipen-edit-agent", daemon=True)
                self._worker.start()
            return run

    def _need_footage(self, project_id, run_id) -> None:
        """Before anybody's usage is spent: an AI looks at the footage itself, and it may be on a disk that is away."""
        whence.needed(self.repository.projects, project_id, [(row["version_id"], row.get("role") or "source") for row in self.repository.production_session(project_id, run_id)["sources"]])

    def _who_goes_on(self, project_id, run_id, provider) -> None:
        """Nobody's usage is spent but that of the AI the person was told of: the one in use must be the one they pressed for."""
        now = self.provider
        if provider is not None and provider != now.provider_id:
            raise ProjectError("another_ai_now", tr(f"現在用的是 {now.display_name}，請再按一次。", f"{now.display_name} is in use now. Press again."), status_code=409)
        if provider is None and (theirs := self.repository.get(project_id, run_id).provider) != now.provider_id:
            from clipen.provider_registry import get_provider

            name = get_provider(theirs).display_name
            raise ProjectError("provider_mismatch", tr(f"這支停在 {name} 手上，要換 {now.display_name} 接著做，請在剪輯頁按。", f"{name} was at this one. To have {now.display_name} go on, press it on the Edit page."), status_code=409)

    def _made_whole(self, project_id, run_id) -> None:
        """Only a film one conversation made can be given back to an AI. One an earlier Clipen put together step by step is
        watched, changed by hand and exported; the tools an AI changed it with are gone."""
        try:
            self.repository.get(project_id, run_id)
        except ProjectError:
            return  # Whoever asked is told that there is none.
        if not one_film.is_one(self.repository, project_id, run_id):
            raise ProjectError(
                "made_the_earlier_way",
                "這支是舊版做的，可以看、手改、匯出；要請 AI 改，請開新作品。",
                status_code=409,
            )

    def cancel(self, project_id: str, run_id: str) -> AgentRun:
        with self._lock:
            run = self.repository.cancel(project_id, run_id)
            token = self._cancel.get((project_id, run_id))
            if token is not None:
                token.set()
            return run

    def close(self, timeout: float = 15) -> None:
        for tools in self._user_previews.values():
            tools.close_production()
        with self._lock:
            if self._closed:
                return
            self._closed = True
            active = tuple(self._cancel)
            for token in self._cancel.values():
                token.set()
            while True:
                try:
                    queued = self._queue.get_nowait()
                except queue.Empty:
                    break
                if queued is not None:
                    self._queue.task_done()
            worker = self._worker
            if worker is not None:
                self._queue.put_nowait(None)
        if worker is not None:
            worker.join(max(0, timeout))
        for project_id, run_id in active:
            try:
                self.repository.interrupt_for_shutdown(project_id, run_id)
            except ProjectError:
                pass
            usage_data.over(project_id, run_id, closing_down=True)
        usage_data.written()
        for project_id in self._projects:
            try:
                self.repository.interrupt_incomplete(project_id)
            except ProjectError:
                pass  # Deleted since.

    def _end_attempt_renders(self, key) -> None:
        from clipen.rendering import PreviewRenderRepository
        from clipen.rendering.scratch import sweep

        try:
            PreviewRenderRepository(self.repository.projects).interrupt_attempt_renders(*key)
            sweep(self.repository.projects.root / key[0])
        except (ProjectError, OSError):
            pass

    def cancel_workbench_render(self, project_id, run_id) -> dict:
        """The person stops the preview under way; the film and every shot made so far stay."""
        from clipen.rendering import PreviewRenderRepository

        self.repository.get(project_id, run_id)
        store = PreviewRenderRepository(self.repository.projects)
        current = store.current(project_id)
        if current is None or current["state"] not in {"queued", "running"}:
            return {"render": current}
        store.request_cancel(project_id, current["render_id"])
        job = getattr(self._user_previews.get((project_id, run_id)), "_preview_jobs", {}).get(current["render_id"])
        if job is not None:
            job[0].set()
        return {"render": store.get(project_id, current["render_id"])}

    def _one_film(self, provider_id):
        return one_film.OneFilm(self.repository, self.attempt_root, provider_id, self.local_runtime)

    def _open_footage(self, key, cancel) -> None:
        """Reads the footage's disks once before the AI starts, while whoever pressed the button is still there."""
        from clipen.media.waiting import first_look

        try:
            first_look(self.repository.projects, key[0], cancel)
        except Exception as error:  # noqa: BLE001 - a look ahead never stops a film
            errorlog.note("first look at the footage", error)

    def _never_left_running(self, key, cancel, error) -> bool:
        """Nothing works on this film any more, so it is not left as one being made. With no room or no disk to write that down on, it
        is tried again until there is. Tells whether it had been left so."""
        while True:
            try:
                if self.repository.get(*key).state not in {"queued", "running"}:
                    return False
                self.repository.record_provider_outcome(
                    *key,
                    "agent-launch-" + key[1].removeprefix("editrun_"),
                    usage=None,
                    # The AI's own failures are told by whoever asked it; what lands here is a fault of Clipen's, or of the disk.
                    error_code=trouble.of_the_disk(self.repository.projects.root, error) or "clipen_error",
                )
                return True
            except ProjectError as again:
                if again.code not in trouble.WORDS or cancel.wait(3):
                    return True

    def _loop(self) -> None:
        while True:
            key = self._queue.get()
            try:
                if key is None:
                    return
                with self._lock:
                    cancel = self._cancel[key]
                if cancel.is_set():
                    continue
                provider_id = self.repository.get(*key).provider
                if provider_id != self.provider.provider_id and not one_film.goes_on_alone(self.repository, *key):
                    # Never spend another provider's quota on a run the user
                    # authorised for the provider it was created with.
                    self.repository.record_provider_outcome(
                        *key,
                        "agent-mismatch-" + key[1].removeprefix("editrun_"),
                        usage=None,
                        error_code="provider_mismatch",
                    )
                    continue
                self._end_attempt_renders(key)
                self._open_footage(key, cancel)
                self.films(provider_id).execute(*key, cancel=cancel)
            except ProviderCancelled:
                pass
            except Exception as error:
                # One that was stopped, or is another AI's, ends this way as well: that is written down already and nothing to note.
                if (key is not None and self._never_left_running(key, cancel, error)) or not isinstance(error, ProjectError):
                    errorlog.note("AI edit", error)
            finally:
                if key is not None:
                    try:
                        with self.repository.projects.connect(key[0]) as db:
                            db.execute(
                                "UPDATE production_evidence_jobs SET state='interrupted',error_code='provider_ended' WHERE run_id=? AND state='running'",
                                (key[1],),
                            )
                    except ProjectError:
                        pass
                    self._end_attempt_renders(key)
                    try:
                        from .production_media import prune_unused_stills

                        prune_unused_stills(self.repository.projects, key[0])
                    except Exception:
                        pass
                    usage_data.over(*key, closing_down=self._closed)
                    with self._lock:
                        self._cancel.pop(key, None)
                self._queue.task_done()
