"""Bounded contact sheets and recorded visual coverage of the source inventory."""

import json
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from clipen.domain import Rational, SourceSpan
from clipen.media import MediaPreviewRepository
from clipen.projects import ProjectError

from .agent_models import ToolResult
from .production_media import sample_frames
from .production_preview import _event

# Sources per page, shown as sheets of SHEET_ROWS: fewer calls without shrinking any frame.
PAGE_SIZE = 16
SHEET_ROWS = 8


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


def survey(tools, offset):
    sources = video_sources(tools)
    page = sources[offset : offset + PAGE_SIZE]
    if not page:
        return ToolResult({"sources": [], "total": len(sources), "next_offset": None})
    width, height = 240, 136
    row_height = height + 24
    sheets = [
        Image.new("RGB", (width * 3, row_height * len(page[n : n + SHEET_ROWS])), (18, 18, 20))
        for n in range(0, len(page), SHEET_ROWS)
    ]
    folder = tools._workdir("samples")
    media = getattr(tools, "media", None) or MediaPreviewRepository(tools.repository.projects)
    covered = []
    results = []
    for index, source in enumerate(page):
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
        sheet = sheets[index // SHEET_ROWS]
        draw = ImageDraw.Draw(sheet)
        y = index % SHEET_ROWS * row_height
        label = offset + index + 1
        entry = {
            "row": label,
            "version_id": span.version_id,
            "stream_index": span.stream_index,
            "display_name": source["display_name"],
            "duration_seconds": duration,
        }
        draw.text((5, y + height + 4), f"{label}   {' / '.join(f'{t:.2f}s' for t in offsets)}", fill="white")
        try:
            with TemporaryDirectory(dir=folder) as temporary:
                paths, _ = sample_frames(
                    media,
                    tools.project_id,
                    span,
                    offsets,
                    Path(temporary),
                    tools._cancel_event(),
                    width=width,
                    measure_scene=False,
                )
                for column, path in enumerate(paths):
                    with Image.open(path) as frame:
                        frame.thumbnail((width, height))
                        sheet.paste(
                            frame, (column * width + (width - frame.width) // 2, y + (height - frame.height) // 2)
                        )
        except ProjectError as error:
            if error.code == "user_cancelled":
                raise
            entry["error_code"] = error.code
            results.append(entry)
            continue
        entry["offsets_seconds"] = offsets
        results.append(entry)
        covered.append((span.version_id, span.stream_index))
    paths = []
    for sheet in sheets:
        paths.append(folder / f"survey-{secrets.token_hex(12)}.jpg")
        sheet.save(paths[-1], quality=85)
    if covered:
        _event(tools, "source_survey", {"streams": covered})
    next_offset = offset + len(page)
    return ToolResult(
        {"sources": results, "total": len(sources), "next_offset": next_offset if next_offset < len(sources) else None},
        tuple(paths),
    )
