"""A film made whole (one_film.py) is shown and exported whatever a check says of it: the file is there, and the person is to see
it. What Clipen can mend it mends; what a check finds is noted in the log and never keeps the film from its person."""

from __future__ import annotations

import os
import shutil
import subprocess

from clipen import errorlog, on_disk
from clipen.domain import MediaClip, TrackKind

FILMS = ".films/"


def version_of(timeline):
    """The one source every shot on the timeline is cut from, or None."""
    video = next((t for t in timeline.tracks if t.kind is TrackKind.VIDEO), None)
    found = {i.source.span.version_id for i in video.items if isinstance(i, MediaClip)} if video else set()
    return next(iter(found)) if len(found) == 1 else None


def film_file(projects, project_id, timeline, cancel=None, again=False, progress=None):
    """Where the finished file of a film made whole is, or None for any other version. again: a file that is gone is made
    once more from the film's document, without an AI, which takes as long as its shots do."""
    if (version := version_of(timeline)) is None:
        return None
    with projects.connect(project_id) as db:
        row = db.execute("SELECT a.relative_path FROM asset_versions v JOIN assets a ON a.asset_id=v.asset_id WHERE v.version_id=? AND a.role='added'", (version,)).fetchone()
    if row is None or not row["relative_path"].startswith(FILMS):
        return None
    path = projects.root / project_id / projects.ADDED_FOOTAGE / row["relative_path"]
    from .one_film import sounding

    if (mended := sounding(path)) != path:
        return mended
    if not path.is_file():
        if not again:
            return None
        from .one_film import made_again

        made_again(projects, project_id, version, path, cancel, progress)
        return sounding(path)
    return path


def put(made, output):
    """The same file under another name where the disk can do that: neither is ever written to again."""
    on_disk.folder(output.parent, mode=0o700)
    try:
        output.unlink(missing_ok=True)
        os.link(made, output)
    except OSError:
        shutil.copyfile(made, output)


def rendered(renderer, project_id, timeline, output, cancel, progress, checking=None):
    """render_checked, and for a film made whole the film as it is where that fails."""
    from clipen.finishing.renderer import render_checked

    try:
        return render_checked(renderer, project_id, timeline, output, cancel, progress, checking=checking)
    except Exception as error:
        projects = getattr(getattr(renderer, "media", None), "projects", None)
        if cancel.is_set() or projects is None or (made := film_file(projects, project_id, timeline, cancel, again=True)) is None:
            raise
        errorlog.note("a film made whole is shown as it is", error, getattr(error, "details", ""))
        if not _pictured(made):
            # The file itself is damaged. It is set aside, and the film made once more from its document.
            os.replace(made, made.with_suffix(".damaged"))
            made = film_file(projects, project_id, timeline, cancel, again=True)
        put(made, output)
        progress(1.0)


def _pictured(path):
    """Whether a file can be opened and has a picture in it."""
    done = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return not done.returncode and done.stdout.strip().rstrip(",").isdigit() and int(done.stdout.strip().rstrip(",")) > 0


def or_else(other, asked, *args):
    """What a check or a measure answers, or `other` where it fails: nothing it could say is worth more than the film."""
    try:
        return asked(*args)
    except Exception as error:  # noqa: BLE001 - the film is shown without it
        errorlog.note(f"left out for a film made whole: {getattr(asked, '__name__', asked)}", error)
        return other
