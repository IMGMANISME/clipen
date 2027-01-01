"""The short fixed samples a new model is tried on, beside the one in use, before Clipen changes over to it.

It is a check that the new model works here and has not become plainly worse, not a measure of how good it is: two
short recordings and a drawn picture cannot show that."""

from __future__ import annotations

import json
import tempfile
import threading
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

SAMPLES = Path(__file__).with_name("samples")
# What is said in each recording, in the writing the speech worker gives (Traditional Chinese).
SPOKEN = {
    "zh": "砸自己的腳",
    "en": "ask not what your country can do for you ask what you can do for your country",
}
# How much less of the words a new recognizer may get right than the one in use.
_SLACK = 0.1
# How far a word's edges may lie from where the aligner in use puts them, on average, in seconds.
_EDGE = 0.25
# How much of the two cutouts of the drawn object must be the same.
_OVERLAP = 0.85


class NotAsGood(RuntimeError):
    """The new model did not pass; the message says on what, for the person and the log."""


def _of_the_one_in_use(measure: Callable):
    """What the model in use makes of a sample; None when it cannot do it itself, which is no reason against the new
    one. Being cancelled is not that."""
    try:
        return measure()
    except Exception as error:  # noqa: BLE001 - each job's worker fails with an error of its own.
        if getattr(error, "code", "") in ("cancelled", "user_cancelled"):
            raise
        return None


def _letters(text: str) -> str:
    return "".join(c.casefold() for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c)[0] in "LN")


def likeness(text: str, spoken: str) -> float:
    """How much of what was said is in the text, from 0 to 1."""
    return SequenceMatcher(None, _letters(text), _letters(spoken), autojunk=False).ratio()


def _length(audio: Path) -> tuple[int, int, int, int]:
    with wave.open(str(audio), "rb") as sound:
        return sound.getframerate(), sound.getnchannels(), sound.getsampwidth(), sound.getnframes()


def speech(new: Callable, old: Callable | None, cancel: threading.Event | None = None) -> dict:
    """`new` and `old` make a transcriber (LocalSpeechAdapter). Each hears both recordings; the new one must get about
    as much of the words as the one in use, and most of them in at least one language."""
    from clipen.analysis.audio import PreparedAudio

    def hear(factory) -> dict[str, float]:
        transcriber, found = factory(), {}
        try:
            for language, spoken in SPOKEN.items():
                audio = SAMPLES / f"{language}.wav"
                with tempfile.TemporaryDirectory() as folder:
                    output = Path(folder).resolve() / "heard.json"
                    output.touch(mode=0o600)
                    result = transcriber.transcribe(
                        PreparedAudio(audio, *_length(audio)), output, language=language, cancel=cancel
                    )
                found[language] = round(likeness(result.text, spoken), 3)
        finally:
            transcriber.close()
        return found

    after = hear(new)
    before = {} if old is None else _of_the_one_in_use(lambda: hear(old)) or {}
    for language, share in after.items():
        if share < before.get(language, 0) - _SLACK:
            raise NotAsGood(f"{language}: {share:.0%} of the words, {before[language]:.0%} with the one in use")
    if max(after.values()) < 0.6:
        raise NotAsGood(f"it recognised at most {max(after.values()):.0%} of the words")
    return {"new": after, "in_use": before}


def alignment(new: Callable, old: Callable | None) -> dict:
    """`new` and `old` give the raw words of (audio, text, language) as their worker writes them, and the grid their
    times are on. The new one must time every word, about where the one in use does."""
    from clipen.editing.alignment import validate_alignment

    off = {}
    for language, spoken in SPOKEN.items():
        audio = SAMPLES / f"{language}.wav"
        rate, _, _, frames = _length(audio)

        def edges(align) -> list[tuple[float, float]]:
            """When each letter starts and ends: words may be grouped otherwise, letters stay the same."""
            raw, grid = align(audio, spoken, language)
            letters = []
            for word in validate_alignment(raw, spoken, frames / rate, grid):
                letters += [(word["start_seconds"], word["end_seconds"])] * len(_letters(word["text"]))
            return letters

        after = edges(new)
        before = None if old is None else _of_the_one_in_use(lambda: edges(old))
        if before is None:
            continue
        distance = sum(abs(a - c) + abs(b - d) for (a, b), (c, d) in zip(after, before)) / (2 * max(1, len(before)))
        off[language] = round(distance, 3)
        if len(after) != len(before) or distance > _EDGE:
            raise NotAsGood(f"{language}: the words lie {distance:.2f} s from where the one in use puts them")
    return {"seconds_apart": off}


def picture(path: Path) -> tuple[float, float, float, float]:
    """Draw the picture to cut from: a figure in front of a plain wall. Returns the box around the figure."""
    from PIL import Image, ImageDraw

    width, height = 640, 480
    drawn = Image.new("RGB", (width, height), (176, 190, 200))
    pen = ImageDraw.Draw(drawn)
    pen.rectangle((0, 360, width, height), fill=(120, 104, 90))
    pen.ellipse((270, 90, 370, 200), fill=(224, 172, 140))
    pen.rounded_rectangle((235, 190, 405, 420), radius=40, fill=(178, 34, 40))
    drawn.save(path)
    return 0.34, 0.16, 0.66, 0.9


def cutout(new: Callable, old: Callable | None) -> dict:
    """`new` and `old` cut (picture, box, output). The new one must find the figure, and about the same of it."""
    import numpy as np
    from PIL import Image

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        box = picture(root / "scene.png")

        def mask(name: str, cut) -> np.ndarray:
            cut(root / "scene.png", box, root / f"{name}.png")
            with Image.open(root / f"{name}.png") as made:
                return np.asarray(made.convert("RGBA"))[..., 3] > 127

        after = mask("new", new)
        inside = after[200:400, 250:390].mean()
        if inside < 0.9 or after[:, :150].mean() > 0.05:
            raise NotAsGood(f"it took {inside:.0%} of the drawn figure")
        before = None if old is None else _of_the_one_in_use(lambda: mask("old", old))
        if before is None:
            return {"same": None}
        same = float((after & before).sum() / max(1, (after | before).sum()))
        if same < _OVERLAP:
            raise NotAsGood(f"{same:.0%} of the cutout is the same as with the one in use")
        return {"same": round(same, 3)}


def written(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)
