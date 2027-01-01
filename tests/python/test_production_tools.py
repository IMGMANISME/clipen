"""Production tools exercised through real dispatch and real local renders; no AI calls."""

import asyncio
import json
import os
import shutil
import subprocess
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from production_fixture import ProductionFixture

from clipen import trial
from clipen.media import MediaPreview
from clipen.projects import ProjectError
from clipen.rendering import FfmpegPreviewRenderer


class ProductionToolsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProductionFixture()
        self.fixture.setUp()
        self.projects = self.fixture.projects
        self.project = self.fixture.project
        self.run, self.tools = self.fixture.create_tools(calls=120)
        from free_designs import design_captions

        design_captions(self.tools)
        self.candidate = self.fixture.candidate
        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": o, "duration_seconds": 4}
                for o in (0, 0.5, 1, 1.5, 2, 2.5, 3, 4)
            ],
            summary="先建立可看的粗剪",
        )
        timeline = self.tools._timeline()
        self.fixture.repository.save_revision(
            self.project.project_id, self.run.run_id, replace(timeline, width=320, height=180), "使用小尺寸測試畫布"
        )

    def tearDown(self):
        self.tools.close_production()
        self.fixture.tearDown()

    def call(self, name, **args):
        return self.fixture.call(self.tools, name, args)

    def test_native_export_download_requires_session_and_run_owned_revision(self):
        self.enterContext(patch.object(trial, "TRIAL", True))  # Whatever number this Clipen bears.
        from test_project_api import request_app

        from clipen.controller import ControllerConfig, LocalSessionAuthority, ProviderState, ProviderStatus, create_app
        from clipen.editing import EditAgentCoordinator

        result = self.tools.export_edit().payload
        root = Path(self.fixture.temporary.name)
        attempts = root / "attempts"
        attempts.mkdir()
        static = root / "static"
        static.mkdir()
        (static / "index.html").write_text("test")
        coordinator = EditAgentCoordinator(self.fixture.repository, attempts)
        path = coordinator.export_path(self.project.project_id, self.run.run_id, result["export_id"])
        self.assertEqual(json.loads(path.read_text())["format"], "clipen.native.v1")
        with self.assertRaises(ProjectError):
            coordinator.export_path(self.project.project_id, self.run.run_id, "../outside")
        with patch.object(trial, "TRIAL", False):  # Only its makers' tools read it.
            self.assertIsNone(coordinator._export_url(self.project.project_id, self.run.run_id, result["export_id"]))
        self.assertTrue(coordinator._export_url(self.project.project_id, self.run.run_id, result["export_id"]))
        authority = LocalSessionAuthority()
        credentials = authority.connect_local_browser()
        app = create_app(
            ControllerConfig(static),
            provider=ProviderStatus("Codex", ProviderState.READY, "ready"),
            authority=authority,
            edit_agents=coordinator,
        )
        code, _, _ = asyncio.run(request_app(app, "GET", result["download_url"]))
        self.assertEqual(code, 401)
        headers = {"cookie": f"clipen_session_4200={credentials.session_token}"}
        code, _, body = asyncio.run(request_app(app, "GET", result["download_url"], headers=headers))
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["format"], "clipen.native.v1")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_fractional_source_ranges_keep_exact_frames_across_batches(self):
        root = Path(self.fixture.temporary.name)
        source = root / "fractional.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=30000/1001:duration=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=10",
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
        projects = self.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (1,), (0,))

        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": n * 0.13, "duration_seconds": 4.017}
                for n in range(9)
            ],
            summary="29.97fps來源精剪到30fps時間軸，不能逐鏡累積四捨五入誤差",
        )
        timeline = self.tools._timeline()
        output = root / "fractional-output.mp4"
        FfmpegPreviewRenderer(Media()).render(
            self.project.project_id, timeline, output, threading.Event(), lambda _: None
        )
        info = json.loads(
            subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)])
        )
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        self.assertEqual(video["avg_frame_rate"], "30/1", video)
        self.assertEqual(int(video["nb_frames"]), timeline.duration_frames, video)
        from clipen.finishing.renderer import verify_output

        verify_output(output, timeline, threading.Event())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed")
    def test_preview_frame_seek_lands_on_the_requested_frame_through_the_last(self):
        from PIL import Image, ImageStat

        from clipen.editing.production_preview import frame_seek_seconds

        root = Path(self.fixture.temporary.name)
        source = root / "numbered.mp4"
        # Frame n is a flat grey 20n steps above video black, so each decoded frame names itself.
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=64x64:rate=30:duration=0.4,format=yuv444p,geq=lum='16+20*N':cb=128:cr=128",
                "-c:v",
                "libx264",
                "-qp",
                "0",
                str(source),
            ],
            check=True,
        )
        for frame in range(12):
            image = root / f"frame-{frame}.png"
            for offset in (frame / 30, (frame + 0.99) / 30):
                image.unlink(missing_ok=True)
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-ss",
                        str(frame_seek_seconds(offset, 30)),
                        "-i",
                        str(source),
                        "-frames:v",
                        "1",
                        str(image),
                    ],
                    check=True,
                )
                self.assertTrue(image.is_file(), (frame, offset))
                brightness = ImageStat.Stat(Image.open(image).convert("L")).mean[0]
                self.assertAlmostEqual(brightness, 20 * frame * 255 / 219, delta=4, msg=(frame, offset))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_fractional_cuts_show_next_shot_on_its_first_frame(self):
        root = Path(self.fixture.temporary.name)
        source = root / "cut-colors.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=red:size=320x180:rate=30000/1001:duration=4",
                "-f",
                "lavfi",
                "-i",
                "color=blue:size=320x180:rate=30000/1001:duration=4",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(source),
            ],
            check=True,
        )
        projects = self.projects

        class Media:
            def __init__(self):
                self.projects = projects

            def open(self, *args):
                return MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (), (0,))

        self.call(
            "replace_sequence",
            clips=[
                {
                    "candidate_id": self.candidate,
                    "start_offset_seconds": 0.015 + 4 * (n % 2),
                    "duration_seconds": 2.97125,
                }
                for n in range(12)
            ],
            reprise_reason="交替色塊驗證分數影格剪點與分批邊界",
            summary="字幕切換時不應仍顯示上一鏡",
        )
        timeline = self.tools._timeline()
        output = root / "cut-colors-output.mp4"
        FfmpegPreviewRenderer(Media()).render(
            self.project.project_id, timeline, output, threading.Event(), lambda _: None
        )
        selection = "+".join(f"eq(n\\,{i.start_frame})" for i in self.tools._video().items)
        frames = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(output),
                "-vf",
                "select=" + selection,
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ]
        )
        size = timeline.width * timeline.height * 3
        self.assertEqual(len(frames), 12 * size)
        for n in range(12):
            red, _, blue = frames[n * size : n * size + 3]
            self.assertGreater(blue if n % 2 else red, 180, f"wrong source at cut {n}")
            self.assertLess(red if n % 2 else blue, 40, f"wrong source at cut {n}")


if __name__ == "__main__":
    unittest.main()
