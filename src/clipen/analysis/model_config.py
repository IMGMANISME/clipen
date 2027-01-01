"""What a downloaded speech model says about itself, read by the workers instead of being written into them.

The next generation of a family may be called something else, listen at another rate or speak other languages. What
Clipen can follow is read from the model's own files; what it cannot is said as Unsupported, so the model in use
stays. Standard library only, and beside the workers, which run on their own runtime's Python."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

# The sound Clipen prepares for every speech model.
SAMPLE_RATE = 16_000
_NAMES = {"zh": "Chinese", "en": "English", "ja": "Japanese"}


# Said to a worker in place of a language: tell from the sound which one is spoken, stretch by stretch.
AUTO = "auto"
# What a stretch in none of Clipen's languages is marked as.
OTHER = "und"
_CODES = {**{name.casefold(): code for code, name in _NAMES.items()}, "cantonese": "zh"}
_ASR_TEXT = "<asr_text>"
_HEADER = re.compile(r"\s*language\s+([A-Za-z]+)")


def language_code(name: str) -> str:
    """Clipen's code for a language as a speech model names it; a stretch in two is its first."""
    return _CODES.get(name.split(",")[0].strip().casefold(), OTHER)


def told_apart(decode, tokens: list[int], probabilities: list[float]) -> tuple[str, float, int]:
    """(the language a model said it hears, how sure it was, how many tokens that took), for a text that begins
    "language Japanese<asr_text>". Nothing heard is ("", 1.0, n); a text without that beginning is (und, 0.0, 0)."""
    for count in range(1, min(len(tokens), 48) + 1):
        head = decode(tokens[:count])
        if _ASR_TEXT not in head:
            continue
        sure = 1.0
        for value in probabilities[:count]:
            sure *= value
        found = _HEADER.match(head)
        if found is None:
            return OTHER, 0.0, count
        if found[1].casefold() == "none":
            return "", 1.0, count
        return language_code(found[1]), sure, count
    return OTHER, 0.0, 0


# Below this a model had other words nearly as likely.
_WEAK = 0.5


def weak_spots(decode, tokens: list[int], probabilities: list[float]) -> list[str]:
    """The words of a text its model hesitated at, as written. A whole line's score hides them: two wrong characters
    in twenty barely move an average."""
    spots, part, likely, weak_before = [], [], 1.0, False
    for token, probability in zip(tokens, probabilities):
        part.append(token)
        likely = min(likely, probability)
        written = decode(part)
        if "\ufffd" in written:
            continue  # One character may be several tokens.
        weak = likely < _WEAK and any(character.isalnum() for character in written)
        if weak and weak_before:
            spots[-1] += written
        elif weak:
            spots.append(written)
        part, likely, weak_before = [], 1.0, weak
    return [spot.strip()[:40] for spot in spots][:12]


class Unsupported(ValueError):
    """This model is not one the worker can run; the message says why."""


@dataclass(frozen=True)
class ModelConfig:
    # The generation as the model names it (qwen3_asr, say); the runtime's modules and classes are found by it.
    model_type: str


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unsupported(f"{path.name} cannot be read") from error
    if not isinstance(value, dict):
        raise Unsupported(f"{path.name} is of another format")
    return value


def _known(languages: object) -> set[str]:
    """Which of Clipen's languages a model lists, by name or by code; empty when its list is written another way."""
    listed = {str(one).casefold() for one in languages} if isinstance(languages, list) else set()
    return {code for code, name in _NAMES.items() if code in listed or name.casefold() in listed}


def read(model: str | Path, languages: tuple[str, ...]) -> ModelConfig:
    """Check that the model can do what Clipen asks: this sound, in these languages."""
    folder = Path(model)
    config = _read(folder / "config.json")
    model_type = config.get("model_type")
    if not isinstance(model_type, str) or not model_type.isidentifier():
        raise Unsupported("config.json does not say what kind of model it is")
    known = _known(config.get("support_languages"))
    if known and (missing := set(languages) - known):
        raise Unsupported(f"the model does not know {', '.join(sorted(missing))}")
    if (folder / "preprocessor_config.json").is_file():
        rate = _read(folder / "preprocessor_config.json").get("sampling_rate", SAMPLE_RATE)
        if rate != SAMPLE_RATE:
            raise Unsupported(f"the model listens at {rate} Hz, and Clipen prepares {SAMPLE_RATE} Hz")
    return ModelConfig(model_type)
