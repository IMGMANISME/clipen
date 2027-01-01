"""Music sites as Clipen reads them: whether a song is there, who made it, its terms, and the file the site offers.

An AI may name a page; what is kept about the song comes from the page or from the site's own public data, never from
the AI. Four sites publish such data, and two of them can also be searched by kind of music, with no daily allowance
that they mention. Any other page is read as a page.

A song is confirmed when the site itself states terms that allow a film to use it. When the page says nothing clear
the song may be used but is marked as not confirmed. When the page forbids it, it is left out."""

from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit
from uuid import NAMESPACE_URL, uuid5

UNCONFIRMED = "unconfirmed"
AUDIO_SUFFIXES = {".mp3", ".ogg", ".oga", ".m4a", ".flac", ".wav", ".aac", ".opus"}
_LONGEST, _SHORTEST = 3600, 30

# Places that play songs but do not hand out the file, and one whose terms refuse programs.
_NOT_A_SOURCE = (
    "youtube.com",
    "youtu.be",
    "googlevideo.com",
    "vimeo.com",
    "tiktok.com",
    "bilibili.com",
    "facebook.com",
    "instagram.com",
    "spotify.com",
    "scdn.co",
    "music.apple.com",
    "itunes.apple.com",
    "soundcloud.com",
    "sndcdn.com",
    "bandcamp.com",
    "bcbits.com",
    "deezer.com",
    "tidal.com",
    "mixcloud.com",
    "music.amazon.com",
    # Free Music Archive's terms refuse automated requests, and it no longer has an interface for programs.
    "freemusicarchive.org",
)

# What a track says of itself when it is not music to lay under a film.
_SUNG = {"vocal", "vocals", "voice", "voices", "singer", "singing", "song with lyrics", "lyrics", "rap", "acapella"}
_SUNG |= {"acappella", "male vocals", "female vocals", "spoken word"}
_NOT_MUSIC = {
    "field recording",
    "sound effect",
    "sound effects",
    "sfx",
    "podcast",
    "audiobook",
    "speech",
    "spoken",
    "interview",
    "test tone",
}


class Refused(ValueError):
    """Why a page's song cannot be used: a short code."""


def on_site(url, *names):
    host = (urlsplit(url).hostname or "").lower()
    return any(host == name or host.endswith("." + name) for name in names)


def not_a_source(url):
    return on_site(url, *_NOT_A_SOURCE)


def site_of(url):
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def past_a_search(url):
    """The page a search engine's own link leads to, when the link says so itself. Refused when it does not: the
    engines ask programs not to follow those (Gemini's search answers with vertexaisearch.cloud.google.com links)."""
    parts = urlsplit(url)
    asked = parse_qs(parts.query)
    if parts.path == "/url" and re.fullmatch(r"(www\.)?google\.[a-z.]{2,6}", parts.hostname or ""):
        inside = asked.get("q") or asked.get("url")
    elif on_site(url, "duckduckgo.com") and parts.path.startswith("/l/"):
        inside = asked.get("uddg")
    elif on_site(url, "vertexaisearch.cloud.google.com") or on_site(url, "bing.com") and parts.path.startswith("/ck/"):
        inside = None
    else:
        return url
    if not inside or not re.match(r"https?://", inside[0]):
        raise Refused("search_link")
    return _https(inside[0])


# Terms


def licence(url):
    """{license, license_version, license_url} for terms that let a film use the song and be shared freely; Refused
    for a Creative Commons licence that does not; None when the address is not a licence at all."""
    parts = urlsplit(str(url or "").strip())
    if not (parts.hostname or "").lower().endswith("creativecommons.org"):
        return None
    path = parts.path.lower()
    if found := re.match(r"/publicdomain/(zero|mark)/1\.0(/|$)", path):
        kind = found[1]
        return {
            "license": "cc0" if kind == "zero" else "pd",
            "license_version": "1.0",
            "license_url": f"https://creativecommons.org/publicdomain/{kind}/1.0/",
        }
    if found := re.match(r"/licenses/([a-z+-]+)/(\d\.\d)(/|$)", path):
        # Not for sale, no changes, or sharing alike would bind the whole film.
        if found[1] != "by":
            raise Refused("license")
        return {
            "license": "by",
            "license_version": found[2],
            "license_url": f"https://creativecommons.org/licenses/by/{found[2]}/",
        }
    return None


def _unknown_terms():
    return {"license": UNCONFIRMED, "license_version": "", "license_url": ""}


def _plain(value, limit=200):
    """Text a page wrote, as one line without markup."""
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", str(value or ""))).split())[:limit]


def song(page, download, title, creator, terms, *, site, seconds=None, tags=(), genres=(), instrumental=None):
    """One song as the rest of Clipen knows it, or Refused. instrumental: whether the site says so; None when it is silent."""
    title, creator = _plain(title), _plain(creator)
    if not title or not creator:
        raise Refused("incomplete")
    if seconds is not None and not _SHORTEST <= seconds <= _LONGEST:
        raise Refused("length")
    tags = [t for t in dict.fromkeys(_plain(t, 60).lower().replace("_", " ") for t in tags) if t][:80]
    if _NOT_MUSIC & set(tags):
        raise Refused("not_music")
    if _SUNG & set(tags):
        raise Refused("may_have_singing")
    if urlsplit(page).scheme != "https" or urlsplit(download).scheme != "https":
        raise Refused("source")
    suffix = PurePosixPath(unquote(urlsplit(download).path)).suffix.lower()
    if suffix not in AUDIO_SUFFIXES:
        raise Refused("no_file")
    named = "授權狀態未確認 / license not confirmed" if terms["license"] == UNCONFIRMED else terms["license_url"]
    return {
        "catalog_id": str(uuid5(NAMESPACE_URL, page)),
        "title": title,
        "creator": creator,
        "duration_seconds": seconds,
        "source_url": page,
        "download_url": download,
        "suffix": ".ogg" if suffix == ".oga" else suffix,
        **terms,
        "attribution": f"{title} — {creator}. {named} {page}",
        "site": site,
        "instrumental": instrumental,
        "tags": tags,
        "genres": [_plain(g, 60) for g in genres][:12],
    }


def _seconds(value):
    """Seconds from 245.3, "4:05" or "00:04:05"; None when it is none of these."""
    try:
        total = 0.0
        for part in str(value).strip().split(":"):
            total = total * 60 + float(part)
        return total or None
    except ValueError:
        return None


# incompetech: Kevin MacLeod's own catalogue, one file for programs to read


class Incompetech:
    name = "incompetech.com"
    root = "https://incompetech.com/music/royalty-free/"
    list_url = root + "pieces.json"

    def is_page(self, url):
        return on_site(url, self.name)

    def read(self, url, ask, title=""):
        asked = {k.lower(): v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        wanted = _name(title or asked.get("title") or "")
        for piece in ask.kept(self.list_url):
            if not isinstance(piece, dict):
                continue
            if asked.get("isrc") and asked["isrc"] == piece.get("isrc") or wanted and wanted == _name(piece["title"]):
                return self._song(piece)
        raise Refused("not_there")

    def search(self, tags, ask):
        found = []
        for piece in ask.kept(self.list_url):
            try:
                found.append(self._song(piece))
            except (Refused, KeyError, TypeError, AttributeError):
                continue
        return found

    def _song(self, piece):
        played = [w.strip() for w in str(piece.get("instruments") or "").split(",")]
        felt = [w.strip() for w in str(piece.get("feel") or "").split(",")]
        told = re.findall(r"[a-z]{4,}", str(piece.get("description") or "").lower())[:40]
        if any(re.search(r"\b(voice|vocal|choir|sing)", w, re.IGNORECASE) for w in played):
            raise Refused("may_have_singing")
        page = f"{self.root}index.html?{urlencode({'isrc': piece['isrc']})}" if piece.get("isrc") else self.root
        if page == self.root:
            raise Refused("incomplete")
        return song(
            page,
            self.root + "mp3-royaltyfree/" + quote(piece["filename"]),
            piece["title"],
            "Kevin MacLeod",
            licence("https://creativecommons.org/licenses/by/4.0/"),
            site=self.name,
            seconds=_seconds(piece.get("length")),
            # Its list names every instrument, so one without a voice is instrumental.
            tags=[*felt, *played, *(w for w in told if w not in _SUNG | _NOT_MUSIC)],
            instrumental=True,
        )


# ccMixter: its Query API is "open, publicly available", its About page says


class CcMixter:
    name = "ccmixter.org"
    api = "https://ccmixter.org/api/query?"

    def is_page(self, url):
        return on_site(url, self.name)

    def read(self, url, ask, title=""):
        found = re.search(r"/files/[^/]+/(\d+)", urlsplit(url).path)
        if not found:
            raise Refused("not_there")
        rows = ask.json(self.api + urlencode({"f": "json", "ids": found[1]}))
        if not isinstance(rows, list) or not rows:
            raise Refused("not_there")
        return self._song(rows[0])

    def search(self, tags, ask):
        """Instrumental tracks a film may use, for each kind of music."""
        found = []
        for tag in tags:
            words = "instrumental " + tag.replace("-", "").replace(" ", "_")
            asked = {"f": "json", "tags": words, "type": "all", "lic": "by", "sort": "rank", "limit": 40}
            rows = ask.json(self.api + urlencode(asked))
            for row in rows if isinstance(rows, list) else ():
                try:
                    found.append(self._song(row))
                except (Refused, KeyError, TypeError, AttributeError):
                    continue
        return found

    def _song(self, row):
        terms = licence(row.get("license_url"))
        if terms is None:
            terms = _unknown_terms()
        files = [f for f in row.get("files") or () if isinstance(f, dict) and f.get("download_url")]
        files.sort(key=lambda f: not str(f["download_url"]).lower().endswith(".mp3"))
        if not files:
            raise Refused("no_file")
        about = files[0].get("file_format_info")
        tags = [t for t in str(row.get("upload_tags") or "").split(",") if t.strip()]
        return song(
            _https(row.get("file_page_url") or f"https://ccmixter.org/files/{row['user_name']}/{row['upload_id']}"),
            _https(files[0]["download_url"]),
            row.get("upload_name"),
            row.get("user_real_name") or row.get("user_name"),
            terms,
            site=self.name,
            seconds=_seconds(about.get("ps")) if isinstance(about, dict) else None,
            tags=tags,
            instrumental=True if "instrumental" in {t.strip().lower() for t in tags} else None,
        )


# Wikimedia Commons


class Commons:
    name = "commons.wikimedia.org"

    def is_page(self, url):
        return on_site(url, self.name) and "File:" in unquote(urlsplit(url).path + urlsplit(url).query)

    def read(self, url, ask, title=""):
        named = re.search(r"(File:[^&#]+)", unquote(urlsplit(url).path + "?" + urlsplit(url).query))[1].replace(
            "_", " "
        )
        asked = {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "titles": named,
            "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata",
        }
        answer = ask.json("https://commons.wikimedia.org/w/api.php?" + urlencode(asked))
        info = ((answer.get("query") or {}).get("pages") or [{}])[0].get("imageinfo")
        if not info:
            raise Refused("not_there")
        about = {k: v.get("value") for k, v in (info[0].get("extmetadata") or {}).items() if isinstance(v, dict)}
        terms = licence(about.get("LicenseUrl"))
        code = str(about.get("License") or "").lower()
        if terms is None and code.startswith(("pd", "cc0")):
            terms = {
                "license": "cc0" if code.startswith("cc0") else "pd",
                "license_version": "",
                "license_url": "https://commons.wikimedia.org/wiki/" + quote(named.replace(" ", "_")),
            }
        page = "https://commons.wikimedia.org/wiki/" + quote(named.replace(" ", "_"))
        return song(
            page,
            _https(info[0]["url"]),
            PurePosixPath(named.removeprefix("File:")).stem,
            about.get("Artist") or about.get("Credit"),
            terms or _unknown_terms(),
            site=self.name,
            seconds=_seconds(info[0].get("duration")),
            tags=str(about.get("Categories") or "").split("|"),
        )


# Internet Archive


class InternetArchive:
    name = "archive.org"

    def is_page(self, url):
        return on_site(url, self.name) and re.match(r"/(details|download)/[^/]+", urlsplit(url).path)

    def read(self, url, ask, title=""):
        parts = [unquote(p) for p in urlsplit(url).path.split("/") if p]
        item, inner = parts[1], "/".join(parts[2:])
        answer = ask.json(f"https://archive.org/metadata/{quote(item, safe='')}")
        about = answer.get("metadata") if isinstance(answer, dict) else None
        if not isinstance(about, dict):
            raise Refused("not_there")
        terms = licence(about.get("licenseurl"))
        if terms is None:
            if _forbids(str(about.get("rights") or "")):
                raise Refused("license")
            terms = _unknown_terms()
        files = [
            f
            for f in answer.get("files") or ()
            if isinstance(f, dict)
            and PurePosixPath(str(f.get("name"))).suffix.lower() in AUDIO_SUFFIXES
            and "sample" not in str(f.get("format")).lower()
            and f.get("private") != "true"
        ]
        chosen = [f for f in files if inner and f["name"] == inner] or _titled(
            files, title, lambda f: f.get("title") or PurePosixPath(f["name"]).stem
        )
        if not chosen:
            raise Refused("which_song")
        chosen.sort(key=lambda f: not f["name"].lower().endswith(".mp3"))
        file, subject = chosen[0], about.get("subject") or []
        creator = file.get("artist") or file.get("creator") or about.get("creator")
        return song(
            f"https://archive.org/details/{quote(item, safe='')}/{quote(file['name'])}",
            f"https://archive.org/download/{quote(item, safe='')}/{quote(file['name'])}",
            file.get("title") or PurePosixPath(file["name"]).stem,
            ", ".join(map(str, creator)) if isinstance(creator, list) else creator,
            terms,
            site=self.name,
            seconds=_seconds(file.get("length")),
            tags=subject if isinstance(subject, list) else re.split(r"[;,]", str(subject)),
        )


# Any other page

_OPEN_WORDS = re.compile(
    r"royalty[- ]free|free to use|free for (?:commercial|personal|any)|creative commons|public domain|copyright[- ]free|"
    r"free download|no attribution|free music|免費(?:使用|商用|下載|音樂)|無版權|免版稅|可商用|公有領域|フリー(?:BGM|音楽|素材)",
    re.IGNORECASE,
)
_CLOSED_WORDS = re.compile(
    r"all rights reserved|版權所有|著作權所有|不得(?:轉載|使用|下載)|無断(?:転載|使用)|"
    r"(?:personal|non-?commercial|private) use only|not (?:be )?used? (?:in|for) (?:video|film|commercial)|"
    r"(?:buy|purchase) (?:a |the )?licen[cs]e",
    re.IGNORECASE,
)


def _forbids(text):
    """Words that keep every right, with nothing on the page that gives any away."""
    return bool(_CLOSED_WORDS.search(text)) and not _OPEN_WORDS.search(text)


class _Page(HTMLParser):
    """What a page says that matters here: its name, its links, the terms it links to, and its words."""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.links, self.stated, self.linked, self.data = base, [], [], [], []
        self.meta, self.words, self.title, self._in, self._link = {}, [], "", None, None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "base" and a.get("href"):
            self.base = urljoin(self.base, a["href"])
        if tag == "meta" and (name := a.get("property") or a.get("name")):
            self.meta.setdefault(name.lower(), a.get("content", ""))
        if tag in {"a", "link"} and a.get("href"):
            address = urljoin(self.base, a["href"])
            if on_site(address, "creativecommons.org"):
                (self.stated if "license" in a.get("rel", "").lower().split() else self.linked).append(address)
            if tag == "a":
                self._link = {"url": address, "words": [a.get("title", ""), a.get("download", "")]}
                self.links.append(self._link)
        if tag in {"script", "style", "title"}:
            self._in = "ld" if a.get("type", "").lower() == "application/ld+json" else tag
            if self._in == "ld":
                self.data.append("")

    def handle_endtag(self, tag):
        if tag == "a":
            self._link = None
        if tag in {"script", "style", "title"}:
            self._in = None

    def handle_data(self, data):
        if self._in == "ld":
            self.data[-1] += data
        elif self._in == "title":
            self.title += data
        elif self._in is None:
            self.words.append(data)
            if self._link is not None:
                self._link["words"].append(data)

    def recordings(self):
        """The songs the page describes for machines (schema.org)."""
        waiting = []
        for text in self.data:
            try:
                waiting.append(json.loads(text))
            except ValueError:
                continue
        found = []
        while waiting and len(found) < 200:
            item = waiting.pop()
            if isinstance(item, list):
                waiting += item[:500]
            elif isinstance(item, dict):
                kinds = item.get("@type")
                if {"AudioObject", "MusicRecording"} & set(kinds if isinstance(kinds, list) else [str(kinds)]):
                    found.append(item)
                waiting += [v for v in item.values() if isinstance(v, (dict, list))]
        return found


def read_page(url, html, title="", creator=""):
    """The song on a page that is no known music site: only a file the page itself links to for downloading."""
    page = _Page(url)
    page.feed(html)
    page.close()
    text = " ".join(" ".join(page.words).split())
    offers = {}
    for recording in page.recordings():
        address = recording.get("contentUrl")
        if isinstance(address, str) and _is_audio(urljoin(url, address)):
            offers[_https(urljoin(url, address))] = {
                "title": recording.get("name"),
                "creator": _names(recording.get("byArtist") or recording.get("author") or recording.get("creator")),
                "terms": recording.get("license"),
                "seconds": _iso_seconds(recording.get("duration")),
            }
    for link in page.links:
        if _is_audio(link["url"]):
            offers.setdefault(_https(link["url"]), {"title": " ".join(link["words"])})
    if not offers:
        raise Refused("no_file")

    def called(pair):
        return f"{pair[1].get('title') or ''} {PurePosixPath(unquote(urlsplit(pair[0]).path)).stem}"

    # A page of its own usually ends in the song's name, whatever the AI called it.
    own = PurePosixPath(unquote(urlsplit(url).path)).stem
    chosen = _titled(list(offers.items()), title, called) or _titled(list(offers.items()), own, called)
    if not chosen:
        raise Refused("which_song")
    address, about = chosen[0]
    terms = _page_terms(page, about, text)
    named = page.meta.get("og:title") or page.title
    return song(
        url,
        address,
        # The person sees the page's own name for it where the page has one song.
        (title if title and _name(title) in _name(called(chosen[0]) + " " + named) else None)
        or about.get("title")
        or named
        or title,
        about.get("creator") or page.meta.get("author") or creator or urlsplit(url).hostname,
        terms,
        site=urlsplit(url).hostname,
        seconds=about.get("seconds"),
        tags=re.split(r"[,;]", page.meta.get("keywords", "")),
    )


def page_named(url, html, title):
    """The address of the song's own page, when this one only lists it: the one link on the same site that has its name."""
    wanted, page = _name(title), _Page(url)
    page.feed(html)
    page.close()
    named = {
        _https(link["url"]).split("#")[0]
        for link in page.links
        if wanted
        and site_of(link["url"]) == site_of(url)
        and wanted in {_name(" ".join(link["words"])), *map(_name, link["words"])}
        and not _is_audio(link["url"])
    }
    return named.pop() if len(named) == 1 and named != {url.split("#")[0]} else None


def _page_terms(page, about, text):
    """What the page states for this song, or not confirmed; Refused when it forbids the use."""
    own = about.get("terms")
    own = own.get("url") or own.get("@id") if isinstance(own, dict) else own
    # Said of the recording itself, or by the page of its main content in the form made for that.
    for stated in ([own] if isinstance(own, str) else [], page.stated):
        terms = [t for t in map(licence, dict.fromkeys(stated)) if t]
        if len({t["license_url"] for t in terms}) == 1:
            return terms[0]
    # A licence only linked to may be about something else on the page: it says no, but it does not confirm.
    allowed = refused = 0
    for address in dict.fromkeys(page.linked):
        try:
            allowed += licence(address) is not None
        except Refused:
            refused += 1
    if (refused and not allowed) or _forbids(text):
        raise Refused("license")
    return _unknown_terms()


def _is_audio(url):
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and PurePosixPath(unquote(parts.path)).suffix.lower() in AUDIO_SUFFIXES


def _https(url):
    return re.sub(r"^http://", "https://", str(url))


def _names(value):
    if isinstance(value, list):
        return ", ".join(filter(None, map(_names, value)))
    return str(value.get("name") or "") if isinstance(value, dict) else str(value or "")


def _iso_seconds(value):
    found = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", str(value or ""))
    return sum(float(n or 0) * by for n, by in zip(found.groups(), (3600, 60, 1))) or None if found else None


def _name(text):
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def _titled(entries, title, called):
    """The entries that are the song asked for; the only song there is, when nothing was named or it has another name."""
    wanted = _name(title)
    exact = [e for e in entries if wanted and _name(called(e)) == wanted]
    near = exact or [e for e in entries if wanted and f" {wanted} " in f" {_name(called(e))} "]
    if near:
        return near
    # "Slow Morning by A Maker" for a file called "Slow Morning".
    within = [e for e in entries if len(_name(called(e))) > 3 and f" {_name(called(e))} " in f" {wanted} "]
    if len({_name(called(e)) for e in within}) == 1:
        return within
    return entries if len({_name(called(e)) for e in entries}) == 1 else []


SITES = (Incompetech(), CcMixter(), Commons(), InternetArchive())
# Those that can be searched by kind of music.
LIBRARIES = SITES[:2]
