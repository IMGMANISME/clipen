"""Sound files among the footage: what each seems to be, laid under a film as songs, over it as somebody who speaks, or at a moment."""

import json
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import made_sounds as made
import numpy as np
import test_one_film

from clipen.editing import film_elements, one_film, sounds
from clipen.editing.production_requirements import production_contents
from clipen.editing.whole_file import film_file
from clipen.onefilm import captions, elements, footage, paper, plainly
from clipen.onefilm.making import Maker
from clipen.projects import ProjectError

SAID = [("第一句在這裡", 0.4, 1.7), ("第二句接著說", 2.4, 4.6)]
FILM = (
    '<film size="1920x1080" fps="30">\n<music song="歌" out="0.2"/>\n<shot name="red" clip="c1" from="0" seconds="2"><sound file="門鈴" at="0.5" gain="-3"/></shot>\n'
    '<shot name="blue" clip="c2" from="0" seconds="3"/>\n<sound name="旁白" file="旁白" at="1" from="0.4" seconds="1.4" speech="1"/>\n</film>'
)
CLIPS = {"c1": 4, "c2": 4}


def loud(path, a, b, band=None):
    """How loud a stretch of a file is, in dB; band: only between these tones."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    power = np.abs(np.fft.rfft(np.frombuffer(raw, np.float32))) ** 2
    tones = np.linspace(0, 8000, len(power))
    some = power if band is None else power[(tones >= band[0]) & (tones <= band[1])]
    return 10 * np.log10(some.sum() / len(power) ** 2 + 1e-12)


class SoundTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)

    def kept(self, name, sound):
        made.save(self.home / f"{name}.wav", sound)
        return self.home / f"{name}.wav"

    def test_what_a_file_seems_to_be_is_told_from_its_sound(self):
        voice, quick = made.speech([7, 11, 5, 9])[0], made.speech([14, 3, 20, 8], 210, 5, 0.35)[0]
        for name, sound, seems in (("a", voice, "voice"), ("b", quick, "voice"), ("c", made.song(20), "music"), ("d", made.song(20, 70, False), "music"), ("e", made.bell(), "effect"), ("f", made.rain(), "effect")):
            self.assertEqual(sounds.of(self.kept(name, sound))["seems"], seems, name)
        self.assertAlmostEqual(sounds.of(self.home / "e.wav")["loudest"], 0.25, delta=0.06)

    def test_a_sound_in_a_shot_goes_where_its_shot_goes(self):
        film = paper.parse(FILM, CLIPS)
        self.assertEqual([(s.name, s.at, s.shot, s.speech) for s in film.sounds], [("門鈴", 0.5, "red", False), ("旁白", 1.0, None, True)])
        later = paper.parse(FILM.replace('<shot name="red"', '<shot name="first" clip="c2" seconds="1"/><shot name="red"'), CLIPS)
        self.assertEqual([s.at for s in later.sounds], [1.5, 1.0])
        with self.assertRaisesRegex(paper.Unclear, "give file"):
            paper.parse(FILM.replace('file="門鈴"', ""), CLIPS)
        self.assertEqual(plainly.compared(paper.parse(FILM, CLIPS), paper.parse(FILM.replace('gain="-3"', 'gain="2"'), CLIPS)), [{"shot": None, "n": None, "changes": [{"what": "sounds"}]}])

    def test_it_is_changed_by_hand_and_nothing_else_is(self):
        at = paper.parse(FILM, CLIPS).sounds[0].tag
        louder = paper.heard(FILM, at, {"gain": 2.5})
        self.assertEqual(louder.replace('at="0.5" gain="2.5"', 'at="0.5" gain="-3"'), FILM)
        moved = paper.parse(paper.heard(FILM, at, {"at": (1.25, (0, 2))}), CLIPS)
        self.assertEqual((moved.sounds[0].at, moved.sounds[0].shot), (1.25, "red"))
        out = paper.parse(text := paper.heard(FILM, at, {"at": (3.5, (0, 2))}), CLIPS)
        self.assertEqual([(s.name, s.at, s.shot) for s in out.sounds], [("旁白", 1.0, None), ("門鈴", 3.5, None)])
        self.assertTrue(text.endswith("</film>"))
        gone = paper.heard(FILM, at, {"gone": True})
        self.assertEqual(gone, FILM.replace('<sound file="門鈴" at="0.5" gain="-3"/>', ""))
        song = paper.tags(FILM, "music")[0]
        self.assertIn('<music song="歌" out="0.2" gain="-6" at="1"/>', paper.heard(FILM, song, {"gain": -6, "at": (1, None)}))

    def test_each_is_heard_at_its_moment_and_the_song_makes_room_for_who_speaks(self):
        voice, _ = made.speech([7, 11])
        files = {"門鈴": self.kept("門鈴", made.bell()), "旁白": self.kept("旁白", voice), "歌": self.kept("歌", made.song(8, drums=False))}
        maker = Maker(self.home, {}, {"歌": files["歌"]})
        maker.sounds = {name: footage.Heard(name, str(files[name]), seconds) for name, seconds in (("門鈴", 1.65), ("旁白", 5.0))}
        film = paper.parse(FILM, CLIPS)
        maker.clips = {}
        whole = maker.sound(film, self.home / "whole.wav")
        bell = maker.sound(paper.parse(FILM.replace('<music song="歌" out="0.2"/>', "").replace(' speech="1"', ' gain="-80"'), CLIPS), self.home / "bell.wav")
        # Struck a quarter of a second into its file, which begins half a second into its shot.
        self.assertLess(loud(bell, 0.5, 0.74), loud(bell, 0.76, 0.9) - 40)
        low = (150, 340)
        alone = maker.sound(paper.parse(FILM.replace(' speech="1"', ' gain="-80"').replace('gain="-3"', 'gain="-80"'), CLIPS), self.home / "alone.wav")
        under = maker.sound(paper.parse(FILM.replace(' speech="1"', ' speech="1" gain="-80"').replace('gain="-3"', 'gain="-80"'), CLIPS), self.home / "under.wav")
        self.assertAlmostEqual(loud(alone, 1.2, 2.2, low) - loud(under, 1.2, 2.2, low), 9.1, delta=0.5)
        self.assertAlmostEqual(loud(alone, 3.2, 4.2, low), loud(under, 3.2, 4.2, low), delta=0.5)
        self.assertGreater(loud(whole, 1, 2.4), loud(under, 1, 2.4) + 3)

    def test_a_file_that_is_a_list_of_others_is_not_followed(self):
        secret = self.kept("secret", made.bell(0))
        (self.home / "list.mp3").write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:1.4,\n{secret}\n#EXT-X-ENDLIST\n")
        maker = Maker(self.home, {}, {})
        maker.sounds = {"門鈴": footage.Heard("門鈴", str(self.home / "list.mp3"), 1.4)}
        with self.assertRaisesRegex(RuntimeError, "could not be put together"):
            maker.sound(paper.parse('<film><shot colour="#000" seconds="2"/><sound file="門鈴"/></film>', {}), self.home / "x.wav")

    def test_what_is_said_over_the_pictures_has_its_captions_when_it_is_said(self):
        text = FILM.replace("</film>", '<captions><p>{words}</p></captions>\n<sound name="再說" file="旁白" at="3" from="2.3" speech="1"/>\n</film>')
        film = paper.parse(text, CLIPS)
        book = {"clips": {"c1": {}, "c2": {}}, "sounds": {"旁白": {"seconds": 5.0, "speech": [[a, b, words, False, "zh"] for words, a, b in SAID]}, "門鈴": {"seconds": 1.65}}}
        shown, _, left = captions.spoken(film, book)
        self.assertEqual([(round(l.start, 2), l.html) for l in shown], [(1.0, f"<p>{SAID[0][0]}</p>"), (3.1, f"<p>{SAID[1][0]}</p>")])
        self.assertEqual(left, [])
        book["sounds"]["旁白"]["speech"][1][3] = True
        [one] = captions.spoken(film, book)[2]
        self.assertEqual((one["shot"], one["at"], one["why"]), ("blue", 3.1, "unsure"))
        written = paper.parse(captions.written(text, film, book, one, "聽清楚了"), CLIPS)
        self.assertEqual([(l.name, round(written.shots[1].at + l.start, 2)) for l in written.shots[1].layers], [("caption-by-hand-1", 3.1)])

    def test_whoever_cannot_hear_it_is_told_what_does_not_fit(self):
        film = paper.parse(FILM.replace('at="1" from="0.4" seconds="1.4"', 'at="1"').replace("</film>", '<sound name="二" file="旁白" at="2.5" seconds="2" speech="1"/></film>'), CLIPS)
        maker = Maker(self.home, {}, {}, book={"clips": {}, "sounds": {"旁白": {"seconds": 5.0, "speech": [[a, b, words] for words, a, b in SAID]}, "門鈴": {"seconds": 1.65}}})
        maker.sounds = {"旁白": footage.Heard("旁白", "", 5.0), "門鈴": footage.Heard("門鈴", "", 1.65)}
        told = "\n".join(maker._over_the_pictures(film))
        for one in ('"旁白" goes on 1.0 s past the end', '"旁白" is cut off in a line: 「第二句接著說」', "speak at once"):
            self.assertIn(one, told)


class SoundFilmTests(test_one_film.OneFilmTests):
    def there(self):
        """The person's own sounds, beside the clips."""
        folder = self.projects.root.parent / "footage"
        for name, sound in (("旁白", made.speech([7, 11])[0]), ("我的歌", made.song(14)), ("門鈴", made.bell())):
            made.save(folder / f"{name}.wav", sound)
        self.checked(self.projects.get_project(self.project))
        self.was = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}
        return folder

    def said(self):
        from clipen.editing import source_cards
        from clipen.editing.production_media import source_rows

        cards = source_cards.folder(self.projects, self.project)
        cards.mkdir(exist_ok=True)
        row = next(r for r in source_rows(self.projects, self.project) if r["display_name"] == "旁白.wav")
        (cards / f"{source_cards.name(row['version_id'], row['stream_index'])}.speech-{source_cards.AUTO}.json").write_text(
            json.dumps({"segments": [[a, b, words, False, "zh"] for words, a, b in SAID]}, ensure_ascii=False), encoding="utf-8"
        )

    FILM = (
        '<film size="1920x1080" fps="30">\n<music song="我的歌" out="0.2"/>\n<shot name="red" clip="c1" from="0" seconds="2"><sound file="門鈴" at="0.5"/></shot>\n'
        '<shot name="blue" clip="c2" from="0" seconds="4"/>\n<sound file="旁白" at="0.6" speech="1"/>\n<captions><p style="position:absolute;top:80%;font-size:64px;color:#fff">{words}</p></captions>\n</film>'
    )

    def test_the_persons_own_sounds_are_told_used_shown_and_changed_by_hand(self):
        self.there()
        self.said()
        asked = []
        with mock.patch.object(one_film._Round, "_hunt", lambda _, wish: asked.append(wish)):
            run = self.start(("see_footage", {}), ("listen", {"clips": ["旁白", "我的歌"]}), ("write_film", {"film": self.FILM}), test_one_film.DONE, no_music=None)
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertEqual(asked, [])  # There is a song: nobody looks for another.
        self.assertIn("這次的素材裡有聲音檔", self.prompts[0])
        self.assertIn('"songs": [\n  "我的歌"\n ]', self.prompts[0])
        first = self.answers[0]["footage"]
        for line in ("sound 旁白: ", "somebody speaks as far as can be measured", "第一句在這裡", "sound 門鈴: 1.6s", "loudest at 0.25s", "sound 我的歌: 14.0s"):
            self.assertIn(line, first)
        self.assertIn("beats:", self.answers[1]["said"])
        timeline = self.repository.current_revision(self.project, run.run_id).timeline
        inside = {one["kind"]: one for one in one_film.inside(self.projects, self.project, timeline) if one["kind"] in ("music", "voice", "effect")}
        self.assertEqual({k: (v["name"], v["start_frame"]) for k, v in inside.items()}, {"music": ("我的歌", 0), "voice": ("旁白", 18), "effect": ("門鈴", 15)})
        self.assertEqual(inside["music"]["text"], "我的歌.wav")
        self.assertEqual(len([one for one in one_film.inside(self.projects, self.project, timeline) if one["kind"] == "caption"]), 2)
        self.assertEqual([m["name"] for m in production_contents(self.projects, self.project, timeline)["music"]], ["我的歌.wav"])
        film = self.played()
        self.assertGreater(loud(film, 0.75, 0.95, (800, 960)), loud(film, 0.2, 0.45, (800, 960)) + 20)
        before = self.frames(film)

        # By hand: the bell later, and quieter; its picture is the one there was.
        revision = self.repository.get(self.project, run.run_id).current_revision_id
        with mock.patch.object(Maker, "prepare", side_effect=AssertionError("nothing is drawn again")):
            done = film_elements.sound(self.repository, self.project, run.run_id, revision, str(uuid.uuid4()), inside["effect"]["id"], {"start_frame": 45, "gain": -6}, wait=True)
        self.assertEqual(done["state"], "done", done)
        now = self.repository.current_revision(self.project, run.run_id)
        [bell] = [one for one in one_film.inside(self.projects, self.project, now.timeline) if one["kind"] == "effect"]
        self.assertEqual((bell["start_frame"], bell["gain"]), (45, -6))
        film = film_file(self.projects, self.project, now.timeline)
        self.assertEqual(self.frames(film), before)
        self.assertLess(loud(film, 0.75, 0.95, (800, 960)), loud(film, 1.8, 2, (800, 960)) - 15)
        with self.assertRaises(ProjectError):
            film_elements.sound(self.repository, self.project, run.run_id, now.revision_id, str(uuid.uuid4()), bell["id"], {"gain": 99})

        # Whoever changes the film next finds it as the person left it, and is told.
        run = self.repository.get(self.project, run.run_id)
        run = self.refine(run, "第二顆短一點", ("change_film", {"changes": [{"find": 'from="0" seconds="4"', "replace": 'from="0" seconds="3.5"'}]}), ("hand_over", {"says": "短了", "missing": []}))
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        self.assertIn('gain="-6"', self.prompts[-1])
        self.assertIn("門鈴 (red)", self.prompts[-1])
        inside = one_film.inside(self.projects, self.project, self.repository.current_revision(self.project, run.run_id).timeline)
        self.assertEqual([(one["name"], one["start_frame"]) for one in inside if one["kind"] == "effect"], [("門鈴", 45)])
        [voice] = [one for one in inside if one["kind"] == "voice"]

        # Taken out: its captions go with it.
        done = film_elements.sound(self.repository, self.project, run.run_id, run.current_revision_id, str(uuid.uuid4()), voice["id"], {"gone": True}, wait=True)
        self.assertEqual(done["state"], "done", done)
        inside = one_film.inside(self.projects, self.project, self.repository.current_revision(self.project, run.run_id).timeline)
        self.assertFalse([one for one in inside if one["kind"] in ("voice",) or one["kind"] == "caption" and one.get("text")])
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.was}, self.was)
        while self.coordinator.status(self.project)["production"]["preview"]["state"] == "running":
            time.sleep(0.1)

    def test_a_sound_that_got_lost_in_a_change_is_told(self):
        self.there()
        run = self.start(("see_footage", {}), ("write_film", {"film": self.FILM}), test_one_film.DONE)
        self.assertEqual(run.state, "succeeded")

        def told(table):
            with self.assertRaisesRegex(ProjectError, '"門鈴" \\(red\\) was in the film and is gone'):
                table.call("hand_over", {"says": "好了", "missing": []})

        self.refine(run, "短一點", ("change_film", {"changes": [{"find": '<sound file="門鈴" at="0.5"/>', "replace": ""}]}), told, ("hand_over", {"says": "好了", "missing": []}))

    def test_a_change_to_one_stretch_leaves_what_is_heard_with_the_others(self):
        self.there()
        run, told = self.start(("write_film", {"film": self.FILM.replace("<captions>", "").replace("</captions>", "").replace('<p style="position:absolute;top:80%;font-size:64px;color:#fff">{words}</p>', "")}), test_one_film.DONE), []
        self.assertEqual((run.state, run.error_code), ("succeeded", None))

        def refused(table):
            for find, put in (('<sound file="門鈴" at="0.5"/>', ""), ('at="0.6" speech="1"', 'at="0.6" gain="-9" speech="1"'), ("</film>", '<sound file="門鈴" at="1.9"/>\n</film>')):
                with self.assertRaises(ProjectError) as caught:
                    table.call("change_film", {"changes": [{"find": find, "replace": put}, {"find": 'clip="c2" from="0"', "replace": 'clip="c2" from="0.5"'}], "look": False})
                told.append(str(caught.exception))

        mine = ("change_film", {"changes": [{"find": 'clip="c2" from="0" seconds="4"/>', "replace": 'clip="c2" from="0"\n seconds="4"><sound file="門鈴" at="1"/></shot>'}]})
        run = self.refine(run, "第二顆加個聲音", refused, mine, test_one_film.DONE, scope=[{"start_frame": 60, "end_frame": 180}])
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        for said, line in zip(told, ('- <sound name="門鈴"> in red\n', '- <sound name="旁白">; to have it softer only here', '- <sound name="門鈴"> is heard outside of it'), strict=True):
            self.assertIn(line, said)
        inside = one_film.inside(self.projects, self.project, self.repository.current_revision(self.project, run.run_id).timeline)
        self.assertEqual(sorted((one["kind"], one["start_frame"]) for one in inside if one["kind"] in ("voice", "effect")), [("effect", 15), ("effect", 90), ("voice", 18)])
        self.assertNotIn("is heard outside", told[1])
        # The voice softer in the second shot only: it is written in two parts, and heard like that.
        before = self.played()
        parts = '<sound file="旁白" at="0.6" seconds="1.4" out="0" speech="1"/>\n<sound file="旁白" at="2" from="1.4" gain="-15" in="0" speech="1"/>'
        run = self.refine(run, "這顆的旁白小聲一點", ("change_film", {"changes": [{"find": '<sound file="旁白" at="0.6" speech="1"/>', "replace": parts}]}), test_one_film.DONE, scope=[{"start_frame": 60, "end_frame": 180}])
        self.assertEqual((run.state, run.error_code), ("succeeded", None))
        after = self.played()
        voice = lambda film, a, b: loud(film, a, b, (100, 700))
        self.assertAlmostEqual(voice(after, 0.9, 1.9), voice(before, 0.9, 1.9), delta=0.5)
        self.assertLess(voice(after, 4.2, 5), voice(before, 4.2, 5) - 8)

    def test_what_the_person_says_a_file_is_counts(self):
        from clipen.editing.workbench import footage_sounds, say_what_sounds

        self.there()
        kinds = lambda rows: {row["name"]: row["kind"] for row in rows}
        rows = footage_sounds(self.repository, self.project)
        self.assertEqual(kinds(rows), {"我的歌.wav": "music", "旁白.wav": "voice", "門鈴.wav": "effect"})
        song = next(row["version_id"] for row in rows if row["name"] == "我的歌.wav")
        self.assertEqual(kinds(say_what_sounds(self.repository, self.project, song, "effect"))["我的歌.wav"], "effect")
        run = self.start(("see_footage", {}), ("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertEqual(run.state, "succeeded")
        self.assertRegex(self.answers[0]["footage"], r"sound 我的歌: 14.0s · a sound · ")

    def test_a_film_with_captions_is_written_before_its_clips_are_measured(self):
        def write(table):
            table.job.book["clips"]["c1"].clear()
            self.assertIsNone(table._known("c1").get("speech"))
            table.call("write_film", {"film": test_one_film.TWO.replace("</film>", "<captions><p>{words}</p></captions></film>").replace('<shot name="red"', '<shot name="red" sound="1"'), "look": False})

        self.start(write, ("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertEqual(len(self.answers), 2)

    def test_an_ai_is_told_nothing_of_sounds_where_there_are_none(self):
        run = self.start(("see_footage", {}), ("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertEqual(run.state, "succeeded")
        self.assertNotIn("聲音檔", self.prompts[0].replace("沒有外部檔案", ""))
        self.assertNotIn("<sound", self.prompts[0])
        self.assertNotIn("sound ", self.answers[0]["footage"].replace("sudden sound", ""))


for name in [n for n in dir(test_one_film.OneFilmTests) if n.startswith("test_")]:
    setattr(SoundFilmTests, name, None)  # Those are run where they stand.

if __name__ == "__main__":
    unittest.main()
