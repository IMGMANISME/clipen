"""The review workbench: read the current film, restore a version, reword graphics, render and export it."""

import json
import threading

from clipen.projects import DirectoryReference, DirectoryRole, ProjectError
from clipen.projects.storage import utc_now

from .agent_tools import EditAgentTools
from .production_media import AgentAudioStore
from .refinement_references import public_state, sent

# Changes go through review notes to the AI; the user picks which version is current and edits graphics directly.
USER_TOOLS = frozenset(
    {
        "restore_revision",
        "edit_component",
        "edit_component_look",
        "remove_program_component",
        "edit_caption",
        "slip_clip",
    }
)


def _captions(repository, project_id, timeline):
    """Every caption a person may correct: its delivery and emphasis, and whether its design plays live."""
    from .production_media import load_text_styles

    styles = load_text_styles(repository.projects, project_id)
    result = {}
    for track in timeline.tracks:
        if track.track_id != "agent-subtitles":
            continue
        for item in track.items:
            profile = styles.get(item.style_id, {})
            result[item.item_id] = {
                "delivery": profile.get("delivery", "dialogue"),
                "emphasis": profile.get("emphasis", []),
                "live": bool(styles.get(profile.get("design") or "")),
            }
    return result


def _shots(repository, project_id, run_id, timeline):
    """How far each shot can slip in its footage, in frames earlier and later."""
    from clipen.domain import TrackKind

    from .slip import room

    try:
        tools = tools_for(repository, project_id, run_id)
        video = next(t for t in timeline.tracks if t.kind is TrackKind.VIDEO)
    except (ProjectError, StopIteration):
        return {}
    result = {}
    for item in video.items:
        earlier, later = room(tools, item)
        span = item.source.span
        unit = span.time_base.numerator / span.time_base.denominator
        result[item.item_id] = {
            "earlier": earlier,
            "later": later,
            "source_start_seconds": round(int(span.start_pts) * unit, 3),
            "source_end_seconds": round(int(span.end_pts) * unit, 3),
            "version_id": span.version_id,
        }
    return result


def idle(repository, project_id, run_id):
    run = repository.get(project_id, run_id)
    latest = repository.latest(project_id)
    if latest is None or latest.run_id != run_id or run.state in {"queued", "running"}:
        raise ProjectError("edit_agent_busy", "請先停止 AI 製作，再還原、更新預覽或匯出這一版。", status_code=409)
    if repository.production_session(project_id, run_id) is None:
        raise ProjectError("production_required", "這個版本不是可編輯的影片製作。", status_code=409)
    return run


def tools_for(repository, project_id, run_id):
    tools = EditAgentTools(repository, project_id, run_id)
    tools._user_edit = True
    return tools


def state(repository, project_id, run_id):
    revision = repository.current_revision(project_id, run_id)
    from .versions import film_seconds, film_usage, versions

    with repository.projects.connect(project_id) as db:
        # One entry per complete edit; the AI's per-step revisions stay internal.
        from .production_media import load_text_styles

        history = versions(
            db,
            run_id,
            repository.get(project_id, run_id).provider,
            load_text_styles(repository.projects, project_id),
            revision.revision_id,
        )
        usage = film_usage(db, run_id)
        seconds = film_seconds(db, run_id)
        for version in history:
            row = db.execute(
                "SELECT payload_json FROM edit_agent_revisions WHERE revision_id=? AND run_id=?",
                (version["revision_id"], run_id),
            ).fetchone()
            if row:
                value = json.loads(row["payload_json"])
                rate = value["frame_rate"]
                version["duration_seconds"] = value["duration_frames"] * rate["den"] / rate["num"]
            preview = db.execute(
                "SELECT render_id FROM preview_renders WHERE timeline_id=? AND state='succeeded' ORDER BY created_at DESC LIMIT 1",
                (version["revision_id"],),
            ).fetchone()
            version["preview_url"] = (
                f"/api/projects/{project_id}/preview/{preview['render_id']}/media" if preview else None
            )
    intent = (repository.production_session(project_id, run_id) or {}).get("intent", {})
    try:
        editing = tools_for(repository, project_id, run_id)._component_editing()
    except (ProjectError, KeyError, StopIteration):
        editing = {"components": {}, "visual_styles": [], "font_styles": []}
    return {
        "revision": revision.to_public(include_timeline=True),
        "component_editing": editing,
        "captions": _captions(repository, project_id, revision.timeline),
        "shots": _shots(repository, project_id, run_id, revision.timeline),
        "history": history,
        "ai_usage": usage,
        "ai_seconds": seconds,
        "references": public_state(intent, revision.timeline),
        "sent_notes": sent(intent),
        "audio_assets": AgentAudioStore(repository.projects, project_id).public_assets(),
        "style_skill": _style(repository, project_id, run_id),
    }


def _style(repository, project_id, run_id):
    """The film's own editing style, rewritten once a version is finished; never in the way of the page."""
    from . import style_skill

    try:
        if repository.get(project_id, run_id).state in {"queued", "running"}:
            return style_skill.summary(repository, project_id)
        return style_skill.refresh(repository, project_id, run_id)
    except (OSError, ProjectError, KeyError, ValueError):
        return {"ready": False}


def edit(repository, project_id, run_id, name, arguments, expected, mutation_id):
    idle(repository, project_id, run_id)
    if name not in USER_TOOLS:
        raise ProjectError(
            "tool_not_allowed", "請用審片注記交給 AI 修改；這裡只能還原版本或編輯畫面效果。", status_code=422
        )
    tools = tools_for(repository, project_id, run_id)
    try:
        result = tools.call(name, {**arguments, "expected_revision_id": expected, "mutation_id": mutation_id})
        return result.payload
    finally:
        tools.close_production()


def import_music(repository, project_id, path, display_name):
    from clipen.finishing.audio import inspect_library

    store = AgentAudioStore(repository.projects, project_id)
    directory = path.parent
    info = directory.stat()
    reference = DirectoryReference(
        DirectoryRole.SOURCE, str(directory), directory.name, "使用者指定配樂", info.st_dev, info.st_ino, utc_now()
    ).to_storage()
    assets, issues = inspect_library("music", reference, threading.Event(), lambda _: None)
    if len(assets) != 1:
        raise ProjectError("music_invalid", "音樂檔無法解碼或沒有可用聲音。", status_code=422)
    asset = assets[0]
    asset["name"] = display_name
    asset["provenance"] = {
        "source": "user_upload",
        "title": display_name,
        "license": "user_supplied",
        "rights_verified": False,
        "attribution": "使用者提供；系統未驗證授權。",
        "changes": "將依剪輯需要截取、調整音量及淡入淡出。",
    }
    store.add(assets, reference)
    return next(a for a in store.public_assets() if a["asset_id"] == asset["asset_id"])


_MUSIC_SUFFIXES = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif"}


def footage_music(repository, project_id):
    """Sound-only files found in the footage check, offered as music so a song beside the clips needs no upload."""
    from pathlib import PurePosixPath

    with repository.projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT items.version_id,items.display_name,assets.relative_path,versions.probe_json "
            "FROM current_inventory AS current "
            "JOIN inventory_items AS items ON items.run_id=current.run_id "
            "JOIN assets ON assets.asset_id=items.asset_id "
            "JOIN asset_versions AS versions ON versions.version_id=items.version_id "
            "WHERE items.kind='audio' AND items.status='usable' ORDER BY items.display_name"
        ).fetchall()
    result = []
    for row in rows:
        if PurePosixPath(row["relative_path"]).suffix.lower() not in _MUSIC_SUFFIXES:
            continue
        probe = json.loads(row["probe_json"] or "{}")
        try:
            seconds = float(probe.get("duration_seconds"))
        except (TypeError, ValueError):
            seconds = None
        result.append(
            {
                "version_id": row["version_id"],
                "name": row["display_name"],
                "duration_seconds": seconds,
                "media_url": f"/api/projects/{project_id}/media/{row['version_id']}",
            }
        )
    return result


def import_footage_music(repository, project_id, version_id):
    """A sound file from the footage folder, copied into the project's music like an upload; the original stays put."""
    import os
    import secrets
    import shutil
    from pathlib import PurePosixPath

    from clipen.media import MediaPreviewRepository

    chosen = next((m for m in footage_music(repository, project_id) if m["version_id"] == version_id), None)
    if chosen is None:
        raise ProjectError("music_missing", "這個聲音檔不在素材檢查的結果裡，請重新檢查素材。", status_code=404)
    store = AgentAudioStore(repository.projects, project_id)
    preview = MediaPreviewRepository(repository.projects).open(project_id, version_id)
    directory = store.directory / ("upload-" + secrets.token_hex(16))
    try:
        directory.mkdir(mode=0o700)
        path = directory / ("music" + PurePosixPath(chosen["name"]).suffix.lower())
        with os.fdopen(os.dup(preview.descriptor), "rb") as source, path.open("xb") as output:
            path.chmod(0o600)
            source.seek(0)
            shutil.copyfileobj(source, output)
        asset = import_music(repository, project_id, path, chosen["name"])
        directory = None
        # The person's own file from their footage folder, not one downloaded or uploaded here.
        records = store.records()
        for record in records:
            if record["asset"]["asset_id"] == asset["asset_id"]:
                record["asset"]["provenance"] = {**record["asset"]["provenance"], "source": "user_footage"}
        from .production_media import atomic_json

        atomic_json(store.manifest, records)
        return next(a for a in store.public_assets() if a["asset_id"] == asset["asset_id"])
    finally:
        preview.close()
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)


def music_file(repository, project_id, asset_id):
    """A stored music track's file, for listening before it is chosen."""
    import os
    from pathlib import Path, PurePosixPath

    from clipen.finishing.audio import open_asset

    context = AgentAudioStore(repository.projects, project_id).context(asset_id)
    descriptor, asset = open_asset(context, asset_id)  # checks the file is still the one stored
    os.close(descriptor)
    folder = Path(context["directories"][asset["role"]]["canonical_path"])
    return folder.joinpath(*PurePosixPath(asset["relative_path"]).parts)


def music_choice(repository, project_id, asset_id):
    if asset_id is None:
        return None
    asset = next(
        (
            a
            for a in AgentAudioStore(repository.projects, project_id).public_assets()
            if a["asset_id"] == asset_id and a["role"] == "music"
        ),
        None,
    )
    if asset is None:
        raise ProjectError("music_missing", "指定的配樂不在本作品，請重新選擇。", status_code=422)
    return {"mode": "user", "asset_id": asset_id, "name": asset["name"]}


# Enough steps per read to keep a replay moving without sending the whole run at once.
_REPLAY_BATCH = 40


def replay(repository, project_id, run_id, after):
    """The AI's steps in order, each with the cut it left, so the person can watch the edit take shape.

    Every tool change already saved a revision; nothing extra is recorded or asked of the AI."""
    if isinstance(after, bool) or not isinstance(after, int) or after < -1:
        raise ProjectError("command_invalid", "after 必須是整數。", status_code=422)
    repository.get(project_id, run_id)
    with repository.projects.connect(project_id) as db:
        rows = db.execute(
            "SELECT revision_id,ordinal,summary,created_at,payload_json FROM edit_agent_revisions "
            "WHERE run_id=? AND ordinal>? ORDER BY ordinal LIMIT ?",
            (run_id, after, _REPLAY_BATCH),
        ).fetchall()
        latest = db.execute(
            "SELECT COALESCE(MAX(ordinal),-1) FROM edit_agent_revisions WHERE run_id=?", (run_id,)
        ).fetchone()[0]
    return {
        "latest": latest,
        "steps": [
            {
                "revision_id": row["revision_id"],
                "ordinal": row["ordinal"],
                "summary": row["summary"],
                "created_at": row["created_at"],
                "timeline": json.loads(row["payload_json"]),
            }
            for row in rows
        ],
    }
