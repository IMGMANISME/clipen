"""A film written as one document: what can be read, what is told when it cannot, and that it comes out as it was written."""

import json
import os
import re
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from clipen.onefilm import book, captions, faces, footage, looking, paper, tongues, turn, voices, within
from clipen.onefilm.browser import ORIGIN, file_for
from clipen.onefilm.job import Job
from clipen.onefilm.server import FilmMcpServer
from clipen.onefilm.table import NAMES, Table
from clipen.onefilm.trembling import trembling
from clipen.post.ways import Unclear
from clipen.projects import ProjectError

CLIPS = {"c1": 4.0, "c2": 3.0}
TWO = '<film size="640x360" fps="10"><shot name="a" clip="c1" from="1" seconds="1"/><shot name="b" clip="c2" seconds="1.5"/></film>'


def ran(*command):
    subprocess.run([footage.ffmpeg(), "-v", "error", "-y", *map(str, command)], check=True)


class PaperTests(unittest.TestCase):
    def wrong(self, text):
        with self.assertRaises(Unclear) as caught:
            paper.parse(text, CLIPS)
        return str(caught.exception)

    def test_shots_follow_each_other_and_begin_on_frames(self):
        film = paper.parse(TWO.replace('seconds="1"', 'seconds="1.04"'), CLIPS)
        self.assertEqual([(s.name, s.at, s.seconds) for s in film.shots], [("a", 0, 1.0), ("b", 1.0, 1.5)])
        self.assertEqual(film.seconds, 2.5)

    def test_everything_wrong_is_told_at_once_with_its_line(self):
        told = self.wrong('<shot name="a" clip="c9" seconds="1"/>\n<shot name="b" clip="c2" from="9" seconds="1" blur="2">\n<layer behind="who">x</layer></shot>')
        self.assertIn('there is no clip "c9"', told)
        self.assertIn("line 2, shot does not know blur", told)

    def test_only_a_lead_or_what_comes_through_stands_before_what_is_drawn(self):
        shot = '<shot clip="c1" seconds="1"><mark name="m" kind="{}" points="0 0 1 0 1 1"/><layer behind="m">x</layer></shot>'
        paper.parse(shot.format("subject"), CLIPS)
        self.assertIn("is a people", self.wrong(shot.format("people")))

    def test_what_is_drawn_keeps_its_html_and_the_footage_in_it(self):
        inner = '<b style="color:#fff">東京</b><footage clip="c2" from=".5" speed="2"></footage><script>frame((t) => t < 1)</script>'
        film = paper.parse(f'<shot clip="c1" seconds="1"><layer name="l" from=".2" follow="scene" takes-light="0 -> .5">{inner}</layer></shot>', CLIPS)
        layer = film.shots[0].layers[0]
        self.assertEqual((layer.html, layer.start, layer.said["stick"], layer.said["flat"]), (inner, 0.2, "scene", False))
        self.assertEqual(paper.footage_in(layer.html), [("c2", 0.5, 2.0, False)])

    def test_the_typefaces_a_film_names_are_found(self):
        css = ".a{font:600 34px/1.2 'Noto Sans TC', serif}.b{font-family:\"Anton\",sans-serif}.c{font-family:var(--x)}"
        film = paper.parse(f'<style>{css}</style><shot clip="c1" seconds="1"><layer><text font-family="Caveat">a</text></layer></shot>', CLIPS)
        self.assertEqual(sorted(faces.named(film)), ["Anton", "Caveat", "Noto Sans TC"])
        for families, found in (
            ('"Noto Sans TC",sans-serif', ["Noto Sans TC"]),
            ('"Noto Sans TC", "Anton", monospace', ["Noto Sans TC", "Anton"]),
            ('"Noto Sans TC","Anton"', ["Noto Sans TC", "Anton"]),
        ):
            film = paper.parse(f'<style>.a{{font:600 34px {families}}}</style><shot clip="c1" seconds="1"/>', CLIPS)
            self.assertEqual(faces.named(film), found)
        self.assertEqual(faces.lacking('"Yomogi"', "a你")[1], "你")
        self.assertEqual(faces.lacking('"Yomogi","Clipen Iansui"', "a你")[1], "")


class WithinTests(unittest.TestCase):
    """The person lets the 2 seconds of b change (3 to 5 s); a, c and d stay what they are."""

    CLIPS = {"c1": 20.0, "c2": 20.0}
    A = '<shot name="a" clip="c1" from="1" seconds="3" sound="1"><layer name="hat" from=".5" seconds="1"><p>帽子</p></layer></shot>'
    B = '<shot name="b" clip="c2" from="0" seconds="2" sound="1"><layer name="mine" move="40 -20"><p>我的</p></layer><layer name="line-b" from=".2" seconds="1"><p>二</p></layer></shot>'
    C = '<shot name="c" clip="c1" from="8" seconds="2.52" sound="1"><layer name="line-c"><p>三</p></layer></shot>'
    D = '<shot name="d" clip="c2" from="6" seconds="3.17" look="contrast: .1"/>'
    JOIN = '<join seconds=".5" x="1"/>'
    LOGO = '<over name="logo" from="6" seconds="2"><b>LOGO</b></over>'
    SONG = '<music song="歌" from="0" at="0" gain="-6" out="1"/>'
    LATER = '<music song="鼓" from="2" at="7.52"/>'
    CAPTIONS = '<captions><p>{words}</p><fix clip="c1" at="2">對的字</fix><fix clip="c2" at="1">第二顆的字</fix></captions>'
    WHOLE = f'<film size="640x360" fps="30" look="grain: .1"><style>p{{color:red}}</style>{SONG}{LATER}{CAPTIONS}{A}{B}{C}{JOIN}{D}{LOGO}</film>'

    def told(self, *changes, scope=((3, 5),)):
        text = self.WHOLE
        for find, put in changes:
            self.assertEqual(text.count(find), 1, find)
            text = text.replace(find, put)
        read = lambda one: paper.parse(one, self.CLIPS)
        return within.outside(read(self.WHOLE), read(text), [{"start_seconds": a, "end_seconds": b} for a, b in scope], {"新": 3.0, "鐘": 2.0, "旁白": 9.0})

    def test_whatever_is_outside_is_told(self):
        a, b, c, d = self.A, self.B, self.C, self.D
        for what, says, *changes in (
            ("a shot gone", "a is gone", (a, "")),
            ("the last one shorter", "d: seconds", ('seconds="3.17"', 'seconds="1"')),
            ("another order", "the order of the shots", (c + self.JOIN + d, d + self.JOIN + c)),
            ("another look of a shot", "d: look", ("contrast: .1", "contrast: .4")),
            ("other footage", "a: from", ('from="1" seconds="3"', 'from="2" seconds="3"')),
            ("silence", "c: sound", ('seconds="2.52" sound="1"', 'seconds="2.52"')),
            ("a layer gone", 'a: the layer "hat"', ('<layer name="hat" from=".5" seconds="1"><p>帽子</p></layer>', "")),
            ("other words", 'a: the layer "hat"', ("帽子", "鞋子")),
            ("a new layer", 'c: the layer "new"', ('<layer name="line-c">', '<layer name="new"><i>x</i></layer><layer name="line-c">')),
            ("a new shot at the end", "e is new and stands after d", (d, d + '<shot name="e" clip="c1" seconds="1"/>')),
            ("a new shot between two that stay", "e is new and stands between c and d", (self.JOIN, '<shot name="e" clip="c1" seconds="1"/>' + self.JOIN)),
            ("their own shot moved out of its place", "b was moved after d", (b, ""), (d, d + b)),
            ("one of them in two", "d: ", (d, '<shot name="d" clip="c2" from="6" seconds="1" look="contrast: .1"/><shot name="d2" clip="c2" from="7" seconds="2.17" look="contrast: .1"/>')),
            ("another join", "d: the join before it", (' x="1"', ' x="-1"')),
            ("no song", '<music song="歌">', (self.SONG, "")),
            ("a softer song", '<music song="歌">', ('gain="-6"', 'gain="-20"')),
            ("one more song", '<music song="新">', (self.SONG, self.SONG + '<music song="新" at="6"/>')),
            ("another size", "the film's size", ("640x360", "360x640")),
            ("the shared style", "<style>", ("color:red", "color:blue")),
            ("the look of all of it", "the look of the whole film", ("grain: .1", "grain: .5")),
            ("how all captions look", "the design in <captions>", ("<p>{words}</p>", "<b>{words}</b>")),
            ("a caption of another shot", '<fix clip="c1" at="2">', ("對的字", "別的字")),
            ("all captions", "<captions>", (self.CAPTIONS, "")),
            ("a logo gone", '<over name="logo">', (self.LOGO, "")),
            ("a new one over all of it", '<over name="all">', (self.LOGO, self.LOGO + '<over name="all"><i>x</i></over>')),
        ):
            with self.subTest(what):
                self.assertIn(says, "\n".join(self.told(*changes)))

    def test_inside_everything_goes_and_what_follows_moves_along(self):
        b = self.B
        later = lambda by: [('<over name="logo" from="6"', f'<over name="logo" from="{6 + by}"'), ('at="7.52"', f'at="{7.52 + by:.2f}"')]
        for what, *changes in (
            ("nothing at all",),
            ("other footage", ('clip="c2" from="0"', 'clip="c1" from="12.5"')),
            ("longer by a part of a frame", ('from="0" seconds="2"', 'from="0" seconds="3.35"'), *later(1.35)),
            ("shorter", ('from="0" seconds="2"', 'from="0" seconds="1.21"'), *later(-0.79)),
            ("something drawn in it", ('<layer name="mine"', '<layer name="new"><i>x</i></layer><layer name="mine"')),
            ("other words", ("<p>二</p>", "<p>貳</p>")),
            ("gone", (b, ""), *later(-2)),
            ("two of it", (b, b.replace('seconds="2"', 'seconds="1.2"', 1) + '<shot name="b2" clip="c2" from="1.2" seconds=".8" sound="1"/>')),
            ("another name", ('<shot name="b"', '<shot name="bee"')),
            ("a join into it and out of it", (b, self.JOIN + b + '<join seconds=".4" open="fade"/>')),
            ("a look and a camera", ('from="0" seconds="2"', 'from="0" seconds="2" camera="zoom: 1 -> 1.2" look="warmth: .3"')),
            ("what is said in it", ("第二顆的字", "改過的字")),
            ("something over only it", (self.LOGO, self.LOGO + '<over name="mark" from="3.2" seconds="1.5"><i>x</i></over>')),
            ("written another way", ('seconds="3.17"', 'seconds="3.170"'), ("<b>LOGO</b>", "<b>LOGO</b>\n")),
        ):
            with self.subTest(what):
                self.assertEqual(self.told(*changes), [])

    def test_what_lies_over_the_film_or_is_heard_goes_along_with_its_shots(self):
        told = self.told(('from="0" seconds="2"', 'from="0" seconds="3"'))
        self.assertEqual(told, ['<over name="logo"> goes along with the shots it was with: from="7.00" seconds="2.00"', '<music song="鼓"> goes along with the shots it was with: at="8.52"'])

    def test_sounds_belong_to_their_shot_and_what_is_heard_with_the_others_stays(self):
        bell = lambda at, more="": f'<sound file="鐘" at="{at}" seconds=".5"{more}/>'
        voice = '<sound file="旁白" at="5.5" seconds="4" speech="1"/>'
        a, b, c = (s.replace("</shot>", one + "</shot>") for s, one in ((self.A, bell(1)), (self.B, bell(0.2) + bell(1.2)), (self.C, bell(2))))
        self.WHOLE = f'<film size="640x360" fps="30">{voice}<captions><p>{{words}}</p><fix clip="旁白" at="1">我說的</fix></captions>{a}{b}{c}{self.D}</film>'
        for what, says, *changes in (
            ("gone from a shot that stays", '<sound name="鐘"> in a', (bell(1), "")),
            ("gone from the last", '<sound name="鐘"> in c', (bell(2), "")),
            ("softer", '<sound name="鐘"> in a', (bell(1), bell(1, ' gain="-9"'))),
            ("later in it", 'at="1.00"', (bell(1), bell(1.6))),
            ("no voice", '<sound name="旁白">', (voice, "")),
            ("the voice elsewhere", '<sound name="旁白"> goes along with the shots it was with: at="5.50"', ('at="5.5"', 'at="6.5"')),
            ("a new one in a shot that stays", '<sound name="新"> in c is heard outside', (bell(2), bell(2) + '<sound file="新" at="1"/>')),
            ("a new one over the film", '<sound name="新"> is heard outside', (voice, voice + '<sound file="新" at="8"/>')),
            ("a new one that rings on", '<sound name="新"> in b is heard outside', (bell(1.2), '<sound file="新" at="1.2"/>')),
            ("moved out of theirs", '<sound name="鐘"> in c is heard outside', (bell(1.2), ""), (bell(2), bell(2) + bell(1.2))),
            ("another word of the voice", '<fix clip="旁白" at="1">', ("我說的", "別的")),
            ("with the shots wrong too", "a is gone", (a, "")),
        ):
            with self.subTest(what):
                self.assertIn(says, "\n".join(self.told(*changes)))
        # A voice over all of it, softer only here.
        long = '<sound file="旁白" at="2" seconds="7.5" speech="1"/>'
        three = '<sound file="旁白" at="2" seconds="1" speech="1" out="0"/><sound file="旁白" at="3" from="1" seconds="2" gain="{}" speech="1" in="0" out="0"/><sound file="旁白" at="5" from="{}" seconds="4.5" speech="1" in="0"/>'
        whole, self.WHOLE = self.WHOLE, self.WHOLE.replace(voice, long).replace('<fix clip="旁白" at="1">我說的</fix>', "")
        self.assertEqual(self.told((long, three.format(-9, 3))), [])
        self.assertTrue(self.told((long, three.format(-9, 4))))
        self.assertIn("write it as parts", self.told((long, long.replace('at="2"', 'at="2" gain="-9"')))[0])
        self.WHOLE = whole
        for what, *changes in (
            ("nothing at all",),
            ("a line further down", ("<captions>", "\n\n<captions>")),
            ("gone from theirs", (bell(1.2), "")),
            ("elsewhere in theirs", (bell(1.2), bell(0.7))),
            ("softer in theirs", (bell(1.2), bell(1.2, ' gain="-9"'))),
            ("a new one in theirs", (bell(1.2), '<sound file="新" at=".5" seconds="1"/>')),
            ("the bell of it written over the film", (bell(1.2), ""), (voice, voice + '<sound file="鐘" at="4.2" seconds=".5"/>')),
            ("the voice in two parts", (voice, '<sound file="旁白" at="5.5" seconds="2" speech="1" out="0"/><sound file="旁白" at="7.5" from="2" seconds="2" speech="1" in="0"/>')),
            ("their shot gone", (b, ""), ('at="5.5"', 'at="3.5"')),
            ("their shot longer", ('from="0" seconds="2"', 'from="0" seconds="3"'), ('at="5.5"', 'at="6.5"')),
        ):
            with self.subTest(what):
                self.assertEqual(self.told(*changes), [])

    def test_a_song_softer_in_one_stretch_and_captions_for_one_stretch(self):
        parts = lambda third, low="-20": f'<music song="歌" from="0" at="0" to="3" gain="-6" out="0"/><music song="歌" from="3" at="3" to="5" gain="{low}" in="0" out="0"/><music song="歌" from="{third}" at="5" gain="-6" in="0" out="1"/>'
        self.assertEqual(self.told((self.SONG, parts(5))), [])
        self.assertEqual(self.told((self.SONG, parts(5).replace('<music song="歌" from="3" at="3" to="5" gain="-20" in="0" out="0"/>', ""))), [])
        told = self.told((self.SONG, parts(6)))
        self.assertTrue(told and 'up to to="3" with out="0", again at="3" to="5"' in told[-1], told)
        self.assertTrue(self.told((self.SONG, parts(5).replace('out="1"', 'out="3"'))))
        # Asked for in a film without any: under every shot that is heard, or only here.
        whole = self.WHOLE
        try:
            type(self).WHOLE = whole.replace(self.CAPTIONS, "")
            add = (self.B, self.CAPTIONS + self.B)
            self.assertIn("write each line that is said as a <layer> of its shot", self.told(add)[0])
            type(self).WHOLE = self.WHOLE.replace(self.A, self.A.replace(' sound="1"', "")).replace(self.C, self.C.replace(' sound="1"', ""))
            self.assertEqual(self.told(add), [])
        finally:
            type(self).WHOLE = whole

    def test_two_stretches_and_a_film_that_is_the_same(self):
        self.assertEqual(self.told((self.A, ""), (self.B, self.B + '<shot name="new" clip="c1" seconds="1"/>'), *((x, y) for x, y in [('from="6" seconds="2"', 'from="4" seconds="2"'), ('at="7.52"', 'at="5.52"')]), scope=((0, 1), (3, 5))), [])
        self.assertEqual(self.told(scope=()), [])
        self.assertTrue(self.told(("<p>二</p>", "<p>貳</p>"), scope=()))


class CaptionTests(unittest.TestCase):
    BOOK = {"clips": {"c1": {"speech": [[1.2, 1.8, "走吧", False, "zh"], [2.0, 2.6, "聽不清楚", True, "zh"]]}, "c2": {"speech": []}}}

    def lines(self, inner, sound="1"):
        text = f'<shot name="a" clip="c1" from="1" seconds="2" sound="{sound}"/><captions><p>{{words}}</p>{inner}</captions>'
        return captions.lines(paper.parse(text, CLIPS), self.BOOK)

    def test_what_is_said_comes_when_it_is_said_and_what_was_unclear_is_left_out_and_told(self):
        rows, notes = self.lines("")
        self.assertEqual([(r.html, round(r.start, 2)) for r in rows], [("<p>走吧</p>", 0.2)])
        self.assertIn("聽不清楚", notes[0])

    def test_words_the_ai_is_sure_of_take_their_place(self):
        rows, notes = self.lines('<fix clip="c1" at="2.3">看<br>那裡</fix><fix clip="c1" at="1.5"></fix>')
        self.assertEqual([r.html for r in rows], ["<p>看<br>那裡</p>"])
        self.assertEqual(notes, [])

    def test_a_silent_shot_has_no_captions(self):
        self.assertEqual(self.lines("", "0")[0], [])


class LeftOutTests(unittest.TestCase):
    """What is said and stands in no caption: told with where it is, and written in by a person."""

    BOOK = {"clips": {"c1": {"speech": [[1.2, 1.8, "走吧", False, "zh"], [2.0, 2.6, "聽不清楚", True, "zh"], [2.8, 3.4, "下一句", False, "zh"], [2.85, 3.6, "同時講", False, "zh"], [3.9, 4.8, "後面", True, "zh"]]}, "c2": {"speech": [[0.5, 1.5, "快放也要", False, "zh"]]}}}
    FILM = '<film size="1080x1920" fps="30"><captions><p class="s">{words}</p></captions><shot name="a" clip="c1" from="1" seconds="3" sound="1"/><shot name="b" clip="c2" from="0" seconds="2" speed="0: 1, end: 3" sound="1"></shot></film>'

    def read(self, text):
        return paper.parse(text, CLIPS)

    def test_only_what_was_not_sure_is_left_out(self):
        rows, _, left = captions.spoken(self.read(self.FILM), self.BOOK)
        # Two at once stand one after the other, and a shot whose speed changes keeps its words.
        self.assertEqual([r.html[13:-4] for r in rows], ["走吧", "下一句", "同時講", "快放也要"])
        self.assertTrue(all(a.start + a.seconds <= b.start + 1e-6 for a, b in zip(rows, rows[1:])))
        # The end of a line that was cut away is no gap.
        self.assertEqual([(one["id"], one["why"], one["text"]) for one in left], [("c1@2.0", "unsure", "聽不清楚")])

    def test_what_a_person_writes_stands_as_the_films_own_and_stays_when_an_ai_writes_it_anew(self):
        from clipen.onefilm import kept

        [place] = captions.spoken(self.read(self.FILM), self.BOOK)[2]
        text = captions.written(self.FILM, self.read(self.FILM), self.BOOK, place, "第一行\n第二行 <b>")
        film = self.read(text)
        self.assertEqual([l.html for l in film.shots[0].layers], ['<p class="s">第一行</p>', '<p class="s">第二行 &lt;b&gt;</p>'])
        self.assertEqual(captions.spoken(film, self.BOOK)[2], [])
        anew = self.FILM.replace('name="a" clip="c1" from="1" seconds="3"', 'name="z" clip="c1" from="1.5" seconds="2"')
        mended = kept.mended(text, anew, self.read)[0]
        layers = self.read(mended).shots[0].layers
        self.assertEqual([round(l.start, 2) for l in layers][0], 0.5)
        self.assertEqual(len(layers), 2)

    def test_a_film_whose_captions_were_written_line_by_line_is_told_the_same(self):
        line = lambda name, at, words: f'<layer name="{name}" from="{at}" seconds=".6"><div class="cap">{words}</div></layer>'
        text = f'<film size="1080x1920" fps="30"><shot name="a" clip="c1" from="1" seconds="3" sound="1">{line("l1", ".2", "走吧")}{line("l2", "1.8", "下一<br>句")}</shot></film>'
        self.assertEqual(captions.spoken(self.read(text), self.BOOK)[2][0]["id"], "c1@2.0")
        none = '<film size="1080x1920" fps="30"><shot name="a" clip="c1" from="1" seconds="3" sound="1"/></film>'
        self.assertEqual(captions.spoken(self.read(none), self.BOOK)[2], [])  # Nobody wanted any there.


class TonguesTests(unittest.TestCase):
    """Captions of what is said in another language than the person writes in."""

    ROWS = [[1.0, 2.0, "This is so good", False, "en"], [2.2, 2.9, "mumbled", True, "en"], [3.0, 4.0, "真的好吃", False, "zh"]]
    FILM = '<film size="1080x1920" fps="30"><captions><p class="s">{words}</p></captions><shot name="a" clip="c1" from="1" seconds="3" sound="1"/></film>'

    def job(self, asked="剪一支探店的片", film="", **more):
        said = {"asked": asked, "language": "zh-TW", "settled": {}, "change": None, **more}
        return types.SimpleNamespace(said=said, book={"clips": {"c1": {"speech": self.ROWS}, "c2": {}}}, read=lambda name: film)

    def read(self, text):
        return paper.parse(text, CLIPS)

    def shown(self, text):
        return [re.sub("<[^>]*>", "", l.html) for l in captions.lines(self.read(text), self.job().book)[0]]

    def test_a_language_is_told_from_what_is_written(self):
        for text, language in (("剪一支 Tokyo 的 vlog", "zh"), ("Make a film of my trip to 東京", "en"), ("東京の動画を作って", "ja"), ("서울 여행 영상", "ko"), ("Quiero un video de la comida", "es"), ("Cut it", "en"), ("123", None)):
            self.assertEqual(tongues.of(text), language, text)
        for text in ("英文字幕", "字幕翻成中文", "把字幕改回原文", "add English subtitles", "captions in Spanish"):
            self.assertTrue(tongues.names_one(text), text)
        for text in ("要有字幕", "字幕大一點", "剪一支中文歌的片，字幕放下面", "bigger captions"):
            self.assertFalse(tongues.names_one(text), text)

    def test_only_what_is_heard_in_another_language_is_asked_for(self):
        [one] = tongues.missing(self.read(self.FILM), self.job())
        self.assertEqual(one[:4], ("c1", 1.0, 2.0, "This is so good"))
        self.assertIn("up to 7: This is so good", tongues.lines_to_say([one], self.job()))
        self.assertIsNotNone(tongues.told_of(self.job(), ["c1"]))
        same = self.job("Make a film", captions_as_spoken=True), self.job(settled={"captions": "none, though what is said may be heard"})
        for job in same:
            self.assertEqual((tongues.missing(self.read(self.FILM), job), tongues.told_of(job, ["c1"])), ([], None))
        # A film that has only what was spoken stays so when something else of it is changed.
        self.assertEqual(tongues.missing(self.read(self.FILM), self.job(change={"instruction": "短一點"})), [])
        self.assertEqual(len(tongues.missing(self.read(self.FILM), self.job(change={"instruction": "字幕翻成中文"}))), 2)

    def test_the_one_or_the_other_is_shown_and_both_are_kept(self):
        both = self.FILM.replace("</film>", '<say clip="c1" at="1.5">這也 &amp; 太好吃</say></film>')
        self.assertEqual(self.shown(self.FILM), ["This is so good", "真的好吃"])
        self.assertEqual(self.shown(both), ["這也 &amp; 太好吃", "真的好吃"])
        spoken = paper.show(both, "spoken")
        self.assertEqual(self.shown(spoken), ["This is so good", "真的好吃"])
        self.assertEqual(self.shown(paper.show(spoken, "said")), self.shown(both))
        self.assertEqual(tongues.missing(self.read(both), self.job()), [])
        told = lambda text: tongues.state(self.read(text), self.job())
        self.assertEqual([told(t) for t in (self.FILM, both, spoken)], [{"shown": a, "both": b, "language": "zh"} for a, b in (("spoken", False), ("said", True), ("spoken", True))])
        # Written anew without them, the lines and the choice are there again.
        again = tongues.kept(spoken, self.FILM.replace('seconds="3"', 'seconds="2.5"'))
        self.assertEqual((paper.says(again), paper.shown(again)), (paper.says(both), "spoken"))
        self.assertEqual(tongues.kept(self.FILM, self.FILM), self.FILM)

    def test_what_a_person_wrote_stands_whichever_is_shown(self):
        both = self.FILM.replace("</film>", '<say clip="c1" at="1.5">太好吃</say></film>')
        book = self.job().book
        [place] = captions.spoken(self.read(both), book)[2]
        self.assertEqual(place["text"], "mumbled")
        text = captions.written(both, self.read(both), book, place, "我補的")
        for one in (text, paper.show(text, "spoken")):
            self.assertEqual([re.sub("<[^>]*>", "", l.html) for l in self.read(one).shots[0].layers], ["我補的"])


class VoiceTests(unittest.TestCase):
    """Where somebody speaks and no word was caught, told from the lines that were understood in the same sound."""

    @staticmethod
    def sound(*parts):
        rng, out = np.random.default_rng(3), []
        for what, seconds in parts:
            t = np.arange(int(seconds * voices.RATE)) / voices.RATE
            voice = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 20)) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))
            out.append({"voice": 0.1 * voice, "quiet": 0 * t, "noise": 0.1 * rng.standard_normal(len(t))}[what] + 0.0005 * rng.standard_normal(len(t)))
        return voices.measured(np.concatenate(out).astype(np.float32))

    def test_a_voice_nobody_wrote_down_is_found_and_noise_is_not_taken_for_one(self):
        rows = self.sound(("quiet", 1), ("voice", 2), ("quiet", 1), ("voice", 1.5), ("quiet", 1), ("noise", 2), ("quiet", 1))
        [(a, b)] = voices.unwritten(rows, [(1, 3)], [(1, 3)])
        self.assertAlmostEqual(a, 4, delta=0.2)
        self.assertAlmostEqual(b, 5.5, delta=0.2)
        self.assertEqual(voices.unwritten(rows, [(1, 3)], [(1, 3), (4, 5.5)]), [])

    def test_nothing_is_said_where_no_line_was_understood(self):
        self.assertEqual(voices.unwritten(self.sound(("quiet", 1), ("voice", 2)), [], []), [])


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        root = Path(cls.home.name)
        (root / "clips").mkdir()
        ran("-f", "lavfi", "-i", "testsrc2=s=640x360:r=10:d=4", "-f", "lavfi", "-i", "sine=440:d=4", "-pix_fmt", "yuv420p", root / "clips/one.mp4")
        ran("-f", "lavfi", "-i", "color=0x2040a0:s=360x640:r=10:d=3", "-pix_fmt", "yuv420p", root / "clips/two.mp4")
        cls.job = Job.begin(root / "job", footage.sources(root / "clips"), {}, "剪一支短片", size=(640, 360), fps=10)
        cls.table = Table(root / "job")

    def refused(self, name, **arguments):
        with self.assertRaises(ProjectError) as caught:
            self.table.call(name, arguments)
        return caught.exception.message

    def test_a_project_never_says_which_program_is_run(self):
        # It may be somebody else's: brought in, or there already in the folder Clipen is started in.
        with TemporaryDirectory() as home, patch.dict(os.environ, {"CLIPEN_FFMPEG": "/mine"}), patch("clipen.bootstrap.clipen_data_root", return_value=Path(home) / "clipen"):
            for name in ("job.json", "book.json"):
                (Path(home) / name).write_bytes((self.job.folder / name).read_bytes())
            self.assertNotIn("/mine", (self.job.folder / "job.json").read_text(encoding="utf-8"))
            said = json.loads((Path(home) / "job.json").read_text(encoding="utf-8"))
            self.assertEqual(said["environment"], {})
            said |= {"environment": {"CLIPEN_FFPROBE": "/theirs", "CLIPEN_FILM_PAINTER": '["/theirs"]'}, "data_root": f"{home}/theirs"}
            (Path(home) / "job.json").write_text(json.dumps(said), encoding="utf-8")
            before = dict(os.environ)
            with patch("clipen.editing.painting_tools.PaintingTools._cutout_model", lambda tools: tools.local_data_root):
                self.assertEqual(Job(home).maker().cutter, Path(home) / "clipen")
            self.assertEqual(dict(os.environ), before)

    def test_the_tools_answer_in_a_program_of_their_own(self):
        asked = "".join(json.dumps({"jsonrpc": "2.0", "id": n, "method": m, "params": {}}) + "\n" for n, m in ((1, "initialize"), (2, "tools/list")))
        said = subprocess.run([sys.executable, "-m", "clipen.onefilm.server", "--folder", str(self.job.folder)], input=asked, capture_output=True, text=True, timeout=60)
        self.assertEqual(said.stderr, "")
        self.assertEqual([tool["name"] for tool in json.loads(said.stdout.splitlines()[1])["result"]["tools"]], list(NAMES))

    def test_the_footage_is_told_with_pictures_of_every_clip(self):
        answer = self.table.call("see_footage", {})
        self.assertIn("c1 4.0s 640x360", answer.payload["footage"])
        self.assertIn("c2 3.0s 360x640", answer.payload["footage"])
        # Upright footage has pages of its own, so that it is not shown as stamps.
        self.assertEqual([p.parent.name for p in answer.images], ["pages", "pages-tall"])
        self.assertEqual(len(self.table.call("look_closer", {"places": [{"clip": "c1", "from": "1", "to": 2}]}).images), 1)
        self.assertIn("past its end", self.refused("look_closer", places=[{"clip": "c1", "from": 8, "to": 9}]))

    def test_a_film_is_written_changed_and_handed_over(self):
        told = self.table.call("write_film", {"film": f"```html\n{TWO}\n```"})
        self.assertEqual(told.payload["shots"], ["a 0.00-1.00", "b 1.00-2.50"])
        self.assertTrue(told.images)
        self.assertIn("nothing was changed", self.refused("change_film", changes=[{"find": "shot", "replace": "x"}]))
        self.assertIn("4.0 s", self.refused("change_film", changes=[{"find": 'from="1"', "replace": 'from="3.5"'}]))
        self.assertIn("4.0 s", self.refused("hand_over", says="好了", missing=[]))
        told = self.table.call("change_film", {"changes": [{"find": 'from="3.5"', "replace": 'from="2"'}]})
        self.assertEqual(told.payload["pictures"], "of the shots that became different")
        self.table.call("hand_over", {"says": "好了", "missing": ["沒有字"]})
        self.assertEqual(json.loads(self.table.job.read("handed.json"))["missing"], ["沒有字"])
        target = Path(self.home.name) / "film.mp4"
        turn.finish(self.job, target)
        source = footage.probe(target, "film")
        self.assertEqual((source.width, source.height, round(source.seconds, 1), source.sound), (640, 360, 2.5, True))

    def made(self, count):
        """Waits until so many shots were made beside whoever writes the film."""
        until = time.monotonic() + 60
        while time.monotonic() < until:
            if (told := self.job.read("ahead.txt").splitlines() or [""])[-1].endswith(f"{count} of {count} there"):
                return
            time.sleep(0.1)
        self.fail(f"not made: {told}")

    def test_the_full_size_is_made_while_the_film_is_looked_at_and_only_what_changed_is_made_again(self):
        self.addCleanup(self.table.close)
        self.job.keep("ahead.txt", "")
        self.table.call("write_film", {"film": TWO.replace('from="1"', 'from="1.5"')})
        folder = self.job.folder / "pieces"
        self.made(2)
        first = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
        self.table.call("change_film", {"changes": [{"find": 'clip="c2"', "replace": 'clip="c2" from="1"'}]})
        self.table.close()
        target = Path(self.home.name) / "again.mp4"
        turn.finish(self.job, target)
        now = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
        self.assertEqual({k: now[k] for k in first}, first)
        self.assertEqual(len(now) - len(first), 1)
        film, frames, last = cv2.VideoCapture(str(target)), 0, None
        while True:
            there, picture = film.read()
            if not there:
                break
            frames, last = frames + 1, picture
        self.assertEqual(frames, 25)
        self.assertLess(np.abs(last[180, 320].astype(int) - [160, 64, 32]).max(), 8)

    def test_what_takes_long_begins_while_the_ai_goes_on(self):
        self.addCleanup(self.table.close)
        self.job.keep("ahead.txt", "")
        marked = TWO.replace('seconds="1"/>', 'seconds="1"><mark name="m" kind="surface" points=".2 .2 .8 .2 .8 .8 .2 .8"/></shot>')
        told = self.table.call("write_film", {"film": marked, "look": False})
        self.assertFalse(told.images)
        self.assertIn("begun", told.payload)
        self.made(2)
        self.assertIn("4.0 s", self.refused("write_film", film=TWO.replace('from="1"', 'from="3.9"'), look=False))

    def test_what_is_thought_through_is_made_while_the_rest_is_still_written(self):
        self.addCleanup(self.table.close)
        self.job.keep("ahead.txt", "")
        folder = self.job.folder / "pieces"
        self.table.call("write_film", {"film": TWO.replace('from="1"', 'from="0.5"'), "look": False})
        self.made(2)
        first = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
        told = self.table.call("change_film", {"add": '<shot name="c" clip="c1" from="2.5" seconds="1"/>', "look": False})
        self.assertEqual(told.payload["shots"][-1], "c 2.50-3.50")
        self.made(3)
        now = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
        self.assertEqual({k: now[k] for k in first}, first)
        self.assertEqual(len(now) - len(first), 1)

    def test_a_shot_made_alone_is_the_shot_of_the_whole_film_and_all_that_passes_in_a_quick_layer_is_there(self):
        # The footage in the second layer runs through many of its pictures while the shutter is open once.
        quick = '<layer name="q" from=".2"><div id="d" style="position:absolute;left:0;top:0;width:200px;height:200px">'
        quick += '<footage clip="c1" from=".3" speed="6"></footage></div><script>frame((t) => { d.style.left = t * 1500 % 440 + "px" })</script></layer>'
        film = paper.parse(
            '<film size="640x360" fps="10"><shot name="a" clip="c1" from="1" seconds="1"/>'
            f'<join seconds=".4" x=".3"/><shot name="b" clip="c2" seconds="1.5">{quick}</shot><shot name="c" clip="c1" seconds=".5"/>'
            '<over from="0" seconds="3"><layer name="o"><b style="font-size:60px;color:#fff">東京</b></layer></over></film>',
            {k: s.seconds for k, s in self.job.clips.items()},
        )
        maker = self.job.maker()
        self.assertEqual(maker.one_by_one(film, lambda: False), (3, 3, []))
        made = maker.prepare(film, False)
        self.assertTrue(all(path.is_file() for path, _ in maker._places(made)))
        maker.ready(made, range(30), True)
        self.assertEqual(made.trouble, [])

    def test_nobody_waits_for_footage_that_is_not_measured_yet(self):
        with TemporaryDirectory() as home:
            job = Job.begin(Path(home) / "job", self.job.clips, {}, "剪", size=(640, 360), fps=10, wait=True)
            rows = sorted(job.read("measured.jsonl").splitlines(keepends=True), key=lambda row: '"c1"' not in row)
            job.keep("measured.jsonl", rows[0])
            table = Table(job.folder)
            self.addCleanup(table.close)
            with patch("clipen.onefilm.table.SOME", 1):
                told = table.call("see_footage", {})
                self.assertIn("c1 4.0s", told.payload["footage"])
                self.assertIn("1 clips are left", told.payload["footage"])
                job.keep("measured.jsonl", "".join(rows))
                told = table.call("see_footage", {}).payload["footage"]
            self.assertIn("c2 3.0s", told)
            self.assertNotIn("c1 4.0s", told)
            self.assertNotIn("are left", told)

    def test_only_what_is_asked_for_is_listened_to_and_the_rest_comes_later(self):
        with TemporaryDirectory() as home, patch("clipen.onefilm.table.HEARING", 0.5):
            job = Job.begin(Path(home) / "job", self.job.clips, {}, "剪", size=(640, 360), fps=10)
            table = Table(job.folder)
            self.addCleanup(table.close)
            job.heard({}, True)
            self.assertIn("nobody listened to 1 of the clips", table.call("see_footage", {}).payload["footage"])
            told = table.call("listen", {"clips": ["c1", "c2"]}).payload["said"]
            self.assertIn("c2 has no sound", told)
            self.assertIn("comes with a later answer", told)
            self.assertEqual(job.to_hear(), ["c1"])
            job.heard({"c1": [[1.0, 1.6, "走吧", False, "zh"]]}, False)
            told = table.call("look_closer", {"places": [{"clip": "c1", "from": 1, "to": 2}]}).payload
            self.assertIn("走吧", told["said_in_the_clips"])
            self.assertIn("走吧", table.call("listen", {"clips": ["c1"]}).payload["said"])

    def test_what_is_broken_is_told_once_and_all_together(self):
        self.addCleanup(self.table.close)
        dark = TWO.replace('seconds="1"/>', 'seconds="1" look="dark: 1"/>').replace('seconds="1.5"/>', 'seconds="1.5" look="dark: 1"/>')
        self.table.call("write_film", {"film": dark, "look": False})
        self.table.told_of = False
        told = self.refused("hand_over", says="好了", missing=[])
        self.assertIn("black at 0.", told)
        self.assertIn("black at 1.", told)
        self.table.call("hand_over", {"says": "好了", "missing": []})
        self.assertEqual(json.loads(self.table.job.read("handed.json"))["front"], [])

    def test_a_plain_colour_is_the_colour_that_was_asked_for(self):
        _, clip = self.table.maker.prepare(self.table.maker.read('<film size="640x360"><shot colour="#17140f" seconds="1"/></film>'), True).clips.popitem()
        picture = cv2.imread(str(next(Path(clip[0]["folder"]).glob("*.jpg"))))
        self.assertLess(np.abs(picture[5, 5].astype(int) - [15, 20, 23]).max(), 4)

    def test_the_server_has_these_tools_and_no_others_and_the_ai_is_told_what_was_asked(self):
        server = FilmMcpServer(self.table)
        listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        self.assertEqual(tuple(t["name"] for t in listed), NAMES)
        answer = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "write_film", "arguments": {"film": "<film></film>" + " " * 40}}})
        self.assertTrue(answer["result"]["isError"])
        self.assertIn("there is no <shot>", answer["result"]["content"][0]["text"])
        said = turn.prompt(self.job, [("家", "只用黑白")])
        for part in ("剪一支短片", "只用黑白", "hand_over", "Noto Serif TC"):
            self.assertIn(part, said)

    @unittest.skipUnless(os.environ.get("CLIPEN_FILM_PAINTER"), "needs the app's own page")
    def test_what_is_drawn_stands_where_it_was_drawn(self):
        layer = '<layer name="box" follow="footage"><div style="position:absolute;left:0;top:0;width:320px;height:180px;background:#f00"></div></layer>'
        maker = self.table.maker
        made = maker.prepare(maker.read(f'<film size="640x360" fps="10"><shot clip="c2" seconds="1" camera="zoom: 1"/><shot clip="c1" seconds="1" camera="zoom: 2; x: .5; y: .5">{layer}</shot></film>'), False)
        picture = next(iter(maker.frames(made, [15])))
        # Twice as close about the middle: the footage's upper left quarter reaches from the corner to the middle of the film.
        self.assertGreater(picture[90, 160, 2], 230)
        self.assertLess(picture[90, 160, 1], 30)
        self.assertFalse(picture[300, 500, 2] > 230 and picture[300, 500, 1] < 30)


    @unittest.skipUnless(os.environ.get("CLIPEN_FILM_PAINTER"), "needs the app's own page")
    def test_a_script_may_draw_with_the_picture_its_shot_shows(self):
        """An effect no tool has: the shot's own picture, taken to pieces by the layer's script."""
        layer = """<layer name="own" follow="footage"><footage style="display:none"></footage><canvas width="640" height="360"></canvas><script>
        const c = layer.querySelector('canvas').getContext('2d')
        frame(() => { c.drawImage(picture(), 0, 0, 640, 360); const d = c.getImageData(0, 0, 640, 360); for (let k = 0; k < d.data.length; k += 4) { d.data[k] = 255 - d.data[k]; d.data[k + 1] = 255 - d.data[k + 1]; d.data[k + 2] = 255 - d.data[k + 2] } c.putImageData(d, 0, 0) })
        </script></layer>"""
        maker, shot = self.table.maker, '<film size="640x360" fps="10"><shot clip="c1" from=".5" seconds="1" speed="0: 1, end: 3" camera="zoom: 1">{}</shot></film>'
        plain, turned = (next(iter(maker.frames(maker.prepare(maker.read(shot.format(inner)), False), [7]))).astype(int) for inner in ("", layer))
        off = np.abs(plain + turned - 255)
        self.assertLess(np.median(off), 8)


class TremblingTests(unittest.TestCase):
    def outlines(self, wide):
        """Somebody who walks by, with a soft rim as wide as told for every frame."""
        made = []
        for n in range(30):
            one = np.zeros((360, 640), np.float32)
            cv2.ellipse(one, (200 + 4 * n, 220), (70, 130), 0, 0, 360, 1, -1)
            made.append(cv2.GaussianBlur(one, (0, 0), wide(n)))
        return made

    def test_an_edge_that_comes_and_goes_is_told_and_one_that_only_moves_is_not(self):
        there = [np.ones((360, 640), np.uint8)] * 30
        self.assertEqual(trembling(self.outlines(lambda n: 1.0), there), [])
        self.assertEqual(trembling(self.outlines(lambda n: 1.0 + n / 15), there), [])
        self.assertGreater(len(trembling(self.outlines(lambda n: 4.0 if n % 3 == 0 else 1.0), there)), 6)
        self.assertEqual(trembling(self.outlines(lambda n: 4.0 if n % 3 == 0 else 1.0), [np.zeros((360, 640), np.uint8)] * 30), [])


class QuietTests(unittest.TestCase):
    def quiet(self, inner, songs=None):
        return looking._quiet(paper.parse(TWO.replace("</film>", inner + "</film>"), CLIPS), {"s": {"analyzed_seconds": 2.0}} if songs is None else songs)

    def test_a_song_that_ends_before_the_film_is_told(self):
        self.assertIn("from 1.0 to 2.5", self.quiet('<music song="s" from="1"/>')[0])
        self.assertEqual(self.quiet('<music song="s"/>'), [])
        self.assertEqual(self.quiet('<music song="s" from="1"/><music song="s" from=".5" at="1"/>'), [])
        self.assertIn("from 0.0 to 2.5", self.quiet("")[0])
        self.assertEqual(self.quiet("", {}), [])


class ManyClipsTests(unittest.TestCase):
    def test_every_clip_is_seen_however_many_there_are(self):
        counts = {f"c{n}": 3 + n % 8 for n in range(150)}
        kept = book._within(counts, 330)
        self.assertLessEqual(sum(map(len, kept.values())), 330)
        self.assertTrue(all(kept[k] and max(kept[k]) < counts[k] for k in counts))
        self.assertEqual(book._within({"a": 3}, 330), {"a": [0, 1, 2]})


class PageTests(unittest.TestCase):
    def test_the_page_reaches_the_files_of_its_job_and_nothing_else(self):
        job = {"files": {"page.js": "/x/page.js"}, "folders": {"clip/k/": "/frames"}}
        self.assertEqual(file_for(ORIGIN + "page.js?1", job), Path("/x/page.js"))
        self.assertEqual(file_for(ORIGIN + "clip/k/00001.jpg", job), Path("/frames/00001.jpg"))
        for address in ("https://example.com/page.js", ORIGIN + "clip/k/../../etc", ORIGIN + "clip/z/1.jpg", "file:///etc/passwd"):
            self.assertIsNone(file_for(address, job))


if __name__ == "__main__":
    unittest.main()
