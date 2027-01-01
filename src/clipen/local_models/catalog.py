"""Which models Clipen can run on this computer: catalog.json, read and checked. Standard library only.

To offer the next generation of a family, add its entry after the one before it (scripts/pin_model.py writes it) and
leave the older entries in place: computers that have an older model keep using it until the new one has passed its
comparison, and can go back to it."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Iterator, Mapping

SCHEMA = 1
_PACKAGE = Path(__file__).resolve().parents[1]
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,99}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Job:
    """A kind of work. `folder` is where its models are kept in Clipen's data; `workers` names the script that runs
    each (family, backend), which speaks the one protocol the job has."""

    folder: str
    workers: Mapping[tuple[str, str], str]


# Another kind of model is one line here and its worker; another job (listening to music, say) is one entry.
JOBS: dict[str, Job] = {
    "speech": Job(
        "asr",
        {("qwen-asr", "mlx"): "analysis/qwen_worker.py", ("qwen-asr", "torch"): "analysis/qwen_worker.py"},
    ),
    "alignment": Job(
        "alignment",
        {
            ("qwen-aligner", "mlx"): "editing/alignment_worker.py",
            ("qwen-aligner", "torch"): "analysis/qwen_align_worker.py",
        },
    ),
    "cutout": Job(
        "cutout",
        {("sam", "coreml"): "editing/cutout_worker.py", ("sam", "onnx"): "editing/cutout_worker.py"},
    ),
}


@dataclass(frozen=True)
class Release:
    """One entry: a model, the packages that run it, and where."""

    release_id: str
    model_id: str
    model_name: str
    repository: str
    revision: str
    files: tuple[tuple[str, int, str], ...]
    # The requirements file in requirements/ its packages are pinned in, when it has one.
    requirements: str = ""
    # "mlx" and "coreml" run on Apple silicon; "torch" on an NVIDIA graphics card ("cuda") or the processor ("cpu").
    backend: str = ""
    device: str = ""
    software_license: str = ""
    software_license_url: str = ""
    license_notice: str = ""
    # Downloaded and installed sizes beyond the model files: the runtime's packages.
    runtime_download_bytes: int = 0
    runtime_installed_bytes: int = 0
    job: str = "speech"
    target: str = ""
    family: str = ""
    model_license: str = ""
    # The folder of the repository the files are in, ending in "/", or "".
    folder: str = ""
    runtime_name: str = ""
    packages: tuple[str, ...] = ()
    # What the receipt of an install says its runtime is; kept as first written, so installs made before still match.
    runtime_receipt: object = None
    # The job whose runtime runs this model, when it brings none of its own.
    shared_with: str = ""
    notice_version: str = ""

    def url(self, name: str) -> str:
        return f"https://huggingface.co/{self.repository}/resolve/{self.revision}/{self.folder}{name}"

    @property
    def downloads(self) -> tuple[tuple[str, str, int, str], ...]:
        return tuple((name, self.url(name), size, digest) for name, size, digest in self.files)

    @property
    def model_bytes(self) -> int:
        return sum(size for _, size, _ in self.files)

    @property
    def download_bytes(self) -> int:
        return self.model_bytes + self.runtime_download_bytes

    @property
    def installed_bytes(self) -> int:
        return self.model_bytes + self.runtime_installed_bytes

    @property
    def pinned(self) -> bool:
        """Whether its model files are pinned by size and SHA-256; an unpinned release is never installed."""
        return bool(self.revision) and bool(self.files)

    @property
    def receipt(self) -> dict:
        """What ready.json says in an install of the word aligner or the cutout model."""
        return {"model": self.repository, "revision": self.revision, "runtime": self.runtime_receipt}

    @property
    def worker(self) -> Path:
        return _PACKAGE / JOBS[self.job].workers[(self.family, self.backend)]

    def requirements_path(self, anchor: Path) -> Path:
        """This release's requirements, found beside the first Mac one, which is the file callers pass around."""
        anchor = Path(anchor)
        return anchor if self.requirements == "asr-runtime.txt" else anchor.with_name(self.requirements)


def _files(raw: object) -> tuple[tuple[str, int, str], ...]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("no files")
    files = []
    for name, size, digest in raw:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or str(path) != name:
            raise ValueError(f"file name {name!r}")
        if type(size) is not int or size < 1 or _DIGEST.fullmatch(digest) is None:
            raise ValueError(f"file {name!r} is not pinned")
        files.append((name, size, digest))
    if len({name for name, _, _ in files}) != len(files):
        raise ValueError("a file is listed twice")
    return tuple(files)


def read_entry(entry: Mapping) -> Release:
    """One entry of the list; ValueError says what this Clipen cannot use about it."""
    try:
        job, family, backend = entry["job"], entry["family"], entry["backend"]
        model, runtime = entry["model"], entry["runtime"]
        if job not in JOBS:
            raise ValueError(f"unknown job {job!r}")
        if (family, backend) not in JOBS[job].workers:
            raise ValueError(f"no worker runs {family!r} on {backend!r}")
        for name in (entry["id"], model["id"]):
            if _ID.fullmatch(name) is None:
                raise ValueError(f"id {name!r}")
        folder = model.get("folder", "")
        if _REPOSITORY.fullmatch(model["repository"]) is None or not re.fullmatch(r"[0-9a-f]{40}", model["revision"]):
            raise ValueError("the model is not pinned to a revision")
        if folder and (not folder.endswith("/") or ".." in folder or folder.startswith("/")):
            raise ValueError(f"folder {folder!r}")
        requirements = runtime.get("requirements", "")
        if requirements and Path(requirements).name != requirements:
            raise ValueError(f"requirements {requirements!r}")
        packages = tuple(runtime.get("packages", ()))
        if any("==" not in package for package in packages):
            raise ValueError("a package is not pinned")
        if not (requirements or packages or runtime.get("shared_with")):
            raise ValueError("nothing says what runs it")
        return Release(
            release_id=entry["id"],
            model_id=model["id"],
            model_name=model["name"],
            repository=model["repository"],
            revision=model["revision"],
            files=_files(model["files"]),
            requirements=requirements,
            backend=backend,
            device=entry.get("device", ""),
            software_license=runtime.get("license", ""),
            software_license_url=runtime.get("license_url", ""),
            license_notice=entry.get("notice", ""),
            runtime_download_bytes=int(runtime.get("download_bytes", 0)),
            runtime_installed_bytes=int(runtime.get("installed_bytes", 0)),
            job=job,
            target=entry["target"],
            family=family,
            model_license=model["license"],
            folder=folder,
            runtime_name=runtime.get("name", ""),
            packages=packages,
            runtime_receipt=runtime.get("receipt"),
            shared_with=runtime.get("shared_with", ""),
            notice_version=entry.get("notice_version", ""),
        )
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"incomplete entry: {error}") from error


@dataclass(frozen=True)
class Catalog:
    releases: tuple[Release, ...]
    # Folders of models Clipen no longer lists at all, by job: cleared once a newer one works.
    retired: Mapping[str, tuple[str, ...]]
    # Entries this Clipen cannot use, and why. They are never offered; the models in use stay in use.
    skipped: tuple[str, ...] = ()


def parse(raw: object) -> Catalog:
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        return Catalog((), {}, ("the list is of another format",))
    releases: list[Release] = []
    skipped: list[str] = []
    for entry in raw.get("releases", ()):
        try:
            release = read_entry(entry)
            if any(other.release_id == release.release_id and other.job == release.job for other in releases):
                raise ValueError("listed twice")
            releases.append(release)
        except ValueError as error:
            skipped.append(f"{entry.get('id') if isinstance(entry, dict) else entry}: {error}")
    retired = {job: tuple(ids) for job, ids in raw.get("retired", {}).items()}
    return Catalog(tuple(releases), retired, tuple(skipped))


@lru_cache(maxsize=1)
def _shipped() -> Catalog:
    try:
        return parse(json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        return Catalog((), {}, (str(error),))


_instead: Catalog | None = None


def catalog() -> Catalog:
    return _instead or _shipped()


@contextmanager
def using(*releases: Release, retired: Mapping[str, tuple[str, ...]] | None = None) -> Iterator[Catalog]:
    """Another list for the length of a test."""
    global _instead
    before, _instead = _instead, Catalog(tuple(releases), dict(retired or {}))
    try:
        yield _instead
    finally:
        _instead = before


def releases(job: str, target: str) -> tuple[Release, ...]:
    """What there is for this job on this kind of computer, oldest first."""
    return tuple(r for r in catalog().releases if r.job == job and r.target == target)


def newest(job: str, target: str) -> Release | None:
    found = releases(job, target)
    return found[-1] if found else None


def find(job: str, release_id: str) -> Release | None:
    return next((r for r in catalog().releases if r.job == job and r.release_id == release_id), None)
