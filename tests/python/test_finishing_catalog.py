import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clipen.finishing import music_sites
from clipen.finishing.catalog import PublicMusicCatalog, in_order, measured_fault
from clipen.finishing.known_songs import KnownSongs
from clipen.finishing.music_sites import Refused, licence
from clipen.music_vocabulary import tags_in
from clipen.projects import ProjectError


def measured(name):
    """What Clipen measures of a usable song."""
    return {
        "asset_id": "music-one",
        "name": name,
        "role": "music",
        "relative_path": name,
        "fingerprint": "sound",
        "duration_seconds": 135.0,
        "rms_db": -14.0,
        "sample_rate": 44100,
        "bit_rate": 192000,
        "beats_seconds": [1.0],
    }


def known():
    """A memory of its own, never this computer's."""
    folder = tempfile.mkdtemp()
    unittest.addModuleCleanup(shutil.rmtree, folder, True)
    return KnownSongs(Path(folder) / "found-songs.json")


def song(n):
    page = f"https://maker{n}.example.org/song"
    terms = licence("https://creativecommons.org/licenses/by/4.0/")
    made = music_sites.song(page, page + ".mp3", f"Song {n}", f"Maker {n}", terms, site="example.org", tags=["calm"])
    return {**made, "confirmed_at": time.time()}


class MusicCatalogTests(unittest.TestCase):
    def test_order_follows_the_tags_and_one_song_or_maker_does_not_fill_it(self):
        def song(n, title, creator, tags, seconds=120):
            return {
                "catalog_id": str(n),
                "title": title,
                "creator": creator,
                "tags": tags,
                "genres": [],
                "duration_seconds": seconds,
            }

        songs = [
            song(1, "Drums", "A", ["percussion"]),
            song(2, "Harbour", "B", ["relaxing", "piano"]),
            song(3, "Harbour (60s)", "B", ["relaxing"], 60),
            song(4, "Hills", "B", ["calm", "piano"], 40),
            song(5, "Rain", "B", ["calm", "piano"]),
            song(6, "Dawn", "C", ["calm"]),
        ]
        ranked, repeats = in_order(songs, ["calm", "piano"], seconds=60)
        self.assertEqual(repeats, 1)
        # Both tags first and long enough before too short; the third song of one maker waits behind another maker's.
        self.assertEqual([c["title"] for c in ranked], ["Harbour", "Rain", "Dawn", "Drums", "Hills"])
        self.assertEqual(ranked[0]["matched_tags"], ["calm", "piano"])

    def test_a_file_that_is_not_what_the_catalogue_said_is_not_used(self):
        good, listed = measured("a"), {"duration_seconds": 135.0}
        self.assertIsNone(measured_fault(good, listed))
        for change, fault in (
            ({"duration_seconds": 12.0}, "too_short"),
            ({"duration_seconds": 40.0}, "cut_short"),
            ({"rms_db": -60.0}, "almost_silent"),
            ({"sample_rate": 16000}, "poor_sound"),
            ({"bit_rate": 48000}, "poor_sound"),
        ):
            with self.subTest(fault=fault):
                self.assertEqual(measured_fault({**good, **change}, listed), fault)

    def test_what_a_person_writes_is_read_here_for_musical_words(self):
        for text, tags in (
            ("安靜的鋼琴、旅行感", ["calm", "piano", "travel"]),
            ("輕快的木吉他或 lo-fi 節拍，說話時退到背景。", ["upbeat", "acoustic", "guitar", "lofi"]),
            ("不要鋼琴，想要日系 city pop", ["japanese", "citypop"]),
            ("warm guitar, no drums, relaxing", ["uplifting", "guitar", "calm"]),
            ("funk", ["funk"]),
            ("我媽生日那天在淡水", []),
        ):
            with self.subTest(text=text):
                self.assertEqual(tags_in(text), tags)

    def test_only_kinds_of_music_that_are_known_are_searched(self):
        with self.assertRaises(ProjectError):
            PublicMusicCatalog(known()).look(["private-project-location"], threading.Event())

    def test_something_that_listens_decides_the_order_and_its_words_stay_here(self):
        found = [song(n) for n in range(12)]
        asked = []

        class Catalog(PublicMusicCatalog):
            pause = 0

            def fetch(self, url, cancel, *, limit=None, destination=None):
                asked.append(url)
                destination.write_bytes(url.encode())
                return b""

        class Ears:
            name = "stand-in"
            heard = 0

            def near(self, path, words):
                Ears.heard += 1
                assert words == "清晨的港口"
                return None if Ears.heard == 1 else Ears.heard

        def inspected(role, reference, cancel, progress, only=None):
            return [{**measured(next(iter(only))), "fingerprint": next(iter(only))}], []

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("clipen.finishing.catalog.inspect_library", side_effect=inspected),
                patch("clipen.finishing.catalog.listener", return_value=Ears()),
            ):
                kept, *_ = Catalog(known()).acquire(found, Path(tmp) / "m", threading.Event(), words="清晨的港口")
            self.assertEqual([a["name"] for a in kept], ["Song 9", "Song 8", "Song 7", "Song 6", "Song 5"])
            self.assertEqual(kept[0]["heard"], {"near": 10.0, "words": "清晨的港口", "by": "stand-in"})
            self.assertEqual(len(list((Path(tmp) / "m").glob("*.mp3"))), 5)
        self.assertFalse([u for u in asked if "%E6" in u or "港口" in u])

    def test_a_song_found_long_ago_is_confirmed_again_and_forgotten_when_its_terms_changed(self):
        memory = known()
        old, fresh = {**song(1), "confirmed_at": 0}, song(2)
        memory.keep([old, fresh])
        read = []

        class Catalog(PublicMusicCatalog):
            pause = 0

            def confirm(self, url, cancel, title="", creator=""):
                read.append(url)
                raise Refused("license")

            def fetch(self, url, cancel, *, limit=None, destination=None):
                destination.write_bytes(b"x")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("clipen.finishing.catalog.inspect_library", return_value=([measured("a")], [])),
        ):
            kept, _, issues, used = Catalog(memory).acquire([old, fresh], Path(tmp) / "m", threading.Event())
        self.assertEqual(([a["name"] for a in kept], used), (["Song 2"], 2))
        self.assertEqual((read, issues[0]["reason"]), ([old["source_url"]], "license"))
        self.assertEqual(set(memory.read()["songs"]), {fresh["catalog_id"]})
        self.assertEqual(kept[0]["provenance"]["verification"], "stated_by_source")

    def test_what_is_known_survives_a_broken_file_and_two_writers(self):
        memory = known()
        memory.path.write_text("{broken")
        writers = [
            threading.Thread(target=lambda n=n: KnownSongs(memory.path).keep([song(n)], wish="w")) for n in range(40)
        ]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        self.assertEqual(len(memory.hunted("w")), 40)
        self.assertIsNone(memory.hunted("another"))
        # Offered to a film already: the others come first for the next one.
        first = memory.hunted("w")[0]["catalog_id"]
        memory.shown(first)
        self.assertEqual(memory.hunted("w")[-1]["catalog_id"], first)
        # A month later the same wish is worth searching again.
        with patch("clipen.finishing.known_songs.time.time", return_value=time.time() + 31 * 24 * 3600):
            self.assertIsNone(memory.hunted("w"))
        # Nowhere to write: a search still works, it is only forgotten.
        lost = KnownSongs(memory.path / "not-a-folder" / "x.json")
        lost.keep([song(1)])
        self.assertEqual(lost.read()["songs"], {})


if __name__ == "__main__":
    unittest.main()
