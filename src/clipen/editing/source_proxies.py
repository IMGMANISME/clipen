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

from clipen.media.handles import ffmpeg_input, passed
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

    A Mac uses its media engine, and Windows its graphics card's encoder (NVENC, Quick Sync or AMF, the
    first that works); both fall back to a fast software encode where there is none (some Intel Macs,
    virtual machines, a computer whose card has no encoder).
    """
    if (platform or sys.platform) == "darwin":
        return [(["-hwaccel", "videotoolbox"], ["-c:v", "h264_videotoolbox", "-b:v", "1500k"]), _SOFTWARE]
    if (platform or sys.platform) == "win32":
        from clipen.rendering.hardware import encode_flags

        accelerated = encode_flags("1500k")
        if accelerated:
            return [([], accelerated), _SOFTWARE]
    return [_SOFTWARE]


def _build(projects, media, project_id, source, cancel, sound=None):
    """Make one stand-in; with sound, the same read of the original also writes its recording there."""
    from .production_media import atomic_json

    base = _folder(projects, project_id) / _name(source["version_id"], source["stream_index"])
    partial = base.with_name(base.name + ".part.mp4")
    heard = sound.with_name(sound.name + ".part.wav") if sound is not None else None
    choices = _codecs()
    for number, (decode, encode) in enumerate(choices, 1):
        try:
            _encode(media, project_id, source, partial, decode, encode, cancel, heard)
            width = _width(partial, cancel)
            break
        except ProjectError as error:
            partial.unlink(missing_ok=True)
            if heard is not None:
                heard.unlink(missing_ok=True)
            if error.code != "finishing_render_failed" or number == len(choices):
                raise
        except BaseException:
            partial.unlink(missing_ok=True)
            if heard is not None:
                heard.unlink(missing_ok=True)
            raise
    os.replace(partial, base.with_suffix(".mp4"))
    if heard is not None and heard.is_file():
        os.replace(heard, sound)
    base_time = source["time_base"]
    atomic_json(
        base.with_suffix(".json"),
        {"width": width, "start_seconds": int(source["start_pts"]) * base_time["num"] / base_time["den"]},
    )


def _encode(media, project_id, source, partial, decode, encode, cancel, sound=None):
    from clipen.finishing.audio import run_process

    from .source_cards import wav_output

    opened = media.open(project_id, source["version_id"])
    # Reading a large original is the slow part; its sound for the source card comes from the same read.
    heard = wav_output(opened.audio_stream_indices[0], sound) if sound and opened.audio_stream_indices else []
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
                ffmpeg_input(opened.descriptor),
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
                *heard,
            ],
            cancel,
            pass_fds=passed((opened.descriptor,)),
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
    """Makes the missing stand-ins and source cards of a project's checked footage, one project at a time.

    Each source's card follows its stand-in; speech is recognised on a second thread meanwhile, so the
    media engine and the speech model work at the same time.
    """

    def __init__(self, projects, media, speech=None):
        self.projects = projects
        self.media = media
        # () -> (recogniser factory, model facts) or None while local speech recognition is not installed.
        self.speech = speech
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._waiting: list[str] = []
        self._languages: dict[str, str] = {}
        self._worker = None

    def request(self, project_id, language=None):
        """Make whatever this project still lacks; already-made stand-ins and cards are kept."""
        from clipen.i18n import current

        with self._lock:
            if self._cancel.is_set():
                return
            self._languages[project_id] = "en" if (language or current()).startswith("en") else "zh"
            if project_id in self._waiting:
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
                language = self._languages.get(project_id, "zh")
            try:
                self.prepare(project_id, language)
            except Exception:
                # Only a speed-up: looking at the footage still works from the originals.
                pass
            finally:
                with self._lock:
                    self._waiting.remove(project_id)

    def prepare(self, project_id, language="zh"):
        from . import source_cards
        from .production_media import source_rows

        sources = [row for row in source_rows(self.projects, project_id) if row["kind"] == "video"]
        folder = _folder(self.projects, project_id)
        cards = source_cards.folder(self.projects, project_id)
        if folder.is_symlink() or cards.is_symlink():
            return
        folder.mkdir(mode=0o700, exist_ok=True)
        cards.mkdir(mode=0o700, exist_ok=True)
        wanted = {_name(s["version_id"], s["stream_index"]) for s in sources}
        for path in [*folder.iterdir(), *cards.iterdir()]:
            # Footage that left the project, or a copy cut short when Clipen stopped.
            stem = path.name.split(".", 1)[0]
            if stem not in wanted or ".part." in path.name or path.name.count(".wav.") or path.is_symlink():
                path.unlink(missing_ok=True)

        def card_missing(source):
            return (
                source_cards.read_card(self.projects, project_id, source["version_id"], source["stream_index"]) is None
            )

        def one(source):
            if self._cancel.is_set():
                return
            base = cards / _name(source["version_id"], source["stream_index"])
            wav = base.with_suffix(".wav")
            try:
                if proxy_for(self.projects, project_id, source["version_id"], source["stream_index"]) is None:
                    _build(self.projects, self.media, project_id, source, self._cancel, wav)
                if card_missing(source):
                    if not wav.is_file() and not source_cards.extract_wav(
                        self.media, project_id, source["version_id"], wav, self._cancel
                    ):
                        wav = None
                    proxy = proxy_for(self.projects, project_id, source["version_id"], source["stream_index"])
                    if proxy is None:
                        return
                    source_cards.build_card(proxy[0], source["duration_seconds"], wav, base, self._cancel)
            except ProjectError:
                # A stream the media engine cannot read keeps being read from the original.
                pass
            finally:
                carded.add(_name(source["version_id"], source["stream_index"]))

        carded = {_name(s["version_id"], s["stream_index"]) for s in sources if not card_missing(s)}
        listening = threading.Thread(
            target=self._listen, args=(project_id, sources, language, carded), name="clipen-source-speech", daemon=True
        )
        listening.start()
        try:
            with ThreadPoolExecutor(max_workers=_PARALLEL) as pool:
                list(pool.map(one, [s for s in sources if _name(s["version_id"], s["stream_index"]) not in carded]))
        finally:
            carded.add(None)  # the cards are done; speech may go on to the sources that had none
            listening.join()

    def _listen(self, project_id, sources, language, carded):
        """Recognise each source's speech once its card is made, in footage order."""
        from . import source_cards

        binding = self.speech() if self.speech is not None else None
        cards = source_cards.folder(self.projects, project_id)
        try:
            # Gives the speech model over to the AI between pieces of audio whenever the AI waits for it.
            adapter = binding[0](background=True) if binding is not None else None
        except Exception:
            adapter = None
        try:
            for source in sources:
                key = _name(source["version_id"], source["stream_index"])
                while key not in carded and None not in carded and not self._cancel.is_set():
                    self._cancel.wait(0.5)
                if self._cancel.is_set():
                    return
                wav = (cards / key).with_suffix(".wav")
                if adapter is None:
                    wav.unlink(missing_ok=True)
                    continue
                if (
                    source_cards.read_speech(
                        self.projects, project_id, source["version_id"], source["stream_index"], language
                    )
                    is not None
                ):
                    wav.unlink(missing_ok=True)
                    continue
                try:
                    if wav.is_file() or source_cards.extract_wav(
                        self.media, project_id, source["version_id"], wav, self._cancel
                    ):
                        source_cards.transcribe(adapter, wav, cards / key, language, self._cancel)
                    else:
                        # No sound track: nobody speaks.
                        from .production_media import atomic_json

                        atomic_json((cards / key).with_name(key + f".speech-{language}.json"), {"segments": []})
                except Exception:
                    # Speech stays unread for this source; the AI can still transcribe the range itself.
                    if self._cancel.is_set():
                        return
                finally:
                    wav.unlink(missing_ok=True)
        finally:
            if adapter is not None:
                adapter.close()
