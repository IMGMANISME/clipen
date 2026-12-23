#!/usr/bin/env python3
"""Pin a Qwen3-ASR model for Clipen on Windows: its revision, and each file's size and SHA-256.

Run it where huggingface.co can be reached:

    python scripts/pin_asr_model.py Qwen/Qwen3-ASR-1.7B Qwen/Qwen3-ASR-0.6B
    python scripts/pin_asr_model.py --alignment Qwen/Qwen3-ForcedAligner-0.6B

It writes src/clipen/asr_windows_models.json, which Clipen's speech setup downloads from and checks against;
with --alignment, src/clipen/alignment_windows_model.json, for the word aligner on Windows.
Large files are pinned by the SHA-256 Hugging Face stores for them; small files are downloaded and hashed here.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

_KEEP = (".json", ".txt", ".safetensors", ".jinja", ".model", ".tiktoken")
_TARGET = Path(__file__).resolve().parents[1] / "src" / "clipen" / "asr_windows_models.json"
_ALIGNMENT_TARGET = _TARGET.with_name("alignment_windows_model.json")


def _get(url: str) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": "clipen-pin"}), timeout=60) as response:
        return response.read()


def pin(repository: str, revision: str | None = None) -> dict:
    info = json.loads(
        _get(f"https://huggingface.co/api/models/{repository}" + (f"/revision/{revision}" if revision else ""))
    )
    sha = info["sha"]
    tree = json.loads(_get(f"https://huggingface.co/api/models/{repository}/tree/{sha}"))
    files = []
    for entry in sorted(tree, key=lambda item: item["path"]):
        name = entry["path"]
        if entry.get("type") != "file" or "/" in name or not name.endswith(_KEEP):
            continue
        lfs = entry.get("lfs")
        if lfs:
            files.append([name, int(lfs["size"]), lfs["oid"]])
        else:
            data = _get(f"https://huggingface.co/{repository}/resolve/{sha}/{name}")
            files.append([name, len(data), hashlib.sha256(data).hexdigest()])
        print(f"  {name}  {files[-1][1]:,} bytes", file=sys.stderr)
    return {"revision": sha, "files": files}


def main(repositories: list[str]) -> int:
    target = _TARGET
    if repositories[:1] == ["--alignment"]:
        target, repositories = _ALIGNMENT_TARGET, repositories[1:]
    if not repositories:
        print(__doc__, file=sys.stderr)
        return 2
    pinned = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    for repository in repositories:
        print(repository, file=sys.stderr)
        pinned[repository] = pin(repository)
    target.write_text(json.dumps(pinned, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {target}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
