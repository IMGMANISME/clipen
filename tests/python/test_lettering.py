"""Words an earlier version of Clipen drew over the film: in the film and its export, and changed by a person."""

import base64
import shutil
import unittest
import uuid

import numpy as np
import test_painting
from test_painting import DRAWS, PaintingCase

from clipen.editing.production_media import load_text_styles
from clipen.editing.visual_preview import frame as still
from clipen.editing.visual_preview import live_page
from clipen.editing.workbench import tools_for
from clipen.painting import lettering

TYPED = "export function ink(c, t, data) { data.write(c, 'words') }\n"
# Each letter leans and climbs as the drawing sets it, not as the typeface gives it.
INK = TYPED.replace(
    "'words')", "'words', (c, l) => { c.rotate(0.3 * (l.n - 1)); c.translate(0, -l.height * 0.4 * l.n) })"
)
PIECE = (
    "export function frame(t, data) { return { clips: {}, uniforms: { colour: data.color('words'), there: Math.min(1, t * 6) } } }\n"
    + INK
)
# Lit by the picture right under each letter, with its stones in it.
SHADER = """
vec4 paint(vec2 p) {
  float a = texture(ink, p).a;
  vec3 here = toLinear(texture(film, p).rgb), about = toLinear(textureLod(film, p, 3.0).rgb);
  float grain = dot(here, vec3(0.33)) / max(dot(about, vec3(0.33)), 0.02);
  return vec4(toScreen(toLinear(colour) * mix(0.25, 1.0, dot(about, vec3(0.33))) * mix(1.0, clamp(grain, 0.0, 2.0), 0.6)), a * there);
}
"""
WORD = {
    "key": "words",
    "label": "片名",
    "text": "海到了",
    "font": "Clipen Iansui",
    "size": 0.3,
    "x": 0.5,
    "y": 0.5,
    "color": "#f4f1e6",
}


@unittest.skipUnless(shutil.which("ffmpeg") and DRAWS, "needs FFmpeg and something to draw with")
class LetteringTests(PaintingCase):
    def placed(self, item_id="title"):
        item = next(i for t in self.tools._timeline().tracks for i in t.items if i.item_id == item_id)
        return item, load_text_styles(self.projects, self.project.project_id)[item.style_id]

    def place(self, piece=PIECE):
        files = {"piece.mjs": piece, "paint.glsl": SHADER}
        self.call("lettering", name="片名", start_frame=3, duration_frames=24, words=[WORD], files=files)

    def cover(self, item_id="title", at=12):
        import cv2

        item, profile = self.placed(item_id)
        path = lettering.frames(self.tools._timeline(), item, profile, [at])[at]
        return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)[..., 3] / 255

    def person(self, item_id="title", **edits):
        """What a person sees while they change it, and what is saved."""
        item, _ = self.placed(item_id)
        run = (self.tools.repository, self.project.project_id, self.tools.run_id)
        revision = self.tools.repository.current_revision(*run[1:]).revision_id
        draft = {"element_id": item_id, **edits}
        shown = still(*run, revision, item.start_frame + 12, component=draft)
        base64.b64decode(shown["image_data_url"].split(",")[1])
        return live_page(*run, revision, draft)

    def change(self, item_id="title", **edits):
        """What a person saves on the edit page."""
        revision = self.tools.repository.current_revision(self.project.project_id, self.tools.run_id).revision_id
        self.running("succeeded")
        tools_for(self.tools.repository, self.project.project_id, self.tools.run_id).call(
            "edit_component",
            {
                "element_id": item_id,
                "expected_revision_id": revision,
                "mutation_id": uuid.uuid4().hex,
                "summary": "改",
                **edits,
            },
        )
        self.running("running")

    def running(self, state):
        with self.projects.connect(self.project.project_id) as database:
            database.execute("UPDATE edit_agent_runs SET state=? WHERE run_id=?", (state, self.tools.run_id))
            database.commit()

    def test_longer_words_stay_inside_the_picture(self):
        self.place(PIECE.replace(INK, TYPED))
        self.person(texts={"words": "我們終於走到有海的那一條路上了"})
        self.change(texts={"words": "我們終於走到有海的那一條路上了"})
        there = self.cover() > 0.5
        self.assertGreater(there.sum(), 200)
        for side in (there[:, 0], there[:, -1], there[0], there[-1]):
            self.assertFalse(side.any())

    def test_it_is_in_the_preview_and_the_export(self):
        plain = test_painting.DrawnTests.film(self, "plain")
        self.place()
        for name, options in (("drawn", {}), ("exported", {"quality": "high"})):
            made = test_painting.DrawnTests.film(self, name, **options)
            self.assertGreater(np.abs(made[15] - plain[15]).mean(), 1.5, name)
            self.assertLess(np.abs(made[40] - plain[40]).mean(), 6, name)


if __name__ == "__main__":
    unittest.main()
