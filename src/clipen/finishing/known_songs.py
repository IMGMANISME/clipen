"""Songs found before, kept on this computer for every project.

Looking on the web costs the person's AI quota, so what a search brought is used again: by the next batch, the next
film and the AI alike. Kept are the songs, a fingerprint of the wish they were for (not its words), the lists that
music sites publish, and which sites gave no song to a program. Nothing about a project or a film."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from clipen import file_lock

from .models import digest, encoded

# After this long the same wish is worth searching again; songs unseen for longest are let go first.
_FRESH_SECONDS = 30 * 24 * 3600
_MOST_SONGS = 1500
_MOST_FOR_A_WISH = 200
_MOST_SITES = 200
_FILE = "found-songs.json"


class KnownSongs:
    def __init__(self, path=None):
        self._path = path

    @property
    def path(self):
        if self._path is None:
            from clipen.places import data_root

            self._path = data_root() / _FILE
        return Path(self._path)

    def read(self):
        """Everything known. An unreadable file is an empty one: it only costs a search."""
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        state = state if isinstance(state, dict) else {}
        for part in ("songs", "hunts", "sites"):
            if not isinstance(state.get(part), dict):
                state[part] = {}
        return state

    @contextmanager
    def changing(self):
        """The state to change; saved at the end. Clipen's page and the AI's tools may both be at work."""
        path = self.path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            guard = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            # Nowhere to keep it: this search still works, the next one just knows nothing of it.
            yield self.read()
            return
        try:
            file_lock.lock(guard)
            state = self.read()
            yield state
            temporary = path.with_suffix(f".{os.getpid()}.tmp")
            try:
                temporary.write_text(encoded(state), encoding="utf-8")
                temporary.chmod(0o600)
                os.replace(temporary, path)
            except OSError:
                temporary.unlink(missing_ok=True)
        finally:
            os.close(guard)

    # What was found

    def hunted(self, wish):
        """The songs found for this wish lately, the ones offered to fewest films first; None when it is a new wish."""
        state = self.read()
        entry = state["hunts"].get(wish)
        if not entry or time.time() - entry["at"] > _FRESH_SECONDS:
            return None
        songs = [state["songs"][i] for i in entry["ids"] if i in state["songs"]]
        return sorted(songs, key=lambda s: s.get("shown", 0))

    def keep(self, songs, wish=None):
        """Songs to know from now on; with a wish, as what was found for it, the best first."""
        now = time.time()
        with self.changing() as state:
            if wish is not None:
                before = state["hunts"].get(wish) or {"at": 0, "ids": []}
                earlier = before["ids"] if now - before["at"] < _FRESH_SECONDS else []
                ids = list(dict.fromkeys([*earlier, *(s["catalog_id"] for s in songs)]))
                state["hunts"][wish] = {"at": now, "ids": ids[-_MOST_FOR_A_WISH:]}
                state["hunts"] = {w: h for w, h in state["hunts"].items() if now - h["at"] < _FRESH_SECONDS}
            for song in songs:
                shown = state["songs"].get(song["catalog_id"], {}).get("shown", 0)
                state["songs"][song["catalog_id"]] = {**song, "seen": now, "shown": shown}
            if len(state["songs"]) > _MOST_SONGS:
                latest = sorted(state["songs"].items(), key=lambda pair: -pair[1]["seen"])[:_MOST_SONGS]
                state["songs"] = dict(latest)

    def shown(self, catalog_id):
        """One more film was offered this song, so equally fitting ones come before it next time."""
        with self.changing() as state:
            if catalog_id in state["songs"]:
                state["songs"][catalog_id]["shown"] = state["songs"][catalog_id].get("shown", 0) + 1

    def forget(self, catalog_id):
        """Its page no longer has it, or no longer on terms a film may use."""
        with self.changing() as state:
            state["songs"].pop(catalog_id, None)

    # Which sites a program gets nothing from, so an AI does not spend its search on them again

    def visited(self, gave, closed):
        """gave: sites a song came from. closed: {site: why} for those whose page gave none for a reason of the site's
        own. A site is only held to be closed when its rules say so, or when no page of it ever had a file."""
        if not gave and not closed:
            return
        now = time.time()
        with self.changing() as state:
            sites = {s: v for s, v in state["sites"].items() if now - v["at"] < _FRESH_SECONDS}
            for site, why in closed.items():
                if site not in gave and not sites.get(site, {}).get("gave"):
                    sites[site] = {"at": now, "why": why, "times": sites.get(site, {}).get("times", 0) + 1}
            for site in gave:
                sites[site] = {"at": now, "gave": True}
            state["sites"] = dict(sorted(sites.items(), key=lambda pair: -pair[1]["at"])[:_MOST_SITES])

    def closed_sites(self):
        now = time.time()
        return [
            site
            for site, seen in self.read()["sites"].items()
            if now - seen["at"] < _FRESH_SECONDS
            and not seen.get("gave")
            and (seen.get("why") != "no_file" or seen.get("times", 0) >= 2)
        ]

    # Lists that sites publish whole, asked for once a month at most

    def listed(self, url):
        path = self._list(url)
        try:
            if time.time() - path.stat().st_mtime < _FRESH_SECONDS:
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        return None

    def keep_list(self, url, content):
        path = self._list(url)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)

    def _list(self, url):
        return self.path.with_name(f"{self.path.stem}-{digest(url)[:12]}.json")
