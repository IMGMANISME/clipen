"""A still from a project's own footage, shown as its cover on the home page."""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import threading
from pathlib import Path

from clipen.first_come import somebody_waits
from clipen.media import MediaPreviewRepository, whence
from clipen.media.discovery import kind_for_name
from clipen.media.models import AssetKind, InventoryRoot
from clipen.projects import DirectoryRole, ProjectError, ProjectRepository
from clipen.projects.models import validate_project_id

from . import hdr
from .storage import PreviewRenderRepository

# Far enough in to skip a black fade-in, then the very first frame for clips shorter than that.
_STILL_OFFSETS = (3.0, 0.0)
_SOURCE_CANDIDATES = 20
# Stills of the footage at a moment, for the page to show while the AI works: small on the timeline, large on its own.
_STILL_WIDTHS = (240, 960)
_STILLS_KEPT = 600
# A cut of 30 shots asks for 30 stills at once; the AI's own work keeps the rest of the computer.
_CUTTING = threading.BoundedSemaphore(2)


def _remove_if_free(path: Path) -> None:
    """Remove an old still. On Windows one a page is still loading cannot be removed (PermissionError); it is
    left for the next new still to clear."""
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        pass


def _publish(staging: Path, cached: Path) -> None:
    """Move a finished still into place. On Windows the place is refused while another request is serving or
    writing the same still (PermissionError); that still is the same picture, so it is kept."""
    try:
        os.replace(staging, cached)
    except PermissionError:
        if not cached.is_file():
            raise


class ProjectCoverRepository:
    def __init__(
        self,
        projects: ProjectRepository,
        executable: str | None = None,
        *,
        timeout_seconds: float = 20,
    ) -> None:
        self.projects = projects
        self.executable = executable or shutil.which("ffmpeg")
        self.timeout_seconds = timeout_seconds

    def cover(self, project_id: str) -> Path:
        """The cover still, cut once from the latest finished film or else the first source video."""
        validate_project_id(project_id)
        source = self._source(project_id)
        if source is None:
            raise _unavailable()
        key, media = source
        directory = self._directory(project_id)
        cached = directory / f"{key}.jpg"
        if cached.is_file() and not cached.is_symlink():
            return cached
        if not self.executable or not os.path.isabs(self.executable):
            raise _unavailable()
        staging = directory / f".{secrets.token_hex(8)}.partial.jpg"
        try:
            for offset in _STILL_OFFSETS:
                if self._cut(media, offset, staging):
                    break
            else:
                raise _unavailable()
            # A newer film or source replaces the old still rather than piling up beside it.
            for stale in directory.glob("*.jpg"):
                if not stale.name.startswith("."):
                    _remove_if_free(stale)
            _publish(staging, cached)
        finally:
            staging.unlink(missing_ok=True)
        return cached

    def asset_thumb(self, project_id: str, asset_id: str) -> Path:
        """A cached small thumbnail for one video or image asset in the footage bin."""
        validate_project_id(project_id)
        if not asset_id or "/" in asset_id or "\\" in asset_id or ".." in asset_id:
            raise _unavailable()
        with self.projects.connect(project_id) as database:
            row = database.execute(
                "SELECT items.version_id, items.kind FROM inventory_items AS items "
                "JOIN assets ON assets.asset_id=items.asset_id "
                "JOIN inventory_runs AS runs ON runs.run_id=items.run_id "
                "WHERE assets.project_id=? AND items.asset_id=? AND items.version_id IS NOT NULL "
                "ORDER BY runs.created_at DESC LIMIT 1",
                (project_id, asset_id),
            ).fetchone()
        if row is None or row["kind"] not in ("video", "image"):
            raise _unavailable()
        version_id = row["version_id"]
        directory = self._directory(project_id) / "assets"
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise ProjectError("storage_corrupt", "Clipen 無法安全建立縮圖資料夾。", status_code=500)
        cached = directory / f"{version_id}.jpg"
        if cached.is_file() and not cached.is_symlink():
            return cached
        if row["kind"] == "image":
            media = self._locate_image(project_id, version_id)
        else:
            previews = MediaPreviewRepository(self.projects)
            media, _ = previews.locate(project_id, version_id)
        if not self.executable or not os.path.isabs(self.executable):
            raise _unavailable()
        staging = directory / f".{secrets.token_hex(8)}.partial.jpg"
        try:
            offsets = (0.0,) if row["kind"] == "image" else (1.0, 0.0)
            with somebody_waits():
                seen = any(self._cut(media, offset, staging, width=360, on_a_card=True) for offset in offsets)
            if not seen:
                raise _unavailable()
            _publish(staging, cached)
        finally:
            staging.unlink(missing_ok=True)
        return cached

    def footage_still(self, project_id: str, version_id: str, at: float, width: int) -> Path:
        """One cached still of a clip or photo at a moment in it, in ordinary colours also for HDR footage."""
        validate_project_id(project_id)
        if width not in _STILL_WIDTHS or not 0 <= at < 1e6:
            raise _unavailable()
        with self.projects.connect(project_id) as database:
            row = database.execute(
                "SELECT items.kind FROM inventory_items AS items JOIN assets ON assets.asset_id=items.asset_id "
                "WHERE assets.project_id=? AND items.version_id=? LIMIT 1",
                (project_id, version_id),
            ).fetchone()
        if row is None or row["kind"] not in ("video", "image"):
            raise _unavailable()
        moment = 0 if row["kind"] == "image" else round(at * 10)
        directory = self._directory(project_id) / "stills"
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise ProjectError("storage_corrupt", "Clipen 無法安全建立縮圖資料夾。", status_code=500)
        cached = directory / f"{version_id}-{moment}-{width}.jpg"
        if cached.is_file() and not cached.is_symlink():
            return cached
        colours = ""
        if row["kind"] == "image":
            media = self._locate_image(project_id, version_id)
        else:
            media, streams = MediaPreviewRepository(self.projects).locate(project_id, version_id)
            picture = next((stream for stream in streams.values() if stream.get("kind") == "video"), {})
            colours = hdr.to_sdr(picture.get("color_transfer"), full_range=picture.get("color_range") == "pc")
        if not self.executable or not os.path.isabs(self.executable):
            raise _unavailable()
        staging = directory / f".{secrets.token_hex(8)}.partial.jpg"
        try:
            with _CUTTING:
                if not any(
                    self._cut(media, offset, staging, width=width, colours=colours) for offset in (moment / 10, 0.0)
                ):
                    raise _unavailable()
            _publish(staging, cached)
        finally:
            staging.unlink(missing_ok=True)
        self._keep_newest(directory)
        return cached

    @staticmethod
    def _keep_newest(directory: Path) -> None:
        kept = [path for path in directory.glob("*.jpg") if not path.name.startswith(".")]
        if len(kept) <= _STILLS_KEPT:
            return
        for old in sorted(kept, key=lambda path: path.stat().st_mtime)[: len(kept) - _STILLS_KEPT]:
            _remove_if_free(old)

    def _locate_image(self, project_id: str, version_id: str) -> Path:
        with self.projects.connect(project_id) as database:
            row = database.execute(
                "SELECT assets.role,assets.relative_path,versions.size_bytes,versions.mtime_ns FROM asset_versions AS versions "
                "JOIN assets ON assets.asset_id=versions.asset_id "
                "WHERE versions.version_id=? AND assets.project_id=?",
                (version_id, project_id),
            ).fetchone()
            roots = whence.folders(database, version_id, row["role"]) if row is not None else ()
        if not roots:
            raise _unavailable()
        if row["role"] == DirectoryRole.ADDED.value:
            folder = self.projects.added_footage_folder(project_id)
            info = folder.stat()
            roots = [InventoryRoot(DirectoryRole.ADDED, str(folder), info.st_dev, info.st_ino, roots[0].saved_at)]
        descriptor, root = whence.opened_beneath(roots, row["relative_path"], row["size_bytes"], row["mtime_ns"])
        os.close(descriptor)
        return whence.path_in(root, row["relative_path"])

    def _source(self, project_id: str) -> tuple[str, Path] | None:
        renders = PreviewRenderRepository(self.projects)
        with self.projects.connect(project_id) as database:
            finished = database.execute(
                "SELECT render_id FROM preview_renders WHERE project_id=? AND state='succeeded' "
                "ORDER BY completed_at DESC LIMIT 1",
                (project_id,),
            ).fetchone()
            videos = database.execute(
                "SELECT versions.version_id FROM asset_versions AS versions "
                "JOIN assets ON assets.asset_id=versions.asset_id "
                "WHERE assets.project_id=? AND assets.role IN ('source','added') AND versions.probe_status='ready' "
                "AND EXISTS(SELECT 1 FROM media_streams AS streams "
                "WHERE streams.version_id=versions.version_id AND streams.kind='video') "
                "ORDER BY assets.relative_path, versions.created_at DESC LIMIT ?",
                (project_id, _SOURCE_CANDIDATES),
            ).fetchall()
        if finished is not None:
            try:
                return finished["render_id"], renders.media_path(project_id, finished["render_id"])
            except ProjectError:
                pass
        previews = MediaPreviewRepository(self.projects)
        for row in videos:
            try:
                path, _ = previews.locate(project_id, row["version_id"])
            except ProjectError:
                continue
            return row["version_id"], path
        return None

    def _directory(self, project_id: str) -> Path:
        root = self.projects.root / project_id
        if root.is_symlink() or not root.is_dir():
            raise ProjectError("project_not_found", "找不到這個作品。", status_code=404)
        directory = root / "covers"
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise ProjectError("storage_corrupt", "Clipen 無法安全建立封面資料夾。", status_code=500)
        return directory

    def _cut(self, media: Path, offset: float, output: Path, *, width: int = 640, colours: str = "", on_a_card: bool = False) -> bool:
        if kind_for_name(media.name) is AssetKind.IMAGE:
            from clipen.media import stills

            try:
                (stills.card(stills.read(media, width, clear=True), width) if on_a_card else stills.read(media, width)).save(output, "JPEG", quality=88)
            except (stills.NotRead, OSError, subprocess.TimeoutExpired):
                return False
            return True
        from clipen.onefilm import cutouts

        if on_a_card and media.suffix.lower() in cutouts.MAY_BE_CLEAR and (picture := cutouts.moment(media, offset, width)):
            from clipen.media import stills

            stills.card(picture, width).save(output, "JPEG", quality=88)
            return True
        command = (
            self.executable,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{offset:.3f}",
            "-i",
            str(media),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-2{colours}",
            "-q:v",
            "4",
            "-y",
            str(output),
        )
        try:
            completed = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=self.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return completed.returncode == 0 and output.is_file() and output.stat().st_size > 0


def _unavailable() -> ProjectError:
    return ProjectError("cover_unavailable", "這個作品還沒有可用的封面。", status_code=404)
