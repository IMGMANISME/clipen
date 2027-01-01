"""How a song's page is read: what is confirmed, what is only possible, and what is left out."""

import json
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlsplit

from clipen.finishing.catalog import Moved, PublicMusicCatalog, checked_url
from clipen.finishing.known_songs import KnownSongs
from clipen.finishing.music_sites import Refused, licence, past_a_search, read_page

BY = "https://creativecommons.org/licenses/by/4.0/"
PIECES = [
    {
        "title": "Quiet Harbour",
        "filename": "Quiet Harbour.mp3",
        "length": "00:03:05",
        "instruments": "Piano, Strings",
        "genre": "22",
        "bpm": "80",
        "description": "Good for a podcast, or a calm evening.",
        "feel": "Calming, Relaxed",
        "isrc": "USUAN0000001",
    },
    {"title": "Choir Hall", "filename": "c.mp3", "length": "00:02:00", "instruments": "Choir", "isrc": "USUAN0000002"},
]
UPLOAD = {
    "upload_id": 4312,
    "upload_name": "Slow Morning",
    "user_name": "maker",
    "user_real_name": "A Maker",
    "file_page_url": "http://ccmixter.org/files/maker/4312",
    "license_url": "http://creativecommons.org/licenses/by/3.0/",
    "upload_tags": ",instrumental,piano,chill,",
    "files": [
        {"download_url": "http://ccmixter.org/content/maker/slow.flac"},
        {"download_url": "http://ccmixter.org/content/maker/slow.mp3", "file_format_info": {"ps": "2:31"}},
    ],
}


class Sites(PublicMusicCatalog):
    """The sites, as far as their published descriptions say how they answer."""

    pause = 0

    def __init__(self, pages=None, robots=""):
        folder = tempfile.mkdtemp()
        unittest.addModuleCleanup(shutil.rmtree, folder, True)
        super().__init__(KnownSongs(Path(folder) / "known.json"))
        self.pages, self.robots, self.asked = pages or {}, robots, []

    def fetch(self, url, cancel, *, limit=None, destination=None, follow=True):
        self.asked.append(url)
        if url.endswith("/robots.txt"):
            if self.robots is None:
                raise HTTPError(url, 403, "no", {}, None)
            return self.robots.encode()
        if url.endswith("pieces.json"):
            return json.dumps(PIECES).encode()
        if url.startswith("https://ccmixter.org/api/query"):
            asked = parse_qs(urlsplit(url).query)
            return json.dumps([UPLOAD] if asked.get("ids", ["4312"]) == ["4312"] else []).encode()
        answer = self.pages.get(url)
        if isinstance(answer, Moved):
            raise answer
        if answer is None:
            raise HTTPError(url, 404, "gone", {}, None)
        return answer.encode() if isinstance(answer, str) else json.dumps(answer).encode()

    def read(self, url, title="", creator=""):
        with patch("clipen.finishing.catalog.checked_url"):
            return self.confirm(url, threading.Event(), title, creator)


def page(body, head=""):
    return f"<html><head><title>Slow Morning | Maker</title>{head}</head><body>{body}</body></html>"


FILE = '<a href="/music/slow-morning.mp3">Download Slow Morning</a>'


class KnownSiteTests(unittest.TestCase):
    def test_incompetech_is_read_from_its_own_list_which_is_fetched_once(self):
        sites = Sites()
        song = sites.read("https://incompetech.com/music/royalty-free/index.html?isrc=USUAN0000001")
        self.assertEqual((song["title"], song["creator"], song["license"]), ("Quiet Harbour", "Kevin MacLeod", "by"))
        self.assertEqual(song["duration_seconds"], 185)
        self.assertTrue(song["download_url"].endswith("/mp3-royaltyfree/Quiet%20Harbour.mp3"))
        # An AI may only know the name.
        again = sites.read("https://incompetech.com/music/royalty-free/", "quiet harbour")
        self.assertEqual(again["catalog_id"], song["catalog_id"])
        self.assertEqual(len(sites.asked), 1)
        for url, title in (("https://incompetech.com/", "No Such Song"), ("https://incompetech.com/", "Choir Hall")):
            with self.assertRaises(Refused):
                sites.read(url, title)

    def test_ccmixter_gives_the_maker_the_terms_and_the_file(self):
        song = Sites().read("https://ccmixter.org/files/maker/4312")
        self.assertEqual((song["title"], song["creator"]), ("Slow Morning", "A Maker"))
        self.assertEqual((song["license"], song["license_version"], song["duration_seconds"]), ("by", "3.0", 151))
        self.assertEqual(song["download_url"], "https://ccmixter.org/content/maker/slow.mp3")
        self.assertTrue(song["instrumental"])
        with self.assertRaises(Refused):
            Sites().read("https://ccmixter.org/files/maker/99")

    def test_wikimedia_commons_and_internet_archive(self):
        class Commons(Sites):
            about = {
                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"},
                "Artist": {"value": "<a>Li</a>"},
            }

            def fetch(self, url, cancel, **more):
                assert unquote(urlsplit(url).query).count("File:Slow+song.ogg"), url
                info = {
                    "url": "https://upload.wikimedia.org/a/Slow_song.ogg",
                    "duration": 95.5,
                    "extmetadata": self.about,
                }
                return json.dumps({"query": {"pages": [{"imageinfo": [info]}]}}).encode()

        song = Commons().read("https://commons.wikimedia.org/wiki/File:Slow_song.ogg")
        self.assertEqual(
            (song["title"], song["creator"], song["license"], song["suffix"]), ("Slow song", "Li", "by", ".ogg")
        )
        with patch.dict(Commons.about, {"LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0"}}):
            with self.assertRaises(Refused):
                Commons().read("https://commons.wikimedia.org/wiki/File:Slow_song.ogg")

        files = [
            {"name": "01 Dawn.mp3", "title": "Dawn", "length": "3:10", "format": "VBR MP3"},
            {"name": "02 Dusk.mp3", "title": "Dusk", "length": "200.5", "format": "VBR MP3"},
            {"name": "cover.jpg"},
        ]
        item = {"metadata": {"creator": "Band", "licenseurl": BY, "subject": ["ambient"]}, "files": files}
        archive = Sites({"https://archive.org/metadata/an-album": item})
        song = archive.read("https://archive.org/details/an-album", "Dusk")
        self.assertEqual((song["title"], song["duration_seconds"], song["license"]), ("Dusk", 200.5, "by"))
        # The song's own address names the song, so it is read again without a title.
        self.assertEqual(archive.read(song["source_url"])["catalog_id"], song["catalog_id"])
        with self.assertRaisesRegex(Refused, "which_song"):
            archive.read("https://archive.org/details/an-album", "Noon")
        del item["metadata"]["licenseurl"]
        self.assertEqual(archive.read("https://archive.org/details/an-album", "Dusk")["license"], "unconfirmed")
        item["metadata"]["rights"] = "All rights reserved."
        with self.assertRaisesRegex(Refused, "license"):
            archive.read("https://archive.org/details/an-album", "Dusk")


class PageTests(unittest.TestCase):
    url = "https://maker.example.org/songs/slow-morning"

    def terms(self, body, head=""):
        return read_page(self.url, page(body, head), "Slow Morning", "Someone")["license"]

    def test_three_states(self):
        # Stated by the page of its own content, or of the recording itself: confirmed.
        self.assertEqual(self.terms(f'{FILE}<a rel="license" href="{BY}">CC BY</a>'), "by")
        data = {
            "@type": "AudioObject",
            "name": "Slow Morning",
            "contentUrl": "/a.mp3",
            "license": BY,
            "duration": "PT2M5S",
        }
        found = read_page(self.url, page("", f'<script type="application/ld+json">{json.dumps(data)}</script>'))
        self.assertEqual((found["license"], found["duration_seconds"]), ("by", 125))
        # Said unclearly, or not at all: usable, and marked.
        for body in (
            FILE,
            f'{FILE}<a href="{BY}">Creative Commons</a>',
            f"{FILE}<p>Royalty free music for your videos.</p><footer>© 2026 All rights reserved</footer>",
            f'{FILE}<a rel="license" href="{BY}">x</a><a rel="license" href="https://creativecommons.org/licenses/by/3.0/">y</a>',
        ):
            with self.subTest(body=body):
                self.assertEqual(self.terms(body), "unconfirmed")
        # Forbidden: left out.
        for body in (
            f"{FILE}<footer>© 2026 Maker. All rights reserved.</footer>",
            f"{FILE}<p>版權所有，不得轉載</p>",
            f'{FILE}<a rel="license" href="https://creativecommons.org/licenses/by-nc/4.0/">x</a>',
            f'{FILE}<a href="https://creativecommons.org/licenses/by-nd/4.0/">x</a>',
        ):
            with self.subTest(body=body), self.assertRaisesRegex(Refused, "license"):
                self.terms(body)

    def test_an_unconfirmed_song_says_so_in_its_credit(self):
        song = read_page(self.url, page(FILE), "Slow Morning", "Someone")
        self.assertIn("授權狀態未確認", song["attribution"])
        self.assertIn(self.url, song["attribution"])
        self.assertEqual(song["license_url"], "")
        self.assertIsNone(song["instrumental"])

    def test_only_a_file_the_page_links_to_and_only_the_song_meant(self):
        for body, reason in (
            ("<p>Listen</p>", "no_file"),
            ('<audio src="/stream/slow.mp3"></audio>', "no_file"),
            ('<a href="/buy">Slow Morning</a>', "no_file"),
            ('<a href="/a.mp3">Dawn</a><a href="/b.mp3">Dusk</a>', "which_song"),
        ):
            with self.subTest(body=body), self.assertRaisesRegex(Refused, reason):
                self.terms(body)
        both = page('<a href="/a.mp3">Dawn</a><a href="/b.mp3">Slow Morning</a>')
        self.assertEqual(read_page(self.url, both, "Slow Morning")["download_url"], "https://maker.example.org/b.mp3")
        # Among others of the same maker: by the page's own name, or when the AI wrote more than the name.
        more = page('<a href="/dawn.mp3">Get</a><a href="/slow-morning.mp3">Get</a>')
        for title in ("The Morning Song", "Slow Morning by A Maker", ""):
            with self.subTest(title=title):
                self.assertTrue(read_page(self.url, more, title)["download_url"].endswith("/slow-morning.mp3"))

    def test_an_ais_word_never_becomes_a_licence_or_an_instruction(self):
        song = read_page(self.url, page(FILE), "Slow Morning CC BY 4.0", "CC0")
        self.assertEqual(song["license"], "unconfirmed")

    def test_licence_addresses(self):
        for url in (
            "https://creativecommons.org/publicdomain/zero/1.0/",
            "http://creativecommons.org/licenses/by/2.5/tw/",
        ):
            self.assertIn(licence(url)["license"], {"cc0", "by"})
        for url in (
            "https://creativecommons.org.evil.example/licenses/by/4.0/",
            "https://creativecommons.org/about",
            "",
        ):
            self.assertIsNone(licence(url))
        for kind in ("by-sa", "by-nc", "by-nd", "by-nc-sa", "sampling+"):
            with self.assertRaises(Refused):
                licence(f"https://creativecommons.org/licenses/{kind}/4.0/")


class ReachTests(unittest.TestCase):
    url = "https://maker.example.org/songs/slow-morning"

    def test_a_sites_own_rules_for_programs_are_kept(self):
        pages = {self.url: page(FILE)}
        self.assertEqual(Sites(pages).read(self.url, "Slow Morning")["title"], "Slow Morning")
        for robots, why in (
            ("User-agent: *\nDisallow: /songs", "site_rules"),
            ("User-agent: *\nDisallow: /music", "site_rules"),
            # The rules themselves are kept from programs: that is a no as well, and said as what it is.
            (None, "turned_away"),
        ):
            with self.subTest(robots=robots), self.assertRaisesRegex(Refused, why):
                Sites(pages, robots).read(self.url, "Slow Morning")

    def test_a_search_engines_own_link_is_never_followed_only_read(self):
        # What Gemini's search hands the model: the site asks programs not to follow these.
        for url in (
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQabc",
            "https://www.bing.com/ck/a?!&&p=abc",
            "https://www.google.com/url?sa=t&q=javascript:alert(1)",
        ):
            sites = Sites()
            with self.subTest(url=url), self.assertRaisesRegex(Refused, "search_link"):
                sites.read(url, "Slow Morning")
            self.assertEqual(sites.asked, [])
        # One that has the page's address in itself is read for it, and nobody is asked.
        for link in (
            f"https://www.google.com/url?q={quote(self.url, safe='')}",
            f"https://duckduckgo.com/l/?uddg={quote(self.url, safe='')}",
        ):
            sites = Sites({self.url: page(FILE)})
            self.assertEqual(sites.read(link, "Slow Morning")["source_url"], self.url)
            self.assertFalse(any("google" in u or "duckduckgo" in u for u in sites.asked))
        self.assertEqual(past_a_search("https://www.google.org/url-guide"), "https://www.google.org/url-guide")
        self.assertRaises(Refused, Sites().read, "https://www.google.com/url?q=https://youtu.be/x")

    def test_a_page_that_moved_is_read_where_it_is_now_under_the_rules_there(self):
        old = "https://old.example.org/x"
        song = Sites({old: Moved(self.url), self.url: page(FILE)}).read(old, "Slow Morning")
        self.assertEqual(song["source_url"], self.url)
        self.assertEqual(song["download_url"], "https://maker.example.org/music/slow-morning.mp3")
        # To a library Clipen knows: read there as that library publishes it.
        song = Sites({old: Moved("https://ccmixter.org/files/maker/4312")}).read(old)
        self.assertEqual(song["site"], "ccmixter.org")
        with self.assertRaisesRegex(Refused, "site"):
            Sites({old: Moved("https://soundcloud.com/a/b")}).read(old)
        with self.assertRaisesRegex(Refused, "site_rules"):
            Sites({old: Moved(self.url), self.url: page(FILE)}, "User-agent: *\nDisallow: /songs").read(old)
        with self.assertRaisesRegex(Refused, "unreadable"):
            Sites({old: Moved(old)}).read(old)

    def test_a_list_leads_to_the_songs_own_page_on_the_same_site_and_no_further(self):
        library = "https://www.maker.example.org/library"
        listed = (
            '<a href="/library/dawn">Dawn</a><a href="https://maker.example.org/songs/slow-morning">Slow Morning</a>'
        )
        pages = {library: page(listed), self.url: page(FILE)}
        self.assertEqual(Sites(pages).read(library, "Slow Morning")["source_url"], self.url)
        for body in (
            '<a href="https://elsewhere.example/slow-morning">Slow Morning</a>',
            '<a href="/a">Slow Morning</a><a href="/b">Slow Morning</a>',
            '<a href="/a">Dawn</a>',
        ):
            sites = Sites({library: page(body)})
            with self.subTest(body=body), self.assertRaisesRegex(Refused, "no_file"):
                sites.read(library, "Slow Morning")
            self.assertEqual(len([u for u in sites.asked if "robots" not in u]), 1)
        # One step, never a walk through the site.
        around = {
            library: page('<a href="/two">Slow Morning</a>'),
            "https://www.maker.example.org/two": page('<a href="/three">Slow Morning</a>'),
        }
        with self.assertRaisesRegex(Refused, "no_file"):
            Sites(around).read(library, "Slow Morning")

    def test_sites_are_read_side_by_side_and_one_site_never_twice_at_once(self):
        class Slow(Sites):
            now, most, by_site, clash = 0, 0, {}, False
            guard = threading.Lock()

            def fetch(self, url, cancel, **more):
                host = urlsplit(url).hostname
                with self.guard:
                    self.now, self.by_site[host] = self.now + 1, self.by_site.get(host, 0) + 1
                    self.most, self.clash = max(self.most, self.now), self.clash or self.by_site[host] > 1
                time.sleep(0.02)
                with self.guard:
                    self.now, self.by_site[host] = self.now - 1, self.by_site[host] - 1
                return super().fetch(url, cancel, **more)

        urls = [f"https://m{n % 4}.example.org/songs/slow-morning-{n}" for n in range(12)]
        sites = Slow({u: page(FILE) for u in urls[:-1]})
        with patch("clipen.finishing.catalog.checked_url"):
            answers = sites.confirm_each([{"page_url": u} for u in urls], threading.Event())
        self.assertEqual([song["source_url"] for song, _ in answers[:-1]], urls[:-1])
        self.assertEqual(answers[-1][1]["reason"], "gone")
        self.assertGreater(sites.most, 1)
        self.assertFalse(sites.clash)

    def test_places_that_only_play_songs_are_never_asked(self):
        for url in (
            "https://www.youtube.com/watch?v=1",
            "https://soundcloud.com/a/b",
            "https://a.bandcamp.com/track/b",
            "https://freemusicarchive.org/music/a/b",
        ):
            sites = Sites()
            with self.subTest(url=url), self.assertRaisesRegex(Refused, "site"):
                sites.read(url)
            self.assertEqual(sites.asked, [])

    def test_network_destinations_are_public(self):
        for url in (
            "http://example.org/a",
            "https://127.0.0.1/a",
            "https://localhost/a",
            "https://example.org:8080/a",
            "https://user:secret@example.org/a",
            "https://youtube.com/a",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                checked_url(url)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.4", 443))]):
            with self.assertRaises(ValueError):
                checked_url("https://example.org/a")

    def test_one_page_that_fails_never_stops_the_others(self):
        sites = Sites({self.url: page(FILE)})
        named = [{"page_url": u} for u in ("https://gone.example.org/x", self.url, "nonsense", "https://youtu.be/x")]
        with patch("clipen.finishing.catalog.checked_url"):
            answers = sites.confirm_each(named, threading.Event())
        self.assertEqual([song and song["source_url"] for song, _ in answers], [None, self.url, None, None])
        self.assertEqual([page and page["reason"] for _, page in answers], ["gone", None, "unreadable", "site"])
        self.assertEqual(answers[0][1]["detail"], "HTTP 404")

    def test_open_libraries_are_asked_for_kinds_of_music_only(self):
        sites = Sites()
        found, notes = sites.look(["piano", "calm"], threading.Event())
        self.assertEqual({s["title"] for s in found}, {"Quiet Harbour", "Slow Morning"})
        self.assertEqual(notes["unreached"], [])
        asked = [parse_qs(urlsplit(u).query) for u in sites.asked if "api/query" in u]
        self.assertEqual([a["tags"] for a in asked], [["instrumental piano"], ["instrumental calm"]])
        self.assertTrue(all(re.fullmatch(r"[\w ]+", a["tags"][0]) and a["lic"] == ["by"] for a in asked))


if __name__ == "__main__":
    unittest.main()
