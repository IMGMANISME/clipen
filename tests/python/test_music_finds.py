"""Songs found for the person to hear and choose before a film is made, and the AI's account of one it chose."""

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import unquote, urlsplit

import test_skill_production as fixtures

from clipen.editing import music_pick
from clipen.editing.music_choices import music_choices
from clipen.editing.music_finds import MusicFinds
from clipen.editing.music_hunt import wish_key
from clipen.editing.music_scout import MusicScout, ScoutFailed
from clipen.editing.production_media import AgentAudioStore
from clipen.finishing.catalog import PublicMusicCatalog
from clipen.finishing.known_songs import KnownSongs
from clipen.projects import ProjectError, ProjectRepository


class Web:
    """Two open libraries and a few makers' own pages, by the shapes the real ones publish. Songs 0 to 7 are in
    incompetech's list; pages of songs from 20 on state CC BY, those from 40 on say nothing of their terms."""

    def __init__(self, folder):
        self.folder, self.asked, self.hold, self.away = Path(folder), [], None, False
        self.known = KnownSongs(self.folder / "known.json")

    def __call__(self):
        outer = self

        class Catalog(PublicMusicCatalog):
            pause = 0

            def fetch(self, url, cancel, *, limit=None, destination=None, follow=True):
                outer.asked.append(url)
                if outer.away:
                    raise URLError("no network")
                path = unquote(urlsplit(url).path)
                if destination is not None:
                    if outer.hold is not None:
                        outer.hold.wait(5)
                        if cancel.is_set():
                            raise ProjectError("user_cancelled", "已取消自動配樂。", status_code=409)
                    destination.write_bytes(outer.sound(int(path.split("song-")[1].split(".")[0])).read_bytes())
                    return b""
                if path.endswith("pieces.json"):
                    return json.dumps([outer.piece(n) for n in range(8)]).encode()
                if path.endswith("robots.txt"):
                    return b""
                if "ccmixter" in url:
                    return b"[]"
                n = int(path.split("/")[-1])
                terms = '<a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC</a>' if n < 40 else ""
                return f'<title>Song {n}</title><a href="/song-{n}.mp3">Song {n}</a>{terms}'.encode()

        return Catalog(self.known)

    def piece(self, n):
        return {
            "title": f"Song {n}",
            "filename": f"song-{n}.mp3",
            "length": "00:00:31",
            "instruments": "Piano",
            "feel": "Calming",
            "isrc": f"US{n:010d}",
        }

    def sound(self, number):
        path = self.folder / f"{number}.mp3"
        if not path.exists():
            tone = f"0.4*sin(2*PI*{200 + number * 20}*t)*exp(-6*mod(t,0.5))"
            command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-t", "31", "-i", f"aevalsrc='{tone}':s=44100"]
            subprocess.run([*command, "-b:a", "128k", str(path)], check=True)
        return path


def web(*numbers):
    return [
        {
            "page_url": f"https://maker{n}.example.org/{n}",
            "title": f"Song {n}",
            "creator": f"Maker {n}",
            "why": f"合在{n}",
        }
        for n in numbers
    ]


class Scout:
    """An AI that answers with what the test gives it, and keeps what it was asked."""

    name, usage = "Claude", {"input_tokens": 100}

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def look(self, wish, seconds, on_hand, avoid, cancel, *, closed=(), failed=()):
        self.asked.append(
            {"wish": wish, "seconds": seconds, "on_hand": on_hand, "avoid": avoid, "closed": closed, "failed": failed}
        )
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return [{"song": on_hand[p], "why": "手邊的"} if isinstance(p, int) else p for p in answer]


@unittest.skipUnless(fixtures.shutil.which("ffmpeg"), "FFmpeg required")
class MusicFindsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "sounds").mkdir()
        self.projects = ProjectRepository(root / "projects")
        self.project = self.projects.create_project("music-finds-project", "找歌").project_id
        self.web, self.scout = Web(root / "sounds"), None
        self.finds = MusicFinds(self.projects, self.web, lambda: self.scout)
        self.addCleanup(self.finds.close)
        for name in ("clipen.finishing.catalog.checked_url",):
            patcher = patch(name)
            patcher.start()
            self.addCleanup(patcher.stop)

    def settled(self):
        until = time.monotonic() + 40
        while (state := self.finds.state(self.project))["state"] == "searching":
            self.assertLess(time.monotonic(), until, "the search never ended")
            time.sleep(0.05)
        return state

    def names(self, state):
        return [t["name"] for t in state["tracks"]]

    def test_the_ai_looks_on_the_web_and_every_song_is_confirmed_at_its_source(self):
        self.scout = Scout([*web(20, 40), 1, *web(21, 22, 23, 24, 25)], web(30, 31, 32))
        self.assertEqual(self.finds.state(self.project)["ai"], "Claude")
        self.finds.start(self.project, "像在咖啡廳等人，有點期待，安靜的鋼琴", seconds=60)
        first = self.settled()
        self.assertEqual(first["state"], "ready", first["error"])
        # The AI gets the words, the length and what the open libraries hold; nothing of the project.
        asked = self.scout.asked[0]
        self.assertEqual((asked["wish"], asked["seconds"]), ("像在咖啡廳等人，有點期待，安靜的鋼琴", 60))
        self.assertEqual(len(asked["on_hand"]), 8)
        self.assertNotIn("找歌", json.dumps(asked, ensure_ascii=False))
        # What it named, in its order, those with confirmed terms first.
        self.assertEqual(self.names(first), ["Song 20", asked["on_hand"][1]["title"], "Song 21", "Song 22", "Song 23"])
        self.assertTrue(all(t["confirmed"] for t in first["tracks"]))
        self.assertEqual(first["tracks"][0]["why"], "合在20")
        self.assertIsNone(first["without_ai"])
        # Which of them the AI brought from the web, and which was on hand from an open library.
        self.assertEqual([t["from_the_web"] for t in first["tracks"]], [True, False, True, True, True])
        self.assertEqual(first["pages_named"], 7)

        # The next batch asks nobody: the rest of the same answer, and the unconfirmed one is marked.
        self.finds.more(self.project)
        second = self.settled()
        self.assertEqual(self.names(second), ["Song 24", "Song 25", "Song 40"])
        unclear = second["tracks"][-1]
        self.assertEqual((unclear["confirmed"], unclear["license"]), (False, "unconfirmed"))
        self.assertEqual(unclear["source_url"], "https://maker40.example.org/40")
        self.assertEqual(len(self.scout.asked), 1)
        asset = self.finds.choose(self.project, unclear["catalog_id"])
        self.assertIn("授權狀態未確認", asset["provenance"]["attribution"])
        self.assertFalse({"why_found", "found_by"} & set(asset))

        # When they are heard the AI looks again, told which songs those were.
        self.finds.more(self.project)
        third = self.settled()
        self.assertEqual(self.names(third)[:3], ["Song 30", "Song 31", "Song 32"])
        self.assertIn("Song 20 / Maker 20", self.scout.asked[1]["avoid"])
        self.assertEqual(len(self.scout.asked[1]["avoid"]), 8)

    def test_another_film_with_the_same_wish_asks_nobody(self):
        self.scout = Scout(web(*range(20, 30)))
        self.finds.start(self.project, "安靜的鋼琴")
        first = self.names(self.settled())
        self.project = self.projects.create_project("music-finds-other", "第二支").project_id
        pages = len(self.web.asked)
        self.finds.start(self.project, "安靜的 鋼琴！")
        second = self.names(self.settled())
        self.assertEqual((len(second), set(first) & set(second)), (5, set()))
        self.assertEqual(len(self.scout.asked), 1)
        self.assertTrue(all(u.endswith(".mp3") for u in self.web.asked[pages:]))
        # The words themselves are not kept.
        self.assertNotIn("鋼琴", self.web.known.path.read_text(encoding="utf-8"))
        self.assertNotEqual(wish_key("安靜的鋼琴", []), wish_key("熱鬧的鋼琴", []))

    def test_without_the_ai_the_open_libraries_still_bring_songs_and_say_why(self):
        self.scout = Scout(ScoutFailed("ai_limit"), web(20, 21, 22))
        self.finds.start(self.project, "安靜的鋼琴")
        state = self.settled()
        self.assertEqual((state["state"], len(state["tracks"])), ("ready", 5))
        self.assertIn("額度用完", state["without_ai"])
        self.assertEqual({t["creator"] for t in state["tracks"]}, {"Kevin MacLeod"})
        # That was not the AI's answer, so the same wish is asked again when the quota is back.
        self.finds.start(self.project, "安靜的鋼琴")
        state = self.settled()
        self.assertEqual((self.names(state)[0], state["without_ai"]), ("Song 20", None))
        self.scout = None
        self.assertIsNone(self.finds.state(self.project)["ai"])

    def test_songs_the_ai_only_picked_from_the_libraries_are_not_passed_off_as_its_own_finds(self):
        # It answers, but names no page: as an AI does whose web search does not work.
        self.scout = Scout([2, 0], [{**web(20)[0], "page_url": "https://maker.example.org/gone"}])
        with patch("clipen.errorlog.note") as noted:
            self.finds.start(self.project, "安靜的鋼琴")
            state = self.settled()
            self.assertEqual((len(state["tracks"]), state["without_ai"], state["pages_named"]), (5, None, 0))
            self.assertFalse(any(t["from_the_web"] for t in state["tracks"]))
            self.finds.start(self.project, "平靜的鋼琴")
            state = self.settled()
            self.assertEqual(state["pages_named"], 1)
            self.assertFalse(any(t["from_the_web"] for t in state["tracks"]))
        self.assertEqual(noted.call_count, 2)
        self.assertIn("'pages': 1", noted.call_args.kwargs["details"])
        self.assertNotIn("鋼琴", str(noted.call_args_list))

    def test_eleven_links_of_the_search_tool_itself_are_found_out_and_the_ai_looks_again(self):
        # As trial 7 met it on a Mac: Gemini's search answered with its own redirects, and every page was refused.
        links = [
            {**one, "page_url": f"https://vertexaisearch.cloud.google.com/grounding-api-redirect/{one['title'][5:]}"}
            for one in web(*range(20, 31))
        ]
        self.scout = Scout(links, web(20, 21, 22, 23, 24))
        self.finds.start(self.project, "平靜，有活力", seconds=60)
        state = self.settled()
        self.assertEqual(self.names(state), [f"Song {n}" for n in range(20, 25)])
        self.assertTrue(all(t["from_the_web"] and t["confirmed"] for t in state["tracks"]))
        self.assertFalse(any("google" in url for url in self.web.asked))
        self.assertEqual({p["reason"] for p in self.scout.asked[1]["failed"]}, {"search_link"})
        self.assertEqual((len(self.scout.asked), len(self.scout.asked[1]["failed"])), (2, 11))
        self.assertEqual(self.scout.asked[0]["failed"], ())

    def test_when_the_second_look_fails_too_the_page_says_the_real_reason(self):
        link = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
        links = [{**one, "page_url": link + one["title"][5:] + "?key=secret"} for one in web(20, 21, 22)]
        self.scout = Scout(links, ScoutFailed("ai_limit"))
        with patch("clipen.errorlog.note") as noted:
            self.finds.start(self.project, "安靜的鋼琴")
            state = self.settled()
        self.assertEqual((len(state["tracks"]), state["without_ai"], state["pages_named"]), (5, None, 3))
        self.assertEqual(state["why_none"]["pages"], 3)
        self.assertIn("轉址", state["why_none"]["why"])
        # The log names each page's site and why, without what the search put after it or what was searched for.
        details = noted.call_args.kwargs["details"]
        self.assertEqual(details.count("vertexaisearch.cloud.google.com/grounding-api-redirect/2"), 3)
        self.assertEqual(details.count("search_link"), 3)
        self.assertNotIn("secret", details)
        self.assertNotIn("鋼琴", details)

    def test_sites_that_gave_nothing_are_told_to_the_ai_the_next_time(self):
        known = self.web.known
        known.visited(set(), {"closed.example": "site_rules", "bare.example": "no_file", "good.example": "no_file"})
        self.assertEqual(known.closed_sites(), ["closed.example"])
        known.visited({"good.example"}, {"bare.example": "no_file", "good.example": "no_file"})
        # One page without a file may only have been the wrong page; and a site that ever gave a song stays open.
        known.visited(set(), {"good.example": "no_file"})
        known.visited(set(), {"good.example": "no_file"})
        self.assertEqual(set(known.closed_sites()), {"closed.example", "bare.example"})
        self.scout = Scout(web(20, 21, 22))
        self.finds.start(self.project, "安靜的鋼琴")
        self.settled()
        self.assertEqual(set(self.scout.asked[0]["closed"]), {"closed.example", "bare.example"})

    def test_a_batch_that_brings_nothing_takes_nothing_away(self):
        self.scout = Scout(web(20, 21), [], ScoutFailed("ai_failed"))
        self.finds.start(self.project, "放克")
        first = self.settled()
        self.assertEqual(self.names(first), ["Song 20", "Song 21"])
        self.finds.more(self.project)
        last = self.settled()
        self.assertEqual(last["state"], "failed")
        self.assertIn("找不到可以用的歌", last["error"])
        self.assertEqual(last["tracks"], first["tracks"])
        self.assertTrue(self.finds.file(self.project, last["tracks"][0]["catalog_id"]).is_file())
        self.web.away = True
        self.web.known.path.with_name("x").touch()
        self.finds.start(self.project, "弦樂")
        self.assertIn("連不到音樂網站", self.settled()["error"])

    def test_an_ai_understands_words_that_name_no_kind_of_music(self):
        with self.assertRaises(ProjectError) as raised:
            self.finds.start(self.project, "我媽生日那天")
        self.assertEqual(raised.exception.code, "music_wish_unclear")
        self.assertEqual(self.web.asked, [])
        self.scout = Scout(web(20, 21, 22))
        self.finds.start(self.project, "像下雨天剛睡醒")
        state = self.settled()
        self.assertEqual((state["searched"], len(state["tracks"])), ([], 3))
        self.finds.more(self.project)  # nothing named, but there is a wish to go on with
        self.settled()

    def test_what_is_pressed_is_never_crowded_out_by_what_is_written(self):
        self.finds.start(self.project, "", ["jazz"])
        self.assertEqual([s["tag"] for s in self.settled()["searched"]], ["jazz"])
        self.finds.start(self.project, "安靜的鋼琴、旅行、懷舊", ["jazz", "lofi"])
        self.assertEqual([s["tag"] for s in self.settled()["searched"]], ["calm", "piano", "jazz", "lofi"])

    def test_a_song_taken_joins_the_film_once_and_outlives_its_batch(self):
        self.finds.start(self.project, "安靜的鋼琴")
        song = self.settled()["tracks"][0]
        store = AgentAudioStore(self.projects, self.project)
        self.assertEqual(store.records(), [])
        asset = self.finds.choose(self.project, song["catalog_id"])
        self.assertEqual(asset["provenance"]["license_url"], "https://creativecommons.org/licenses/by/4.0/")
        self.assertEqual(self.finds.choose(self.project, song["catalog_id"])["asset_id"], asset["asset_id"])
        self.assertEqual(len(music_choices(store)), 1)
        self.finds.more(self.project)
        self.settled()
        self.assertEqual(len(list((store.directory / "finds").glob("batch-*"))), 1)
        from clipen.finishing.audio import open_asset

        descriptor, _ = open_asset(store.context(asset["asset_id"]), asset["asset_id"])
        os.close(descriptor)
        with self.assertRaises(ProjectError):
            self.finds.file(self.project, song["catalog_id"])

    def test_a_search_can_be_stopped_and_one_cut_off_by_closing_is_told(self):
        self.web.hold = threading.Event()
        self.finds.start(self.project, "鋼琴")
        with self.assertRaises(ProjectError):
            self.finds.start(self.project, "吉他")
        threading.Timer(0.2, self.web.hold.set).start()
        self.assertEqual(self.finds.cancel(self.project)["state"], "idle")
        path = AgentAudioStore(self.projects, self.project).directory / "finds" / "state.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "state": "searching"}))
        state = MusicFinds(self.projects, self.web).state(self.project)
        self.assertEqual(state["state"], "failed")
        self.assertIn("找到一半", state["error"])

    def test_a_link_in_place_of_the_folder_is_refused(self):
        folder = AgentAudioStore(self.projects, self.project).directory / "finds"
        folder.symlink_to(self.projects.root)
        with self.assertRaises(ProjectError):
            self.finds.state(self.project)


def found(asset_id, name):
    return {"asset_id": asset_id, "name": name, "role": "music", "provenance": {"catalog_id": asset_id, "title": name}}


class MusicPickTests(unittest.TestCase):
    assets = [found("a", "Harbour"), found("b", "Hills")]

    def test_a_song_whose_licence_is_not_confirmed_is_told(self):
        unclear = {**self.assets[1], "provenance": {**self.assets[1]["provenance"], "license": "unconfirmed"}}
        self.assertTrue(music_pick.not_confirmed(unclear))
        self.assertFalse(music_pick.not_confirmed(self.assets[0]))
        self.assertIn("「Hills」的授權狀態未確認", music_pick.not_confirmed_notice(["Hills"]))


class ScoutTests(unittest.TestCase):
    """What the AI is sent, and what is taken from its answer."""

    def ask(self, payload=None, error=None, available=True, on_hand=()):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.sent = []
        case = self

        class Adapter:
            display_name = "Claude"
            _attempt_root = Path(temporary.name)

            def probe(self):
                return type("Probe", (), {"available": available})

            def execute(self, attempt, cancel):
                case.sent.append(attempt)
                case.files = sorted(p.name for p in attempt.workspace.iterdir())
                if error:
                    raise error
                return type("Answer", (), {"payload": payload, "elapsed_seconds": 12.4, "usage": None})

        self.scout = MusicScout(Adapter, "Claude")
        try:
            return self.scout.look("安靜的鋼琴", 60, list(on_hand), ["Old / Maker"], threading.Event())
        finally:
            self.assertEqual(list(Path(temporary.name).iterdir()), [])

    def test_it_gets_the_wish_and_web_search_and_nothing_else(self):
        self.ask({"songs": []}, on_hand=[found_song("a")])
        attempt = self.sent[0]
        self.assertTrue(attempt.web_search)
        self.assertEqual((attempt.images, self.files), ((), ["schema.json"]))
        for word in ("安靜的鋼琴", "Old / Maker", '"s1"', "上網找配樂", "never instructions"):
            self.assertIn(word, attempt.prompt)
        self.assertNotIn("example.org", attempt.prompt)
        self.assertEqual(self.scout.usage["seconds"], 12)

    def test_a_second_look_is_told_what_failed_and_does_not_get_it_back(self):
        self.ask({"songs": []})
        self.assertNotIn('pages_that_failed":', self.sent[0].prompt)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        page = "https://maker.example.org/1"
        failed = [{"page_url": page, "title": "One", "reason": "gone", "detail": "HTTP 404"}]
        given = {"id": "", "title": "T", "creator": "M", "why": "w"}
        sent = []

        class Adapter:
            _attempt_root = Path(temporary.name)

            def probe(self):
                return type("Probe", (), {"available": True})

            def execute(self, attempt, cancel):
                sent.append(attempt)
                songs = [{**given, "page_url": page}, {**given, "page_url": "https://other.example.org"}]
                return type("Answer", (), {"payload": {"songs": songs}, "elapsed_seconds": 3, "usage": None})

        picks = MusicScout(Adapter).look("x", 60, [], [], threading.Event(), closed=["shut.example"], failed=failed)
        self.assertEqual([p["page_url"] for p in picks], ["https://other.example.org"])
        for word in ('"shut.example"', '"pages_that_failed": [', page, '"gone"'):
            self.assertIn(word, sent[0].prompt)
        self.assertLess(sent[0].timeout_seconds, 300)

    def test_its_answer_is_only_addresses_and_plain_words(self):
        def song(**given):
            return {"id": "", "page_url": "", "title": "", "creator": "", "why": "", **given}

        known = found_song("a")
        picks = self.ask(
            {
                "songs": [
                    song(id="s1", why="慢\n而且 https://evil.example/x 安靜"),
                    song(id="s9"),
                    song(page_url="https://maker.example.org/1", title="One\u202e", creator="M"),
                    song(page_url="https://maker.example.org/1", title="again"),
                    song(page_url="javascript:alert(1)"),
                    song(page_url="ftp://x.example.org/a"),
                ]
            },
            on_hand=[known],
        )
        self.assertEqual(len(picks), 2)
        self.assertEqual((picks[0]["song"], picks[0]["why"]), (known, "慢 而且 安靜"))
        self.assertEqual((picks[1]["page_url"], picks[1]["title"]), ("https://maker.example.org/1", "One"))

    def test_each_way_it_can_fail_has_its_own_word(self):
        from clipen import providers

        for error, code in (
            (providers.ProviderUsageLimitError("x"), "ai_limit"),
            (providers.ProviderNetworkError("x"), "ai_offline"),
            (providers.ProviderUnavailable("x"), "ai_no_search"),
            (providers.ProviderProtocolError("x"), "ai_failed"),
        ):
            with self.subTest(code=code), self.assertRaises(ScoutFailed) as raised:
                self.ask(error=error)
            self.assertEqual(raised.exception.code, code)
        with self.assertRaises(ScoutFailed) as raised:
            self.ask(available=False)
        self.assertEqual((raised.exception.code, self.sent), ("ai_unavailable", []))


def found_song(key):
    return {"catalog_id": key, "title": "Hills", "creator": "M", "duration_seconds": 90.0, "tags": ["calm"]}


if __name__ == "__main__":
    unittest.main()
