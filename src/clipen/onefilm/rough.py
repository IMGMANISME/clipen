"""The film as far as it is, to be played while it is still being made: the bare footage of its shots, small and quickly there;
or every shot that is made already, just as it will be in the finished film, and the bare footage of the others."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clipen import errorlog

from .footage import Shelf, ffmpeg, opened, quick
from .making import COLOURS, PIECE

SHORT = 540
SMALL = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-video_track_timescale", "90000"]


def rough(maker, film, target, made=()):
    """made: the file of each shot that is there, or None; without any the film is a small one."""
    with tempfile.TemporaryDirectory(prefix=".rough-", dir=maker.folder) as work:
        maker.joined(bare(maker, film, made, any(made)), maker.sound(film, Path(work) / "sound.wav"), target)


def bare(maker, film, made=(), whole=True):
    """The picture of every shot: the file that is there, or else its bare footage. whole: at the film's own size."""
    share = 1 if whole else SHORT / min(film.width, film.height)
    size = tuple(round(v * share / 2) * 2 for v in (film.width, film.height))
    starts = [round(s.at * film.fps) for s in film.shots] + [round(film.seconds * film.fps)]
    fit = f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase:flags=bilinear,crop={size[0]}:{size[1]},setsar=1"
    # What is joined without being encoded again has to be encoded alike.
    code = [*(PIECE if whole else SMALL), "-pix_fmt", "yuv420p", *COLOURS, "-an"]
    kept = maker.folder / "bare"
    kept.mkdir(exist_ok=True)
    shelf = Shelf(maker.folder, maker.clips, size, maker.cancel)

    def one(n):
        shot, frames = film.shots[n], starts[n + 1] - starts[n]
        if n < len(made) and made[n] is not None:
            return made[n]
        said = {k: str(shot.said.get(k)) for k in ("clip", "from", "speed", "colour")}
        path = kept / f"{hashlib.sha256(json.dumps([said, frames, size, code], sort_keys=True).encode()).hexdigest()[:24]}.mp4"
        if path.is_file():
            return path
        if used := maker._used(shot):
            from clipen.rendering import hdr

            source, start, long = used
            small = source.standin()
            if source.still:
                long = shot.seconds
                photo = shelf.whole(source, width=min(source.width, round(max(size[0], size[1] * source.width / source.height))), look=not whole)
                shelf.need(photo, [0])
                before, filters = ["-loop", "1", "-framerate", f"{film.fps:g}", "-t", f"{long + 0.2:.4f}", "-i", str(photo.path(0))], ""
                fit_ = fit.replace("scale=", "scale=in_color_matrix=bt601:in_range=full:out_color_matrix=bt709:out_range=limited:", 1)
            else:
                before, filters = opened(small or source.path, start, long + 0.2)
                fit_ = fit
            filters += f"setpts=PTS*{shot.seconds / max(long, 1e-3):.5f},fps={film.fps:g}:start_time=0,{fit_}"
            filters += "" if small else hdr.to_sdr(source.transfer, full_range=source.full_range)
        else:
            before, filters = ["-f", "lavfi", "-i", f"color=c=0x{shot.said['colour'].lstrip('#')[:6]}:s={size[0]}x{size[1]}:r={film.fps:g}"], "null"
        # A clip that ends a little early holds its last picture.
        filters += f",tpad=stop_mode=clone:stop_duration={frames / film.fps:.3f}"
        part = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.part.mp4")
        for fast in dict.fromkeys((quick() if used and not used[0].still else (), ())):
            command = [ffmpeg(), "-v", "error", "-nostdin", "-y", *fast, *before, "-vf", filters, "-frames:v", str(frames), *code, str(part)]
            done = subprocess.run(command, capture_output=True, timeout=300)
            if not done.returncode and part.is_file():
                part.replace(path)
                return path
        # Footage that cannot be read just now: the others are shown, and this one is dark as long as it lasts.
        errorlog.note(f"the footage of {shot.name} could not be shown", None, done.stderr.decode(errors="replace")[-300:])
        dark = ["-f", "lavfi", "-i", f"color=c=black:s={size[0]}x{size[1]}:r={film.fps:g}", "-frames:v", str(frames), *code, str(part)]
        done = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-y", *dark], capture_output=True, timeout=300)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-300:])
        part.replace(path := path.with_suffix(".dark.mp4"))
        return path

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, range(len(film.shots))))
