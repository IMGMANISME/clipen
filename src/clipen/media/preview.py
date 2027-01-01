"""Read-only, range-capable access to user-authorized source media."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterator

from clipen.media.handles import read_at
from clipen.projects import DirectoryRole, ProjectError, ProjectRepository
from clipen.projects.models import validate_project_id

from . import whence
from .discovery import DiscoveryError, open_file_beneath
from .models import InventoryRoot
from .waiting import opened

_VERSION_ID = re.compile(r"av_[0-9a-f]{32}\Z")
_VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime"}
_PICTURE_TYPES = {".heic": "image/heic", ".heif": "image/heif", ".webp": "image/webp"}
_AUDIO_TYPES = {".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".aac": "audio/aac"}


@dataclass
class MediaPreview:
    descriptor: int
    size: int
    media_type: str
    audio_stream_indices: tuple[int, ...] = ()
    video_stream_indices: tuple[int, ...] = ()
    # What was probed of each picture's colours, by its stream.
    colors: dict[int, dict] = field(default_factory=dict)

    def chunks(self, start: int, end: int, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
        position = start
        try:
            while position <= end:
                chunk = read_at(self.descriptor, min(chunk_size, end - position + 1), position)
                if not chunk:
                    break
                position += len(chunk)
                yield chunk
        finally:
            os.close(self.descriptor)

    def close(self) -> None:
        os.close(self.descriptor)


class MediaPreviewRepository:
    def __init__(self, projects: ProjectRepository) -> None:
        self.projects = projects

    def locate(self, project_id: str, version_id: str) -> tuple[Path, dict[int, dict]]:
        """The unchanged source file on disk and its probed streams, for handing to another editor."""
        opened_, path = self._opened(project_id, version_id, stills=True)
        opened_.close()
        with self.projects.connect(project_id) as database:
            streams = database.execute(
                "SELECT stream_index,kind,details_json FROM media_streams WHERE version_id=?",
                (version_id,),
            ).fetchall()
        return path, {
            stream["stream_index"]: {**json.loads(stream["details_json"]), "kind": stream["kind"]} for stream in streams
        }

    def open(self, project_id: str, version_id: str, *, stills: bool = False, **wait) -> MediaPreview:
        """stills: a photo does as well, for whoever does not mean to play it. wait: cancel and longest, for whoever can wait for the person to let the disk be read."""
        return self._opened(project_id, version_id, stills=stills, **wait)[0]

    def _opened(self, project_id: str, version_id: str, *, stills: bool = False, **wait) -> tuple[MediaPreview, Path]:
        validate_project_id(project_id)
        if not isinstance(version_id, str) or _VERSION_ID.fullmatch(version_id) is None:
            raise ProjectError("media_not_found", "找不到這個素材。", status_code=404)
        try:
            with self.projects.connect(project_id) as database:
                row = database.execute(
                    "SELECT assets.role,assets.relative_path,versions.size_bytes,versions.mtime_ns FROM asset_versions AS versions "
                    "JOIN assets ON assets.asset_id=versions.asset_id "
                    "WHERE versions.version_id=? AND assets.project_id=?",
                    (version_id, project_id),
                ).fetchone()
                streams = database.execute(
                    "SELECT stream_index,kind,details_json FROM media_streams WHERE version_id=? ORDER BY stream_index",
                    (version_id,),
                ).fetchall()
                roots = whence.folders(database, version_id, row["role"]) if row is not None else ()
            if not roots:
                raise ProjectError("media_not_found", "找不到這個素材。", status_code=404)
            audio_stream_indices = tuple(stream["stream_index"] for stream in streams if stream["kind"] == "audio")
            video_streams = [stream for stream in streams if stream["kind"] == "video"]
            primary_video_streams = tuple(
                stream["stream_index"]
                for stream in video_streams
                if not json.loads(stream["details_json"]).get("attached_pic", False)
            )
            video_stream_indices = primary_video_streams or tuple(stream["stream_index"] for stream in video_streams)
            colors = {stream["stream_index"]: json.loads(stream["details_json"]) for stream in video_streams}
            added = row["role"] == DirectoryRole.ADDED.value
            if added:
                # The project's own folder: wherever the project is now, not where it was checked.
                folder = self.projects.added_footage_folder(project_id)
                info = folder.stat()
                roots = [InventoryRoot(DirectoryRole.ADDED, str(folder), info.st_dev, info.st_ino, roots[0].saved_at)]
            # A film Clipen made (editing/one_film.py) is nobody's footage: one that was put back or made again is still that film,
            # and one whose sound was put together again is that file.
            own = added and row["relative_path"].startswith(".films/")
            relative = row["relative_path"]
            if own:
                from clipen.editing.one_film import sounding

                relative = f".films/{sounding(Path(roots[0].canonical_path) / relative).name}"

            def open_in(root, relative):
                return opened(
                    lambda: open_file_beneath(root, relative),
                    project_id=project_id,
                    project_folder=self.projects.root / project_id,
                    footage_folder=root.canonical_path,
                    **wait,
                )

            if own:
                root = roots[0]
                descriptor = open_in(root, relative)
            else:
                descriptor, root = whence.opened_beneath(roots, relative, row["size_bytes"], row["mtime_ns"], open_in)
            details = os.fstat(descriptor)
            suffix = PurePosixPath(row["relative_path"]).suffix.lower()
            media_type = _VIDEO_TYPES.get(suffix) or _AUDIO_TYPES.get(suffix) or _PICTURE_TYPES.get(suffix)
            if media_type is None:
                media_type = mimetypes.guess_type(row["relative_path"])[0]
            if media_type is None or not media_type.startswith(("video/", "audio/", *(("image/",) if stills else ()))):
                os.close(descriptor)
                raise ProjectError(
                    "media_preview_unsupported",
                    "這個素材無法在瀏覽器中直接播放。",
                    status_code=415,
                )
            return MediaPreview(
                descriptor,
                details.st_size,
                media_type,
                audio_stream_indices,
                video_stream_indices,
                colors,
            ), whence.path_in(root, relative)
        except ProjectError:
            raise
        except DiscoveryError as error:
            raise ProjectError("media_offline", "目前無法讀取素材，請確認外接硬碟已連接。", status_code=409) from error
        except (json.JSONDecodeError, OSError, sqlite3.Error, TypeError, ValueError) as error:
            raise ProjectError("media_unavailable", "Clipen 無法安全開啟這個素材。", status_code=500) from error
