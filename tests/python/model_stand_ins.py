"""Stand-in models for tests of changing one: made-up weights, and just enough of each runtime's packages for
Clipen's real workers to run them in their own process, as they run the real ones."""

import hashlib
import io
import json
import sys
import threading
import venv
from dataclasses import replace
from pathlib import Path
from unittest import mock
from urllib.error import URLError

from clipen import places
from clipen.local_models.catalog import Release, newest

_MLX = """
import numpy as np
float32, int32, array = np.float32, np.int32, np.array
argmax = np.argmax
def eval(*_): pass
def set_cache_limit(_): pass
def clear_cache(): pass
def softmax(x, axis=-1):
    e = np.exp(x - x.max(axis=axis, keepdims=True))
    return e / e.sum(axis=axis, keepdims=True)
"""
# A recognizer whose "weights" say what it hears; each generation has its own module, as mlx-speech lays them out.
_ASR = """
import json
from pathlib import Path
from types import SimpleNamespace as Some
import numpy as np
KNOWN = {known}
def load(folder):
    kind = json.loads((Path(folder) / "config.json").read_text())["model_type"]
    if kind not in KNOWN:
        raise ValueError(f"Unknown ASR model_type {{kind}}")
    hears = json.loads((Path(folder) / "model.safetensors").read_text(encoding="utf-8"))["hears"]
    letters = sorted(set("".join(hears.values())))
    end = len(letters)
    state = Some(left=[])
    def ahead():
        token = letters.index(state.left.pop(0)) if state.left else end
        logits = np.full((1, 1, end + 1), -20.0, np.float32)
        logits[0, 0, token] = 20.0
        return Some(logits=logits, past_key_values="cache")
    def prompt(context, audio_length, language):
        # Asked for no language, a real one says first which it hears.
        state.left = list(hears[language or "told"])
        return Some(input_ids=[1], language=language)
    features = lambda audio, sample_rate: Some(
        audio_lengths=np.array([len(audio)]), input_features=[0], feature_attention_mask=[1])
    model = Some(
        get_audio_features=lambda *_, **__: 0, embed_input_ids=lambda _: 0,
        prefill=lambda **_: ahead(), decode_step=lambda **_: ahead())
    tokenizer = Some(decode=lambda tokens, skip_special_tokens=False: "".join(letters[t] for t in tokens))
    return Some(_runtime=Some(
        processor=Some(feature_extractor=features, build_prompt=prompt, tokenizer=tokenizer),
        model=model, config=Some(audio_token_id=0), eos_token_ids=(end,)))
"""
_STEPS = """
def _first_token_id(token): return int(token.reshape(-1)[0])
def parse_asr_output(raw, user_language): return user_language, raw
def replace_audio_embeddings(*_, **__): return 0
"""
_ALIGNER = """
import json
from pathlib import Path
from types import SimpleNamespace as Some
def load(folder):
    late = json.loads((Path(folder) / "model.safetensors").read_text())["late"]
    def generate(audio, text, language):
        words = text.split() if " " in text else list(text)
        step = 0.08 if language == "Chinese" else 0.4
        return [Some(text=w, start_time=late + n * step, end_time=late + (n + 1) * step) for n, w in enumerate(words)]
    return Some(generate=generate)
"""
_CORE_ML = """
import json
from pathlib import Path
from types import SimpleNamespace as Some
import numpy as np
from PIL import Image
class ComputeUnit: CPU_AND_GPU = 1
class MLModel:
    def __init__(self, path, compute_units):
        self.path = path
        self.size = json.loads((Path(path) / "Data/weight.bin").read_text())["size"]
    def get_spec(self):
        image = Some(type=Some(imageType=Some(width=self.size)))
        return Some(description=Some(input=[image]))
    def predict(self, given):
        if "ImageEncoder" in self.path:
            assert given["image"].size == (self.size, self.size), given["image"].size
            small = np.asarray(given["image"].resize((256, 256), Image.BILINEAR), np.float32)
            return {"image_embedding": small, "feats_s0": 0, "feats_s1": 0}
        if "PromptEncoder" in self.path:
            assert given["points"].max() <= self.size
            return {"sparse_embeddings": 0, "dense_embeddings": 0}
        picture = given["image_embedding"]
        figure = picture[..., 0] - picture[..., 2] > 40
        if self.size == 777:  # A model that takes the wall for the figure.
            figure = ~figure
        return {"scores": np.array([[0.9, 0.5, 0.4]]), "low_res_masks": np.where(figure, 6.0, -6.0)[None, None].repeat(3, 1)}
models = Some(MLModel=MLModel)
"""


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def runtime(destination: Path, known: tuple[str, ...]) -> None:
    """A real virtual environment holding the stand-in packages, with this Python's numpy and Pillow within reach."""
    venv.EnvBuilder(with_pip=False, symlinks=False).create(destination)
    site = next(iter(places.venv_site_packages(destination)))
    import numpy

    (site / "host.pth").write_text(str(Path(numpy.__file__).parents[1]) + "\n", encoding="utf-8")
    write(
        site,
        {
            "mlx/__init__.py": "",
            "mlx/core.py": _MLX,
            "opencc.py": "class OpenCC:\n    def __init__(self, _): pass\n    def convert(self, t): return t.replace('脚', '腳')\n",
            "mlx_speech/__init__.py": "from . import asr\n",
            "mlx_speech/asr.py": _ASR.format(known=known),
            "mlx_speech/generation/__init__.py": "",
            **{f"mlx_speech/generation/{kind}.py": _STEPS for kind in known},
            "mlx_audio/__init__.py": "",
            "mlx_audio/stt.py": _ALIGNER,
            "coremltools.py": _CORE_ML,
        },
    )


GOOD = {
    "Chinese": "砸自己的脚",
    "English": "Ask not what your country can do for you. Ask what you can do for your country.",
}


def _entry(job: str, identifier: str, contents: dict[str, str], **changes) -> tuple[Release, dict[str, bytes]]:
    held = {name: text.encode("utf-8") for name, text in contents.items()}
    files = tuple((name, len(body), hashlib.sha256(body).hexdigest()) for name, body in held.items())
    revision = hashlib.sha1(identifier.encode()).hexdigest()
    entry = replace(
        newest(job, "mac"),
        release_id=identifier,
        model_id=identifier,
        model_name=identifier,
        revision=revision,
        files=files,
        **changes,
    )
    return entry, {entry.url(name): body for name, body in held.items()}


def speech(identifier: str, kind: str = "qwen3_asr", hears: dict = GOOD, extra: dict | None = None, **config):
    contents = {
        "config.json": json.dumps({"model_type": kind, "support_languages": ["Chinese", "English"], **config}),
        "model.safetensors": json.dumps({"hears": hears}, ensure_ascii=False),
        "vocab.json": json.dumps(["x" * 4000, identifier]),
        **(extra or {}),
    }
    return _entry("speech", identifier, contents, runtime_installed_bytes=1000, runtime_download_bytes=1000)


def aligner(identifier: str, late: float = 0.0):
    contents = {"config.json": '{"model_type": "any"}', "model.safetensors": json.dumps({"late": late})}
    return _entry("alignment", identifier, contents)


def cutout(identifier: str, size: int = 1024):
    part = "Version{}{}.mlpackage/Data/weight.bin"
    contents = {
        part.format(identifier.replace("-", ""), name): json.dumps({"size": size})
        for name in ("ImageEncoder", "PromptEncoder", "MaskDecoder")
    }
    return _entry("cutout", identifier, contents)


class Web:
    """The internet as far as Clipen's downloads see it: the stand-ins' files, and a line that can drop."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.drop_after: int | None = None

    def __call__(self, request, timeout):
        url = request.full_url
        if self.drop_after is not None:
            if self.drop_after == 0:
                raise URLError("no internet")
            self.drop_after -= 1
        self.asked.append(url)
        return io.BytesIO(self.files[url])


class Computer:
    """An Apple-silicon Mac as far as Clipen asks, with stand-ins for what it would download."""

    def __init__(self, test, data: Path, known: tuple[str, ...] = ("qwen3_asr", "qwen4_asr")) -> None:
        self.data, self.web = data, Web()
        self.requirements = data.parent / "asr-runtime.txt"
        self.requirements.write_text("stand-in==1\n", encoding="utf-8")
        build = lambda _manager, destination, _requirements, _cancel: runtime(destination, known)  # noqa: E731
        for patch in (
            mock.patch("platform.system", return_value="Darwin"),
            mock.patch("platform.machine", return_value="arm64"),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch("clipen.analysis.setup.ASRSetupManager._install_runtime", build),
            mock.patch(
                "clipen.editing.alignment_setup._build_runtime", lambda d, _cancel, _packages: runtime(d, known)
            ),
            mock.patch("clipen.editing.cutout_setup._build_runtime", lambda d, _cancel, _packages: runtime(d, known)),
            mock.patch("clipen.analysis.setup.urlopen", self.web),
            mock.patch("urllib.request.urlopen", self.web),
            mock.patch("clipen.fetch.WAITS", (0,)),
            mock.patch(
                "clipen.fetch.fetch.__kwdefaults__",
                {**__import__("clipen.fetch").fetch.fetch.__kwdefaults__, "waits": (0,)},
            ),
        ):
            patch.start()
            test.addCleanup(patch.stop)
        self.cancel = threading.Event()
