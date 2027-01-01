"""The Qwen speech recognizers on PyTorch, for the speech worker on Windows: on an NVIDIA graphics card, or on the processor.

Loaded by qwen_worker.py only when it runs with --backend torch; it gives the worker the same two things the
Mac's MLX runtime gives it: a loaded model, and one window's text with the probability of each token.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import sys
import types
from dataclasses import dataclass

from model_config import Unsupported, told_apart, weak_spots

# What qwen-asr asks the model to say when the language is given: the text alone.
_ASR_TEXT = "<asr_text>"


@dataclass
class TorchRuntime:
    model: object
    processor: object
    device: str
    dtype: object
    eos: frozenset[int]


# The tokens a text ends with, by name, for a model whose generation settings leave them out.
_ENDS = ("<|im_end|>", "<|endoftext|>")


def _generation(backend, model_type: str):
    """The configuration, model and processor classes of one generation, found by what the model calls itself, so
    the next generation needs no change here once the installed qwen-asr has it."""
    for name in dir(backend):
        config = getattr(backend, name)
        if name.endswith("Config") and getattr(config, "model_type", None) == model_type:
            stem = name.removesuffix("Config")
            model = getattr(backend, f"{stem}ForConditionalGeneration", None)
            processor = getattr(backend, f"{stem}Processor", None)
            if model is not None and processor is not None:
                return config, model, processor
    raise Unsupported(f"the installed qwen-asr does not run {model_type}")


def _transformers_backend(model_type: str):
    """qwen-asr's model classes for this generation, without the package's own __init__, which imports librosa and
    its scientific stack for features the worker does not use."""
    if "qwen_asr" not in sys.modules:
        spec = importlib.util.find_spec("qwen_asr")
        if spec is None or not spec.submodule_search_locations:
            raise ImportError("qwen_asr")
        package = types.ModuleType("qwen_asr")
        package.__path__ = list(spec.submodule_search_locations)
        package.__spec__ = spec
        sys.modules["qwen_asr"] = package
    from qwen_asr.core import transformers_backend
    from transformers import AutoConfig, AutoModel, AutoProcessor

    config, model, processor = _generation(transformers_backend, model_type)
    try:
        AutoConfig.register(model_type, config)
        AutoModel.register(config, model)
        AutoProcessor.register(config, processor)
    except ValueError:
        pass  # Registered already in this process.
    return AutoModel, AutoProcessor


def load(model_path: str, device: str, model_type: str) -> TorchRuntime:
    import torch

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("cuda unavailable")
    auto_model, auto_processor = _transformers_backend(model_type)
    # bfloat16 on the graphics card; full precision on the processor, where bfloat16 ran slower on AVX2 machines.
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = auto_model.from_pretrained(model_path, dtype=dtype, local_files_only=True)
    model = model.to(device).eval()
    processor = auto_processor.from_pretrained(model_path, fix_mistral_regex=True, local_files_only=True)
    eos = getattr(model.generation_config, "eos_token_id", None) or [
        processor.tokenizer.convert_tokens_to_ids(name) for name in _ENDS
    ]
    eos = frozenset(eos if isinstance(eos, (list, tuple)) else [eos])
    return TorchRuntime(model, processor, device, dtype, eos)


def transcribe(
    runtime: TorchRuntime, audio, language: str | None, max_new_tokens: int, context: str = ""
) -> tuple[str, list[float], bool, str | None, float, list[str]]:
    """One window's text, each token's probability, whether the model ended the text itself, and, when it was asked to
    tell the language from the sound (None), which one it heard and how sure it was; last, the words it hesitated at.
    context: names and words likely to be said, which the model reads before it listens."""
    import torch

    messages = [{"role": "system", "content": context}, {"role": "user", "content": [{"type": "audio", "audio": ""}]}]
    prompt = runtime.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
    if language is not None:
        prompt += f"language {language}{_ASR_TEXT}"
    inputs = runtime.processor(text=[prompt], audio=[audio], return_tensors="pt", padding=True)
    inputs = inputs.to(runtime.device).to(runtime.dtype)
    with torch.inference_mode():
        # The model's own generate already asks for a dictionary; the raw logits give each token's probability
        # as the Mac reads it, before any sampling adjustments.
        out = runtime.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, output_logits=True)
    produced = out.sequences[0, inputs["input_ids"].shape[1] :].tolist()
    logits = out.logits or ()
    tokens: list[int] = []
    probabilities: list[float] = []
    ended = False
    for index, token in enumerate(produced):
        if token in runtime.eos:
            ended = True
            break
        if index < len(logits):
            step = logits[index][0].float()
            probabilities.append(float(torch.softmax(step, dim=-1)[token]))
        tokens.append(token)
    heard, sure = None, 1.0
    if language is None:

        def written(part):
            return runtime.processor.batch_decode([part], skip_special_tokens=False)[0]

        heard, sure, said = told_apart(written, tokens, probabilities)
        tokens, probabilities = tokens[said:], probabilities[said:]
    text = runtime.processor.batch_decode([tokens], skip_special_tokens=True, clean_up_tokenization_spaces=False)[0]
    if runtime.device == "cuda":
        torch.cuda.empty_cache()
    weak = weak_spots(
        lambda part: runtime.processor.batch_decode([part], skip_special_tokens=True)[0], tokens, probabilities
    )
    return text.strip(), probabilities, ended, heard, sure, weak


def version(device: str) -> str:
    """The runtime as the worker reports it, once the device it runs on is known to work."""
    import torch

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("cuda unavailable")
    parts = (
        f"torch-{importlib.metadata.version('torch')}-{device}",
        f"transformers-{importlib.metadata.version('transformers')}",
        f"qwen-asr-{importlib.metadata.version('qwen-asr')}",
    )
    return "+".join(parts)[:80]
