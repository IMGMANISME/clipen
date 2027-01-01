"""Songs a film may use: found in open libraries or on pages an AI named, confirmed at their source, and fetched."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from clipen.music_vocabulary import MUSIC_TAGS, carries
from clipen.projects import DirectoryReference, DirectoryRole, ProjectError
from clipen.projects.storage import utc_now

from .audio import inspect_library
from .known_songs import KnownSongs
from .listening import listener, nearest_first
from .models import digest, encoded
from .music_sites import (
    LIBRARIES,
    SITES,
    UNCONFIRMED,
    Refused,
    _https,
    not_a_source,
    page_named,
    past_a_search,
    read_page,
    site_of,
)

_USER_AGENT = "Clipen/1 (+https://github.com/IMGMANISME/clipen)"
_LARGEST_SONG = 48 * 1024 * 1024
_LARGEST_PAGE = 6 * 1024 * 1024
# A page read this recently is not read again before its song is fetched.
_CONFIRMED_FOR = 24 * 3600
# How many sites are read side by side.
_AT_ONCE = 6


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Moved(Exception):
    """A page that has another address now."""

    def __init__(self, url):
        super().__init__(url)
        self.url = url


def checked_url(url):
    """The address, if it is an ordinary public one on a site that music may come from."""
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError("invalid address")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or "." not in parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or not_a_source(url)
    ):
        raise ValueError("unapproved address")
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("non-public address")
    return url


# How many tracks one batch brings back ready to hear, and how many may be fetched to get there.
WANTED = 5
_TRIES = 12


class PublicMusicCatalog:
    """Reads music sites and brings songs here. Nothing about a project is ever part of what it asks."""

    # Seconds between two requests to one site.
    pause = 1.0

    def __init__(self, known=None):
        self.known = known or KnownSongs()
        self._asked_at = {}
        self._rules = {}
        self._turn = defaultdict(threading.Lock)

    def fetch(self, url, cancel, *, limit=2 * 1024 * 1024, destination=None, follow=True):
        opener = build_opener(NoRedirect)
        deadline = time.monotonic() + (60 if destination is None else 180)
        for _ in range(5):
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消自動配樂。", status_code=409)
            checked_url(url)
            try:
                response = opener.open(
                    Request(
                        url,
                        headers={
                            "User-Agent": _USER_AGENT,
                            "Accept": "application/json, audio/*;q=0.9, text/html;q=0.8, */*;q=0.1",
                        },
                    ),
                    timeout=20,
                )
            except HTTPError as error:
                if error.code in {301, 302, 303, 307, 308} and error.headers.get("Location"):
                    url = _https(urljoin(url, error.headers["Location"]))
                    error.close()
                    if not follow:
                        raise Moved(url) from None
                    continue
                raise
            with response:
                length = response.headers.get("Content-Length")
                if length and int(length) > limit:
                    raise ValueError("answer too large")
                data = bytearray()
                output = None if destination is None else destination.open("xb")
                size = 0
                try:
                    while True:
                        if cancel.is_set():
                            raise ProjectError("user_cancelled", "已取消自動配樂。", status_code=409)
                        if time.monotonic() > deadline:
                            raise TimeoutError("music transfer exceeded its time bound")
                        block = response.read(65536)
                        if not block:
                            break
                        size += len(block)
                        if size > limit:
                            raise ValueError("answer too large")
                        if output is None:
                            data.extend(block)
                        else:
                            output.write(block)
                finally:
                    if output is not None:
                        output.close()
                return bytes(data)
        raise ValueError("too many redirects")

    def _politely(self, url, cancel, **options):
        """One request to a site, no sooner than a moment after the last one there."""
        host = urlsplit(url).hostname
        with self._turn[host]:
            if host in self._asked_at:
                cancel.wait(max(0.0, self._asked_at[host] + self.pause - time.monotonic()))
            try:
                return self.fetch(url, cancel, **options)
            finally:
                self._asked_at[host] = time.monotonic()

    # What the sites are read through

    def _asking(self, cancel):
        catalog = self

        class Ask:
            @staticmethod
            def json(url):
                return json.loads(catalog._politely(url, cancel))

            @staticmethod
            def kept(url):
                """A list the site publishes whole, from this computer when it was fetched lately."""
                content = catalog.known.listed(url)
                if content is None:
                    content = json.loads(catalog._politely(url, cancel, limit=16 * 1024 * 1024))
                    if not isinstance(content, list) or not content:
                        raise ValueError("not a list")
                    catalog.known.keep_list(url, content)
                return content

        return Ask

    def _held_to_rules(self, url, cancel):
        """Refused unless the site's rules for programs (robots.txt) let this address be read."""
        root = "https://" + urlsplit(url).hostname
        if root not in self._rules:
            rules, why = RobotFileParser(), "site_rules"
            try:
                rules.parse(self._politely(root + "/robots.txt", cancel).decode("utf-8", "replace").splitlines())
            except HTTPError as error:
                # Without the rules nothing is read there, unless the site has none.
                rules.allow_all = 400 <= error.code < 500 and error.code not in {401, 403, 429}
                rules.disallow_all = not rules.allow_all
                why = "turned_away" if error.code in {401, 403} else "unreadable"
            self._rules[root] = rules, why
        rules, why = self._rules[root]
        if not rules.can_fetch(_USER_AGENT, url):
            raise Refused(why)

    def confirm(self, page_url, cancel, title="", creator=""):
        """The song on this page as its own site gives it, or Refused. title and creator say which one is meant; they
        are what someone claimed, so they never stand for what the page says."""
        url, listed = past_a_search(_https(str(page_url or "").strip())), False
        for _ in range(6):
            # Every address on the way is held to the same rules as the first.
            if not_a_source(url):
                raise Refused("site")
            site = next((s for s in SITES if s.is_page(url)), None)
            if site is not None:
                found = site.read(url, self._asking(cancel), title)
                break
            checked_url(url)
            self._held_to_rules(url, cancel)
            try:
                page = self._politely(url, cancel, limit=_LARGEST_PAGE, follow=False).decode("utf-8", "replace")
            except Moved as moved:
                url = moved.url
                continue
            try:
                found = read_page(url, page, title, creator)
            except Refused as error:
                # A list of songs: the one meant may have a page of its own there.
                own = None if listed or str(error) not in {"no_file", "which_song"} else page_named(url, page, title)
                if own is None:
                    raise
                url, listed = own, True
                continue
            self._held_to_rules(found["download_url"], cancel)
            break
        else:
            raise Refused("unreadable")
        if not_a_source(found["download_url"]):
            raise Refused("site")
        return {**found, "confirmed_at": time.time()}

    def confirm_each(self, named, cancel):
        """For each page someone named, in their order, (song, None) or (None, {page_url, reason}).

        Sites are read side by side, the pages of one site one after another."""

        def held(one):
            if cancel.is_set():
                raise ProjectError("user_cancelled", "已取消自動配樂。", status_code=409)
            try:
                found = self.confirm(one["page_url"], cancel, one.get("title", ""), one.get("creator", ""))
                return {**found, "found_by": "ai"}, None
            except ProjectError:
                raise
            except Refused as error:
                why = {"reason": str(error)}
            except HTTPError as error:
                # Not there, or the site turned Clipen away; it is not asked in another way.
                kind = (
                    "gone" if error.code in {404, 410} else "turned_away" if error.code in {401, 403} else "unreadable"
                )
                why = {"reason": kind, "detail": f"HTTP {error.code}"}
            except Exception as error:  # noqa: BLE001 - one page that cannot be read never stops the others
                why = {"reason": "unreadable", "detail": type(error).__name__}
            return None, {"page_url": str(one["page_url"]), **why}

        sites = {}
        for place, one in enumerate(named):
            sites.setdefault(site_of(str(one["page_url"])), []).append(place)
        answers = [None] * len(named)

        def visit(places):
            for place in places:
                answers[place] = held(named[place])

        with ThreadPoolExecutor(_AT_ONCE) as readers:
            list(readers.map(visit, sites.values()))
        return answers

    def look(self, tags, cancel, *, seconds=None, exclude=()):
        """Songs of these kinds in the open libraries and among those found before, the best described first.

        Costs no AI quota. Returns (songs, notes); notes say which libraries could not be reached."""
        if len(tags) > 4 or any(t not in MUSIC_TAGS for t in tags):
            raise ProjectError("finishing_music_query_invalid", "AI 配樂方向無效。", status_code=422)
        tags, notes = list(dict.fromkeys(tags)), {"left_out": {}, "unreached": [], "reached": []}
        if not tags:
            return [], notes
        songs = dict(self.known.read()["songs"])
        for library in LIBRARIES:
            try:
                for one in library.search(tags, self._asking(cancel)):
                    songs.setdefault(one["catalog_id"], {**one, "found_by": "library"})
                notes["reached"].append(library.name)
            except (HTTPError, URLError, OSError, ValueError, AttributeError, TypeError):
                notes["unreached"].append(library.name)
        exclude = frozenset(exclude)
        for least in dict.fromkeys((min(2, len(tags)), 1)):
            fitting = [
                s
                for key, s in songs.items()
                if key not in exclude
                and s["license"] != UNCONFIRMED
                and s.get("instrumental")
                and sum(carries(t, described(s)) for t in tags) >= least
            ]
            if len(fitting) >= WANTED:
                break
        ranked, repeats = in_order(fitting, tags, seconds)
        if repeats:
            notes["left_out"]["same_song"] = repeats
        return ranked, notes

    def acquire(self, candidates, directory, cancel, *, wanted=WANTED, words="", ready=lambda track: None):
        """Fetch tracks in order until enough of them can be used: decoded, long enough, not silent.

        Returns (tracks, reference, issues, how many candidates were looked at). ready is told each one as it comes.
        """
        directory.mkdir(mode=0o700, exist_ok=True)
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
        ears = listener()
        # Something that listens needs more to choose from than what is kept.
        enough = wanted * 2 if ears else wanted
        kept, issues, sounds, used = [], [], set(), 0
        for candidate in candidates[: _TRIES * (2 if ears else 1)]:
            if len(kept) >= enough:
                break
            used += 1
            path = None
            try:
                current = candidate
                if time.time() - candidate.get("confirmed_at", 0) > _CONFIRMED_FOR:
                    # Its terms may have changed since it was found.
                    current = self.confirm(candidate["source_url"], cancel, candidate["title"], candidate["creator"])
                path = directory / ("music-" + digest(current["catalog_id"])[:24] + current["suffix"])
                path.unlink(missing_ok=True)
                self._politely(current["download_url"], cancel, limit=_LARGEST_SONG, destination=path)
                assets, _ = inspect_library("music", reference, cancel, lambda _: None, only={path.name})
                if not assets:
                    raise ValueError("not_decoded")
                asset = assets[0]
                fault = measured_fault(asset, current)
                if fault is None and asset["fingerprint"] in sounds:
                    fault = "same_song"
                if fault is not None:
                    raise ValueError(fault)
                sounds.add(asset["fingerprint"])
                asset["name"] = current["title"]
                asset["tags"] = current["tags"]
                asset["genres"] = current["genres"]
                asset["matched_tags"] = candidate.get("matched_tags", [])
                asset["instrumental"] = current.get("instrumental")
                asset["found_by"] = candidate.get("found_by")
                asset["provenance"] = {
                    k: current[k]
                    for k in (
                        "catalog_id",
                        "title",
                        "creator",
                        "source_url",
                        "license",
                        "license_version",
                        "license_url",
                        "attribution",
                        "site",
                    )
                } | {
                    "retrieved_at": utc_now(),
                    "verification": "not_confirmed" if current["license"] == UNCONFIRMED else "stated_by_source",
                    "changes": "Clipen 將本曲截取、調整音量並混入影片。",
                }
                kept.append((path, asset))
                self.known.shown(current["catalog_id"])
                if not ears:
                    ready(asset)
            except Exception as error:
                if path is not None:
                    path.unlink(missing_ok=True)
                if cancel.is_set():
                    raise
                if isinstance(error, Refused) or isinstance(error, HTTPError) and error.code in {404, 410}:
                    self.known.forget(candidate["catalog_id"])
                issues.append(
                    {"code": "candidate_unavailable", "title": candidate["title"], "reason": str(error)[:120]}
                )
        if ears:
            kept = nearest_first(kept, words, ears)
            for path, _ in kept[wanted:]:
                path.unlink(missing_ok=True)
            kept = kept[:wanted]
            for _, asset in kept:
                ready(asset)
        if kept:
            # What was consulted, as it stood; later changes on the sites do not rewrite this record.
            (directory / "sources.json").write_text(
                encoded({"sources": [a["provenance"] for _, a in kept], "issues": issues}), encoding="utf-8"
            )
        return [asset for _, asset in kept], reference, issues, used


def described(candidate):
    """The words a song's own description holds."""
    return [*candidate["tags"], *(g.lower() for g in candidate["genres"]), candidate["title"].lower()]


def same_song(title, creator):
    """What two entries of one song share: Sunrise, Sunrise (60s) and Sunrise - Short Version are one."""
    name = re.sub(r"[(\[].*?[)\]]", " ", title.lower())
    name = re.sub(r"\s[-–—]\s.*\b(version|edit|mix|remaster(ed)?|instrumental|loop|short|long)\b.*$", " ", name)
    return re.sub(r"[\W_]+", " ", name).strip() or title.lower().strip(), creator.lower().strip()


def in_order(candidates, tags, seconds=None):
    """The tracks whose own description fits most of the tags first, one entry a song, no maker crowding out the rest.

    This orders what the catalogue says; it is not a judgement of the music. Returns them and how many repeats fell out.
    """
    songs, repeats = {}, 0
    for order, candidate in enumerate(candidates):
        words = described(candidate)
        matched = [t for t in tags if carries(t, words)]
        # The first tag matters most; a song that lasts the whole film needs no second one.
        fits = sum(1 - 0.1 * tags.index(t) for t in matched)
        lasts = seconds is not None and (candidate["duration_seconds"] or 0) >= seconds
        # Between equals, one that other films were not offered yet.
        entry = (-fits, not lasts, candidate.get("shown", 0), order, {**candidate, "matched_tags": matched})
        key = same_song(candidate["title"], candidate["creator"])
        if key in songs:
            repeats += 1
        if key not in songs or entry[:4] < songs[key][:4]:
            songs[key] = entry
    ranked = [entry[4] for entry in sorted(songs.values(), key=lambda e: e[:4])]
    makers, front, back = {}, [], []
    for candidate in ranked:
        maker = candidate["creator"].lower()
        makers[maker] = makers.get(maker, 0) + 1
        (front if makers[maker] <= 2 else back).append(candidate)
    return front + back, repeats


def measured_fault(asset, candidate):
    """Why a fetched track cannot be used, from the file itself; None when nothing is wrong with it."""
    if asset["duration_seconds"] < 30:
        return "too_short"
    # A preview or a broken transfer: much less sound than the catalogue lists.
    if candidate["duration_seconds"] and asset["duration_seconds"] < candidate["duration_seconds"] * 0.6:
        return "cut_short"
    if asset.get("rms_db", 0) < -42:
        return "almost_silent"
    if (asset.get("sample_rate") or 44100) < 32000 or (asset.get("bit_rate") or 128000) < 80000:
        return "poor_sound"
    return None
