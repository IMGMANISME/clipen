"""Offline word alignment on Windows: the Qwen aligners on PyTorch, in the speech recognizer's runtime.

Run by the speech runtime's own Python with one request file (model folder, 16 kHz mono WAV, text, language,
device, output). It writes the words with their start and end in seconds, as the Mac's MLX worker does.
Beside qwen_torch.py, which loads the model the way the speech worker does.
"""

import importlib
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

# What each of Clipen's languages is called by the aligner. Japanese needs nagisa, a word splitter the speech
# runtime does not carry; Clipen installs it beside the aligner and names that folder as word_packages.
_LANGUAGES = {"zh": "Chinese", "en": "English", "ja": "Japanese"}


def _text_processor(model_type: str):
    """qwen-asr's text side of the aligner (word splitting and timestamp repair), without the modules it
    imports for Japanese (nagisa) and for decoding audio (librosa), which this worker does not use."""
    import pkgutil

    import model_config
    import qwen_torch

    # Transformers first: it checks at import which packages are installed, and a stand-in without a
    # module spec makes that check fail (ValueError: librosa.__spec__ is None).
    qwen_torch._transformers_backend(model_type)
    for name in ("nagisa", "librosa"):
        if importlib.util.find_spec(name) is None:
            sys.modules.setdefault(name, types.ModuleType(name))
    from qwen_asr import inference

    # Each generation has its own module (qwen3_forced_aligner beside qwen3_asr): the one of this model's.
    family = model_type.split("_")[0]
    for module in pkgutil.iter_modules(inference.__path__):
        if module.name.startswith(family) and module.name.endswith("forced_aligner"):
            aligner = importlib.import_module(f"qwen_asr.inference.{module.name}")
            for name in dir(aligner):
                if name.endswith("ForceAlignProcessor"):
                    return getattr(aligner, name)()
    raise model_config.Unsupported(f"the installed qwen-asr does not align with {model_type}")


def align(request: dict) -> list[dict]:
    import model_config
    import numpy as np
    import qwen_torch
    import soundfile
    import torch

    language = _LANGUAGES.get(request["language"])
    if language is None:
        raise SystemExit(f"alignment_language_unsupported: {request['language']}")
    if language == "Japanese":
        packages = request.get("word_packages")
        if not packages or not Path(packages, "nagisa").is_dir():
            raise SystemExit("alignment_language_unsupported: ja needs nagisa (word_packages)")
        sys.path.insert(0, str(packages))
    audio, rate = soundfile.read(request["audio"], dtype="float32", always_2d=True)
    if rate != 16_000 or audio.shape[1] != 1:
        raise SystemExit("alignment audio must be 16 kHz mono")
    audio = np.ascontiguousarray(audio[:, 0])
    try:
        model_type = model_config.read(request["model"], (request["language"],)).model_type
        processor = _text_processor(model_type)
        runtime = qwen_torch.load(request["model"], request["device"], model_type)
    except model_config.Unsupported as error:
        raise SystemExit(f"alignment_model_unsupported: {error}") from error
    words, prompt = processor.encode_timestamp(request["text"], language)
    inputs = runtime.processor(text=[prompt], audio=[audio], return_tensors="pt", padding=True)
    inputs = inputs.to(runtime.device).to(runtime.dtype)
    with torch.inference_mode():
        predicted = runtime.model.thinker(**inputs).logits.argmax(dim=-1)[0]
    config = runtime.model.config
    marks = predicted[inputs["input_ids"][0] == int(config.timestamp_token_id)]
    milliseconds = (marks * float(config.timestamp_segment_time)).to("cpu").numpy()
    return [
        {
            "text": item["text"],
            "start": round(item["start_time"] / 1000.0, 3),
            "end": round(item["end_time"] / 1000.0, 3),
        }
        for item in processor.parse_timestamp(words, milliseconds)
    ]


def main() -> None:
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    words = align(request)
    Path(request["output"]).write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
