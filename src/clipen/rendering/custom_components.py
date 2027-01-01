"""Graphics an Agent designs freely as a web page (HTML, CSS, SVG, Canvas, JS).

The page fills the whole picture and is transparent wherever it draws nothing.
Frames are drawn by ``custom_render`` in a sealed headless Chrome, cached on
disk by content, and composited like any other programme graphic, so the
preview, the film and the Resolve export show the same picture.
"""

import base64
import functools
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from clipen.painting import lettering

from . import blending
from .custom_render import STILL_ORIGIN
from .titles import TitleRenderError

MAX_HTML_BYTES = 2_000_000
FRAME_TIMEOUT_SECONDS = 10
# What a batch of frames may take on average. Each frame alone may take FRAME_TIMEOUT_SECONDS; rich
# effects drawn on the CPU (noise, displacement and blur over a full vertical frame) take one to two
# seconds a frame, so the batch allows more than that before it gives up.
FRAME_BUDGET_SECONDS = 5
CUSTOM = "custom"


def still_root():
    """Stills are kept by their content, like fetched fonts, so every film's pages can find them."""
    configured = os.environ.get("CLIPEN_STILL_CACHE")
    if configured:
        return Path(configured)
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "component-stills"


def still_files(profile):
    """Every picture a page may load, by the path after https://clipen.local/stills/ without its suffix:
    the still itself, and <key>/<n> for each frame of a followed cutout."""
    files = {}
    for key, still in (profile.get("stills") or {}).items():
        files[key] = str(still_root() / still["file"])
        for n, file in enumerate((still.get("follow") or {}).get("files", ())):
            files[f"{key}/{n}"] = str(still_root() / file)
    for key, held in (profile.get("holds") or {}).items():
        for n, file in enumerate(held.get("front") or ()):
            if file:
                files[f"{key}/{n}"] = str(still_root() / file)
    return files


def present_stills(profile):
    """still_files, refused by name when the still folder no longer has some of them: otherwise the page only
    sees a picture fail to load and the render reports an error inside the page."""
    files = still_files(profile)
    gone = sorted({Path(path).name for path in files.values() if not Path(path).is_file()})
    if gone:
        from clipen.editing.production_media import refused_still

        shown = "、".join(gone[:3]) + (f" 等 {len(gone)} 個" if len(gone) > 3 else "")
        reasons = sorted({reason for name in gone if (reason := refused_still(name))})
        raise CustomRenderError("component_still_missing", "；".join([shown, *reasons]))
    return files


def follow_info(timeline, item, profile):
    """For each followed cutout, the graphic's frame that shows its frame 0, how many frames it has and
    where the object is in each (fractions of the frame), as the page reads it from window.clipen.follow."""
    followed = {key: still for key, still in (profile.get("stills") or {}).items() if still.get("follow")}
    shots = {i.item_id: i for t in timeline.tracks for i in t.items} if followed else {}
    info = {}
    for key, still in followed.items():
        follow = still["follow"]
        shot = shots.get(still.get("item_id"))
        if shot is not None:
            info[key] = {
                "first": shot.start_frame + still["offset_frames"] - item.start_frame,
                "count": len(follow["files"]),
                "bboxes": follow["bboxes"],
            }
    return info


def hold_info(timeline, item, profile):
    """For each held place, the graphic's frame its first matrix is for, and where it is in every frame, as the page
    reads it from window.clipen.hold."""
    shots = {i.item_id: i for t in timeline.tracks for i in t.items} if profile.get("holds") else {}
    info = {}
    for key, held in (profile.get("holds") or {}).items():
        shot = shots.get(held["item_id"])
        if shot is not None:
            info[key] = {
                "first": shot.start_frame + held["from_frame"] - item.start_frame,
                "count": len(held["matrices"]),
                "matrices": held["matrices"],
                **({"corners": held["face"]} if held.get("face") else {}),
                **({"front": [bool(file) for file in held["front"]]} if held.get("front") else {}),
            }
    return info


_locks = {}
_guard = threading.Lock()
_design = threading.local()


def is_custom(profile):
    return profile.get("component_id") == CUSTOM


def cache_root():
    configured = os.environ.get("CLIPEN_CUSTOM_COMPONENT_CACHE")
    if configured:
        return Path(configured)
    from clipen.bootstrap import clipen_data_root

    return clipen_data_root() / "cache" / "custom-components"


def _fps(timeline):
    return timeline.frame_rate.numerator / timeline.frame_rate.denominator


@contextmanager
def designed_at(width, height):
    """Within this, pages keep the layout of the picture size they were designed on, however large the
    film; Chrome draws them at a matching pixel density, so an export keeps them sharp and in place."""
    _design.size = (width, height)
    try:
        yield
    finally:
        _design.size = None


def _page(timeline):
    """The page's own width and height, and how many film pixels each of its pixels covers."""
    size = getattr(_design, "size", None)
    if size is None or size == (timeline.width, timeline.height):
        return timeline.width, timeline.height, 1
    return size[0], size[1], timeline.width / size[0]


def _edits(profile):
    edits = profile.get("edits") or {}
    result = {kind: dict(sorted((edits.get(kind) or {}).items())) for kind in ("texts", "colors") if edits.get(kind)}
    if edits.get("caption"):
        result["caption"] = edits["caption"]
    return result


def _bundled():
    """Fonts Clipen carries itself (pinned in fonts/manifest.json), by family name: nothing to install."""
    from importlib.resources import files

    manifest = json.loads(files("clipen.rendering").joinpath("fonts", "manifest.json").read_text(encoding="utf-8"))
    return {entry["family"]: entry for entry in manifest.values()}


BUNDLED = _bundled()
# Typefaces a look may use: what every Mac has, plus the fonts Clipen carries.
_SYSTEM = {
    "PingFang TC": "蘋方",
    "Heiti TC": "黑體",
    "Songti TC": "宋體",
    "Hiragino Sans": "冬青黑體",
    "Hiragino Mincho ProN": "冬青明朝",
    "Helvetica Neue": "Helvetica Neue",
    "Avenir Next": "Avenir Next",
    "Futura": "Futura",
    "Gill Sans": "Gill Sans",
    "Optima": "Optima",
    "Didot": "Didot",
    "Baskerville": "Baskerville",
    "Georgia": "Georgia",
    "Rockwell": "Rockwell",
    "Copperplate": "Copperplate",
    "Impact": "Impact",
    "Arial Black": "Arial Black",
    "Chalkduster": "Chalkduster",
    "Marker Felt": "Marker Felt",
    "Noteworthy": "Noteworthy",
    "Menlo": "Menlo",
}
FONT_CHOICES = {**{family: entry["label"] for family, entry in BUNDLED.items()}, **_SYSTEM}
# Where a typeface lacks a character (Japanese kana in a Chinese hand, Chinese in a Japanese one,
# anything in a Latin face) the next face of the same feel draws it, so a line keeps its style.
_HAND = ["Clipen Chenyu", "Yomogi", "Clipen Iansui"]
FALLBACKS = {
    "Clipen Chenyu": ["Yomogi", "Clipen Iansui"],
    "Clipen Iansui": [],
    "Yusei Magic": ["Clipen Chenyu", "Clipen Iansui"],
    "Yomogi": ["Clipen Chenyu", "Clipen Iansui"],
    "Zen Kurenaido": ["Clipen Iansui"],
    "Hachi Maru Pop": ["Yomogi", "Clipen Chenyu", "Clipen Iansui"],
    "Dela Gothic One": ["Heiti TC"],
    "RocknRoll One": ["Zen Maru Gothic", "PingFang TC"],
    "Zen Maru Gothic": ["PingFang TC"],
    "Bebas Neue": ["Heiti TC"],
    "Anton": ["Heiti TC"],
    "Caveat": _HAND,
    "Playfair Display": ["Songti TC"],
    "Chalkduster": _HAND,
    "Marker Felt": _HAND,
    "Noteworthy": _HAND,
    "Songti TC": ["Hiragino Mincho ProN"],
    "Hiragino Mincho ProN": ["Songti TC"],
    "Didot": ["Songti TC"],
    "Baskerville": ["Songti TC"],
    "Georgia": ["Songti TC"],
}


# The last resort for Chinese: PingFang on a Mac, Microsoft JhengHei on Windows.
_LAST = ["PingFang TC", "Microsoft JhengHei"]


def _chain(family):
    return list(dict.fromkeys([family, *FALLBACKS.get(family, []), *_LAST]))


def _stack(chain):
    return ", ".join(f'"{name}"' for name in chain) + ", sans-serif"


def font_stack(family):
    """The CSS font list for a typeface: itself, faces of the same feel for missing characters, then the system Chinese face."""
    return _stack(_chain(family))


# Chinese, Japanese kana and half-width kana: where faces of one feel still differ from one another.
_CJK = re.compile("[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]")


@functools.lru_cache(maxsize=None)
def covered(family):
    """The characters a carried font draws, read from its cmap table."""
    from importlib.resources import files

    return characters(files("clipen.rendering").joinpath("fonts", BUNDLED[family]["file"]).read_bytes())


@functools.lru_cache(maxsize=64)
def covered_by(path):
    """The characters a font file draws, as covered does for the carried ones."""
    return characters(Path(path).read_bytes())


def characters(data):
    tables = {
        data[12 + 16 * i : 16 + 16 * i]: struct.unpack(">I", data[20 + 16 * i : 24 + 16 * i])[0]
        for i in range(struct.unpack(">H", data[4:6])[0])
    }
    cmap = tables[b"cmap"]
    subtables = {}
    for i in range(struct.unpack(">H", data[cmap + 2 : cmap + 4])[0]):
        platform, encoding, offset = struct.unpack(">HHI", data[cmap + 4 + 8 * i : cmap + 12 + 8 * i])
        subtables[(platform, encoding)] = cmap + offset
    points = set()
    full = subtables.get((3, 10)) or subtables.get((0, 4)) or subtables.get((0, 6))
    if full is not None and struct.unpack(">H", data[full : full + 2])[0] == 12:
        for g in range(struct.unpack(">I", data[full + 12 : full + 16])[0]):
            first, last, _ = struct.unpack(">III", data[full + 16 + 12 * g : full + 28 + 12 * g])
            points.update(range(first, last + 1))
        return frozenset(points)
    base = subtables.get((3, 1)) or subtables.get((0, 3))
    if base is None or struct.unpack(">H", data[base : base + 2])[0] != 4:
        return frozenset()
    segments = struct.unpack(">H", data[base + 6 : base + 8])[0] // 2
    ends = base + 14
    starts, deltas, ranges = ends + 2 * segments + 2, ends + 4 * segments + 2, ends + 6 * segments + 2

    def word(at):
        return struct.unpack(">H", data[at : at + 2])[0]

    for s in range(segments):
        first, last, delta, offset = (
            word(starts + 2 * s),
            word(ends + 2 * s),
            word(deltas + 2 * s),
            word(ranges + 2 * s),
        )
        for point in range(first, min(last, 0xFFFE) + 1):
            if offset:
                glyph = word(ranges + 2 * s + offset + 2 * (point - first))
                glyph = (glyph + delta) & 0xFFFF if glyph else 0
            else:
                glyph = (point + delta) & 0xFFFF
            if glyph:
                points.add(point)
    return frozenset(points)


def face_plan(profile):
    """Per look font role: the carried faces of its chain that lack Chinese or Japanese characters the page holds."""
    look = profile.get("look")
    if not look:
        return []
    words = "".join(str(v) for v in (_edits(profile).get("texts") or {}).values())
    needed = set(_CJK.findall(profile["html"] + words))
    if not needed:
        return []
    plan = []
    for font in look["fonts"]:
        chain = _chain(font["family"])
        missing = {f: "".join(sorted(c for c in needed if ord(c) not in covered(f))) for f in chain if f in BUNDLED}
        plan.append({"key": font["key"], "chain": chain, "missing": missing})
    return plan


def face_rules(profile):
    """What a page needs to draw each run of Chinese or Japanese text in one face when it names faces itself
    (font-family: 'Dela Gothic One', ...) rather than through a look: the characters of this page each face
    Clipen carries cannot draw, and the faces of the same feel to try next, as a look's typeface has."""
    edits = _edits(profile)
    words = "".join(str(v) for v in (edits.get("texts") or {}).values()) + str(
        (edits.get("caption") or {}).get("html", "")
    )
    needed = set(_CJK.findall(profile["html"] + words))
    missing = {family: "".join(sorted(c for c in needed if ord(c) not in covered(family))) for family in BUNDLED}
    missing = {family: chars for family, chars in missing.items() if chars}
    return {"missing": missing, "fallbacks": {family: FALLBACKS[family] for family in missing if family in FALLBACKS}}


def one_face(role, shown):
    """The stack that draws every Chinese or Japanese character a role shows in one face, or None when its own does.

    Letting each missing character fall to the next face mixes two hands in one word (七里ヶ浜 in two styles);
    instead the role moves to the first face of the same feel that has them all. Faces that draw none of
    those characters, such as a Latin display face, stay first for the Latin letters. Fonts Mac carries
    are taken to draw them all."""
    chars = set(_CJK.findall("".join(shown)))
    lacks = {face: chars & set(role["missing"].get(face, "")) for face in role["chain"]}
    if not chars or not lacks[role["chain"][0]]:
        return None
    for index, face in enumerate(role["chain"]):
        if not lacks[face]:
            kept = [f for f in role["chain"][:index] if lacks[f] == chars]
            return _stack(kept + role["chain"][index:])
    return None


def look_css(look):
    """The CSS a look gives a page: --look-font-<key> and --look-<key> variables on :root."""
    if not look:
        return ""
    names = [f"--look-font-{f['key']}: {font_stack(f['family'])};" for f in look["fonts"]]
    names += [f"--look-{c['key']}: {c['value']};" for c in look["colors"]]
    return ":root { " + " ".join(names) + " }"


def page_css(look):
    """Every font a page may draw with, by name: the ones Clipen carries and the ones the AI fetched,
    then the look's variables if the page uses a look. Faces load only when a page uses them."""
    from .fetched_fonts import faces_css

    carried = "".join(
        f'@font-face {{ font-family: "{family}"; src: url(https://clipen.local/fonts/{entry["file"]}); }}\n'
        for family, entry in BUNDLED.items()
    )
    return carried + faces_css() + look_css(look)


def _key(profile, timeline, duration, follow=None, hold=None):
    width, height, scale = _page(timeline)
    material = json.dumps(
        [
            profile["html"],
            timeline.width,
            timeline.height,
            # A page laid out at another size draws differently; a preview's key stays as it was.
            *((width, height) if scale != 1 else ()),
            timeline.frame_rate.numerator,
            timeline.frame_rate.denominator,
            duration,
            _edits(profile),
            page_css(profile.get("look")),
            # Bumped when the way text picks one face changes, so old frames are drawn again.
            "one-face-2",
            *([{key: still["file"] for key, still in profile["stills"].items()}] if profile.get("stills") else []),
            *([still_files(profile), follow] if follow else []),
            *([still_files(profile), hold] if hold else []),
            *([{"shift": _shift(timeline, profile)}] if _shift(timeline, profile) else []),
        ],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def _lock(key):
    with _guard:
        return _locks.setdefault(key, threading.Lock())


# Drawn frames are kept so the preview and exports do not draw them again, but every new look, wording
# or timing adds a folder; without a limit the cache grew past 12 GB in a week of editing.
CACHE_LIMIT_BYTES = 4 * 1024**3
# A folder nothing has used for this long goes even when the cache is under its limit.
CACHE_UNUSED_SECONDS = 30 * 24 * 3600
# A folder used this recently is never removed: a preview or an export may still be reading its frames.
CACHE_IN_USE_SECONDS = 3600
CACHE_SWEEP_INTERVAL_SECONDS = 3600
_sweep_guard = threading.Lock()
_last_sweep = [None]


def _use(folder):
    """Marks a cache folder as just used, so a sweep keeps it longest."""
    try:
        os.utime(folder)
    except OSError:
        pass


def _folder_size(folder):
    total = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def sweep_cache(now=None):
    """Removes cached frames nothing has used for a long time, then the least recently used ones until
    the cache fits its limit. Folders in use, or used within the last hour, are kept. Returns the bytes freed."""
    import shutil

    now = time.time() if now is None else now
    root = cache_root()
    folders = []
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(
                            (entry.stat(follow_symlinks=False).st_mtime, entry.name, _folder_size(entry.path))
                        )
                except OSError:
                    pass
    except OSError:
        return 0
    folders.sort()
    total = sum(size for _, _, size in folders)
    freed = 0
    for used, key, size in folders:
        if total <= CACHE_LIMIT_BYTES and now - used < CACHE_UNUSED_SECONDS:
            break
        if now - used < CACHE_IN_USE_SECONDS:
            break
        with _guard:
            lock = _locks.get(key)
        if lock is not None and lock.locked():
            continue
        folder = root / key
        try:
            # Another Clipen may have started using it since the listing.
            if now - folder.stat().st_mtime < CACHE_IN_USE_SECONDS:
                continue
        except OSError:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        total -= size
        freed += size
    return freed


def sweep_now_and_then():
    """Sweeps the cache in the background at most once an hour, so drawing frames never waits for it."""
    now = time.monotonic()
    with _sweep_guard:
        if _last_sweep[0] is not None and now - _last_sweep[0] < CACHE_SWEEP_INTERVAL_SECONDS:
            return
        _last_sweep[0] = now
    threading.Thread(target=sweep_cache, name="clipen-frame-cache-sweep", daemon=True).start()


class CustomRenderError(TitleRenderError):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.detail = detail


def frames(timeline, item, profile, wanted, cancel=None):
    """Paths of the requested relative frames, drawing the missing ones in one Chrome run."""
    if lettering.is_lettering(profile):
        return lettering.frames(timeline, item, profile, wanted, cancel)
    if "caption" in profile:
        from clipen.post import captions as lines

        return lines.frames(timeline, item, profile, wanted)
    duration = item.duration_frames
    wanted = sorted({min(max(0, int(n)), duration - 1) for n in wanted})
    follow, hold = follow_info(timeline, item, profile), hold_info(timeline, item, profile)
    key = _key(profile, timeline, duration, follow, hold)
    folder = cache_root() / key
    paths = {n: folder / f"f{n:05d}.png" for n in wanted}
    sweep_now_and_then()
    with _lock(key):
        _use(folder)
        missing = [n for n, path in paths.items() if not path.is_file()]
        if missing:
            folder.mkdir(parents=True, exist_ok=True)
            width, height, scale = _page(timeline)
            job = {
                "html": profile["html"],
                "width": width,
                "height": height,
                "scale": scale,
                "fps": _fps(timeline),
                "duration": duration,
                "frames": missing,
                "words_frame": _resting_frame(item),
                "out": str(folder),
                "frame_timeout": FRAME_TIMEOUT_SECONDS,
                "edits": _edits(profile),
                "look": page_css(profile.get("look")),
                "faces": face_plan(profile),
                "face_rules": face_rules(profile),
                "stills": present_stills(profile),
                "follow": follow,
                "hold": hold,
                "shift": _shift(timeline, profile),
            }
            _run(job, timeout=30 + FRAME_TIMEOUT_SECONDS + len(missing) * FRAME_BUDGET_SECONDS, cancel=cancel)
    return paths


# Each run is a browser drawing on the processor, so half of them leaves room for the film's own encoding.
DRAWING_RUNS = max(1, min(4, (os.cpu_count() or 2) // 2))


def draw_together(timeline, graphics, cancel=None, progress=None):
    """Every frame of many graphics, several drawn at once: a list of paths for each (item, profile), one a frame."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    size = getattr(_design, "size", None)

    def one(item, profile):
        _design.size = size
        try:
            drawn = frames(timeline, item, profile, range(item.duration_frames), cancel)
            return [drawn[n] for n in range(item.duration_frames)]
        finally:
            _design.size = None

    if not graphics:
        return []
    with ThreadPoolExecutor(min(DRAWING_RUNS, len(graphics))) as pool:
        jobs = [pool.submit(one, item, profile) for item, profile in graphics]
        try:
            for count, job in enumerate(as_completed(jobs), 1):
                job.result()
                if progress:
                    progress(count)
        except BaseException:
            for job in jobs:
                job.cancel()
            raise
        return [job.result() for job in jobs]


def _run(job, timeout, cancel=None):
    """Draws in a child Chrome run; a cancelled render stops it instead of waiting for every frame."""
    from .fetched_fonts import root

    job = {**job, "fetched_fonts": str(root())}
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            filter(None, [str(Path(__file__).resolve().parents[2]), os.environ.get("PYTHONPATH")])
        ),
    }
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            [sys.executable, "-m", "clipen.rendering.custom_render"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            env=environment,
            cwd=tempfile.gettempdir(),
        )
        try:
            process.stdin.write(json.dumps(job).encode())
            process.stdin.close()
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    raise CustomRenderError("cancelled")
                if time.monotonic() >= deadline:
                    # The whole batch ran out of time, not one frame.
                    raise CustomRenderError("custom_component_too_slow")
                time.sleep(0.1)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        errors.seek(0)
        stderr = errors.read().decode("utf-8", "replace")
    if process.returncode != 0:
        try:
            problem = json.loads(stderr.strip().splitlines()[-1])
        except (ValueError, IndexError):
            problem = {"code": "custom_component_render_failed", "detail": stderr[-400:]}
        raise CustomRenderError(problem.get("code", "custom_component_render_failed"), problem.get("detail", ""))


def _image(path):
    from PIL import Image

    with Image.open(path) as image:
        return image.convert("RGBA")


def anchored(profile):
    """A design showing pieces of the film moves inside its page, so those pieces stay in place."""
    return bool(profile.get("stills") or profile.get("holds") or lettering.is_lettering(profile))


def _shift(timeline, profile):
    """A person's move of an anchored design, in the page's own pixels; None when the picture moves whole."""
    if not anchored(profile) or not (profile.get("x") or profile.get("y")):
        return None
    width, height, _ = _page(timeline)
    return [round(profile.get("x", 0) * width, 2), round(profile.get("y", 0) * height, 2)]


def _offset(timeline, profile):
    if anchored(profile):
        return 0, 0
    return round(profile.get("x", 0) * timeline.width), round(profile.get("y", 0) * timeline.height)


def _resting_frame(item):
    return item.duration_frames // 2


def bounds(timeline, item, profile, relative_frame=None):
    """Where the graphic draws something, in pixels, after the user's move."""
    frame = _resting_frame(item) if relative_frame is None else relative_frame
    box = (
        _image(frames(timeline, item, profile, [frame])[min(max(0, frame), item.duration_frames - 1)])
        .getchannel("A")
        .getbbox()
    )
    if box is None:
        return None
    dx, dy = _offset(timeline, profile)
    return (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)


def draw(draw_, timeline, item, profile, relative_frame=None):
    frame = _resting_frame(item) if relative_frame is None else min(max(0, relative_frame), item.duration_frames - 1)
    picture = _image(frames(timeline, item, profile, [frame])[frame])
    dx, dy = _offset(timeline, profile)
    target = draw_._image
    if target.mode == "RGB" and blending.blend_of(profile) != "normal":
        from PIL import Image

        page = Image.new("RGBA", target.size, (0, 0, 0, 0))
        page.paste(picture, (dx, dy))
        target.paste(blending.over(target, page, blending.blend_of(profile)))
        return picture.getchannel("A").getbbox()
    # Crop whatever a move pushed off the picture; alpha_composite takes no negative offsets.
    left, top = max(0, -dx), max(0, -dy)
    right, bottom = min(picture.width, timeline.width - dx), min(picture.height, timeline.height - dy)
    if right > left and bottom > top:
        piece = picture.crop((left, top, right, bottom))
        if target.mode == "RGBA":
            target.alpha_composite(piece, dest=(dx + left, dy + top))
        else:
            target.paste(piece, (dx + left, dy + top), piece)
    box = picture.getchannel("A").getbbox()
    return None if box is None else (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)


def changes(timeline, item, profile, cancel=None):
    """Absolute frames where the picture differs from the frame before, so still stretches cost one image."""
    paths = frames(timeline, item, profile, range(item.duration_frames), cancel)
    marks, previous = {item.start_frame, item.start_frame + item.duration_frames}, None
    for n in range(item.duration_frames):
        digest = hashlib.sha256(_image(paths[n]).tobytes()).digest()
        if digest != previous:
            marks.add(item.start_frame + n)
        previous = digest
    return marks


def check(timeline, item, profile):
    """Technical checks only: the page loads, runs and draws something at the start, middle and end."""
    if lettering.is_lettering(profile):
        for _, family, gone in lettering.lacking(profile):
            raise CustomRenderError("custom_component_letters_missing", f"{FONT_CHOICES.get(family, family)}\n{gone}")
    elif not isinstance(profile.get("html"), str) or not profile["html"].strip():
        raise CustomRenderError("custom_component_html_missing")
    elif len(profile["html"].encode()) > MAX_HTML_BYTES:
        raise CustomRenderError("custom_component_html_too_large")
    sample = sorted({0, _resting_frame(item), item.duration_frames - 1})
    paths = frames(timeline, item, profile, sample)
    if all(_image(paths[n]).getchannel("A").getbbox() is None for n in sample):
        raise CustomRenderError("custom_component_empty")


# Where the person's browser loads the fonts Clipen carries, for a design playing live on the page.
LIVE_FONTS = "/component-fonts/"

# Lets the page that embeds a live design set its frame, as Chrome does when drawing the film, and
# reports where the design draws so the page can offer a box to drag.
_LIVE = """
<script>
(() => {
  const seek = __SEEK__;
  const measure = () => {
    const vw = innerWidth, vh = innerHeight;
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
    document.querySelectorAll('body *').forEach((el) => {
      const s = getComputedStyle(el);
      if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0) return;
      const text = Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim());
      const media = ['IMG', 'CANVAS', 'svg', 'SVG', 'VIDEO'].includes(el.tagName);
      const paint = !/^(transparent|rgba\\(.*,\\s*0\\))$/.test(s.backgroundColor) || s.backgroundImage !== 'none' || parseFloat(s.borderTopWidth) > 0 || parseFloat(s.borderBottomWidth) > 0;
      if (!text && !media && !paint) return;
      const box = el.getBoundingClientRect();
      if (box.width < 1 || box.height < 1 || (box.width >= vw * 0.98 && box.height >= vh * 0.98)) return;
      l = Math.min(l, box.left); t = Math.min(t, box.top); r = Math.max(r, box.right); b = Math.max(b, box.bottom);
    });
    return l === Infinity ? null : { x: l / vw, y: t / vh, width: (r - l) / vw, height: (b - t) / vh };
  };
  addEventListener('message', async (event) => {
    if (event.source !== parent || !event.data || typeof event.data.frame !== 'number') return;
    // A design showing pieces of the film moves inside the page, leaving those pieces in place; the
    // player then leaves the page where it is and reads the moved box as is.
    if (window.clipen.anchored && Array.isArray(event.data.shift)) window.__clipenShiftBy = event.data.shift;
    await seek([event.data.frame, event.data.fps]);
    parent.postMessage({ clipenFrame: event.data.frame, box: measure(), anchored: Boolean(window.clipen.anchored) }, '*');
  });
  addEventListener('load', () => document.fonts.ready.then(() => parent.postMessage({ clipenReady: true }, '*')));
})();
</script>
"""


# A design may build a still's address in code (street + n + '.jpg') rather than write it out, so the page
# cannot carry it already filled in. Before the design's own scripts, every way of giving an image an address
# is wrapped: an address of Clipen's stills becomes the picture itself, and one the live page does not carry
# (a followed object's frames) becomes an empty picture, so nothing asks the sealed page's network for it.
_LIVE_STILLS = """
<script>
(() => {
  const origin = __ORIGIN__, stills = __STILLS__;
  const empty = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
  const found = /^[\\w./-]+?\\.(?:jpg|png)/;
  const swap = (value) => {
    if (typeof value !== 'string' || !value.includes(origin)) return value;
    return value.split(origin).map((part, i) => {
      if (!i) return part;
      const m = found.exec(part);
      return m ? (stills[m[0].slice(0, -4)] || empty) + part.slice(m[0].length) : origin + part;
    }).join('');
  };
  const wrap = (proto, name) => {
    const d = proto && Object.getOwnPropertyDescriptor(proto, name);
    if (d && d.set) Object.defineProperty(proto, name, { ...d, set(value) { d.set.call(this, swap(value)); } });
  };
  const through = (proto, name, at) => {
    const f = proto && proto[name];
    if (typeof f === 'function') proto[name] = function (...args) { args[at] = swap(args[at]); return f.apply(this, args); };
  };
  [HTMLImageElement, HTMLSourceElement].forEach((kind) => { wrap(kind.prototype, 'src'); wrap(kind.prototype, 'srcset'); });
  ['innerHTML', 'outerHTML'].forEach((name) => wrap(Element.prototype, name));
  wrap(Node.prototype, 'textContent');
  ['cssText', 'background', 'backgroundImage', 'maskImage', 'webkitMaskImage', 'borderImage', 'borderImageSource',
    'listStyleImage', 'content'].forEach((name) => wrap(CSSStyleDeclaration.prototype, name));
  through(Element.prototype, 'setAttribute', 1);
  through(Element.prototype, 'setAttributeNS', 2);
  through(Element.prototype, 'insertAdjacentHTML', 1);
  through(CSSStyleDeclaration.prototype, 'setProperty', 1);
  through(CSSStyleSheet.prototype, 'insertRule', 0);
  through(CSSStyleSheet.prototype, 'replaceSync', 0);
  through(CSSStyleSheet.prototype, 'replace', 0);
  through(Document.prototype, 'write', 0);
  const load = window.fetch;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : input && input.url;
    const data = typeof url === 'string' && url.startsWith(origin) ? swap(url) : null;
    if (!data || !data.startsWith('data:')) return load.call(this, input, init);
    const [head, body] = data.split(',');
    const bytes = Uint8Array.from(atob(body), (c) => c.charCodeAt(0));
    return Promise.resolve(new Response(new Blob([bytes], { type: head.slice(5, head.indexOf(';')) })));
  };
})();
</script>
"""


def live_page(timeline, item, profile):
    """The design as a page the person's browser plays, with the same clock, words, colours and look as the film."""
    if lettering.is_lettering(profile):
        return lettering.live_page(timeline, item, profile)
    from .custom_render import _PRELUDE, _SEEK

    def safe(value):
        # Kept inside a <script>, so nothing typed can close it.
        return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")

    info = {
        "width": timeline.width,
        "height": timeline.height,
        "fps": _fps(timeline),
        "durationFrames": item.duration_frames,
        "follow": follow_info(timeline, item, profile),
        "hold": hold_info(timeline, item, profile),
        "anchored": anchored(profile),
    }
    prelude = (
        _PRELUDE.replace("__INFO__", safe(info))
        .replace("__EDITS__", safe(_edits(profile)))
        .replace("__LOOK__", safe(page_css(profile.get("look"))))
        .replace("__FACES__", safe(face_rules(profile)))
    )
    html = profile["html"]
    # The person's browser cannot reach Clipen's still folder, so the pictures travel inside the page: written
    # into it where the design writes out a still's address, and carried for its code when it builds one.
    pictures = {}
    for key, path in still_files(profile).items():
        if "/" in key:
            # A followed cutout's frames stay out: dozens of them would make the page huge, and the live page
            # shows the design, not the footage.
            continue
        try:
            data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
        except OSError:
            continue
        kind = "webp" if path.endswith(".webp") else "png" if path.endswith(".png") else "jpeg"
        suffix = "png" if kind in ("png", "webp") else "jpg"
        pictures[key] = f"data:image/{kind};base64,{data}"
        html = html.replace(f"{STILL_ORIGIN}{key}.{suffix}", pictures[key])
    # The page is exactly the film's size; anything a design lets spill past an edge must not give the frame a
    # scroll bar, which Windows draws as a white bar over the picture's edge (a Mac's overlay bars stay hidden).
    head = (
        "<style>html,body{overflow:hidden!important}</style><script>"
        + prelude
        + "</script>"
        + _LIVE.replace("__SEEK__", _SEEK.strip())
    )
    # Only a design that still names the stills' address builds one in code; others carry nothing twice.
    if STILL_ORIGIN in html:
        head += _LIVE_STILLS.replace("__ORIGIN__", safe(STILL_ORIGIN)).replace("__STILLS__", safe(pictures))
    doctype = re.match(r"\s*<!doctype[^>]*>", html, re.IGNORECASE)
    page = html[: doctype.end()] + head + html[doctype.end() :] if doctype else "<!doctype html>" + head + html
    return page.replace("https://clipen.local/fonts/", LIVE_FONTS)


def caption_html(text, emphasis):
    """The caption's words for the page, escaped, with its emphasised words marked as <em>."""
    import html

    marked = [False] * len(text)
    for word in emphasis or ():
        start = 0
        while word and (start := text.find(word, start)) >= 0:
            marked[start : start + len(word)] = [True] * len(word)
            start += len(word)
    parts, run = [], ""
    for index, character in enumerate(text):
        if index and marked[index] != marked[index - 1]:
            parts.append(f"<em>{html.escape(run)}</em>" if marked[index - 1] else html.escape(run))
            run = ""
        run += character
    if run:
        parts.append(f"<em>{html.escape(run)}</em>" if marked[-1] else html.escape(run))
    return "".join(parts)


def caption_profile(design, text, emphasis=(), delivery="dialogue"):
    """A caption drawn by its design, as a free design is: the whole page, never moved."""
    if design.get("drawn") is not None:
        from clipen.post import captions as lines

        return lines.page(design, text, emphasis, delivery)
    return {
        "component_id": CUSTOM,
        "html": design["html"],
        "look": design.get("look"),
        "x": 0,
        "y": 0,
        "edits": {"caption": {"html": caption_html(text, emphasis), "delivery": delivery}},
    }


def caption_frame(design, duration, relative):
    """The frame of a caption's page that shows at relative: its own while entering or leaving, else the still one."""
    entry, leave = design.get("entry_frames", 0), design.get("exit_frames", 0)
    if design.get("throughout") or duration <= entry + leave + 1 or relative < entry or relative >= duration - leave:
        return min(max(0, relative), duration - 1)
    return entry


def caption_moments(design, duration):
    """Relative frames where a caption's picture may change: each entering and leaving frame and the still one."""
    return sorted(
        {caption_frame(design, duration, n) for n in range(duration)} | {duration - design.get("exit_frames", 0)}
    )


def draw_caption(draw_, timeline, item, design, profile, relative_frame):
    page = caption_profile(design, item.text, profile.get("emphasis", ()), profile.get("delivery", "dialogue"))
    return draw(draw_, timeline, item, page, caption_frame(design, item.duration_frames, relative_frame or 0))


# What a drawn caption's page showed a viewer, read off the page itself.
SHOWN_FILE = "shown.json"


def _shown_frame(design, duration):
    """The frame a caption rests on, where the line it shows is read."""
    return caption_frame(design, duration, duration // 2)


def caption_shown(timeline, item, design, profile):
    """The text a drawn caption's page showed, or None when it has not been drawn since Clipen started reading it."""
    if design.get("drawn") is not None:
        return item.text
    page = caption_profile(design, item.text, profile.get("emphasis", ()), profile.get("delivery", "dialogue"))
    path = cache_root() / _key(page, timeline, item.duration_frames) / SHOWN_FILE
    try:
        return str(json.loads(path.read_text(encoding="utf-8"))["text"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def draw_captions(timeline, captions, cancel=None, progress=None):
    """Draw every caption's frames ahead, many captions to a Chrome run and a few runs at once.

    captions is a list of (item, design, profile); frames already drawn are kept."""
    from concurrent.futures import ThreadPoolExecutor

    sweep_now_and_then()
    pages = {}
    # Lines set like the film's other words need no browser: they are drawn when they are asked for.
    captions = [one for one in captions if one[1].get("drawn") is None]
    for item, design, profile in captions:
        page = caption_profile(design, item.text, profile.get("emphasis", ()), profile.get("delivery", "dialogue"))
        duration = item.duration_frames
        key = _key(page, timeline, duration)
        folder = cache_root() / key
        _use(folder)
        wanted = {caption_frame(design, duration, n) for n in range(duration)}
        missing = sorted(n for n in wanted if not (folder / f"f{n:05d}.png").is_file())
        # Pages drawn before Clipen read what they show are opened once more, to read it.
        unread = not (folder / SHOWN_FILE).is_file()
        if (missing or unread) and key not in pages:
            folder.mkdir(parents=True, exist_ok=True)
            pages[key] = (
                design,
                {
                    "out": str(folder),
                    "duration": duration,
                    "edits": _edits(page),
                    "faces": face_plan(page),
                    "face_rules": face_rules(page),
                    "frames": missing,
                    "shown_frame": _shown_frame(design, duration),
                },
            )
    designs = {}
    for design, page in pages.values():
        designs.setdefault((design["html"], json.dumps(design.get("look"), sort_keys=True)), (design, []))[1].append(
            page
        )
    jobs = []
    for design, group in designs.values():
        # Starting Chrome costs about as much as a dozen frames, so a run takes at least several captions.
        size = max(MIN_CAPTIONS_PER_RUN, -(-len(group) // CAPTION_RUNS))
        for start in range(0, len(group), size):
            part = group[start : start + size]
            width, height, scale = _page(timeline)
            jobs.append(
                {
                    "html": design["html"],
                    "width": width,
                    "height": height,
                    "scale": scale,
                    "fps": _fps(timeline),
                    "frame_timeout": FRAME_TIMEOUT_SECONDS,
                    "look": page_css(design.get("look")),
                    "pages": part,
                }
            )
    if not jobs:
        return
    done = [0]
    total = sum(len(job["pages"]) for job in jobs)

    def one(job):
        frames = sum(len(page["frames"]) for page in job["pages"])
        _run(
            job,
            timeout=30 + FRAME_TIMEOUT_SECONDS + frames * FRAME_BUDGET_SECONDS + len(job["pages"]) * 2,
            cancel=cancel,
        )
        done[0] += len(job["pages"])
        if progress:
            progress(done[0] / total)

    with ThreadPoolExecutor(min(CAPTION_RUNS, len(jobs))) as pool:
        for future in [pool.submit(one, job) for job in jobs]:
            future.result()


# Captions are independent, so a few Chrome runs draw them side by side.
CAPTION_RUNS = max(1, min(3, (os.cpu_count() or 2) // 2))
MIN_CAPTIONS_PER_RUN = 8
