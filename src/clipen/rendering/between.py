"""The frames a slowed shot has not got.

Most phone footage has 30 frames a second. Played at 0.7 in a 30 fps film, seven frames have to fill ten: three of them
are shown twice, and the picture stops and goes. Here the frames in between are worked out from how everything moved
between the two on either side, so slow motion runs evenly. Where that cannot be told, the nearest frame is shown.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import replace

from clipen.media.handles import ffmpeg_input, passed

from . import pace

# Movement is found on pictures this wide; the frames themselves are drawn at up to this size, or the film's.
_LOOK, _MOST = 640, 1920
# So close to a frame of the footage, that frame is shown.
_NEAR = 0.06
# More of the picture than this moving in a way that cannot be told: no frame is made up.
_UNCLEAR = 0.3


def wanted(item, footage_rate, film_rate) -> bool:
    """Whether the shot is slowed so far that frames of its footage would be shown twice."""
    curve = pace.points(item)
    return bool(curve and footage_rate) and float(footage_rate) * pace.slowest(curve) < float(film_rate) * 0.95


def plain(item):
    """The shot as it plays once its frames are timed."""
    return replace(item, effects=tuple(e for e in item.effects if e.effect_id != pace.EFFECT))


def _planes(stream):
    """The frames of an uncompressed 4:4:4 film coming in, each as three planes, and its size first."""
    import numpy as np

    header = stream.readline().split()
    if not header or header[0] != b"YUV4MPEG2":
        return
    width, height = (next(int(p[1:]) for p in header if p[:1] == name) for name in (b"W", b"H"))
    yield width, height
    while stream.readline().startswith(b"FRAME"):
        data = stream.read(width * height * 3)
        if len(data) < width * height * 3:
            return
        yield np.frombuffer(data, np.uint8).reshape(3, height, width)


class Between:
    """Two neighbouring frames, and any moment between them."""

    def __init__(self, before, after):
        import cv2
        import numpy as np

        self.before, self.after = before, after
        height, width = before.shape[1:]
        look = (min(_LOOK, width), max(2, round(height * min(_LOOK, width) / width)))
        small = [cv2.resize(p[0], look, interpolation=cv2.INTER_AREA) for p in (before, after)]
        finder = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        there, back = finder.calc(small[0], small[1], None), finder.calc(small[1], small[0], None)
        # What goes there and does not come back to where it was has not been understood.
        x, y = np.meshgrid(np.arange(look[0], dtype=np.float32), np.arange(look[1], dtype=np.float32))
        returned = there + cv2.remap(
            back, x + there[..., 0], y + there[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        off = np.linalg.norm(returned, axis=2) > np.maximum(1.5, 0.1 * np.linalg.norm(there, axis=2))
        self.clear = float(off.mean()) <= _UNCLEAR
        if self.clear:
            full = lambda flow: cv2.resize(flow, (width, height)) * np.float32([width / look[0], height / look[1]])
            self.there, self.back = full(there).astype(np.float32), full(back).astype(np.float32)
            self.x, self.y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))

    def at(self, part):
        import cv2
        import numpy as np

        if part <= _NEAR or part >= 1 - _NEAR or not self.clear:
            return self.before if part < 0.5 else self.after

        def moved(planes, flow, share):
            across, down = self.x - share * flow[..., 0], self.y - share * flow[..., 1]
            picture = cv2.merge(list(planes))
            return cv2.remap(picture, across, down, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

        first, second = moved(self.before, self.there, part), moved(self.after, self.back, 1 - part)
        return np.moveaxis(cv2.addWeighted(first, 1 - part, second, part, 0), 2, 0)


def make(renderer, project_id, item, timeline, footage_rate, stream_of, target, cancel):
    """Writes the shot's footage to target at its own pace, one frame for every frame of the film."""
    from clipen.projects import ProjectError

    from . import hdr

    rate, curve = timeline.frame_rate, pace.points(item)
    seconds = item.duration_frames * rate.denominator / rate.numerator
    source = renderer._open(project_id, item)
    try:
        stream = stream_of(source)
        most = max(_MOST, timeline.width, timeline.height)
        fit = f"scale='if(gte(iw,ih),min(iw,{most}),-2)':'if(gte(iw,ih),-2,min(ih,{most}))'"
        filters = f"setpts=PTS-STARTPTS,fps={footage_rate}:round=near,{fit}{hdr.of(source, stream)},format=yuv444p"
        reading = [renderer.executable, "-v", "error", "-nostdin", *renderer._range(item)]
        reading += ["-i", ffmpeg_input(source.descriptor), "-map", f"0:{stream}", "-vf", filters]
        reading += ["-f", "yuv4mpegpipe", "-"]
        writing = [renderer.executable, "-v", "error", "-y", "-f", "yuv4mpegpipe", "-i", "-", "-an", "-c:v", "libx264"]
        writing += ["-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p", str(target)]
        with tempfile.TemporaryFile() as errors:
            reader = subprocess.Popen(
                reading,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                pass_fds=passed((source.descriptor,)),
            )
            writer = None
            try:
                frames = _planes(reader.stdout)
                size = next(frames, None)
                before = next(frames, None)
                if size is None or before is None:
                    raise ProjectError("shot_frames_missing", "這顆慢動作鏡頭的毛片讀不出來。", status_code=409)
                writer = subprocess.Popen(writing, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
                writer.stdin.write(
                    f"YUV4MPEG2 W{size[0]} H{size[1]} F{rate.numerator}:{rate.denominator} Ip A1:1 C444\n".encode()
                )
                k, after, pair = 0, next(frames, None), None
                for n in range(item.duration_frames):
                    if cancel.is_set():
                        raise ProjectError("user_cancelled", "已取消製作。", status_code=409)
                    at = pace.footage_seconds(curve, seconds, n * rate.denominator / rate.numerator) * float(
                        footage_rate
                    )
                    while after is not None and at >= k + 1:
                        before, after, pair, k = after, next(frames, None), None, k + 1
                    if after is None:
                        shown = before
                    else:
                        pair = pair or Between(before, after)
                        shown = pair.at(at - k)
                    writer.stdin.write(b"FRAME\n" + shown.tobytes())
                writer.stdin.close()
                if writer.wait(timeout=300):
                    raise ProjectError("finishing_render_failed", "慢動作的畫面做不出來。", status_code=409)
            finally:
                for process in (reader, writer):
                    if process is not None and process.poll() is None:
                        process.kill()
                    if process is not None:
                        process.wait()
                reader.stdout.close()
                if writer is not None and not writer.stdin.closed:
                    try:
                        writer.stdin.close()
                    except OSError:
                        pass
    finally:
        source.close()
    return target
