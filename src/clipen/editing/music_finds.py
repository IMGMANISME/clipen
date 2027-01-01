"""Songs found for the person to hear and choose from before a film is made.

A search runs beside everything else and never waits for anyone. What it finds stays apart from the film's own
music until one is chosen, and the next batch replaces the last, so listening to many songs neither fills the
project's list of audio nor its disk."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from clipen.finishing.catalog import PublicMusicCatalog
from clipen.finishing.models import digest
from clipen.finishing.music_sites import UNCONFIRMED
from clipen.i18n import tr
from clipen.music_vocabulary import MOST_TAGS, MUSIC_TAGS, label, tags_in
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError
from clipen.projects.storage import utc_now

from .music_hunt import WHY_NO_AI, from_the_web, hunt, nothing_fetched, nothing_found, why_none
from .production_media import AgentAudioStore, atomic_json

_LONGEST_WISH = 300
# How many songs already heard are left out of the next batches.
_REMEMBERED = 400
_STOPPED = ("music_search_stopped", "上次找歌找到一半就停了，請再找一次。")


class MusicFinds:
    """One search at a time for each project, kept in the project's own folder."""

    def __init__(self, projects, catalog=PublicMusicCatalog, scout=lambda: None):
        """scout() is the AI in use, asked to look on the web (MusicScout), or None when there is none."""
        self._projects = projects
        self._catalog = catalog
        self._scout = scout
        self._lock = threading.RLock()
        self._jobs = {}

    # What the page asks for

    def state(self, project_id):
        with self._lock:
            return self._public(self._read(project_id), project_id)

    def start(self, project_id, feeling="", tags=(), seconds=None):
        """Look for songs that feel the way the person says: the AI in use reads their words and searches the web."""
        if not isinstance(feeling, str) or len(feeling) > _LONGEST_WISH:
            raise ProjectError("music_wish_invalid", "想要的感覺請寫在 300 字以內。", status_code=422)
        if not isinstance(tags, (list, tuple)) or any(t not in MUSIC_TAGS for t in tags):
            raise ProjectError("finishing_music_query_invalid", "AI 配樂方向無效。", status_code=422)
        if seconds is not None and (
            isinstance(seconds, bool) or not isinstance(seconds, int) or not 10 <= seconds <= 1200
        ):
            raise ProjectError("production_input_invalid", "預計片長必須為 10 到 1200 秒。", status_code=422)
        # What they pressed is always searched; what they wrote says it closer, so it leads.
        pressed = list(dict.fromkeys(tags))[:MOST_TAGS]
        written = [t for t in tags_in(feeling) if t not in pressed][: MOST_TAGS - len(pressed)]
        chosen = [*written, *pressed]
        if not chosen and (self._scout() is None or not feeling.strip()):
            raise ProjectError(
                "music_wish_unclear",
                "看不出是哪一種音樂。請寫像「安靜的鋼琴」「輕快的吉他」這樣的字，或點下面的感覺。",
                status_code=422,
            )
        with self._lock:
            before = self._read(project_id)
            return self._begin(
                project_id,
                {
                    "tags": chosen,
                    "feeling": feeling.strip(),
                    "seconds": seconds,
                    "heard": before.get("heard", []),
                    "names": before.get("names", []),
                },
            )

    def more(self, project_id):
        """Another batch for the same feeling, without the songs already shown."""
        with self._lock:
            before = self._read(project_id)
            if not before.get("tags") and not before.get("feeling"):
                raise ProjectError("music_search_missing", "還沒有找過歌，請先找一次。", status_code=409)
            return self._begin(
                project_id,
                {k: before.get(k) for k in ("tags", "feeling", "seconds", "heard", "names")},
            )

    def cancel(self, project_id):
        with self._lock:
            job = self._running(project_id)
            if job:
                job[1].set()
        if job:
            job[0].join(timeout=20)
        return self.state(project_id)

    def close(self):
        with self._lock:
            jobs = list(self._jobs.values())
        for _, cancel in jobs:
            cancel.set()
        for thread, _ in jobs:
            thread.join(timeout=5)

    def file(self, project_id, catalog_id):
        """A found song's file, for listening."""
        with self._lock:
            return self._track(project_id, catalog_id)[0]

    def choose(self, project_id, catalog_id):
        """The song becomes this project's music, as if it had been found for the film; returns it."""
        with self._lock:
            path, track = self._track(project_id, catalog_id)
            store = AgentAudioStore(self._projects, project_id)
            earlier = next(
                (
                    a
                    for a in store.public_assets()
                    if a["role"] == "music" and a.get("provenance", {}).get("catalog_id") == catalog_id
                ),
                None,
            )
            if earlier is not None and _still_there(store, earlier["asset_id"]):
                return earlier
            directory = store.directory / ("search-" + digest([project_id, catalog_id, utc_now()])[:24])
            directory.mkdir(mode=0o700)
            try:
                kept = directory / path.name
                shutil.copy2(path, kept)
                info = directory.stat()
                reference = DirectoryReference(
                    DirectoryRole.SOURCE,
                    str(directory.resolve()),
                    directory.name,
                    directory.name,
                    info.st_dev,
                    info.st_ino,
                    utc_now(),
                ).to_storage()
                asset = {
                    **{k: v for k, v in track.items() if k not in {"why_found", "found_by"}},
                    "asset_id": "fa_" + digest(["music", reference, path.name, track["fingerprint"]])[:32],
                    "mtime_ns": kept.stat().st_mtime_ns,
                }
                store.add([asset], reference)
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
            return next(a for a in store.public_assets() if a["asset_id"] == asset["asset_id"])

    # The search itself

    def _begin(self, project_id, wish):
        if self._running(project_id):
            raise ProjectError("music_search_busy", "正在找歌，請等這一批找完。", status_code=409)
        cancel = threading.Event()
        before = self._read(project_id)
        state = {
            **wish,
            "state": "searching",
            "tracks": [],
            "error": None,
            "stage": None,
            "ai_problem": None,
            "asked_ai": False,
            "pages": 0,
            "why_none": None,
            "folder": "batch-" + digest([project_id, utc_now()])[:16],
            # The songs heard last stay until new ones are here, so a search that brings none takes nothing away.
            "before": {k: before.get(k) for k in ("tracks", "folder", "tags", "feeling")}
            if before.get("tracks")
            else None,
        }
        self._write(project_id, state)
        thread = threading.Thread(target=self._search, args=(project_id, state, cancel), daemon=True)
        self._jobs[project_id] = (thread, cancel)
        thread.start()
        return self._public(state, project_id)

    def _search(self, project_id, state, cancel):
        catalog = self._catalog()

        def save(**changes):
            with self._lock:
                state.update(changes)
                self._write(project_id, state)

        try:
            heard, names = list(state["heard"] or ()), list(state["names"] or ())
            wish = state["feeling"] or ", ".join(label(t) for t in state["tags"])
            found, notes = hunt(
                catalog,
                self._scout(),
                wish,
                state["tags"],
                cancel,
                seconds=state["seconds"],
                exclude=heard,
                avoid=names,
                told=lambda **stage: save(stage=stage),
            )
            save(**{k: notes[k] for k in ("ai_problem", "usage", "asked_ai", "pages")}, why_none=why_none(notes))
            if not found:
                raise nothing_found(notes)
            save(stage={"stage": "fetching"})
            tracks = []

            def ready(track):
                if not tracks:
                    self._drop_batches(project_id, but=state["folder"])
                    state["before"] = None
                track["why_found"] = whys.get(track["provenance"]["catalog_id"])
                tracks.append(track)
                save(tracks=list(tracks))

            whys = {c["catalog_id"]: c.get("why") for c in found}
            kept, _, _, used = catalog.acquire(
                found,
                self._folder(project_id) / state["folder"],
                cancel,
                words=wish,
                ready=ready,
            )
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消自動配樂。", status_code=409)
            if not kept:
                raise nothing_fetched()
            # Songs that could not be fetched beside these are not tried again either.
            heard = [*heard, *(c["catalog_id"] for c in found[:used])][-_REMEMBERED:]
            names = [*names, *(f"{c['title']} / {c['creator']}" for c in found[:used])][-_REMEMBERED:]
            save(state="ready", tracks=kept, heard=heard, names=names)
        except Exception as error:  # noqa: BLE001 - whatever stops a search, the page is told and can search again
            if cancel.is_set():
                # What was already found stays to be heard, and is not brought again as another batch.
                here = [t["provenance"]["catalog_id"] for t in state["tracks"]]
                state["heard"] = [*(state["heard"] or ()), *here][-_REMEMBERED:]
                _bring_back(state)
                save(state="ready" if state["tracks"] else "idle")
                return
            _bring_back(state)
            if isinstance(error, ProjectError):
                save(state="failed", error=[error.code, error._message])
            else:
                from clipen import errorlog

                errorlog.note("music search", error)
                save(state="failed", error=["music_search_failed", "找歌的時候出了問題，請再找一次。"])

    # Where it is kept

    def _running(self, project_id):
        job = self._jobs.get(project_id)
        return job if job and job[0].is_alive() else None

    def _folder(self, project_id):
        self._projects.get_project(project_id)
        folder = AgentAudioStore(self._projects, project_id).directory / "finds"
        if folder.is_symlink():
            raise ProjectError("storage_unsafe", "音訊目錄不安全。", status_code=409)
        folder.mkdir(mode=0o700, exist_ok=True)
        return folder

    def _read(self, project_id):
        path = self._folder(project_id) / "state.json"
        try:
            state = json.loads(path.read_text(encoding="utf-8")) if not path.is_symlink() else {}
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        if state.get("state") == "searching" and not self._running(project_id):
            _bring_back(state)
            state |= {"state": "ready"} if state.get("tracks") else {"state": "failed", "error": list(_STOPPED)}
        return state

    def _write(self, project_id, state):
        atomic_json(self._folder(project_id) / "state.json", state)

    def _drop_batches(self, project_id, but):
        for old in self._folder(project_id).glob("batch-*"):
            if old.name != but:
                shutil.rmtree(old, ignore_errors=True)

    def _track(self, project_id, catalog_id):
        state = self._read(project_id)
        track = next(
            (t for t in state.get("tracks") or () if t["provenance"]["catalog_id"] == catalog_id),
            None,
        )
        path = track and self._folder(project_id) / Path(state["folder"]).name / Path(track["relative_path"]).name
        if not track or path.is_symlink() or not path.is_file():
            raise ProjectError("music_missing", "這首歌已經不在這一批裡，請再找一次。", status_code=404)
        return path, track

    def _public(self, state, project_id):
        error, problem, scout = state.get("error"), state.get("ai_problem"), self._scout()
        return {
            "state": state.get("state") or "idle",
            "feeling": state.get("feeling") or "",
            # The kinds of music read out of their words, which the open libraries are searched for.
            "searched": [{"tag": t, "label": label(t)} for t in state.get("tags") or ()],
            "tracks": [
                {
                    "catalog_id": t["provenance"]["catalog_id"],
                    "name": t["name"],
                    "creator": t["provenance"]["creator"],
                    "license": t["provenance"]["license"],
                    "license_version": t["provenance"]["license_version"],
                    "source_url": t["provenance"]["source_url"],
                    "confirmed": t["provenance"]["license"] != UNCONFIRMED,
                    "from_the_web": from_the_web(t),
                    # Nobody has listened: whether it is free of singing is known only when its page says so.
                    "says_instrumental": bool(t.get("instrumental")),
                    "why": t.get("why_found"),
                    "duration_seconds": t["duration_seconds"],
                    "bpm": t.get("bpm"),
                    "matched": [label(m) for m in t.get("matched_tags") or ()],
                    "media_url": f"/api/projects/{project_id}/production/music/finds/{t['provenance']['catalog_id']}/listen",
                }
                for t in state.get("tracks") or ()
            ],
            "error": ProjectError(*error).message if error and state.get("state") == "failed" else None,
            "stage": state.get("stage") if state.get("state") == "searching" else None,
            # The AI that looks on the web, and why it did not when these songs came without it.
            "ai": scout.name if scout is not None else None,
            "without_ai": tr(*WHY_NO_AI[problem]) if problem in WHY_NO_AI else None,
            # How many pages the AI named in this search; None when it was not asked.
            "pages_named": (state.get("pages") or 0) if state.get("asked_ai") else None,
            # The commonest reason those pages gave no song, and how many had it.
            "why_none": state.get("why_none"),
            "feelings": [{"tag": t, "label": label(t)} for t in MUSIC_TAGS],
        }


def _bring_back(state):
    """A search that brought nothing leaves the songs that were there before it."""
    before = state.get("before")
    if not state.get("tracks") and before:
        state.update(before)
    state["before"] = None


def _still_there(store, asset_id):
    try:
        store.context(asset_id)
        return True
    except ProjectError:
        return False
