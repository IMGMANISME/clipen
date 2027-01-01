"""Programme direction, grounded narrative and real animated caption regressions."""

import os
import re
import shutil
import subprocess
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from production_fixture import ProductionFixture
from test_custom_components import CHROME

from clipen.domain import Track, TrackKind
from clipen.editing.production_media import load_text_styles
from clipen.media import MediaPreview
from clipen.rendering import FfmpegPreviewRenderer
from clipen.rendering.titles import TitleCardRenderer


class ProgramEditingTests(unittest.TestCase):
    def setUp(self):
        self.f = ProductionFixture()
        self.f.setUp()
        self.run, self.tools = self.f.create_tools(calls=120, request_id="programme-direction")
        from free_designs import design_captions

        design_captions(self.tools)
        self.candidate = self.f.candidate
        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": o, "duration_seconds": 4}
                for o in (0, 0.5, 1, 1.5, 2, 2.5, 3, 4)
            ],
            summary="來源對應的節目粗剪",
        )

    def tearDown(self):
        self.tools.close_production()
        self.f.tearDown()

    def call(self, name, **args):
        return self.f.call(self.tools, name, args)

    def test_compound_speech_pages_preserve_words_and_cover_original_segment(self):
        from clipen.editing.program_subtitles import make_subtitle_items

        text = "還有二十五週年的飲料，朋友最喜歡的行程，耶，好開心哦！吹冷氣。"
        cue = {
            "cue_id": "compound",
            "start_frame": 17,
            "duration_frames": 306,
            "text": text,
            "verification": "asr_draft",
        }
        pages = make_subtitle_items(self.tools, cue, {"text": text, "delivery": "quiet", "emphasis": ["吹冷氣"]})
        # Every word is there; the commas and the full stop are not, and a pause inside a line is a space.
        words = lambda value: re.sub(r"[，。 ]", "", value)
        self.assertEqual(words("".join(i.text for i in pages)), words(text))
        self.assertFalse(any(mark in i.text for i in pages for mark in "，。"))
        self.assertTrue(all(2 < len(i.text) <= 18 for i in pages))
        self.assertEqual(pages[0].start_frame, 17)
        self.assertEqual(pages[-1].start_frame + pages[-1].duration_frames, 323)
        self.assertTrue(all(a.start_frame + a.duration_frames == b.start_frame for a, b in zip(pages, pages[1:])))
        styles = load_text_styles(self.f.projects, self.f.project.project_id)
        self.assertTrue(all(styles[i.style_id]["delivery"] == "quiet" for i in pages))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    @unittest.skipUnless(CHROME, "needs Chrome and Playwright")
    def test_a_designed_caption_animates_its_entry_and_marks_emphasis_in_the_film(self):
        from free_designs import design_captions
        from PIL import Image, ImageStat

        design_captions(
            self.tools,
            html="<style>.c { position: absolute; left: 0; right: 0; bottom: 30px; text-align: center; color: #fff;"
            " font: 28px sans-serif; animation: rise .2s linear both; } em { color: rgb(255, 200, 40); font-style: normal; }"
            ' @keyframes rise { from { transform: translateY(40px); } }</style><p class="c" data-clipen-caption></p>',
            entry_frames=6,
            exit_frames=0,
        )

        root = Path(self.f.temporary.name)
        source = root / "camera.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x274858:size=640x360:rate=30:duration=3",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:duration=3",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-c:a",
                "aac",
                str(source),
            ],
            check=True,
        )
        cue = {
            "cue_id": "real",
            "item_id": "agent-video-0001",
            "start_frame": 3,
            "duration_frames": 60,
            "text": "今天最期待的是吹冷氣",
            "verification": "asr_draft",
            "segment_id": "seg-real",
            "source_revision_id": "tr-real",
        }
        with patch("clipen.editing.production_media.transcript_cues", return_value=([cue], [])):
            self.call(
                "replace_subtitles",
                captions=[{"cue_id": "real", "text": cue["text"], "emphasis": ["吹冷氣"]}],
                allow_asr_draft=True,
                summary="用實際影片驗證 AI 設計的字幕",
            )
        caption = next(t for t in self.tools._timeline().tracks if t.track_id == "agent-subtitles").items[0]
        timeline = replace(
            self.tools._timeline(),
            width=640,
            height=360,
            duration_frames=90,
            tracks=(
                Track(
                    "video",
                    TrackKind.VIDEO,
                    (
                        replace(
                            self.tools._video().items[0],
                            duration_frames=90,
                            source=replace(
                                self.tools._video().items[0].source,
                                span=replace(self.tools._video().items[0].source.span, end_pts="270000"),
                            ),
                        ),
                    ),
                ),
                Track("agent-subtitles", TrackKind.TITLE, (caption,)),
            ),
        )
        styles = load_text_styles(self.f.projects, self.f.project.project_id)
        renderer = TitleCardRenderer(styles)
        images = []
        for relative in (0, 8):
            im = Image.new("RGBA", (640, 360))
            from PIL import ImageDraw, ImageFont

            renderer._draw_card(ImageDraw.Draw(im), ImageFont, renderer._font_path(), timeline, caption, relative)
            images.append(im)
        self.assertNotEqual(images[0].getbbox(), images[1].getbbox())
        colors = list(images[1].get_flattened_data())
        self.assertGreater(sum(r > 180 and g > 140 and b < 100 and a > 200 for r, g, b, a in colors), 20)
        self.assertEqual(images[1].getpixel((0, 0))[3], 0)
        projects = self.f.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (1,), (0,))

        output = root / "programme.mp4"
        FfmpegPreviewRenderer(Media()).render(
            self.f.project.project_id, timeline, output, threading.Event(), lambda _: None
        )
        from clipen.finishing.renderer import verify_output

        verify_output(output, timeline, threading.Event())
        for time in (0.1, 0.4, 2.9):
            frame = root / f"output-{time}.png"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", str(time), "-i", str(output), "-frames:v", "1", "-y", str(frame)],
                check=True,
            )
        early = Image.open(root / "output-0.1.png")
        settled = Image.open(root / "output-0.4.png")
        self.assertNotEqual(early.tobytes(), settled.tobytes())
        end = Image.open(root / "output-2.9.png")
        self.assertLess(max(ImageStat.Stat(end).stddev), 2)


if __name__ == "__main__":
    unittest.main()
