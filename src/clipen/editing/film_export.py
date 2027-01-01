"""The finished film at the size the person picks, written beside the footage or where they choose.

The review page plays a quick preview; this renders the same version again with a finer
encode, at 720p, 1080p or (when the footage holds that much detail) 4K, and only the
last step compresses it, so text and graphics are not encoded twice. A film made whole is there in
1080p already; in 4K it is made anew from its footage (film_in_4k.py).
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import shutil
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from clipen import errorlog, on_disk, usage_data
from clipen.domain import MediaClip, TrackKind
from clipen.i18n import current, speaking, tr
from clipen.power import awake
from clipen.projects import ProjectError
from clipen.rendering.hardware import encoder as hardware_encoder

from . import cover, export_size, film_in_4k
from .aspect import aspect_of, canvas

RESOLUTIONS = {720: "720p", 1080: "1080p", 2160: "4K"}
# The first is Clipen's own choice; the person is only offered the other, for a smaller file.
QUALITIES = ("best", "high")
# Asked for by an earlier Clipen: an export it did not finish, or a page still open from before an update.
_EARLIER = {"standard": "high"}
_jobs: dict[tuple[str, str], dict] = {}
_guard = threading.Lock()
_closing = False
_starting: list[str] = []  # The project of each that was asked for and is not under way yet.
# Left free on a disk besides the film itself: its sound is mixed there too, and a disk filled to the last byte
# troubles everything else on it.
_SPARE_BYTES = 200_000_000
_PLACE = "export-place.json"
_LAST = "last-export.json"
_CANNOT_WRITE = {errno.EROFS, errno.EACCES, errno.EPERM}
_FULL = {errno.ENOSPC, errno.EDQUOT}


def _footage_short_side(repository, project_id, timeline) -> int:
    """The shorter side of the sharpest footage the film shows, as probed when it was added."""
    spans = {
        (item.source.span.version_id, item.source.span.stream_index)
        for track in timeline.tracks
        if track.kind is TrackKind.VIDEO
        for item in track.items
        if isinstance(item, MediaClip)
    }
    largest = 0
    with repository.projects.connect(project_id) as db:
        for version_id, stream_index in spans:
            row = db.execute(
                "SELECT details_json FROM media_streams WHERE version_id=? AND stream_index=? AND kind='video'",
                (version_id, stream_index),
            ).fetchone()
            details = json.loads(row["details_json"]) if row else {}
            if details.get("width") and details.get("height"):
                largest = max(largest, min(details["width"], details["height"]))
    return largest


def _in_4k(repository, project_id, run_id, timeline) -> dict:
    """How much of a film would be real 4K, shot by shot, from the points of the footage each shows: {"film": what makes it where it was
    made whole, "shots": how many, "real": [their numbers], "off": why it is not offered, "why": the same in words}. Enlarging footage
    that is smaller, or a small part of a large picture, only adds file size, so with no shot that is real it is not offered."""
    from .one_film import known_of

    whole = known_of(repository.projects, project_id, timeline)
    film = whole and film_in_4k.Film.of(repository.projects, project_id, run_id, timeline)
    if whole and film is None:
        return {"film": None, "shots": 0, "real": [], "off": "later", "why": tr("影片全部算好後，才能選 4K。", "4K can be chosen once the whole film is made.")}
    if film:
        shares, small = film.shares(), film.drawn_small()
        found = {"film": film, "shots": len(shares), "real": film_in_4k.real(shares, small), "drawn_small": [n for n in small if n]}
        sharp = [min(c.width, c.height) >= 2160 for c in film.used()]
        if away := film.missing():
            return found | {"off": "away", "why": film_in_4k.footage_away(away)}
    else:
        shares, sharp = _shares(repository, project_id, timeline)
        found = {"film": None, "shots": len(shares), "real": film_in_4k.real(shares), "drawn_small": []}
    if found["real"] and (film or any(sharp)):
        return found | {"off": None, "why": None}
    if any(sharp):
        return found | {"off": "closer", "why": tr("毛片是 4K，但裁切或放大後，每一顆的點數都不夠真的 4K，所以不能選。", "The footage is 4K, but once cropped or moved in on, no shot has enough detail left for real 4K.")}
    return found | {"off": "footage", "why": tr("原始素材不到 4K，所以不能選 4K。", "The footage is below 4K, so 4K cannot be chosen.")}


def _shares(repository, project_id, timeline):
    """([how much of a 4K picture each shot has from its footage], [whether that footage is 4K])"""
    from clipen.rendering import FfmpegPreviewRenderer

    aspect = aspect_of(timeline.width, timeline.height)
    clips = [i for track in timeline.tracks if track.kind is TrackKind.VIDEO for i in track.items if isinstance(i, MediaClip)]
    if aspect is None or not clips:
        return [], []
    sizes, shares, sharp = {}, [], []
    with repository.projects.connect(project_id) as db:
        for span in {(i.source.span.version_id, i.source.span.stream_index) for i in clips}:
            row = db.execute("SELECT details_json FROM media_streams WHERE version_id=? AND stream_index=? AND kind='video'", span).fetchone()
            details = json.loads(row["details_json"]) if row else {}
            if details.get("width") and details.get("height"):
                size = details["width"], details["height"]
                sizes[span] = size[::-1] if (details.get("rotation") or 0) % 180 == 90 else size
    for item in clips:
        if (size := sizes.get((item.source.span.version_id, item.source.span.stream_index))) is None:
            shares.append(0.0)
            sharp.append(False)
            continue
        held, moves = 1.0, [1.0]
        for effect in item.effects:
            p = effect.parameters
            if effect.effect_id in {"video.punch_in", "video.reframe"}:
                held *= FfmpegPreviewRenderer._held_at(effect)[0]
            elif effect.effect_id == "video.slow_push":
                a, b = (min(2.0, max(1.0, float(p.get(key, usual)))) for key, usual in (("scale_from", 1.0), ("scale_to", 1.08)))
                moves = [m * (a + (b - a) * k / 4) for m, k in zip(moves * 5 if len(moves) == 1 else moves, range(5))]
            elif effect.effect_id == "video.motion":
                moves = [m * _zoom_at(p["points"], k / 4) for m, k in zip(moves * 5 if len(moves) == 1 else moves, range(5))]
        shares.append(film_in_4k.share(size, canvas(aspect, 2160), [held * m for m in moves]))
        sharp.append(min(size) >= 2160)
    return shares, sharp


def _zoom_at(points, at) -> float:
    rows = sorted((float(p["at"]), float(p["zoom"])) for p in points)
    before = max((r for r in rows if r[0] <= at), default=rows[0])
    after = min((r for r in rows if r[0] >= at), default=rows[-1])
    return before[1] if after[0] <= before[0] else before[1] + (after[1] - before[1]) * (at - before[0]) / (after[0] - before[0])


def options(repository, project_id, run_id, side=None, quality=QUALITIES[0]) -> dict:
    """The sizes this film can be exported at, and what is under way or last finished. side, quality: what is chosen in the dialog;
    how long a film made whole takes in 4K is only found out where that is."""
    from .one_film import OWN_WORK

    revision = repository.current_revision(project_id, run_id)
    large = _in_4k(repository, project_id, run_id, revision.timeline)
    film = large["film"]
    sizes = [each for each in RESOLUTIONS if each <= 1080 or not large["off"]]
    # Saved as it is, without compressing it again: how it would be compressed is no choice there.
    exact = {side: made.stat().st_size for side in sizes if (made := _as_made(repository, project_id, revision.timeline, side))}
    # An export needs the processor for itself, and its dialog no longer asks how large the film will be; so does a film
    # that is still being made.
    busy = exporting() or run_id in OWN_WORK
    measuring = not busy and export_size.watch(repository, project_id, run_id, revision, [s for s in sizes if s not in exact and not (film and s == 2160)])
    if not (film and side == 2160 and not busy and not large["off"]):
        film_in_4k.stop_looking()
    return {
        "resolutions": [{"short_side": each, "label": RESOLUTIONS[each], "as_made": each in exact, "off": large["why"] if each not in sizes else None, "footage_away": each not in sizes and large["off"] == "away"} for each in RESOLUTIONS],
        "in_4k": None if large["off"] else _told_of_4k(large, project_id, run_id, revision, quality if quality in QUALITIES else QUALITIES[0], side == 2160 and not busy),
        # 1080p is what most platforms show; smaller footage is enlarged without new detail, but stays sharp text.
        "default_resolution": 1080,
        "qualities": list(QUALITIES),
        "default_quality": QUALITIES[0],
        "estimated_sizes": _estimates(project_id, revision, [s for s in sizes if not (film and s == 2160)], exact.get(1080))
        | ({"2160": {"measured": False} | {q: dict(zip(("least", "likely", "most"), film_in_4k.needs(film, q)[0])) for q in QUALITIES}} if film and 2160 in sizes else {})
        | {str(side): {"measured": True} | {q: dict.fromkeys(("least", "likely", "most"), size) for q in QUALITIES} for side, size in exact.items()},
        "measuring": measuring,
        "place": place(repository, project_id),
        "job": status(project_id, run_id) or _cut_short(repository, project_id, run_id),
    }


def _told_of_4k(large, project_id, run_id, revision, quality, look) -> dict:
    """What the dialog says of 4K before it begins."""
    film = large["film"]
    said = {"shots": large["shots"], "real": large["real"], "drawn_small": large["drawn_small"]}
    if film is None:
        return said
    there = film.places(quality)
    _, room = film_in_4k.needs(film, quality)
    left = {"there": len(there), "kept_bytes": film_in_4k.kept_bytes(film)}
    return said | left | {"room": room + _SPARE_BYTES} | film_in_4k.looked(film, (run_id, revision.revision_id, quality, len(there)), look)


def _as_made(repository, project_id, timeline, side) -> Path | None:
    """The finished file a version is at this size, if it is one: its export is that file, at whichever quality."""
    from clipen.media import MediaPreviewRepository
    from clipen.rendering import FfmpegPreviewRenderer

    if (aspect := aspect_of(timeline.width, timeline.height)) is None:
        return None
    width, height = canvas(aspect, side)
    renderer = FfmpegPreviewRenderer(MediaPreviewRepository(repository.projects))
    return renderer.made_file(project_id, replace(timeline, width=width, height=height))


def _source_folder(repository, project_id) -> Path | None:
    from clipen.media import whence

    return whence.source_folder(repository.projects, project_id)[0]


def place(repository, project_id) -> dict:
    """Where this project's films are saved: the folder the person chose, or 「Clipen 匯出」 beside the footage."""
    from clipen.media import whence
    from clipen.media.discovery import EXPORT_FOLDER

    try:
        chosen = json.loads((repository.projects.root / project_id / _PLACE).read_text(encoding="utf-8"))["folder"]
        if isinstance(chosen, str) and Path(chosen).is_absolute():
            return {"path": chosen, "chosen": True}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    source, away = whence.source_folder(repository.projects, project_id)
    return {"path": None if source is None else str(source / EXPORT_FOLDER), "chosen": False} | ({"away": away} if away else {})


def choose_place(repository, project_id, folder: Path | None) -> dict:
    """Save this project's films in `folder` from now on; None goes back to beside the footage."""
    kept = repository.projects.root / project_id / _PLACE
    source = _source_folder(repository, project_id)
    # Among the footage, a finished film would come back as footage; only 「Clipen 匯出」 is left out there.
    if folder is None or (source is not None and folder.resolve().is_relative_to(source.resolve())):
        kept.unlink(missing_ok=True)
    else:
        _writable(folder)
        staging = kept.with_name(kept.name + ".tmp")
        staging.write_text(json.dumps({"folder": str(folder)}, ensure_ascii=False), encoding="utf-8")
        os.replace(staging, kept)
    return place(repository, project_id)


def _writable(folder: Path) -> None:
    """Prove a file can be put in the folder, by putting one there."""
    probe = folder / f".clipen-{secrets.token_hex(6)}"
    try:
        probe.write_bytes(b"x")
    except OSError as error:
        raise _place_error(error) from error
    finally:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass


def _open_place(repository, project_id) -> Path:
    from .resolve_export import export_folder

    where = place(repository, project_id)
    if where["chosen"]:
        folder = Path(where["path"])
        if not folder.is_dir():
            raise ProjectError(*_MISSING, status_code=409)
    elif where.get("away"):
        raise ProjectError(
            _MISSING[0],
            tr("匯出位置的磁碟未連接。請選擇其他位置。", "The disk of the export location is not connected. Choose another location."),
            status_code=409,
        )
    else:
        try:
            folder = export_folder(repository, project_id)
        except OSError as error:
            raise _place_error(error) from error
    _writable(folder)
    return folder


_MISSING = ("export_place_missing", "找不到存檔的資料夾。請確認磁碟有接上，或換一個位置。")
_READ_ONLY = (
    "export_place_read_only",
    "這個位置只能讀，不能把影片存進去。Windows 格式的外接硬碟接在 Mac 上就會這樣。請換一個位置。"
    if sys.platform == "darwin"
    else "這個位置不能把影片存進去。請換一個位置。",
)
_NO_SPACE = ("export_no_space", "磁碟空間不足，無法儲存影片。釋出空間或換一個位置後，再匯出一次。")
_TOO_LARGE = (
    "export_place_too_large",
    "這顆磁碟的格式放不下這麼大的檔案。請換一個位置，或選小一點的解析度。",
)


def _place_error(error: OSError) -> ProjectError:
    if error.errno in _FULL:
        return ProjectError(*_NO_SPACE, status_code=409)
    if error.errno == errno.EFBIG:
        return ProjectError(*_TOO_LARGE, status_code=409)
    if error.errno in _CANNOT_WRITE:
        return ProjectError(*_READ_ONLY, status_code=409)
    return ProjectError(*_MISSING, status_code=409)


def _size(count: int) -> str:
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{max(1, round(count / 1e6))} MB"


def _room(film: int, making: int, staging: Path, folder: Path) -> None:
    """The film is made on the projects' disk and then put in place; each disk must have room for its part.
    `making` is all that stands on the projects' disk while the film is made, itself included; 0 when it is made."""
    together = staging.stat().st_dev == folder.stat().st_dev
    needed = (max(film, making) if together else film) + _SPARE_BYTES
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise ProjectError(
            "export_no_space",
            tr(
                f"空間不夠。匯出大約需要 {_size(needed)}（含匯出時的暫存和多留的一點空間），存檔的磁碟只剩 {_size(free)}。清出一些空間，或換一個位置，再匯出一次。",
                f"Not enough space. Exporting needs about {_size(needed)}, with what it keeps for a moment and a little to spare, and the disk it is saved to has {_size(free)} left. Free some space or choose another place, then export again.",
            ),
            status_code=409,
        )
    if together or not making:
        return
    needed = making + _SPARE_BYTES
    free = shutil.disk_usage(staging).free
    if free < needed:
        raise ProjectError(
            "export_no_space",
            tr(
                f"空間不夠。匯出時會先在放作品的磁碟暫存大約 {_size(needed)}，那裡只剩 {_size(free)}。清出一些空間，再匯出一次。",
                f"Not enough space. While exporting, about {_size(needed)} is kept for a moment on the disk your projects are on, which has {_size(free)} left. Free some space, then export again.",
            ),
            status_code=409,
        )


def _why(error: Exception, staging: Path, folder: Path) -> ProjectError:
    """The reason to show for a failed export: the disk's when it was the disk, otherwise the work's own."""
    details = getattr(error, "details", "").lower()
    link = error
    while link is not None:
        if isinstance(link, OSError) and link.errno in _FULL | _CANNOT_WRITE | {errno.EFBIG}:
            return _place_error(link)
        link = link.__cause__
    if "no space left on device" in details or "not enough space" in details:
        return ProjectError(*_NO_SPACE, status_code=409)
    for disk in (staging, folder):
        try:
            if shutil.disk_usage(disk).free < 20_000_000:
                return ProjectError(*_NO_SPACE, status_code=409)
        except OSError:
            return ProjectError(*_MISSING, status_code=409)
    if isinstance(error, ProjectError):
        return error
    code = getattr(error, "code", type(error).__name__)
    if code.startswith("media_preview") or code == "ffmpeg_render_failed":
        return ProjectError(
            code, "有素材讀不到，影片沒有匯出。請確認放毛片的磁碟有接上，毛片沒有被搬走，再匯出一次。", status_code=409
        )
    return ProjectError(code, "影片匯出失敗，可以再試一次。", status_code=409)


def _note(repository, project_id, run_id) -> Path:
    """Kept while an export runs, so one cut short by closing Clipen or a crash is known afterwards."""
    return repository.projects.root / project_id / "exports" / f"{run_id}.json"


def _cut_short(repository, project_id, run_id) -> dict | None:
    """The export that was under way when Clipen last stopped; the part it had made is removed."""
    note = _note(repository, project_id, run_id)
    try:
        left = json.loads(note.read_text(encoding="utf-8"))
        job = {key: left[key] for key in ("export_id", "revision_id", "short_side", "quality", "started_at")}
        job["quality"] = _EARLIER.get(job["quality"], job["quality"])
        partial = left.get("partial")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    _clear(note.parent, job["export_id"])
    if isinstance(partial, str) and Path(partial).name.startswith(".") and partial.endswith(".mp4.part"):
        try:
            Path(partial).unlink(missing_ok=True)
        except OSError:
            pass  # Its disk is not connected; the note is kept, so it is tried again.
    return {
        **job, "state": "interrupted", "progress": 0.0, "stage": None, "path": None, "style_path": None, "cover": None,
        "error": None, "error_code": None, "kept": False, "in_4k": None,
    }  # fmt: skip


def forget_cut_short(repository, project_id, run_id) -> None:
    _note(repository, project_id, run_id).unlink(missing_ok=True)


def _clear(folder: Path, export_id: str) -> None:
    for path in folder.glob(f"{export_id}.*") if export_id.startswith("export_") else ():
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _note_saved(repository, project_id, target: Path) -> None:
    kept = repository.projects.root / project_id / _LAST
    try:
        on_disk.write(kept, json.dumps({"path": str(target), "at": time.time()}, ensure_ascii=False))
    except OSError:
        pass  # Only a shortcut to it is lost.


def newest(projects) -> dict:
    """The film exported last from any project: its path, or only its folder when it was moved or renamed since."""
    last = {}
    for note in projects.root.glob(f"*/{_LAST}"):
        try:
            saved = json.loads(note.read_text(encoding="utf-8"))
            if saved["at"] > last.get("at", 0) and Path(saved["path"]).parent.is_dir():
                last = {"at": saved["at"], "path": saved["path"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not last:
        return {"path": None, "folder": None}
    path = Path(last["path"])
    return {"path": str(path) if path.is_file() else None, "folder": str(path.parent)}


def exporting(project_id=None) -> bool:
    """Whether a film is being exported; of one project, where that is given."""
    with _guard:
        begins = any(project_id in (None, project) for project in _starting)
        return begins or any(job["state"] == "running" and project_id in (None, project) for (project, _), job in _jobs.items())


def stop_beside(wait_seconds: float = 5) -> None:
    """End what is found out for the export dialog, and wait until it is over: it opens the project's files and writes among them."""
    until = time.monotonic() + wait_seconds
    export_size.stop()
    film_in_4k.stop_looking()
    export_size.stop(max(0.01, until - time.monotonic()))
    film_in_4k.stop_looking(max(0.01, until - time.monotonic()))


def still_wanted(project_id) -> set[str]:
    """The exports of a project whose files are still needed: under way, or whole and only not in their place yet."""
    with _guard:
        return {job["export_id"] for (project, _), job in _jobs.items() if project == project_id and (job["state"] == "running" or job["kept"])}


def close(wait_seconds: float = 8) -> None:
    """Clipen is closing: end the exports, so no ffmpeg goes on alone, and leave their notes for next time."""
    global _closing
    _closing = True
    export_size.stop()
    film_in_4k.stop_looking()
    with _guard:
        running = [job for job in _jobs.values() if job["state"] == "running"]
        for job in running:
            job["_cancel"].set()
    until = time.monotonic() + wait_seconds
    for job in running:
        job["_thread"].join(max(0.0, until - time.monotonic()))
    stop_beside(max(0.01, until - time.monotonic()))


def _estimates(project_id, revision, sides, made=None) -> dict[str, dict]:
    """About how large each export comes out, and whether that was measured on this film or is only a rough guess."""
    result = {}
    for side in sides:
        found = export_size.estimate(project_id, revision, side, made)
        if found:
            result[str(side)] = {"measured": found["measured"]} | {
                quality: dict(zip(("least", "likely", "most"), found[quality])) for quality in QUALITIES
            }
    return result


def _needed(found, quality, part) -> tuple[int, int]:
    """The film's bytes, and all that stands on the projects' disk at the fullest moment of making it: the cut
    before its graphics as shots and once more joined, and the finished film the same way."""
    film, cut = found[quality][part], found[export_size.CUT][part]
    return film, 2 * cut + 2 * film


def _check_room(repository, project_id, run_id, revision, side, quality, staging, folder) -> None:
    found = export_size.estimate(project_id, revision, side)
    if not found["measured"]:
        try:
            # Room for the largest a film like this may come to: no need to look closer.
            return _room(*_needed(found, quality, 2), staging, folder)
        except ProjectError:
            measured = export_size.measure_now(repository, project_id, run_id, revision, side)
        if measured is None:
            return _room(*_needed(found, quality, 1), staging, folder)
        found = measured
    _room(*_needed(found, quality, 2), staging, folder)


def status(project_id, run_id) -> dict | None:
    from clipen.rendering.program_components import not_drawn_told

    with _guard:
        job = _jobs.get((project_id, run_id))
        if job is None:
            return None
        shown = {k: v for k, v in job.items() if not k.startswith("_")}
    for key in ("stage", "error"):
        if shown[key]:
            shown[key] = tr(shown[key])
    shown["not_drawn"] = not_drawn_told(shown.get("not_drawn"))
    return shown


def start_when_made(repository, project_id, run_id, short_side, quality) -> dict:
    """The AI is through and the last shots of its film are being made: the export begins by itself once they are."""
    from .one_film import OWN_WORK

    quality = _EARLIER.get(quality, quality)
    if quality not in QUALITIES or short_side not in RESOLUTIONS:
        raise ProjectError("export_option_invalid", "這個匯出設定不能用。請關掉匯出視窗，再打開一次。", status_code=422)
    key, cancelled, language = (project_id, run_id), threading.Event(), current()
    job = {
        "export_id": "export_" + secrets.token_hex(8), "revision_id": None, "state": "running", "progress": 0.0,
        "stage": "等剩下的鏡頭算好", "started_at": datetime.now(timezone.utc).isoformat(), "short_side": short_side,
        "quality": quality, "path": None, "error": None, "error_code": None, "style_path": None, "cover": None, "kept": False,
        "in_4k": None, "_cancel": cancelled, "_waits": True,
    }  # fmt: skip
    with _guard:
        if (earlier := _jobs.get(key)) is not None and earlier["state"] == "running":
            raise ProjectError("export_busy", "這支影片正在匯出，請等它完成或先取消。", status_code=409)
        _jobs[key] = job

    def ended(state, error=None, code=None):
        with _guard:
            job.update(state=state, stage=None, error=error, error_code=code, _waits=False)

    def worker():
        try:
            while (run := repository.get(project_id, run_id)).state in {"queued", "running"}:
                if cancelled.wait(0.3):
                    return ended("cancelled", "已取消匯出。", "user_cancelled")
                work = OWN_WORK.get(run_id) or {}
                with _guard:
                    job["progress"] = 0.9 * work["done"] / work["of"] if work.get("of") else job["progress"]
            if run.state != "succeeded":
                return ended("failed", "這支片沒有算完，所以還沒有匯出。", "film_not_made")
            with speaking(language):
                start(repository, project_id, run_id, short_side, quality)
        except Exception as error:  # noqa: BLE001 - the dialog says why
            errorlog.note("film export", error)
            ended("failed", getattr(error, "_message", None) or "匯出沒有開始，請再試一次。", getattr(error, "code", "export_failed"))

    job["_thread"] = threading.Thread(target=worker, name="clipen-film-export", daemon=True)
    job["_thread"].start()
    return status(project_id, run_id)


def start(repository, project_id, run_id, short_side, quality) -> dict:
    # Asked for counts as under way: the checks before it take a moment, and Clipen may be closed in it.
    with _guard:
        _starting.append(project_id)
    try:
        return _start(repository, project_id, run_id, short_side, quality)
    finally:
        with _guard:
            _starting.remove(project_id)


def _start(repository, project_id, run_id, short_side, quality) -> dict:
    from clipen.media import MediaPreviewRepository
    from clipen.rendering import FfmpegPreviewRenderer
    from clipen.rendering.custom_components import designed_at

    from .production_limits import is_one_film
    from .production_preview import check_renderable, lacking
    from .resolve_export import _safe_name, _unique
    from .workbench import tools_for

    quality = _EARLIER.get(quality, quality)
    if quality not in QUALITIES:
        raise ProjectError("export_option_invalid", "這個匯出設定不能用。請關掉匯出視窗，再打開一次。", status_code=422)
    revision = repository.current_revision(project_id, run_id)
    timeline = revision.timeline
    if short_side not in RESOLUTIONS:
        raise ProjectError("export_option_invalid", "這支影片不能匯出成這個解析度。", status_code=422)
    large = _in_4k(repository, project_id, run_id, timeline) if short_side == 2160 else {"film": None, "off": None}
    if large["off"]:
        raise ProjectError("export_not_in_4k", large["why"], status_code=409)
    anew = large["film"]
    aspect = aspect_of(timeline.width, timeline.height)
    if aspect is None:
        raise ProjectError("export_option_invalid", "這支影片的畫面比例無法換算成其他解析度。", status_code=409)
    lacks = []
    if not is_one_film(tools := tools_for(repository, project_id, run_id), timeline):
        check_renderable(tools)
        lacks = lacking(tools)
    folder = _open_place(repository, project_id)
    width, height = canvas(aspect, short_side)
    film = replace(timeline, width=width, height=height)
    name = _safe_name(
        f"{repository.projects.get_project(project_id).name} {datetime.now():%Y-%m-%d %H%M} {RESOLUTIONS[short_side]}"
    )
    cover_name = tr("封面", "cover")
    exports = repository.projects.root / project_id / "exports"
    on_disk.folder(exports, mode=0o700)
    made = _made(project_id, run_id, revision.revision_id, short_side, quality)
    whole = made or _as_made(repository, project_id, timeline, short_side)
    if whole is not None:
        _room(whole.stat().st_size, 0, exports, folder)
    elif anew:
        (_, _, most), standing = film_in_4k.needs(anew, quality)
        _room(most, standing, exports, folder)
        told, weights = film_in_4k.tried_out((run_id, revision.revision_id, quality, len(anew.places(quality))))
    else:
        _check_room(repository, project_id, run_id, revision, short_side, quality, exports, folder)
    export_size.stop()
    film_in_4k.stop_looking()
    with _guard:
        earlier = _jobs.get((project_id, run_id))
        if earlier is not None and earlier["state"] == "running" and not earlier.get("_waits"):
            raise ProjectError("export_busy", "這支影片正在匯出，請等它完成或先取消。", status_code=409)
        cancel = threading.Event()
        job = {
            "export_id": "export_" + secrets.token_hex(8),
            "revision_id": revision.revision_id,
            "state": "running",
            "progress": 0.0,
            "stage": None,
            # The dialog counts the time from here, since a percentage cannot say how long drawing graphics takes.
            "started_at": datetime.now(timezone.utc).isoformat(),
            "short_side": short_side,
            "quality": quality,
            "path": None,
            "error": None,
            "error_code": None,
            "style_path": None,
            # Its cover beside it: {"path", "lacks": None, "title" or "picture"}.
            "cover": None,
            # The film is made and only putting it in place failed: another try, or another place, takes a moment.
            "kept": False,
            # Of a film that is made anew in 4K: {"done", "of": shots, "left_seconds"}, and what came of it when it is there.
            "in_4k": None,
            "not_drawn": lacks,
            "_cancel": cancel,
        }
        _jobs[(project_id, run_id)] = job
        # Whatever no export is working on was left by one that Clipen, or the computer, did not live to finish.
        busy = {entry["export_id"] for (project, _), entry in _jobs.items() if project == project_id}
    staging = job["_staging"] = exports / f"{job['export_id']}.mp4"
    note = _note(repository, project_id, run_id)

    def remember(partial=None):
        kept = {key: job[key] for key in ("export_id", "revision_id", "short_side", "quality", "started_at")}
        note.write_text(json.dumps({**kept, "partial": partial}, ensure_ascii=False), encoding="utf-8")

    try:
        if made is not None:
            os.replace(made, staging)
        for path in exports.glob("export_*"):
            if path.name.split(".")[0] not in busy:
                path.unlink(missing_ok=True)
        remember()
    except OSError as error:
        with _guard:
            _jobs.pop((project_id, run_id), None)
        raise _place_error(error) from error
    renderer = FfmpegPreviewRenderer(
        MediaPreviewRepository(repository.projects),
        hardware_acceleration=hardware_encoder() is not None,
        quality=quality,
    )

    def update(**values):
        with _guard:
            job.update(values)

    def progress(value):
        from clipen.rendering.stage import current_stage

        update(progress=min(0.99, value * 0.95), stage=current_stage())

    counted = {}

    def told_of_4k(**said):
        counted.update(said)
        if "stage" in said:
            words = {"checking": "檢查做好的影片", "joining": "把鏡頭接起來"}
            return update(progress=0.97, stage=words[said["stage"]], in_4k=counted_of() | {"left_seconds": None})
        update(progress=0.95 * counted["frames"] / max(1, counted["all_frames"]), stage=None, in_4k=counted_of())

    def counted_of():
        took, now = counted["seconds"], counted["frames"]
        counted.setdefault("began_with", now)
        if now > counted["began_with"]:
            counted.setdefault("from", (took, now))
        left = counted["all_frames"] - now
        # Counted from the first frame that is there: opening the footage and what draws comes once, whatever is left.
        since, first = counted.get("from", (took, now))
        spent, drawn = took - since, now - first
        # The first shots say little of the others: nothing is told until some of them are there.
        sure = spent > 20 and drawn >= 0.05 * (now - counted["began_with"] + left)
        left_seconds = spent / drawn * left if sure else None
        if sure and told:
            # What was found out before it began counts for less the more there is of it.
            known = min(1.0, 4 * drawn / (drawn + left))
            left_seconds = known * left_seconds + (1 - known) * max(0.0, sum(told) / 2 - took)
        return {"done": counted["done"], "of": counted["of"], "left_seconds": None if left_seconds is None else round(left_seconds)}

    def worker():
        from clipen.rendering.stage import set_stage

        from .whole_file import rendered

        partial, finished, began = None, made is not None, time.monotonic()
        try:
            if not finished and anew:
                came = film_in_4k.make(anew, staging, quality, cancel, told_of_4k, weights)
                update(in_4k=came)
                finished = True
            elif not finished:
                # Graphics keep the layout they were designed and checked at, drawn sharp at the new size.
                with designed_at(timeline.width, timeline.height):
                    rendered(
                        renderer,
                        project_id,
                        film,
                        staging,
                        cancel,
                        progress,
                        checking=lambda: update(progress=0.96, stage="檢查做好的影片"),
                    )
                finished = True
            if anew and not made and told and counted["began_with"] == 0:
                film_in_4k._pace(counted["seconds"], sum(told) / 2)
            update(progress=0.99, stage="存檔")
            target = _unique(folder, name + ".mp4")
            partial = target.with_name(f".{target.name}.part")
            remember(str(partial))
            _copy(staging, partial, cancel)
            target = _put_in_place(partial, folder, name)
            _note_saved(repository, project_id, target)
            # Out of the file that was made: as large as the film and as good.
            beside = cover.saved(repository, project_id, run_id, timeline, staging, lambda made: _cover_beside(made, target, cover_name))
            staging.unlink(missing_ok=True)
            if anew:
                anew.tidy(quality)
            style = None
            try:
                from .style_skill import export_beside

                if is_one_film(tools, timeline):
                    raise KeyError("a film made whole tells its style elsewhere")

                # The film's editing style goes with it, as a folder 加入樣板 accepts.
                style = str(export_beside(repository, project_id, run_id, folder, name))
            except (OSError, ProjectError, KeyError, ValueError):
                pass
            update(state="succeeded", progress=1.0, stage=None, path=str(target), style_path=style, cover=beside)
            from .resolve_export import reveal

            reveal(target)
        except Exception as error:
            if partial is not None:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass  # Its disk went away with it; the note still names it, for the next look.
            if cancel.is_set():
                update(state="cancelled", stage=None, error="已取消匯出。", error_code="user_cancelled")
            else:
                errorlog.note("film export", error, getattr(error, "details", ""))
                reason = _why(error, exports, folder)
                kept = finished and staging.is_file()
                update(state="failed", stage=None, error=reason._message, error_code=reason.code, kept=kept)
        finally:
            set_stage(None)
            if not job["kept"]:
                _clear(exports, job["export_id"])
            # Closed by Clipen going away: the note stays, and says so when it is open again.
            if not (_closing and job["state"] == "cancelled"):
                note.unlink(missing_ok=True)
            facts = {"ended": job["state"], "error_code": job["error_code"], "side": short_side}
            rate = timeline.frame_rate
            film_seconds = timeline.duration_frames * rate.denominator / rate.numerator
            usage_data.exported(run_id, {**facts, "seconds": time.monotonic() - began, "film_seconds": film_seconds})

    job["_thread"] = threading.Thread(target=awake(worker), name="clipen-film-export", daemon=True)
    job["_thread"].start()
    return status(project_id, run_id)


def _made(project_id, run_id, revision_id, short_side, quality) -> Path | None:
    """The film the last try finished making but could not put in place, when the same one is asked for again."""
    with _guard:
        job = _jobs.get((project_id, run_id))
        if job is None or job["state"] != "failed" or not job["kept"]:
            return None
        if (job["revision_id"], job["short_side"], job["quality"]) != (revision_id, short_side, quality):
            return None
        return job["_staging"] if job["_staging"].is_file() else None


def _cover_beside(made: Path, film: Path, called: str) -> Path:
    """The cover under the name of its film, on the same disk."""
    partial = film.with_name(f".{film.stem}.cover.part")
    try:
        shutil.copyfile(made, partial)
        return _put_in_place(partial, film.parent, f"{film.stem} {called}", ".jpg")
    finally:
        partial.unlink(missing_ok=True)


def _put_in_place(partial: Path, folder: Path, name: str, suffix: str = ".mp4") -> Path:
    """The finished film gets its name. Nothing that is there by that name is ever replaced, not even what came this moment."""
    from .resolve_export import _unique

    while True:
        target = _unique(folder, name + suffix)
        try:
            if os.name == "nt":
                os.rename(partial, target)  # It does not replace there.
            else:
                try:
                    os.link(partial, target)
                    partial.unlink()
                except FileExistsError:
                    raise
                except OSError:  # A disk without second names, such as one formatted for Windows.
                    with open(target, "xb"):
                        pass
                    os.replace(partial, target)
            return target
        except FileExistsError:
            continue


def _copy(source: Path, target: Path, cancel: threading.Event) -> None:
    """Put the film on its disk, as a file of its own: what becomes of either later is nothing to the other. A Mac's disk can
    share what is in them until one is changed, and then it takes no time."""
    from clipen.projects.cloning import _clone

    if _clone(str(source), str(target)):
        return target.chmod(0o644)
    with source.open("rb") as reading, target.open("wb") as writing:
        while block := reading.read(8 * 1024 * 1024):
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消匯出。", status_code=409)
            writing.write(block)
        writing.flush()
        os.fsync(writing.fileno())


def clear_4k(repository, project_id, run_id) -> None:
    """The person does not want the shots that were kept of a 4K film."""
    if exporting():
        raise ProjectError("export_busy", "這支影片正在匯出，請等它完成或先取消。", status_code=409)
    film_in_4k.forget(repository.projects, project_id, run_id)


def cancel(project_id, run_id) -> dict | None:
    with _guard:
        job = _jobs.get((project_id, run_id))
        if job is not None and job["state"] == "running":
            job["_cancel"].set()
    return status(project_id, run_id)


def reveal_last(project_id, run_id) -> None:
    from .resolve_export import reveal

    job = status(project_id, run_id)
    if job is None or not job["path"] or not Path(job["path"]).is_file():
        raise ProjectError("export_missing", "找不到匯出的影片，可能已被移動或刪除。", status_code=404)
    reveal(Path(job["path"]))
