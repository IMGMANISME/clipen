"""A new film is measured against its Skill's standards, planned before it is cut, and fixed in a few named places."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_skill_production as fixtures

from clipen.editing import EditAgentTools
from clipen.editing.agent_models import ToolResult
from clipen.editing.film_checks import (
    caption_findings,
    designed_moments,
    duration_range,
    graphic_visibility,
    render_findings,
    standards,
    summary,
    timeline_findings,
)
from clipen.projects import ProjectError


def section(seconds, moment="片頭字"):
    return {"purpose": "抵達", "candidate_ids": [], "treatment": "原音", "seconds": seconds, "visual_moment": moment}


class FilmCheckTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.f.cut()

    def tearDown(self):
        self.f.tearDown()

    def plan(self, **extra):
        return {"intent": "東京", "uncertainties": [], "moments": [], "ending": "回頭的定格", **extra}

    def test_the_core_skill_declares_the_numbers_and_a_persons_own_length_wins(self):
        standard = standards(self.f.tools._skill_value())
        self.assertEqual(standard["max_gap_seconds"], 8)
        self.assertEqual(duration_range(standard, {"aspect_ratio": "9:16"}), (45.0, 60.0))
        self.assertEqual(
            duration_range(standard, {"aspect_ratio": "9:16", "target_duration_seconds": 90}), (81.0, 99.0)
        )
        # A film frozen before Skills declared numbers is measured by nothing.
        self.assertIsNone(standards({}))

    def test_validate_sequence_lists_what_to_fix_first_in_order_of_harm(self):
        checks = self.f.call("validate_sequence").payload["film_checks"]
        # The fixture cut runs 8 s against a 60 s target and has no graphics yet.
        self.assertEqual([f["check"] for f in checks["fix_first"]], ["duration", "opening", "ending"])
        self.assertFalse(checks["rendered"])

    def test_a_new_film_plans_length_and_each_sections_moment_before_it_is_cut(self):
        with self.assertRaises(ProjectError) as missing:
            self.f.call(
                "record_story_plan",
                **self.plan(),
                sections=[{"purpose": "抵達", "candidate_ids": [], "treatment": "原音"}],
            )
        self.assertEqual(missing.exception.code, "story_plan_incomplete")
        with self.assertRaises(ProjectError) as long:
            self.f.call("record_story_plan", **self.plan(), sections=[section(60), section(60), section(60)])
        self.assertEqual(long.exception.code, "story_plan_duration")
        # A reason given for departing from the default is accepted, and later checks report it as declared.
        reason = [{"default": "duration", "reason": "這次要完整收錄兩段表演"}]
        self.f.call(
            "record_story_plan", **self.plan(deviations=reason), sections=[section(60), section(60), section(60)]
        )
        checks = self.f.call("validate_sequence").payload["film_checks"]
        self.assertEqual([f["check"] for f in checks["declared"]], ["duration"])
        self.assertNotIn("duration", [f["check"] for f in checks["fix_first"]])

    def test_finish_waits_for_a_render_then_puts_the_findings_to_the_ai_once(self):
        valid = patch.object(EditAgentTools, "_production_validate_sequence", return_value=ToolResult({"issues": []}))
        found = {
            "rendered": False,
            "fix_first": [{"check": "gap", "message": "4.0–20.0 秒有 16.0 秒沒有設計過的視覺時刻。"}],
        }
        with valid, patch("clipen.editing.film_checks.film_check_summary", return_value=found):
            with self.assertRaises(ProjectError) as unrendered:
                self.f.call("finish_edit", summary="完成")
            self.assertEqual(unrendered.exception.code, "film_checks_need_render")
            found["rendered"] = True
            with self.assertRaises(ProjectError) as named:
                self.f.call("finish_edit", summary="完成")
            self.assertEqual(named.exception.code, "film_checks_open")
            self.assertIn("16.0 秒", str(named.exception))
            # The second time the findings no longer block; the change report gate comes next.
            with self.assertRaises(ProjectError) as next_gate:
                self.f.call("finish_edit", summary="完成")
            self.assertEqual(next_gate.exception.code, "change_report_invalid")

    def test_the_effect_plan_names_long_stretches_without_a_moment_once(self):
        shots = [i.item_id for i in self.f.tools._video().items]
        tight = {**standards(self.f.tools._skill_value()), "max_gap_seconds": 2}
        entry = {"element_id": "title", "item_id": shots[0], "moment": "開頭", "technique": "字卡", "idea": "片名"}
        with patch("clipen.editing.film_checks.standards", return_value=tight):
            with self.assertRaises(ProjectError) as gaps:
                self.f.call("record_effect_plan", effects=[entry])
            self.assertEqual(gaps.exception.code, "effect_plan_gaps")
            self.assertIn("4.0–8.0 秒", str(gaps.exception))
            # Recording the same plan again keeps the quiet stretch on purpose.
            self.assertEqual(self.f.call("record_effect_plan", effects=[entry]).payload["recorded"], 1)


class VisibilityTests(unittest.TestCase):
    """A graphic only fills a gap when a viewer can see it; a nearly invisible one is named, not counted."""

    def setUp(self):
        from PIL import Image

        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.footage = root / "footage.png"
        Image.new("RGB", (90, 160), (90, 110, 130)).save(self.footage)
        self.faint = root / "faint.png"
        Image.new("RGBA", (90, 160), (255, 255, 255, 6)).save(self.faint)
        self.bold = root / "bold.png"
        bold = Image.new("RGBA", (90, 160), (0, 0, 0, 0))
        bold.paste((255, 255, 255, 255), (10, 60, 80, 90))
        bold.save(self.bold)

    def tearDown(self):
        self.folder.cleanup()

    def timeline(self):
        from dataclasses import replace

        from clipen.domain import TextClip, Track, TrackKind

        f = fixtures.SkillProductionTests()
        f.setUp()
        f.cut()
        timeline = f.tools._timeline()
        f.tearDown()
        fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
        graphics = Track(
            "program-components",
            TrackKind.TITLE,
            (
                TextClip("glint", 0, round(2 * fps), "反光", "style-glint"),
                TextClip("title", round(5 * fps), round(2 * fps), "片名", "style-title"),
            ),
        )
        return replace(timeline, tracks=timeline.tracks + (graphics,))

    def test_a_faint_graphic_is_measured_and_does_not_fill_a_gap(self):
        timeline = self.timeline()
        styles = {
            "style-glint": {"component_id": "custom", "html": "<p></p>"},
            "style-title": {"component_id": "custom", "html": "<p></p>"},
        }
        drawn = {"glint": self.faint, "title": self.bold}
        standard = {**standards(compose_core()), "max_gap_seconds": 3}
        seen = graphic_visibility(
            timeline,
            styles,
            lambda shot, offset: self.footage,
            lambda item, profile, wanted: {n: drawn[item.item_id] for n in wanted},
            standard,
        )
        self.assertTrue(seen["glint"]["faint"])
        self.assertFalse(seen["title"]["faint"])
        self.assertEqual(len(designed_moments(timeline, standard, frozenset({"glint"}))), 1)
        found = timeline_findings(timeline, standard, {"aspect_ratio": "16:9"}, None, seen)
        opening = next(f for f in found if f["check"] == "opening")
        self.assertEqual([g["item_id"] for g in opening["faint_graphics"]], ["glint"])
        self.assertIn("幾乎看不見", opening["message"])
        # Where other moments already cover the film, a graphic that changes nothing is still to be fixed or removed.
        loose = {**standard, "opening_seconds": 6, "max_gap_seconds": 100}
        found = timeline_findings(timeline, loose, {"aspect_ratio": "16:9"}, None, seen)
        self.assertEqual(
            [(f["check"], f.get("item_id")) for f in found if f["check"] != "duration"], [("invisible", "glint")]
        )

    def test_effects_must_change_more_of_the_picture_than_text(self):
        from PIL import Image

        small = Path(self.folder.name) / "small.png"
        page = Image.new("RGBA", (90, 160), (0, 0, 0, 0))
        page.paste((255, 255, 255, 255), (10, 60, 22, 72))  # about 1% of the picture
        page.save(small)
        timeline = self.timeline()
        # The first by its name's kind word, as older films only have; the second by the category it was made with.
        styles = {
            "style-glint": {"component_id": "custom", "html": "<p></p>"},
            "style-title": {"component_id": "custom", "html": "<p></p>", "category": "text"},
        }
        seen = graphic_visibility(
            replace_names(timeline, {"glint": "特效｜窗光"}),
            styles,
            lambda shot, offset: self.footage,
            lambda item, profile, wanted: {n: small for n in wanted},
            standards(compose_core()),
        )
        self.assertEqual((seen["glint"]["kind"], seen["glint"]["faint"]), ("effect", True))
        self.assertEqual((seen["title"]["kind"], seen["title"]["faint"]), ("text", False))

    def test_a_graphic_sheet_says_whether_delivery_will_count_it(self):
        from clipen.editing.film_checks import visibility_of

        f = fixtures.SkillProductionTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        f.cut()
        item = type("Item", (), {"item_id": "glow"})()
        measured = {
            "glow": {
                "name": "特效｜窗光",
                "kind": "effect",
                "start_seconds": 1.0,
                "changed_ratio": 0.013,
                "faint": True,
            }
        }
        with patch("clipen.editing.film_checks._measured", return_value=measured):
            seen = visibility_of(f.tools, item)
        self.assertEqual((seen["counts"], seen["needs"]), (False, 0.02))
        self.assertIn("1.3%", seen["note"])
        self.assertIn("不算數", seen["note"])

    def test_a_short_graphic_transition_counts_only_once_measured_as_clearly_visible(self):
        from types import SimpleNamespace

        from clipen.domain import TrackKind

        wipe = SimpleNamespace(item_id="wipe", start_frame=0, duration_frames=18)  # 0.6 s
        timeline = SimpleNamespace(
            frame_rate=SimpleNamespace(numerator=30, denominator=1),
            tracks=[SimpleNamespace(track_id="program-components", kind=TrackKind.TITLE, items=[wipe])],
        )
        standard = {"visible": {"min_seconds": 0.8, "min_transition_seconds": 0.4}}
        # Unmeasured, or measured as anything but a transition, a 0.6 s graphic is too short to count.
        self.assertEqual(designed_moments(timeline, standard), [])
        # A transition measured as clearly visible counts from the built-in transitions' 0.4 s floor.
        self.assertEqual(designed_moments(timeline, standard, transitions=frozenset({"wipe"})), [(0.0, 0.6)])
        # Short and faint never fills a gap: the 2% share of the picture still has to pass.
        self.assertEqual(designed_moments(timeline, standard, frozenset({"wipe"}), frozenset({"wipe"})), [])

    def test_invisible_graphics_are_cleanup_outside_the_three_fixes(self):
        gaps = [{"check": "gap", "seconds": 10 - n, "message": f"gap {n}"} for n in range(4)]
        hidden = [{"check": "invisible", "item_id": f"g{n}", "message": f"hidden {n}"} for n in range(4)]
        fix_first = summary(gaps + hidden, {})["fix_first"]
        self.assertEqual([f["check"] for f in fix_first], ["invisible"] * 4 + ["gap"] * 3)


def caption(start, end, shown, spoken=None, source=None):
    return {"start": start, "end": end, "shown": shown, "spoken": shown if spoken is None else spoken, "source": source}


class CaptionFindingTests(unittest.TestCase):
    """Speech a viewer hears with no caption, and caption lines that come back, measured against the core floor."""

    def setUp(self):
        self.standard = standards(compose_core())

    def test_the_core_skill_sets_six_seconds_of_uncaptioned_speech_like_a_held_shot(self):
        self.assertEqual(self.standard["max_uncaptioned_speech_seconds"], self.standard["max_shot_seconds"])

    def test_a_long_stretch_of_speech_without_captions_is_found_and_a_short_one_is_not(self):
        captions = [caption(0, 3, "大家好"), caption(12, 14, "然後")]
        found = caption_findings(captions, [(0, 3), (3.2, 11.5), (12, 14), (20, 24)], self.standard, required=True)
        self.assertEqual([f["check"] for f in found], ["uncaptioned_speech"])
        self.assertEqual(found[0]["range_seconds"], [3.2, 11.5])
        # A pause inside the speech does not split the stretch when no caption comes between.
        joined = caption_findings([], [(0, 3.5), (4.5, 8)], self.standard, required=True)
        self.assertEqual(joined[0]["range_seconds"], [0, 8])
        # A film that is not captioned is not measured for it.
        self.assertEqual(caption_findings([], [(0, 30)], self.standard, required=False), [])

    def test_one_line_shown_for_different_words_is_a_repeat(self):
        swapped = [
            caption(0.1, 1.1, "為了趕這班飛機 我很早就起床", "I woke up very"),
            caption(1.1, 1.7, "為了趕這班飛機 我很早就起床", "early to catch"),
            caption(8.3, 8.7, "什麼時候都能看", "The day"),
            caption(170.5, 170.9, "什麼時候都能看", "the day,"),
        ]
        found = caption_findings(swapped, [], self.standard, required=True)
        self.assertEqual([f["check"] for f in found], ["caption_repeat"])
        self.assertEqual(found[0]["places"], [[0.1, 1.1]])
        self.assertIn("為了趕這班飛機", found[0]["message"])
        # Captions can carry a translation now, so a repeat is one of the fixes.
        self.assertEqual([f["check"] for f in summary(found, self.standard)["fix_first"]], ["caption_repeat"])

    def test_a_caption_showing_other_words_than_it_was_given_is_named(self):
        table = [
            {**caption(0.1, 1.1, "為了趕這班飛機 我很早就起床", "I woke up very"), "given": "I woke up very"},
            {**caption(2.0, 3.0, "So good", "So good"), "given": "So good"},
        ]
        found = caption_findings(table, [], self.standard, required=True)
        swapped = next(f for f in found if f["check"] == "caption_swapped")
        self.assertEqual(swapped["places"], [0.1])

    def test_the_same_words_said_twice_are_not_a_repeat_but_the_same_footage_captioned_twice_is(self):
        said_twice = [caption(10, 11, "So let's go.", source="a"), caption(60, 61, "So let's go.", source="b")]
        self.assertEqual(caption_findings(said_twice, [], self.standard, required=True), [])
        used_twice = [caption(10, 11, "So let's go.", source="a"), caption(60, 61, "So let's go.", source="a")]
        found = caption_findings(used_twice, [], self.standard, required=True)
        self.assertEqual(found[0]["places"], [[10, 60]])

    def test_validate_sequence_names_speech_the_screening_heard_but_no_caption_covers(self):
        from clipen.editing.source_cards import folder, name

        f = fixtures.SkillProductionTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        f.cut()
        span = f.tools._video().items[0].source.span
        cards = folder(f.projects, f.project.project_id)
        cards.mkdir(parents=True, exist_ok=True)
        # What the footage's screening wrote: someone talks through the whole first eight seconds.
        (cards / (name(span.version_id, span.stream_index) + ".speech-zh.json")).write_text(
            '{"segments": [[0.0, 8.0, "我們今天來吃這家店，先看菜單", false]]}', encoding="utf-8"
        )
        checks = f.call("validate_sequence").payload["film_checks"]
        uncaptioned = [x for x in checks["findings"] if x["check"] == "uncaptioned_speech"]
        self.assertEqual(len(uncaptioned), 1)
        self.assertGreater(uncaptioned[0]["seconds"], 6)
        self.assertIn("uncaptioned_speech", [x["check"] for x in checks["fix_first"]])


class MutedSpeechTests(unittest.TestCase):
    """People speaking about what is on screen are heard by default; a film that still mutes them says so."""

    def setUp(self):
        from clipen.editing.source_cards import folder, name

        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.cut()
        # Two shots cut from one clip, 1–5 s and 5–9 s of it, back to back in the film.
        self.shots = [item.item_id for item in self.f.tools._video().items]
        span = self.f.tools._video().items[0].source.span
        self.speech = folder(self.f.projects, self.f.project.project_id) / (
            name(span.version_id, span.stream_index) + ".speech-zh.json"
        )
        self.speech.parent.mkdir(parents=True, exist_ok=True)

    def says(self, *lines):
        import json

        self.speech.write_text(json.dumps({"segments": [list(line) for line in lines]}), encoding="utf-8")

    def mute(self, *item_ids):
        self.f.call("set_source_audio", item_ids=list(item_ids), mode="mute", gain_db=0, summary="只放配樂")

    def found(self):
        checks = self.f.call("validate_sequence").payload["film_checks"]
        return checks, [x for x in checks["findings"] + checks["declared"] if x["check"] == "muted_speech"]

    def test_the_core_skill_sets_six_seconds_like_uncaptioned_speech(self):
        standard = standards(self.f.tools._skill_value())
        self.assertEqual(standard["max_muted_speech_seconds"], standard["max_uncaptioned_speech_seconds"])

    def test_a_whole_sentence_across_two_muted_shots_is_found(self):
        # The speaker talks about what is on screen from 1.5 to 8.5 s of the clip, over both shots.
        self.says((1.5, 8.5, "這是我剛買的 Subway，還有這些零食和公仔", False))
        self.mute(*self.shots)
        checks, muted = self.found()
        self.assertEqual(len(muted), 1)
        self.assertEqual(muted[0]["seconds"], 7.0)
        self.assertIn("muted_speech", [x["check"] for x in checks["fix_first"]])
        self.assertIn("deviations", muted[0]["message"])

    def test_half_sentences_in_a_montage_and_kept_sound_are_not(self):
        # The sentence starts before the first shot: the cut holds only part of it.
        self.says((0.0, 8.5, "半句話", False))
        self.mute(*self.shots)
        self.assertEqual(self.found()[1], [])
        # Only one of the two shots muted: the sentence is heard in the other, so nobody lost it.
        self.says((1.5, 8.5, "完整的一句", False))
        self.f.call("set_source_audio", item_ids=[self.shots[1]], mode="keep", gain_db=0, summary="留下原音")
        self.assertEqual(self.found()[1], [])

    def test_an_unsure_line_such_as_a_background_song_is_not(self):
        self.says((1.5, 8.5, "背景的歌", True))
        self.mute(*self.shots)
        self.assertEqual(self.found()[1], [])

    def test_music_only_on_purpose_is_declared_and_still_told_beside_the_film(self):
        import json

        from clipen.editing.film_checks import muted_speech_notice

        self.says((1.5, 8.5, "這是我剛買的 Subway", False))
        self.mute(*self.shots)
        plan = self.f.tools._workdir("analysis") / "story-plan.json"
        plan.write_text(
            json.dumps({"deviations": [{"default": "muted_speech", "reason": "使用者要只放配樂"}]}), encoding="utf-8"
        )
        checks, muted = self.found()
        self.assertEqual([x["check"] for x in checks["declared"]], ["muted_speech"])
        self.assertNotIn("muted_speech", [x["check"] for x in checks["fix_first"]])
        notice = muted_speech_notice(checks)
        self.assertIn("7 秒有人講話的原音被靜音", notice)
        self.assertIn("AI 的理由：使用者要只放配樂", notice)
        self.assertIn("保留原聲", notice)
        self.assertIn("「要修改」", notice)
        self.assertIsNone(muted_speech_notice({"findings": [], "declared": []}))

    def test_finish_puts_the_notice_in_the_report_without_blocking_or_asking_again(self):
        from unittest.mock import MagicMock

        found = {
            "rendered": True,
            "fix_first": [],
            "findings": [],
            "declared": [
                {"check": "muted_speech", "range_seconds": [0.0, 8.0], "seconds": 7.0, "declared": "使用者要只放配樂"}
            ],
        }
        finished = MagicMock()
        finished.to_public.return_value = {"status": "completed"}
        with (
            patch.object(EditAgentTools, "_production_validate_sequence", return_value=ToolResult({"issues": []})),
            patch("clipen.editing.film_checks.film_check_summary", return_value=found),
            patch("clipen.editing.change_report.check_report", return_value={"changes": [], "notes": [], "not_done": []}),
            patch("clipen.editing.change_report.unfinished", return_value=False),
            patch.object(EditAgentTools, "_production_export_edit", return_value=ToolResult({})),
            patch.object(self.f.tools.repository, "finish", return_value=finished) as finish,
        ):
            self.f.call("finish_edit", summary="完成")
        report = finish.call_args.kwargs["report"]
        self.assertEqual(len(report["notices"]), 1)
        self.assertIn("原音被靜音", report["notices"][0])

    def test_the_versions_list_carries_the_notice_to_the_page(self):
        from clipen.editing.versions import _report

        shown = _report({"summary": "完成", "report": {"changes": [], "notes": [], "not_done": [], "notices": ["原音被靜音"]}}, {})
        self.assertEqual(shown["notices"], ["原音被靜音"])
        self.assertEqual(_report({"summary": "完成", "report": {}}, {})["notices"], [])

def replace_names(timeline, names):
    from dataclasses import replace

    return replace(
        timeline,
        tracks=tuple(
            replace(
                t,
                items=tuple(
                    replace(i, text=names.get(i.item_id, getattr(i, "text", ""))) if i.item_id in names else i
                    for i in t.items
                ),
            )
            for t in timeline.tracks
        ),
    )


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class RenderFindingTests(unittest.TestCase):
    def test_black_frames_and_an_ending_that_sinks_into_the_dark_are_found(self):
        standard = {**standards(compose_core()), "ending_seconds": 2}
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / "film.mp4"
            parts = [("white", 5), ("black", 1), ("0x303030", 2)]
            command = ["ffmpeg", "-loglevel", "error"]
            for colour, seconds in parts:
                command += ["-f", "lavfi", "-i", f"color=c={colour}:s=64x64:d={seconds}:r=10"]
            command += ["-filter_complex", "concat=n=3:v=1:a=0", str(film)]
            subprocess.run(command, check=True)
            found = render_findings(film, standard, 8.0, None)
        kinds = [f["check"] for f in found]
        self.assertIn("black", kinds)
        black = next(f for f in found if f["check"] == "black")
        self.assertAlmostEqual(black["range_seconds"][0], 5.0, delta=0.2)
        self.assertIn("ending", kinds)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class LoudnessTests(unittest.TestCase):
    """A film quieter than the core floor is raised when it is rendered; one still too quiet is named."""

    def film(self, folder, volume):
        path = Path(folder) / f"film{volume}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=64x64:d=6:r=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=330:sample_rate=48000:duration=6",
                "-af",
                f"volume={volume}dB",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(path),
            ],
            check=True,
        )
        return path

    def test_a_quiet_film_is_named_and_lifted_to_the_target_without_clipping(self):
        import threading

        from clipen.editing.program_audio import integrated_loudness, lift_loudness

        standard = standards(compose_core())
        self.assertEqual(standard["loudness"]["min_lufs"], -16)
        with tempfile.TemporaryDirectory() as folder:
            # About -25 LUFS, as quiet as the first-cut films measured before the floor.
            quiet = self.film(folder, -3)
            found = render_findings(quiet, standard, 6.0, None)
            self.assertEqual([f["check"] for f in found if f["check"] == "loudness"], ["loudness"])
            done = lift_loudness(quiet, standard["loudness"], threading.Event(), ["-c:a", "aac", "-b:a", "256k"])
            self.assertGreater(done["gain_db"], 0)
            self.assertGreaterEqual(integrated_loudness(quiet), -16)
            self.assertEqual(
                [f["check"] for f in render_findings(quiet, standard, 6.0, None) if f["check"] == "loudness"], []
            )
            peak = subprocess.run(
                ["ffmpeg", "-hide_banner", "-nostats", "-i", str(quiet), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True,
                text=True,
                check=True,
            ).stderr
            self.assertLessEqual(float(peak.split("max_volume: ")[1].split(" dB")[0]), -1.0)
            # A raise is capped so the limiter does not flatten the sound; what it cannot reach stays named.
            whisper = self.film(folder, -12)
            self.assertEqual(
                lift_loudness(whisper, standard["loudness"], threading.Event(), ["-c:a", "aac"])["gain_db"], 12
            )
            self.assertIn("loudness", [f["check"] for f in render_findings(whisper, standard, 6.0, None)])
            # A film already loud enough is left as it is.
            loud = self.film(folder, 6)
            before = integrated_loudness(loud)
            self.assertEqual(
                lift_loudness(loud, standard["loudness"], threading.Event(), ["-c:a", "aac"])["gain_db"], 0
            )
            self.assertAlmostEqual(integrated_loudness(loud), before, delta=0.05)

    def test_an_ai_films_preview_comes_out_at_least_at_the_floor(self):
        from clipen.editing.program_audio import integrated_loudness
        from clipen.rendering import PreviewRenderRepository

        f = fixtures.SkillProductionTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        f.real_media()
        f.call("set_canvas", width=640, height=360, summary="測試畫布")
        f.call(
            "replace_sequence",
            clips=[{"candidate_id": f.candidate, "start_offset_seconds": 0, "duration_seconds": 4}],
            summary="一段",
        )
        render = f.call("render_preview").payload["render"]
        shown = f.call("inspect_preview", render_id=render["render_id"], offsets_seconds=[1.0])
        self.assertEqual(shown.payload["render"]["state"], "succeeded", shown.payload)
        path = PreviewRenderRepository(f.projects).output_path(f.project.project_id, render["render_id"], prepare=False)
        self.assertGreaterEqual(integrated_loudness(path), -16)


def compose_core():
    from clipen.skills.catalog import BUILTIN_SKILL, _builtin_skills, _core, compose

    core = _core()
    return compose([_builtin_skills(core)[BUILTIN_SKILL]], core=core)


if __name__ == "__main__":
    unittest.main()
