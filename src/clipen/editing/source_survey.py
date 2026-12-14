"""Pages of the source inventory for the AI to screen, and the record of which sources it has seen."""

import json
import math
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from clipen.domain import Rational, SourceSpan
from clipen.i18n import english
from clipen.media import MediaPreviewRepository
from clipen.projects import ProjectError

from .agent_models import ToolResult
from .production_media import sample_frames
from .production_preview import _event
from .source_cards import TILE, describe_sound, read_card, read_speech, reference_level

PAGE_TILES = 48
COLUMNS = 6
_BACKGROUND = (18, 18, 20)
_SPEECH_LINES = 12
_SPEECH_TEXT = 80


def video_sources(tools):
    return [row for row in tools._source_rows() if row["kind"] == "video"]


def missing_sources(tools):
    with tools.repository.projects.connect(tools.project_id) as db:
        rows = db.execute(
            "SELECT payload_json FROM edit_agent_events WHERE run_id=? AND event_type='source_survey'",
            (tools.run_id,),
        )
        covered = {tuple(key) for row in rows for key in json.loads(row["payload_json"])["streams"]}
    return [row for row in video_sources(tools) if (row["version_id"], row["stream_index"]) not in covered]


def _speech_lines(segments):
    lines = [
        f"{a:.0f}-{b:.0f}s {text[:_SPEECH_TEXT]}" + (" (unsure)" if unsure else "")
        for a, b, text, unsure in segments[:_SPEECH_LINES]
    ]
    if len(segments) > _SPEECH_LINES:
        lines.append(f"+{len(segments) - _SPEECH_LINES} more lines: search_source_dialogue with this version_id")
    return lines


def _sampled(tools, media, source, folder):
    """Frames straight from the original for a source whose card is not made yet."""
    base = source["time_base"]
    span = SourceSpan(
        source["version_id"],
        source["stream_index"],
        source["start_pts"],
        source["end_pts"],
        Rational(base["num"], base["den"]),
    )
    duration = source["duration_seconds"]
    # A very short stream can end before the requested late seek reaches a frame.
    offsets = [0] if duration <= 0.25 else [duration * fraction for fraction in (0.05, 0.5, 0.9)]
    frames = []
    with TemporaryDirectory(dir=folder) as temporary:
        paths, _ = sample_frames(
            media,
            tools.project_id,
            span,
            offsets,
            Path(temporary),
            tools._cancel_event(),
            width=TILE[0],
            measure_scene=False,
        )
        for offset, path in zip(offsets, paths):
            with Image.open(path) as frame:
                frame.thumbnail(TILE)
                tile = Image.new("RGB", TILE, _BACKGROUND)
                tile.paste(frame, ((TILE[0] - frame.width) // 2, (TILE[1] - frame.height) // 2))
                frames.append((offset, tile))
    return frames


def survey(tools, offset):
    """One page of footage: each source's frames where its picture changes, its sound and its speech.

    Sources follow one another across the page, 48 frames at most, so short takes share a page with
    long ones; a red edge marks where the next source starts.
    """
    sources = video_sources(tools)
    if offset >= len(sources):
        return ToolResult({"sources": [], "total": len(sources), "next_offset": None})
    projects = tools.repository.projects
    language = "en" if english() else "zh"
    cards = [read_card(projects, tools.project_id, s["version_id"], s["stream_index"]) for s in sources]
    # Loud and quiet are told against all of this footage, the same on every page.
    reference = reference_level([card[0] for card in cards if card is not None])
    page = []
    used = 0
    for row in range(offset, len(sources)):
        source = sources[row]
        card = cards[row]
        count = len(card[0]["times"]) if card else (1 if source["duration_seconds"] <= 0.25 else 3)
        if page and used + count > PAGE_TILES:
            break
        page.append((row, source, card))
        used += count
    folder = tools._workdir("samples")
    media = getattr(tools, "media", None) or MediaPreviewRepository(projects)
    tiles = []
    covered = []
    results = []
    for row, source, card in page:
        entry = {
            "row": row + 1,
            "version_id": source["version_id"],
            "stream_index": source["stream_index"],
            "display_name": source["display_name"],
            "duration_seconds": round(source["duration_seconds"], 2),
        }
        try:
            if card is not None:
                facts, strip = card
                with Image.open(strip) as image:
                    frames = [
                        (t, image.crop((n * TILE[0], 0, (n + 1) * TILE[0], TILE[1])).convert("RGB"))
                        for n, t in enumerate(facts["times"])
                    ]
                entry["sound"] = describe_sound(facts["levels"], reference)
                if facts["levels"] is not None:
                    speech = read_speech(
                        projects, tools.project_id, source["version_id"], source["stream_index"], language
                    )
                    entry["speech"] = (
                        "not recognised yet" if speech is None else _speech_lines(speech) if speech else "nobody speaks"
                    )
            else:
                frames = _sampled(tools, media, source, folder)
        except ProjectError as error:
            if error.code == "user_cancelled":
                raise
            entry["error_code"] = error.code
            results.append(entry)
            continue
        entry["frames"] = len(frames)  # each labelled with its offset on the page
        tiles += [(row + 1, t, image, n == 0) for n, (t, image) in enumerate(frames)]
        results.append(entry)
        covered.append((source["version_id"], source["stream_index"]))
    sheet = Image.new("RGB", (TILE[0] * COLUMNS, TILE[1] * max(1, math.ceil(len(tiles) / COLUMNS))), _BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for n, (label, t, image, first) in enumerate(tiles):
        x, y = (n % COLUMNS) * TILE[0], (n // COLUMNS) * TILE[1]
        sheet.paste(image, (x, y))
        text = f"#{label} {t:.1f}s"
        draw.rectangle((x, y + TILE[1] - 12, x + 6 * len(text) + 4, y + TILE[1]), fill=(0, 0, 0))
        draw.text((x + 2, y + TILE[1] - 12), text, fill=(250, 210, 80))
        if first:
            draw.line((x, y, x, y + TILE[1]), fill=(255, 80, 80), width=2)
    path = folder / f"survey-{secrets.token_hex(12)}.jpg"
    sheet.save(path, quality=82)
    if covered:
        _event(tools, "source_survey", {"streams": covered})
    next_offset = offset + len(page)
    return ToolResult(
        {
            "sources": results,
            "total": len(sources),
            "next_offset": next_offset if next_offset < len(sources) else None,
            "reading": "Frames are labelled #row offset; a red edge starts the next source. Speech is a local "
            "speech-recognition draft and may mis-hear words; lines marked (unsure) most likely.",
        },
        (path,),
    )
