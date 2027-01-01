"""Lifting one object out of a frame of the film, as a transparent picture a graphic can use."""

import json

from clipen import places
from clipen.local_models import choice
from clipen.projects import ProjectError


def backend():
    """Which build of the model this computer runs: Core ML on a Mac, ONNX Runtime on Windows."""
    return "onnx" if places.WINDOWS else "coreml"


def model_in_use(data_root):
    """The model a cutout is made with now, kept with the cutout; None where none is set up."""
    from .cutout_setup import release_for

    return None if data_root is None else release_for(data_root).release_id


def _seconds_per_frame():
    # ONNX Runtime is slower than Core ML on a Mac's GPU, all the more on a processor alone.
    return 12 if backend() == "onnx" else 4


def run_cutout(data_root, picture, box, output, cancel, *, include=(), exclude=(), release=None):
    """The object inside box (fractions of the frame: x0, y0, x1, y1) as an RGBA PNG the size of the frame,
    with how sure the model is and where the object ended up. Optional include/exclude points ([x, y]
    fractions) keep missed parts (e.g. an outstretched arm) or drop background blobs inside the box."""
    result = _run(
        data_root,
        {"picture": str(picture), "output": str(output)},
        box,
        output,
        cancel,
        timeout=120 if backend() == "coreml" else 180,
        include=include,
        exclude=exclude,
        release=release,
    )
    if not output.is_file():
        raise ProjectError("cutout_invalid", "無法讀取去背結果。", status_code=409)
    if not result.get("bbox"):
        raise ProjectError("cutout_empty", "框裡沒有找到可以取出的物件，請換一格或重新框選。", status_code=422)
    return result


def run_follow(data_root, pictures, box, outputs, cancel, *, include=(), exclude=()):
    """The object inside box in the first of consecutive frames, followed through the rest: one RGBA image and
    one report per frame (a frame where it was lost has bbox None)."""
    result = _run(
        data_root,
        {"pictures": [str(p) for p in pictures], "outputs": [str(o) for o in outputs]},
        box,
        outputs[0],
        cancel,
        timeout=60 + _seconds_per_frame() * len(pictures),
        include=include,
        exclude=exclude,
    )
    if not isinstance(result, list) or len(result) != len(outputs) or not all(o.is_file() for o in outputs):
        raise ProjectError("cutout_invalid", "無法讀取去背結果。", status_code=409)
    if not result[0].get("bbox"):
        raise ProjectError("cutout_empty", "框裡沒有找到可以取出的物件，請換一格或重新框選。", status_code=422)
    return result


def run_ask(data_root, asked, output, cancel):
    """Questions about single bodies ({picture, crop, box, include, exclude, again}, as painting.lead puts them), each
    answered with {crop, scores, odds}: three candidates, 256 places across."""
    import numpy as np

    _run(data_root, {"asked": asked, "output": str(output)}, (), output, cancel, 60 + _seconds_per_frame() * len(asked))
    if not output.is_file():
        raise ProjectError("cutout_invalid", "無法讀取去背結果。", status_code=409)
    with np.load(output, allow_pickle=False) as made:
        return [
            {"crop": one["crop"], "scores": made[f"scores{n}"], "odds": made[f"odds{n}"].astype(np.float32) / 16}
            for n, one in enumerate(asked)
        ]


def _run(data_root, files, box, output, cancel, timeout, *, include=(), exclude=(), release=None):
    if data_root is None:
        raise ProjectError("cutout_unavailable", "本機去背環境尚未設定。", status_code=409)
    from .cutout_setup import release_for, verified_runtime

    # The model in use, unless one is being tried before it is.
    release = release or release_for(data_root)
    binding = verified_runtime(choice.root(data_root, release))
    if binding is None:
        raise ProjectError(
            "cutout_unavailable", "還沒有本機去背模型，先用 prepare_local_cutout 準備。", status_code=409
        )
    python, model = binding
    from clipen.finishing.audio import run_process

    from .production_media import atomic_json

    request = output.with_suffix(".request.json")
    report = output.with_suffix(".report.json")
    payload = {"model": str(model), "backend": release.backend, **files, "box": list(box), "report": str(report)}
    if include:
        payload["include"] = [list(point) for point in include]
    if exclude:
        payload["exclude"] = [list(point) for point in exclude]
    atomic_json(request, payload)
    try:
        run_process(
            # -X utf8: a Windows Python reads and writes text in the system's code page unless told otherwise.
            [str(python), "-X", "utf8", str(release.worker), str(request)],
            cancel,
            timeout=timeout,
        )
        if report.is_symlink() or not report.is_file() or report.stat().st_size > 1024 * 1024:
            raise ProjectError("cutout_invalid", "無法讀取去背結果。", status_code=409)
        return json.loads(report.read_text(encoding="utf-8"))
    finally:
        request.unlink(missing_ok=True)
        report.unlink(missing_ok=True)
