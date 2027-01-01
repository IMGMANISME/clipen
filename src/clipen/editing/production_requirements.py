"""Actual production contents and what the selected Skills require a film to have, not aesthetic scoring."""

import json

from clipen.domain import TextClip, TrackKind
from clipen.painting import is_painting
from clipen.rendering.custom_components import is_custom

from .production_media import AgentAudioStore, load_text_styles
from .whole_file import or_else


def _custom_transitions(projects, project_id, timeline, videos, fps):
    titles = [item for track in timeline.tracks for item in track.items if isinstance(item, TextClip)]
    if not titles or len(videos) < 2:
        return []
    styles = load_text_styles(projects, project_id)
    custom = []
    for item in titles:
        profile = styles.get(item.style_id, {})
        if is_painting(profile):
            shots = set(profile["painting"]["clips"].values())
            custom.append((item, None, shots))
            continue
        if not is_custom(profile):
            continue
        sources = {still.get("item_id") for still in (profile.get("stills") or {}).values() if isinstance(still, dict)}
        custom.append((item, profile.get("anchor_item_id"), sources))

    transitions = []
    for outgoing, incoming in zip(videos, videos[1:]):
        cut = incoming.start_frame
        if outgoing.start_frame + outgoing.duration_frames != cut:
            continue
        # A painted passage or an anchored graphic carrying the outgoing picture over the cut is a
        # transition. A title or light effect confined to one shot is not.
        for item, anchor, sources in custom:
            if (
                item.start_frame <= cut < item.start_frame + item.duration_frames
                and (anchor in (outgoing.item_id, incoming.item_id) or incoming.item_id in sources)
                and outgoing.item_id in sources
            ):
                transitions.append(
                    {
                        "item_id": incoming.item_id,
                        "at_seconds": cut / fps,
                        "kind": "custom",
                        "duration_frames": item.duration_frames,
                    }
                )
                break
    return transitions


def _in_the_film(projects, project_id, videos, assets, fps):
    """The songs inside a film made as one file (one_film.py), where they play in it."""
    told = []
    films = projects.root / project_id / projects.ADDED_FOOTAGE / ".films"
    for version in dict.fromkeys(v.source.span.version_id for v in videos):
        known = films / f"{version}.json"
        if not known.is_file():
            continue
        for song in json.loads(known.read_text(encoding="utf-8"))["songs"]:
            asset = assets.get(song["asset_id"], {})
            made = asset.get("provenance", {})
            told.append(
                {
                    **song,
                    "name": asset.get("name", "未取得音訊來源"),
                    "role": asset.get("role", "music"),
                    "source_duration_seconds": asset.get("duration_seconds"),
                    "duck": True,
                    "licensed": all(made.get(k) for k in ("title", "creator", "source_url", "license_url", "license")) and made.get("license") != "unknown",
                    "provenance": made,
                }
            )
    return told


def production_contents(projects, project_id, timeline):
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    videos = [i for t in timeline.tracks if t.kind is TrackKind.VIDEO for i in t.items]
    directory = projects.root / project_id / "agent-audio"
    # Songs whose records cannot be read lose their names here, not the film its page.
    assets = or_else({}, lambda: {a["asset_id"]: a for a in AgentAudioStore(projects, project_id).public_assets()}) if directory.exists() else {}
    music = []
    transitions = []
    motion = []
    for n, item in enumerate(videos):
        for effect in item.effects:
            if effect.effect_id == "audio.layers":
                for layer in effect.parameters["layers"]:
                    asset = assets.get(layer["asset_id"], {})
                    provenance = asset.get("provenance", {})
                    licensed = (
                        all(provenance.get(k) for k in ("title", "creator", "source_url", "license_url", "license"))
                        and provenance.get("license") != "unknown"
                    )
                    music.append(
                        {
                            "asset_id": layer["asset_id"],
                            "name": asset.get("name", "未取得音訊來源"),
                            "role": asset.get("role", "unknown"),
                            "start_seconds": (item.start_frame + layer["start_frame"]) / fps,
                            "duration_seconds": layer["duration_frames"] / fps,
                            "source_offset_seconds": layer["source_offset_seconds"],
                            "source_duration_seconds": asset.get("duration_seconds"),
                            "gain_db": layer["gain_db"],
                            "duck": layer["duck"],
                            "licensed": bool(licensed),
                            "provenance": provenance,
                        }
                    )
            elif effect.effect_id == "video.transition" and n > 0 and effect.parameters["kind"] != "none":
                transitions.append({"item_id": item.item_id, "at_seconds": item.start_frame / fps, **effect.parameters})
            elif effect.effect_id == "video.join" and n > 0:
                p = effect.parameters
                transitions.append(
                    {
                        "item_id": item.item_id,
                        "at_seconds": item.start_frame / fps,
                        "kind": "join",
                        "duration_frames": round(float(p.get("seconds", 0.6)) * fps),
                    }
                )
            elif effect.effect_id in {
                "video.camera",
                "video.punch_in",
                "video.slow_push",
                "video.reframe",
                "video.speed_ramp",
                "video.speed",
                "video.motion",
            }:
                motion.append({"item_id": item.item_id, "effect_id": effect.effect_id})
    music += _in_the_film(projects, project_id, videos, assets, fps)
    built_in_cuts = {transition["item_id"] for transition in transitions}
    transitions.extend(
        transition
        for transition in _custom_transitions(projects, project_id, timeline, videos, fps)
        if transition["item_id"] not in built_in_cuts
    )
    transitions.sort(key=lambda transition: transition["at_seconds"])
    return {
        "clip_count": len(videos),
        "cut_count": max(0, len(videos) - 1),
        "music": music,
        "transitions": transitions,
        "motion": motion,
        "scope": "Actual timeline contents; placement and metadata do not prove listening or aesthetic quality.",
    }


