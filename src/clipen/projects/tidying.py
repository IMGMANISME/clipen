"""How much room each project takes on the disk, and giving back what it can do without when the person asks for it.

Nothing goes by itself. What goes once "free space" is pressed is only what Clipen made and can make again from the footage and
from what the project knows: whole films of earlier versions, the cuts shown while a film was made, shots that are in no film now,
drawn layers, the small stand-ins for the footage, what was kept for another 4K export, pictures an AI looked at once, and what
interrupted work left behind. The version there is now stays as it is, with its shots, so the next change is not slower for them.

Footage, what the project knows, what was changed by hand, music, templates and exported films are never among it: everything that
may go is named here by the place it is kept in, and the rest stays. A film that could not be made again, because its footage is
not there, stays too."""

from __future__ import annotations

import re
import sqlite3
import struct
import tempfile
import time
from functools import cached_property
from pathlib import Path

from clipen import errorlog

from . import disk
from .importing import _forget_films, _shown_films
from .models import ProjectError
from .storage import ProjectRepository

_BUSY = (
    "SELECT 1 FROM edit_agent_runs WHERE state IN ('queued','running') UNION ALL "
    "SELECT 1 FROM preview_renders WHERE state IN ('queued','running','cancelling')"
)
_VERSION = re.compile(r"av_[0-9a-f]{32}")
# What a film made whole is put together from (onefilm): each is made again from the film's document when it is wanted.
# "pieces" is not among it: the shots of the film there is now stay.
_MADE_FROM = {"sheets", "frames", "bare", "shown", "in-4k"}
# The folder of one step and a file half written, of work that is over: nobody goes on with either.
_STEP = re.compile(r"\.(?:whole|join|rough)-")
_WHOLE = re.compile(r"\.?(?:film|rough)-[0-9a-f]{16}\b.*\.mp4\Z|.*\.damaged\Z|.*\.part(?:\.mp4)?\Z")
# Written beside a film for the length of one step.
_TEMPORARY = re.compile(r"clipen-(?:draw|film|style|edit-frame|size|import|paint|quiet|denied|guard)-")
_LEFT_AFTER_SECONDS = 24 * 3600


class ProjectTidier:
    def __init__(self, repository: ProjectRepository, data_root: Path | None = None) -> None:
        self.repository = repository
        # Clipen's own folder, for what it keeps outside of the projects; None: only the projects are looked at.
        self.data_root = data_root

    # What each takes

    def sizes(self) -> dict[str, object]:
        """Every project with what it takes and what of that can go, the largest first; and the same of what Clipen keeps beside them."""
        found = []
        for project in self.repository.list_projects():
            folder = self.repository.root / project.project_id
            try:
                reclaimable = sum(disk.freed_by(self._unneeded(project.project_id)).values())
            except (OSError, sqlite3.Error, ProjectError, LookupError, TypeError, ValueError) as error:
                errorlog.note("what a project can do without", error)
                reclaimable = 0
            found.append({"project_id": project.project_id, "name": project.name, "size_bytes": disk.taken(folder), "reclaimable_bytes": reclaimable})
        found.sort(key=lambda one: one["size_bytes"], reverse=True)
        beside = sum(disk.freed_by(self._beside()).values())
        return {"projects": found, "beside_bytes": beside, "free_bytes": disk.free(self.repository.root)}

    # What can go

    def _unneeded(self, project_id: str) -> set[Path]:
        project = self.repository.root / project_id
        with self.repository.connect(project_id) as connection:
            known = _Known(self.repository, connection, project_id)
            shown = known.shown
            found = set()
            for path in disk.files(project):
                parts = path.relative_to(project).parts
                if path.name.startswith("._"):
                    # What macOS writes beside files on a disk that cannot hold its extra details; nothing reads it back.
                    found.add(path)
                elif parts[0] == "previews" and len(parts) > 1:
                    # Half-made films, the kept cuts, and sound tracks written beside a film that nothing reads back.
                    film = parts[1].split(".", 1)[0]
                    if parts[1].startswith(".") or parts[1] == "media-cache" or path.suffix == ".wav":
                        found.add(path)
                    elif shown is not None and film.startswith("render_") and film not in shown and known.render_again(film):
                        found.add(path)
                elif parts[:2] == (self.repository.ADDED_FOOTAGE, ".films") and len(parts) == 3:
                    if shown is not None and _WHOLE.fullmatch(path.name) and known.film_again(path):
                        found.add(path)
                elif parts[0] == "agent-production" and len(parts) > 3:
                    if parts[2] in {"reviews", "samples"} or parts[2] == "post" and path.name.startswith("survey-"):
                        found.add(path)
                    elif parts[2] == "onefilm" and len(parts) > 4 and (parts[3] in _MADE_FROM or _STEP.match(parts[3])):
                        found.add(path)
                    elif parts[2] == "onefilm" and len(parts) > 4 and parts[3] == "pieces":
                        # A film that was stopped on its way goes on from the shots it has.
                        if shown is not None and not (path.parent.parent / "round.json").is_file() and not known.in_the_film(path):
                            found.add(path)
                    elif parts[2] == "onefilm" and len(parts) == 4 and _WHOLE.fullmatch(path.name):
                        found.add(path)
                elif parts[0] == "exports" and len(parts) > 1 and parts[1].startswith((".", "export_")):
                    # A film goes to where the person wants it as soon as it is whole; what is here was given up or cut short.
                    if parts[1].split(".")[0] not in known.kept_exports:
                        found.add(path)
                elif parts[0] == "proxies" and known.has_a_film and known.footage_here:
                    # Made again when an AI is to look at the footage the next time.
                    found.add(path)
        return found

    def _beside(self) -> set[Path]:
        """What Clipen keeps outside of the projects and makes again: pictures already drawn, and what ended work left behind."""
        found = set()
        if self.data_root is None:
            return found
        from clipen.painting import store
        from clipen.providers import attempt_cleanup

        for place in (store.cache(), self.data_root / "cache" / "custom-components"):
            found.update(disk.files(place))
        found.update(attempt_cleanup.over(self.data_root / "provider-attempts"))
        try:
            for one in Path(tempfile.gettempdir()).iterdir():
                if _TEMPORARY.match(one.name) and one.is_dir() and not one.is_symlink() and time.time() - one.stat().st_mtime > _LEFT_AFTER_SECONDS:
                    found.update(disk.files(one))
        except OSError:
            pass
        return found

    # Letting it go

    def _busy(self, project_id: str | None = None) -> bool:
        from clipen.editing import earlier_film, film_elements
        from clipen.editing.film_export import exporting
        from clipen.editing.one_film import OWN_WORK

        if exporting() or OWN_WORK or film_elements.anything_under_way() or earlier_film.anything_under_way():
            return True
        ids = [project_id] if project_id else [p.project_id for p in self.repository.list_projects()]
        for one in ids:
            with self.repository.connect(one) as connection:
                if connection.execute(_BUSY).fetchone():
                    return True
        return False

    def tidy(self, project_id: str) -> int:
        """Remove what the project does without and return how many bytes that gave back to the disk."""
        self.repository.get_project(project_id)  # Says so when there is no such project.
        project = self.repository.root / project_id
        try:
            if self._busy(project_id):
                raise ProjectError("tidy_busy", "正在剪輯或匯出影片，等它做完才能清出空間。", status_code=409)
            self._make_nothing_ahead(project_id)
            unneeded = disk.freed_by(self._unneeded(project_id))
            with self.repository.connect(project_id) as connection:
                _forget_films(connection, project, set(unneeded))
        except (OSError, sqlite3.Error) as error:
            raise ProjectError("tidy_failed", "沒有清完，作品沒有受影響，可以再試一次。", status_code=500) from error
        return self._remove(unneeded, project)

    def tidy_beside(self) -> int:
        """The same for what is kept outside of the projects."""
        if self._busy():
            raise ProjectError("tidy_busy", "正在剪輯或匯出影片，等它做完才能清出空間。", status_code=409)
        return self._remove(disk.freed_by(self._beside()))

    @staticmethod
    def _remove(unneeded: dict[Path, int], project: Path | None = None) -> int:
        before, freed = disk.free(next(iter(unneeded)).parent) if unneeded else 0, 0
        for path, size in unneeded.items():
            try:
                path.unlink(missing_ok=True)
                freed += size
            except OSError:
                continue  # Being shown or read just now; it goes the next time.
        for folder in {path.parent for path in unneeded}:
            _without_empty(folder, project)
        if unneeded:
            there = next((p for p in (project, *next(iter(unneeded)).parents) if p and p.exists()), None)
            errorlog.note("space given back", None, f"told {freed}, the disk says {disk.free(there) - before if there else 'nothing'}")
        return freed

    def _make_nothing_ahead(self, project_id: str) -> None:
        """What Clipen makes ahead by itself for this film stops, and is not begun again for the version there is now."""
        from clipen.editing import EditAgentRepository, other_language

        run = EditAgentRepository(self.repository).latest(project_id)
        if run is not None:
            other_language.give_way(run.run_id)
            other_language.leave(self.repository, project_id, run.run_id, run.current_revision_id)


class _Known:
    """What has to be known of a project to tell what of it can go."""

    def __init__(self, repository, connection, project_id):
        self.repository, self.connection, self.project_id = repository, connection, project_id
        self.root = repository.root / project_id
        connection.row_factory = sqlite3.Row
        self.has_a_film = connection.execute("SELECT 1 FROM edit_agent_runs LIMIT 1").fetchone() is not None
        self._again, self._here, self._pieces = {}, {}, None
        # The versions the page opens with; None where that cannot be told, and every film stays then.
        self.current: set[str] = set()
        self.shown = None
        try:
            self.shown = _shown_films(connection)
            for row in connection.execute(
                "SELECT current_revision_id AS id FROM (SELECT current_revision_id FROM edit_agent_runs ORDER BY created_at DESC,rowid DESC LIMIT 1) "
                "UNION SELECT id FROM (SELECT final_revision_id AS id FROM edit_agent_runs WHERE state='succeeded' AND final_revision_id IS NOT NULL ORDER BY completed_at DESC,rowid DESC LIMIT 1)"
            ).fetchall():
                self.current.add(row["id"])
            for render in self.shown:
                row = connection.execute("SELECT timeline_id FROM preview_renders WHERE render_id=?", (render,)).fetchone()
                self.current.add(row["timeline_id"])
            # What is there of a version the page opens with stays, whichever of its previews that is.
            for row in connection.execute("SELECT render_id,timeline_id FROM preview_renders WHERE state='succeeded'").fetchall():
                if row["timeline_id"] in self.current:
                    self.shown.add(row["render_id"])
            self.sources = {source for one in self.current for source in self._sources(one)}
        except (sqlite3.Error, LookupError, TypeError, ValueError) as error:
            errorlog.note("which films of a project are shown", error)
            self.shown = None
        self.films = {
            Path(row["relative_path"]).name: row["version_id"]
            for row in connection.execute(
                "SELECT v.version_id,a.relative_path FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id WHERE a.role='added' AND a.relative_path LIKE '.films/%'"
            ).fetchall()
        }
        from clipen.editing.film_export import still_wanted

        self.kept_exports = still_wanted(project_id)

    def _sources(self, revision_id) -> set[str]:
        """Every source a version of the timeline is cut from."""
        row = self.connection.execute("SELECT payload_json FROM edit_agent_revisions WHERE revision_id=?", (revision_id,)).fetchone()
        return set(_VERSION.findall(row["payload_json"])) if row else set()

    @cached_property
    def footage_here(self) -> bool:
        """Whether the footage the project was given is there: without it no stand-in is made again."""
        rows = self.connection.execute(
            "SELECT v.version_id FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id WHERE a.relative_path NOT LIKE '.films/%'"
        ).fetchall()
        return all(self._file_here(row["version_id"]) for row in rows)

    def _file_here(self, version_id) -> bool:
        if version_id not in self._here:
            row = self.connection.execute(
                "SELECT a.role,a.relative_path FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id WHERE v.version_id=?",
                (version_id,),
            ).fetchone()
            if row is None:
                self._here[version_id] = False
            else:
                from clipen.media import whence

                added = row["role"] == "added"
                folders = [self.root / self.repository.ADDED_FOOTAGE] if added else [Path(r.canonical_path) for r in whence.folders(self.connection, version_id, row["role"])]
                self._here[version_id] = any((folder / row["relative_path"]).is_file() for folder in folders)
        return self._here[version_id]

    def _made_again(self, version_id) -> bool:
        from clipen.editing import one_film

        if version_id not in self._again:
            self._again[version_id] = one_film.can_be_made_again(self.repository, self.project_id, version_id)
        return self._again[version_id]

    def film_again(self, path) -> bool:
        """Whether a whole film can go: no version the page opens with shows it, and it can be made again."""
        from clipen.editing import one_film

        of = self.films.get(one_film._of_film(path).name)
        if of is None:
            return True  # Of no version: what a film left behind that was never finished.
        if of in self.sources:
            # Of the film there is now one file is played: the one whose sound was put together last.
            return path != one_film.sounding(path)
        return self._made_again(of)

    def render_again(self, render_id) -> bool:
        row = self.connection.execute("SELECT timeline_id FROM preview_renders WHERE render_id=?", (render_id,)).fetchone()
        if row is None:
            return True
        films = set(self.films.values())
        return all(self._made_again(one) if one in films else self._file_here(one) for one in self._sources(row["timeline_id"]))

    def in_the_film(self, piece) -> bool:
        """Whether a shot stands in one of the films the page opens with. The films are the shots one after another, not encoded
        again, so the shot is found in them by the sizes of its pictures."""
        if self._pieces is None:
            from clipen.editing import one_film

            folder = self.root / self.repository.ADDED_FOOTAGE / ".films"
            films = [one_film.sounding(folder / name) for name, of in self.films.items() if of in self.sources]
            self._pieces = [_pictures(film) for film in films if film.is_file()]
        own = _pictures(piece)
        return own is None or any(film is None or _stands_in(own, film) for film in self._pieces)


def _boxes(file, end):
    while file.tell() + 8 <= end:
        at = file.tell()
        size, kind = struct.unpack(">I4s", file.read(8))
        head = 8
        if size == 1:
            size, head = struct.unpack(">Q", file.read(8))[0], 16
        elif size == 0:
            size = end - at
        if size < head:
            return
        yield kind, at + head, at + size
        file.seek(at + size)


def _pictures(path) -> tuple[int, ...] | None:
    """The size of every encoded picture of an mp4, read from its table alone; None where there is none to be read."""

    def inside(a, b, way):
        file.seek(a)
        for kind, start, end in list(_boxes(file, b)):
            if kind == way[0]:
                if len(way) == 1:
                    yield start, end
                else:
                    yield from inside(start, end, way[1:])

    try:
        with open(path, "rb") as file:
            whole = file.seek(0, 2)
            for a, b in inside(0, whole, (b"moov", b"trak")):
                handler, _ = next(inside(a, b, (b"mdia", b"hdlr")))
                file.seek(handler + 8)
                if file.read(4) != b"vide":
                    continue
                table, _ = next(inside(a, b, (b"mdia", b"minf", b"stbl", b"stsz")))
                file.seek(table + 4)
                same, count = struct.unpack(">II", file.read(8))
                return (same,) * count if same else struct.unpack(f">{count}I", file.read(4 * count))
    except (OSError, struct.error, StopIteration, MemoryError):
        pass
    return None


def _stands_in(shot, film) -> bool:
    """Joined to others, a shot has a few bytes more in the pictures a player can begin at, and is otherwise what it was."""
    long = len(shot)
    if long < 4:
        return True  # Too short to be told from another.
    at = -1
    while True:
        try:
            at = film.index(shot[1], at + 1)
        except ValueError:
            return False
        part = film[at - 1 : at - 1 + long] if at else ()
        if len(part) == long and all(0 <= a - b < 256 for a, b in zip(part, shot)) and sum(a != b for a, b in zip(part, shot)) <= 1 + long // 10:
            return True


def _without_empty(folder: Path, project: Path | None) -> None:
    """Folders that hold nothing any more go too, up to the project's own."""
    while folder != project and folder.name not in {"previews", "exports", ".films", "pieces", "onefilm", "cache", "provider-attempts"}:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


__all__ = ["ProjectTidier"]
