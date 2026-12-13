"""Small stand-ins for the footage, so the AI can look at it quickly.

Phones and drones record 2.7K-4K HEVC, where pulling one frame meant decoding from the last keyframe of
the original: about 0.65 s a frame on an M2 Pro. A 540p H.264 copy with a keyframe every half second gives
the same frame in about 0.08 s. The copies are made in the background once the footage is checked, three
at a time (on a Mac's media engine about 13x real time), and only ever stand in for looking: stills in
the film and the film itself are always made from the originals. Until a copy is ready, the original is
read as before.
"""

import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clipen.projects import ProjectError

SHORT_SIDE = 540
_FPS = 30
_PARALLEL = 3
_FOLDER = "proxies"


def _folder(projects, project_id):
    return Path(projects.root) / project_id / _FOLDER


def _name(version_id, stream_index):
    return f"{version_id}-{int(stream_index)}"


def proxy_for(projects, project_id, version_id, stream_index):
    """The finished stand-in for one video stream, as (file, width, stream start in seconds), or None."""
    folder = _folder(projects, project_id)
    base = folder / _name(version_id, stream_index)
    video, about = base.with_suffix(".mp4"), base.with_suffix(".json")
    if folder.is_symlink() or video.is_symlink() or about.is_symlink() or not video.is_file() or not about.is_file():
        return None
    try:
        facts = json.loads(about.read_text())
        return video, int(facts["width"]), float(facts["start_seconds"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


_SOFTWARE = ([], ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-threads", "2"])


def _codecs(platform=None):
    """(decoder flags, encoder flags) to try in turn; the only part that differs between systems.

    A Mac uses its media engine and falls back to a fast software encode where there is none (some Intel
    Macs, virtual machines). Other systems use the software encode until a hardware path is added here.
    """
    if (platform or sys.platform) == "darwin":
        return [(["-hwaccel", "videotoolbox"], ["-c:v", "h264_videotoolbox", "-b:v", "1500k"]), _SOFTWARE]
    return [_SOFTWARE]


def _build(projects, media, project_id, source, cancel):
    from .production_media import atomic_json

    base = _folder(projects, project_id) / _name(source["version_id"], source["stream_index"])
    partial = base.with_name(base.name + ".part.mp4")
    choices = _codecs()
    for number, (decode, encode) in enumerate(choices, 1):
        try:
            _encode(media, project_id, source, partial, decode, encode, cancel)
            width = _width(partial, cancel)
            break
        except ProjectError as error:
            partial.unlink(missing_ok=True)
            if error.code != "finishing_render_failed" or number == len(choices):
                raise
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    os.replace(partial, base.with_suffix(".mp4"))
    base_time = source["time_base"]
    atomic_json(
        base.with_suffix(".json"),
        {"width": width, "start_seconds": int(source["start_pts"]) * base_time["num"] / base_time["den"]},
    )


def _encode(media, project_id, source, partial, decode, encode, cancel):
    from clipen.finishing.audio import run_process

    opened = media.open(project_id, source["version_id"])
    try:
        run_process(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                *decode,
                "-i",
                f"/dev/fd/{opened.descriptor}",
                "-map",
                f"0:{source['stream_index']}",
                # The copy's clock starts at the stream's first frame, whatever the file's other streams do;
                # footage already smaller than the copy keeps its size.
                "-vf",
                f"setpts=PTS-STARTPTS,fps={_FPS},"
                f"scale='if(gt(iw,ih),-2,min(iw,{SHORT_SIDE}))':'if(gt(iw,ih),min(ih,{SHORT_SIDE}),-2)'",
                *encode,
                "-pix_fmt",
                "yuv420p",
                "-g",
                str(_FPS // 2),
                "-an",
                str(partial),
            ],
            cancel,
            pass_fds=(opened.descriptor,),
            timeout=max(120, int(source["duration_seconds"])),
        )
    finally:
        opened.close()


def _width(path, cancel):
    from clipen.finishing.audio import run_process

    found = run_process(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width",
            "-of",
            "csv=p=0",
            str(path),
        ],
        cancel,
        timeout=30,
    )
    return int(found.decode().strip())


class SourceProxies:
    """Makes the missing stand-ins of a project's checked footage, one project at a time."""

    def __init__(self, projects, media):
        self.projects = projects
        self.media = media
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._waiting: list[str] = []
        self._worker = None

    def request(self, project_id):
        """Make whatever stand-ins this project still lacks; already-made ones are kept."""
        with self._lock:
            if self._cancel.is_set() or project_id in self._waiting:
                return
            self._waiting.append(project_id)
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, name="clipen-source-proxies", daemon=True)
                self._worker.start()

    def close(self, timeout=3):
        self._cancel.set()
        worker = self._worker
        if worker is not None:
            worker.join(timeout)

    def _loop(self):
        while not self._cancel.is_set():
            with self._lock:
                if not self._waiting:
                    self._worker = None
                    return
                project_id = self._waiting[0]
            try:
                self.prepare(project_id)
            except Exception:
                # Only a speed-up: looking at the footage still works from the originals.
                pass
            finally:
                with self._lock:
                    self._waiting.remove(project_id)

    def prepare(self, project_id):
        from .production_media import source_rows

        sources = [row for row in source_rows(self.projects, project_id) if row["kind"] == "video"]
        folder = _folder(self.projects, project_id)
        if folder.is_symlink():
            return
        folder.mkdir(mode=0o700, exist_ok=True)
        wanted = {_name(s["version_id"], s["stream_index"]) for s in sources}
        for path in folder.iterdir():
            # Footage that left the project, or a copy cut short when Clipen stopped.
            stem = path.name.split(".", 1)[0]
            if stem not in wanted or ".part." in path.name:
                path.unlink(missing_ok=True)
        missing = [
            s for s in sources if proxy_for(self.projects, project_id, s["version_id"], s["stream_index"]) is None
        ]

        def one(source):
            if self._cancel.is_set():
                return
            try:
                _build(self.projects, self.media, project_id, source, self._cancel)
            except ProjectError:
                # A stream the media engine cannot read keeps being read from the original.
                pass

        with ThreadPoolExecutor(max_workers=_PARALLEL) as pool:
            list(pool.map(one, missing))
