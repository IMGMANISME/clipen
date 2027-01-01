#!/usr/bin/env python3
"""Put the next model of a family in Clipen's list: its revision, and each file's size and SHA-256.

Run it where huggingface.co can be reached, naming the entry it follows and where the new one is:

    python scripts/pin_model.py qwen3-asr-1.7b-confidence-v1 owner/next-asr-mlx --id next-asr-v1 --name "Next ASR 2B"

The new entry is a copy of the one it follows (same job, same kind of computer, same worker) with the new model's
files, written into src/clipen/local_models/catalog.json after it. The older entry stays: computers that have it keep it
until the new one passes its comparison there, and can go back to it.

A model that needs newer packages names a new file in requirements/ (--requirements) or its packages (--package, each
pinned with ==). Never change a requirements file an older entry uses: installs made with it would count as damaged.
Large files are pinned by the SHA-256 Hugging Face stores for them; small files are downloaded and hashed here.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from fnmatch import fnmatch
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clipen.local_models.catalog import read_entry  # noqa: E402

LIST = ROOT / "src" / "clipen" / "local_models" / "catalog.json"
_KEEP = ("*.json", "*.txt", "*.safetensors", "*.jinja", "*.model", "*.tiktoken")


def _get(url: str) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": "clipen-pin"}), timeout=60) as response:
        return response.read()


def pin(repository: str, revision: str | None, folder: str, only: list[str], get=_get) -> tuple[str, list[list]]:
    """The commit a model is at, and [name, size, SHA-256] of each of its files."""
    at = f"/revision/{revision}" if revision else ""
    sha = json.loads(get(f"https://huggingface.co/api/models/{repository}{at}"))["sha"]
    files = []
    tree = json.loads(get(f"https://huggingface.co/api/models/{repository}/tree/{sha}?recursive=true"))
    for entry in sorted(tree, key=lambda item: item["path"]):
        path = entry["path"]
        name = path.removeprefix(folder)
        if entry.get("type") != "file" or not path.startswith(folder) or not any(fnmatch(name, one) for one in only):
            continue
        if lfs := entry.get("lfs"):
            files.append([name, int(lfs["size"]), lfs["oid"]])
        else:
            data = get(f"https://huggingface.co/{repository}/resolve/{sha}/{path}")
            files.append([name, len(data), hashlib.sha256(data).hexdigest()])
        print(f"  {name}  {files[-1][1]:,} bytes", file=sys.stderr)
    return sha, files


def add(catalog: dict, follows: str, model: dict, *, identifier: str, requirements: str | None, packages: list[str]):
    """The list with one more entry, after the last one for the same job on the same kind of computer."""
    listed = catalog["releases"]
    if any(entry["id"] == identifier for entry in listed):
        raise SystemExit(f"{identifier} is listed already")
    before = next((entry for entry in listed if entry["id"] == follows), None)
    if before is None:
        raise SystemExit(f"no entry is called {follows}")
    entry = copy.deepcopy(before)
    entry["id"] = identifier
    entry["model"].update(model)
    if requirements:
        entry["runtime"]["requirements"] = requirements
    if packages:
        entry["runtime"]["packages"] = packages
        entry["runtime"]["receipt"] = packages
    read_entry(entry)  # Refused here rather than on someone's computer.
    last = max(n for n, one in enumerate(listed) if (one["job"], one["target"]) == (entry["job"], entry["target"]))
    listed.insert(last + 1, entry)
    return entry


def written(value, indent: int = 0) -> str:
    """The list as it is kept: one file or one plain list to a line, so a change reads as what changed."""
    pad = " " * indent
    if isinstance(value, dict):
        inner = ",\n".join(f"{pad}  {json.dumps(key)}: {written(one, indent + 2)}" for key, one in value.items())
        return "{\n" + inner + "\n" + pad + "}"
    if isinstance(value, list) and any(isinstance(one, (dict, list)) for one in value):
        return "[\n" + ",\n".join(f"{pad}  {written(one, indent + 2)}" for one in value) + "\n" + pad + "]"
    return json.dumps(value, ensure_ascii=False)


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("follows", help="the entry it comes after")
    parser.add_argument("repository")
    parser.add_argument("--id", required=True, help="the new entry, and the folder it is kept in")
    parser.add_argument("--name", required=True, help="what people read")
    parser.add_argument("--revision")
    parser.add_argument("--license")
    parser.add_argument("--folder", help="where in the repository the files are, ending in /")
    parser.add_argument("--only", action="append", help="which files, such as '*.onnx*'; may be given again")
    parser.add_argument("--requirements")
    parser.add_argument("--package", action="append", default=[])
    options = parser.parse_args(arguments)
    catalog = json.loads(LIST.read_text(encoding="utf-8"))
    before = next((entry for entry in catalog["releases"] if entry["id"] == options.follows), None)
    if before is None:
        parser.error(f"no entry is called {options.follows}")
    folder = before["model"].get("folder", "") if options.folder is None else options.folder
    revision, files = pin(options.repository, options.revision, folder, options.only or list(_KEEP))
    model = {
        "id": options.id,
        "name": options.name,
        "repository": options.repository,
        "revision": revision,
        "files": files,
    }
    if options.license:
        model["license"] = options.license
    if folder:
        model["folder"] = folder
    if options.requirements and not (ROOT / "requirements" / options.requirements).is_file():
        parser.error(f"requirements/{options.requirements} is not there")
    add(
        catalog,
        options.follows,
        model,
        identifier=options.id,
        requirements=options.requirements,
        packages=options.package,
    )
    LIST.write_text(written(catalog) + "\n", encoding="utf-8")
    print(f"Added {options.id} to {LIST}. Check its licence and the sizes under runtime.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
