"""Draws a painting's frames, on the graphics card where there is one.

The frames are drawn by a sealed page (``page/``): in the app, by a second run of the app itself (desktop/app/paint.cjs),
which has the graphics card; without the app, by the browser Clipen draws its other graphics with. Either way the page
gets this painting's own files, no network and nothing else of the computer. A drawing that breaks off goes on where it
stopped, since every finished frame is kept under what it was made of."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from clipen import errorlog, trial
from clipen.projects import ProjectError

from . import store

PAGE = Path(__file__).with_name("page")
# With no new frame for this long the drawing is stuck: an endless loop, or a frame far too heavy.
SILENCE_SECONDS = 180
# A drawing program that has asked for nothing and drawn nothing by now did not start.
START_SECONDS = 60
_TRIES = 8
# One painting at a time at the film's size: two would only share the same graphics card and its memory. Small ones,
# for looking at, take their time in starting the page, so a few of them run side by side.
SMALL = 960
_one = threading.Lock()
_few = threading.BoundedSemaphore(4)


class PaintingError(ProjectError):
    def __init__(self, detail, code="painting_failed"):
        super().__init__(code, detail, status_code=422)


@dataclass
class Drawn:
    files: list
    notes: list = field(default_factory=list)
    said: list = field(default_factory=list)
    card: str = ""
    drawn: int = 0
    reused: int = 0
    ms: float = 0.0
    slowest: tuple | None = None
    # Of a drawing over the film: how its words came out.
    words: dict | None = None
    passes: list = field(default_factory=list)


def remember_painter(command, room=None) -> None:
    """The app's own program that draws paintings, kept for the processes that do not get the app's environment. room: where the
    open app is asked to draw (quiet.py)."""
    from clipen.bootstrap import clipen_data_root

    store.write_json(clipen_data_root() / "painter.json", {"command": list(command), **({"room": str(room)} if room else {})})


def painter() -> list[str] | None:
    """The command that draws with the app, or None when Clipen runs without it."""
    if not trial.app_draws():
        return None  # Also where a test version was told of one and noted it down.
    value = os.environ.get("CLIPEN_PAINTER")
    if value:
        return json.loads(value) if value.startswith("[") else [value]
    from clipen.bootstrap import clipen_data_root

    try:
        command = json.loads((clipen_data_root() / "painter.json").read_text(encoding="utf-8"))["command"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return command if command and Path(command[0]).is_file() else None


def fonts():
    """The typefaces a painting may set type in, by name: those Clipen carries, those the AI fetched and the person's own."""
    from clipen.rendering import fetched_fonts, own_brand
    from clipen.rendering.custom_components import BUNDLED

    carried = Path(__file__).parents[1] / "rendering" / "fonts"
    fetched = {family: fetched_fonts.root() / entry["path"] for family, entry in fetched_fonts.available().items()}
    return {**own_brand.drawn_with(), **{family: carried / entry["file"] for family, entry in BUNDLED.items()}, **fetched}


def job_for(
    painting, clips, materials, rate, width, height, moments, *, samples=None, region=None, stands=None, layer=None
):
    """The job as the page reads it. clips: name to (Clip, rows of what the film shows, the first row's frame)."""
    return {
        "width": width,
        "height": height,
        "fps": rate,
        "duration": painting["duration_frames"],
        "start": 0.0,
        "times": moments,
        "samples": samples,
        "region": region,
        **({"stands": stands} if stands else {}),
        **({"layer": layer} if layer else {}),
        "clips": {
            name: {
                "item": clip.item.item_id,
                "key": clip.key,
                "fps": float(clip.rate),
                "first": clip.first,
                "frames": clip.frames,
                "shown": {"first": first, "rows": rows},
            }
            for name, (clip, rows, first) in clips.items()
        },
        "materials": materials,
        "shaders": {name: True for name in painting["files"] if name.endswith(".glsl")},
    }


def draw(
    painting,
    clips,
    materials,
    folders,
    footage,
    rate,
    size,
    moments,
    *,
    samples=None,
    region=None,
    cancel=None,
    stands=None,
    layer=None,
):
    """The files of the painting's frames at moments (seconds from its start), drawn where they are not kept yet.

    stands: the same moments once for each entry, with the clips it names shown lighter, darker or blank.
    layer: the painting lies over the film (see lettering.py): its files are see-through pictures, and the moments are
    drawn once for each of its variants."""
    cancel = cancel or threading.Event()
    store.sweep_now_and_then()
    job = job_for(
        painting, clips, materials, rate, *size, moments, samples=samples, region=region, stands=stands, layer=layer
    )
    kept, many = store.frames_folder(), len(moments) * len(layer["variants"] if layer else stands or (None,))
    suffix = ".png" if layer else ".jpg"
    known = store.cache() / "known" / f"drawn-{_print(painting, job)}.json"
    if (before := _drawn_before(known, kept, many, suffix)) is not None:
        return before
    command = painter()
    before, software, told = -1, bool(os.environ.get("CLIPEN_PAINT_SOFTWARE")), []
    with _waiting(cancel, max(size) > SMALL):
        for attempt in range(_TRIES):
            with tempfile.TemporaryDirectory(prefix="clipen-paint-", ignore_cleanup_errors=True) as temporary:
                folder = Path(temporary).resolve()
                _write(folder, painting, {**job, "software": software}, clips, folders, kept)
                answer, frames, said = _run(command, folder, clips, footage, cancel)
            told = told or said
            if not answer.get("error"):
                files = [kept / f"{frames[i]}{suffix}" for i in range(many)]
                now = time.time()
                for file in set(files):
                    os.utime(file, (now, now))
                keys = ("notes", "card", "drawn", "reused", "ms", "passes")
                made = Drawn(
                    files,
                    said=told[:40],
                    slowest=answer.get("slowest"),
                    words=answer.get("words"),
                    **{k: answer[k] for k in keys},
                )
                store.write_json(
                    known,
                    {"files": [f.stem for f in files]}
                    | {k: getattr(made, k) for k in ("notes", "said", "card", "ms", "passes", "words")},
                )
                return made
            if not answer.get("broke"):
                raise PaintingError(answer["error"])
            if len(frames) <= before or not frames:
                # It broke at the same place, or before its first frame: this way of drawing does not work here. After
                # the app without its graphics card comes the browser Clipen draws its other graphics with.
                errorlog.note(f"painting not drawn by {'the app' if command else 'the browser'}: {answer['error']}")
                if not software:
                    software = True
                elif command is not None:
                    command, software = None, bool(os.environ.get("CLIPEN_PAINT_SOFTWARE"))
                else:
                    break
            before = len(frames)
    raise PaintingError(f"這台電腦畫不出這一段：{answer['error']}", "painting_not_drawn")


def _print(painting, job):
    """Changes whenever anything a drawing is made of does."""
    page = [(PAGE / name).read_text(encoding="utf-8") for name in ("index.html", "draw.js", "words.js")]
    text = json.dumps([page, painting["files"], job], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _drawn_before(known, kept, many, suffix=".jpg"):
    """The very same drawing made earlier, when all its frames are still here: starting the page only to hear that
    nothing is left to draw takes longer than drawing a short passage."""
    try:
        told = json.loads(known.read_text(encoding="utf-8"))
        files = [kept / f"{name}{suffix}" for name in told.pop("files")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if len(files) != many or not all(f.is_file() for f in files):
        return None
    now = time.time()
    try:
        for file in {*files, known}:
            os.utime(file, (now, now))
        return Drawn(files, reused=len(files), **told)
    except (OSError, TypeError):
        return None


class _waiting:
    """Holds the graphics card for a drawing, without keeping a cancelled job waiting for another's."""

    def __init__(self, cancel, large):
        self.cancel, self.turn = cancel, _one if large else _few

    def __enter__(self):
        while not self.turn.acquire(timeout=0.2):
            if self.cancel.is_set():
                raise ProjectError("user_cancelled", "已取消製作。", status_code=409)

    def __exit__(self, *_):
        self.turn.release()


def _write(folder, painting, job, clips, folders, kept):
    piece = folder / "piece"
    piece.mkdir()
    files = {name: PAGE / name for name in ("index.html", "draw.js", "words.js")} | {"job.json": folder / "job.json"}
    for name, text in painting["files"].items():
        (piece / name).write_text(text, encoding="utf-8")
        files[f"piece/{name}"] = piece / name
    named = {}
    for n, (family, path) in enumerate(fonts().items()):
        files[f"font/{n}{path.suffix}"] = path
        named[family] = f"font/{n}{path.suffix}"
    places = {f"clip/{name}/": clip.folder for name, (clip, *_) in clips.items()}
    places |= {f"material/{name}/": path for name, path in folders.items()}
    places["kept/"] = kept
    value = {
        **job,
        "fonts": named,
        "files": {k: str(v) for k, v in files.items()},
        "folders": {k: str(v) for k, v in places.items()},
        "kept": str(kept),
    }
    (folder / "job.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _run(command, folder, clips, footage, cancel):
    """One run of the drawing: (its answer, the frames it left as {place: name}, what the script printed)."""
    browser = [sys.executable, "-m", "clipen.painting.browser", str(folder)]
    environment = {**os.environ, "CLIPEN_PAINTER": ""}
    if command is None:
        environment["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(Path(__file__).resolve().parents[2]), os.environ.get("PYTHONPATH")])
        )
    environment.pop("ELECTRON_RUN_AS_NODE", None)
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                browser if command is None else [*command, "--clipen-paint", str(folder)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                env=environment,
                cwd=tempfile.gettempdir(),
            )
        except OSError as error:
            return {"error": str(error), "broke": True}, {}, []
        heard, last, awake = time.monotonic(), None, False
        try:
            while process.poll() is None and not (folder / "result.json").is_file():
                if cancel.is_set():
                    raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
                if (folder / "need.json").is_file():
                    _bring(folder, clips, footage)
                    heard, awake = time.monotonic(), True
                try:
                    size = (folder / "frames.txt").stat().st_size
                except OSError:
                    size = 0
                if size != last:
                    heard, last, awake = time.monotonic(), size, awake or bool(size)
                if not awake and time.monotonic() - heard > START_SECONDS:
                    return {"error": "the drawing program did not start", "broke": True}, {}, []
                if time.monotonic() - heard > SILENCE_SECONDS:
                    raise PaintingError(
                        f"有一格畫了 {SILENCE_SECONDS} 秒還沒畫完：看看 piece.mjs 有沒有停不下來的迴圈，或把著色器寫輕一點。"
                    )
                time.sleep(0.02)
            _ended(process)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        errors.seek(0)
        tail = errors.read().decode("utf-8", "replace").strip()[-300:]
    try:
        answer = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        answer = {"error": f"the drawing ended without an answer {tail}".strip(), "broke": True}
    frames = {}
    if (folder / "frames.txt").is_file():
        for line in (folder / "frames.txt").read_text(encoding="utf-8").splitlines():
            place, _, name = line.partition("\t")
            frames[int(place)] = name
    said = (folder / "said.txt").read_text(encoding="utf-8").splitlines() if (folder / "said.txt").is_file() else []
    return answer, frames, said


def _ended(process):
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _bring(folder, clips, footage):
    """The page says which footage frames it will read; only those are taken out of the film's footage."""
    asked = json.loads((folder / "need.json").read_text(encoding="utf-8"))
    (folder / "need.json").unlink()
    answer = {}
    try:
        for name, wanted in asked.items():
            footage.need(clips[name][0], wanted)
    except ProjectError as error:
        answer = {"error": error.message}
    store.write_json(folder / "ready.json", answer)
