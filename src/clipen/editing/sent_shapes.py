"""Tool arguments as different AIs send them, brought to the one shape Clipen works with.

Not every AI's program passes a nested value on as the model wrote it. Antigravity hands tools found late to Gemini
behind one call whose arguments have no schema of their own, and lists of objects or names with punctuation in them
have arrived there as null, as numbers, as JSON text or with quotes around the names. What is meant is taken where it
is plain; where it is not, the answer says what arrived and shows a call that works.
"""

from __future__ import annotations

import json
import re

from clipen.projects import ProjectError


def shape(value, deep=2) -> str:
    """What arrived, in kinds and names only: never the text itself."""
    if isinstance(value, dict):
        if not deep:
            return "object"
        inside = ", ".join(f"{str(k)[:40]}: {shape(v, deep - 1)}" for k, v in list(value.items())[:8])
        return "{" + inside + (", …" if len(value) > 8 else "") + "}"
    if isinstance(value, list):
        return "[]" if not value else f"[{shape(value[0], deep - 1) if deep else '…'}] ×{len(value)}"
    if isinstance(value, str):
        return f"text of {len(value)}"
    return {bool: "true/false", type(None): "null"}.get(type(value), "number")


def unpacked(value):
    """JSON text as what it says; anything else as it is."""
    if isinstance(value, str) and value.strip()[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _point(schema) -> bool:
    inner = schema.get("items") or {}
    return schema.get("type") == "array" and inner.get("type") == "array" and inner.get("maxItems") == 2


def fitted(value, schema):
    """The value in the schema's shape where only its wrapping differs."""
    kind = schema.get("type")
    if kind in ("object", "array") and isinstance(value, str):
        value = unpacked(value)
    if kind == "number" and isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
        return float(value) if "." in value else int(value)
    if kind == "integer":
        if isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
            return int(value)
        if isinstance(value, float) and value.is_integer():
            return int(value)
    if kind == "boolean" and isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    if kind == "array" and isinstance(value, list):
        if _point(schema):
            if value and all(isinstance(v, dict) and {"x", "y"} <= set(v) for v in value):
                value = [[v["x"], v["y"]] for v in value]
            elif value and len(value) % 2 == 0 and all(type(v) in (int, float) for v in value):
                value = [value[n : n + 2] for n in range(0, len(value), 2)]
        return [fitted(v, schema.get("items") or {}) for v in value]
    if kind == "object" and isinstance(value, dict):
        known, needed = schema.get("properties") or {}, schema.get("required") or ()
        clean = {}
        for name, inner in value.items():
            bare = str(name).strip().strip("\"'`")
            name = bare if bare in known and bare not in value else name
            if inner is None and name in known and name not in needed:
                continue  # An AI that fills in every field sends null for what it leaves out.
            clean[name] = fitted(inner, known[name]) if name in known else inner
        return clean
    return value


# The painting's files, shots and materials: names the AI makes up itself.

EXAMPLE = (
    '{"painting_id": "door", "start_frame": 60, "duration_frames": 30, '
    '"clips": "a=#1, b=#2", '
    '"piece": "export function frame(t, data) { … }", "paint": "vec4 paint(vec2 p) { … }"}'
)
_FILES = {"piece": "piece.mjs", "piecemjs": "piece.mjs", "paint": "paint.glsl", "paintglsl": "paint.glsl"}


def _refuse(field, value):
    raise ProjectError(
        "painting_input_shape",
        f"write_painting 收到的 {field} 看不懂，是 {shape(value)}。照這個樣子送一次：{EXAMPLE}。"
        "其他檔案放 files：[{name, text}]；素材放 materials，寫成 名字=material_id。",
        status_code=422,
    )


def _file_name(name):
    bare = str(name).strip().strip("\"'`").removeprefix("./")
    if "/" in bare or "\\" in bare:
        return bare
    return _FILES.get(re.sub(r"[^a-z]", "", bare.lower()), bare)


def _named(field, value, says):
    """{name: text} from an object, a list of objects or, for shots and materials, "a=#1, b=#2"."""
    value = unpacked(value)
    if isinstance(value, dict):
        # One entry sent bare instead of in a list.
        value = [value] if "name" in value and any(k in value for k in says) else list(value.items())
    elif isinstance(value, str) and field != "files" and value.strip():
        value = [part for part in re.split(r"[,;\n]+", value) if part.strip()]
    if not isinstance(value, list):
        _refuse(field, value)
    found = {}
    for entry in value:
        entry = unpacked(entry)
        if isinstance(entry, str) and field != "files":
            entry = re.split(r"\s*[=:]\s*", entry.strip(), maxsplit=1)
        if isinstance(entry, dict):
            text = next((entry[k] for k in says if isinstance(entry.get(k), str)), None)
            entry = (entry.get("name"), text)
        if not isinstance(entry, (list, tuple)) or len(entry) != 2 or not all(isinstance(v, str) for v in entry):
            _refuse(field, value)
        name, text = entry
        found[_file_name(name) if field == "files" else name.strip().strip("\"'`")] = (
            text if field == "files" else text.strip().strip("\"'`")
        )
    return found


def painting(arguments):
    """write_painting's arguments with files, clips and materials as {name: text}, however they were wrapped."""
    if not isinstance(arguments, dict):
        return arguments
    made = {str(k).strip().strip("\"'`"): v for k, v in arguments.items()}
    files = {}
    if made.get("files") is not None:
        files |= _named("files", made["files"], ("text", "content", "code", "source"))
    for field in ("piece", "paint", "piece.mjs", "paint.glsl"):
        text = made.pop(field, None)
        if text is not None:
            if not isinstance(text, str):
                _refuse(field, text)
            files[_file_name(field)] = text
    made.pop("files", None)
    if files:
        made["files"] = files
    for field, says in (("clips", ("shot", "item_id", "clip", "id")), ("materials", ("material_id", "material", "id"))):
        value = made.pop(field, None)
        if value is not None:
            made[field] = _named(field, value, says)
    if isinstance(edits := unpacked(made.get("edits")), list):
        made["edits"] = [
            {**e, "file": _file_name(e["file"])} if isinstance(e, dict) and "file" in e else e for e in edits
        ]
    return made
