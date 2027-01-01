"""Passages of a film an earlier version of Clipen painted: drawn in a sealed page, in the film and in its export."""

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from clipen.painting import drawing, film, is_painting, painted_items, store
from clipen.projects import DirectoryReference, DirectoryRole, ProjectRepository

PIECE = """
export function frame(t, data) {
  const cut = data.seconds / 2, first = t < cut - 1e-6, s = data.shown(first ? 'a' : 'b', t);
  return { clips: { a: first ? s.time : null, b: first ? null : s.time }, uniforms: { view: s.view, first } };
}
"""
SHADER = """
vec4 paint(vec2 p) {
  vec2 q = (view * vec3(p, 1.0)).xy;
  return vec4(first ? texture(a, q).rgb : texture(b, q).rgb, 1.0);
}
"""


def _can_draw():
    if not shutil.which("ffmpeg"):
        return False
    if drawing.painter():
        return True
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            playwright.chromium.launch(headless=True).close()
        return True
    except Exception:
        return False


DRAWS = _can_draw()


class PaintingCase(unittest.TestCase):
    """A project with one real clip, cut into two shots."""

    def setUp(self):
        from old_films import OldFilmTools

        from clipen.editing import EditAgentRepository
        from clipen.media import InventoryCoordinator, InventoryRepository

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        before = os.environ.get("CLIPEN_PAINT_CACHE")
        os.environ["CLIPEN_PAINT_CACHE"] = str(self.root / "cache")
        self.addCleanup(
            lambda: (
                os.environ.pop("CLIPEN_PAINT_CACHE")
                if before is None
                else os.environ.__setitem__("CLIPEN_PAINT_CACHE", before)
            )
        )
        source = self.root / "原片"
        source.mkdir()
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=60:duration=5"]
            + ["-f", "lavfi", "-i", "sine=duration=5", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12"]
            + ["-pix_fmt", "yuv420p", "-colorspace", "bt709", "-shortest", str(source / "一.mp4")],
            check=True,
        )
        self.projects = ProjectRepository(self.root / "projects")
        project = self.projects.create_project("request-project", "畫筆")
        info = source.stat()
        self.project = self.projects.set_directory(
            project.project_id,
            "grant-source",
            "a" * 64,
            project.revision,
            DirectoryReference(
                DirectoryRole.SOURCE,
                str(source),
                str(source),
                "原片",
                info.st_dev,
                info.st_ino,
                "2026-12-01T00:00:00+00:00",
            ),
        )
        inventory = InventoryRepository(self.projects)
        coordinator = InventoryCoordinator(inventory)
        run = coordinator.start(self.project.project_id, "source-inventory", self.project.revision)
        while inventory.get_run(self.project.project_id, run.run_id).state.value not in ("succeeded", "failed"):
            time.sleep(0.05)
        coordinator.close()
        repository = EditAgentRepository(self.projects)
        run, _ = repository.create_run(
            self.project.project_id,
            "request-edit-run",
            production={"skill_id": "clipen-basic", "intent": "試"},
            max_tool_calls=200,
        )
        self.tools = OldFilmTools(repository, self.project.project_id, run.run_id)
        repository.activate(self.project.project_id, run.run_id)
        row = next(r for r in self.tools._source_rows() if r["kind"] == "video")
        self.candidate = self.call(
            "register_source_range",
            ranges=[
                {
                    "version_id": row["version_id"],
                    "stream_index": row["stream_index"],
                    "start_offset_seconds": 0,
                    "duration_seconds": 4.9,
                    "description": "測試畫面",
                }
            ],
        ).payload["candidates"][0]["candidate"]["candidate_id"]
        self.cut((0.5, 1), (2.5, 1))

    def call(self, name, /, **arguments):
        return self.tools.call(name, arguments)

    def cut(self, *shots):
        self.call(
            "replace_sequence",
            clips=[
                {"candidate_id": self.candidate, "start_offset_seconds": at, "duration_seconds": seconds}
                for at, seconds in shots
            ],
        )

    def paint(self, piece=PIECE, shader=SHADER):
        """What was painted, from the middle of the first shot into the second."""
        files = {"piece.mjs": piece, "paint.glsl": shader}
        self.call(
            "painting", name="轉場：原樣", start_frame=15, duration_frames=30, clips={"a": 0, "b": 1}, files=files
        )
        return painted_items(self.tools._timeline())[0]

    def drawn(self, item, wanted=None):
        from clipen.editing.production_media import load_text_styles
        from clipen.media import MediaPreviewRepository
        from clipen.rendering import FfmpegPreviewRenderer

        profile = load_text_styles(self.projects, self.project.project_id)[item.style_id]
        self.assertTrue(is_painting(profile))
        renderer = FfmpegPreviewRenderer(MediaPreviewRepository(self.projects))
        return film.placed_frames(
            renderer, self.project.project_id, self.tools._timeline(), item, profile, wanted=wanted
        )


@unittest.skipUnless(shutil.which("ffmpeg"), "needs FFmpeg")
class KeptTests(PaintingCase):
    def test_the_cache_forgets_what_was_used_longest_ago(self):
        folder = store.frames_folder()
        for name, age in (("old", 9000), ("new", 10)):
            (folder / f"{name}.jpg").write_bytes(b"x" * 100)
            os.utime(folder / f"{name}.jpg", (time.time() - age,) * 2)
        limit, store.LIMIT_BYTES = store.LIMIT_BYTES, 150
        try:
            self.assertEqual(store.sweep(), 100)
        finally:
            store.LIMIT_BYTES = limit
        self.assertEqual([p.name for p in folder.iterdir()], ["new.jpg"])


@unittest.skipUnless(DRAWS, "needs something to draw with")
class DrawnTests(PaintingCase):
    def film(self, name, **options):
        from clipen.media import MediaPreviewRepository
        from clipen.rendering import FfmpegPreviewRenderer

        path, timeline = self.root / f"{name}.mp4", self.tools._timeline()
        renderer = FfmpegPreviewRenderer(MediaPreviewRepository(self.projects), **options)
        renderer.render(self.project.project_id, timeline, path, threading.Event(), lambda _: None)
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            capture_output=True,
            check=True,
        ).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, timeline.height, timeline.width).astype(int)

    def test_a_placed_painting_is_in_the_preview_and_the_export(self):
        plain, sharp = self.film("plain"), self.film("sharp", quality="high")
        item = self.paint()
        self.assertEqual((item.start_frame, item.duration_frames), (15, 30))
        for before, after in ((plain, self.film("painted")), (sharp, self.film("exported", quality="high"))):
            self.assertEqual(len(after), 60)
            for n in (14, 15, 29, 30, 44, 45):
                # The film's own picture, painted: nobody could tell where the passage begins or ends.
                self.assertLess(abs((after[n] - before[n]).mean()), 0.6, n)
                self.assertLess(np.abs(after[n] - before[n]).mean(), 6, n)

    def test_what_was_painted_reaches_no_network_and_no_other_file(self):
        secret = self.root / "secret.txt"
        secret.write_text("private")
        spy = f"""
const tries = {{
  web: () => fetch('https://example.com/'), file: () => fetch('file://{secret}'),
  up: () => fetch('clip/a/..%2f..%2fsecret.txt'), other: () => fetch('piece/../../secret.txt'),
  image: () => new Promise((ok, no) => {{ const i = new Image(); i.onload = () => ok('loaded'); i.onerror = no; i.src = 'https://example.com/x.png' }}),
}};
export async function frame(t, data) {{
  for (const [name, run] of Object.entries(tries)) {{
    let said; try {{ const r = await run(); said = r === 'loaded' || r.ok ? 'REACHED' : 'refused' }} catch {{ said = 'refused' }}
    console.log(name + ' ' + said);
  }}
  console.log('node ' + (typeof require) + ' ' + (typeof process) + ' ' + (typeof RTCPeerConnection) + ' ' + (typeof WebSocket));
  return {{ clips: {{}}, uniforms: {{}} }};
}}
"""
        said = self.drawn(self.paint(spy, "vec4 paint(vec2 p) { return vec4(p, 0.0, 1.0); }"), [0]).said
        self.assertEqual(
            sum("refused" in line for line in said), len([s for s in said if not s.startswith("node")]), said
        )
        self.assertIn("node undefined undefined undefined undefined", said)

    def test_the_film_is_made_again_without_drawing_again(self):
        item = self.paint()
        self.assertEqual(self.drawn(item).drawn, 30)
        again = self.drawn(item)
        self.assertEqual((again.drawn, again.reused), (0, 30))


if __name__ == "__main__":
    unittest.main()
