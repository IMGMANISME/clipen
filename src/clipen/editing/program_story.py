"""A source-bound episode treatment; never a synthetic aesthetic score."""

import json

from clipen.domain import TrackKind
from clipen.finishing.models import digest
from clipen.projects import ProjectError


def cut_signature(timeline):
    return digest(
        [
            {
                "item_id": i.item_id,
                "start_frame": i.start_frame,
                "duration_frames": i.duration_frames,
                "source": i.source.span.to_storage(),
                "source_audio_muted": any(
                    e.effect_id == "audio.source" and e.parameters["mode"] == "mute" for e in i.effects
                ),
            }
            for t in timeline.tracks
            if t.kind is TrackKind.VIDEO
            for i in t.items
        ]
    )


def read_episode(projects, project_id, run_id, timeline):
    base = projects.root / project_id / "agent-production"
    path = base / run_id / "analysis" / "episode.json"
    if any(p.is_symlink() for p in (base, base / run_id, base / run_id / "analysis", path)):
        raise ProjectError("storage_unsafe", "節目規劃路徑不安全。", status_code=409)
    if not path.is_file():
        return None
    if path.stat().st_size > 128000:
        raise ProjectError("storage_corrupt", "節目規劃超過上限。", status_code=409)
    value = json.loads(path.read_text())
    return value if value["cut_signature"] == cut_signature(timeline) else None
