"""What is done to a film after it is cut: the six tools, what they keep, what they measure, and changes made by hand."""

import os
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import test_skill_production as fixtures

from clipen import post
from clipen.editing.production_media import load_text_styles
from clipen.editing.visual_preview import frame as still
from clipen.media import MediaPreview
from clipen.painting import silhouette
from clipen.post import drawn, edited, engine
from clipen.post.recipe import effect, fonts
from clipen.post.ways import Unclear, read
from clipen.projects import ProjectError
from clipen.rendering.shots import ShotFilm


class WaysTests(unittest.TestCase):
    def test_one_number_is_said_in_every_way_a_tool_takes_it(self):
        self.assertEqual(read("1.2"), 1.2)
        self.assertEqual(read("1 -> 1.3"), [[0, 1.0], ["end", 1.3, "inout"]])
        self.assertEqual(read("0: 1, 0.8: 1.4 out, end: 1.1"), [[0.0, 1.0], [0.8, 1.4, "out"], ["end", 1.1]])
        with self.assertRaises(Unclear):
            read("fast", "speed")


class DrawnTests(unittest.TestCase):
    def picture(self, **said):
        drawn.fonts(fonts())
        one = drawn.Drawn({"text": "夏の終わり", "font": "Yomogi", "size": 0.3, **said}, 2, 30, "a")
        return drawn.layer([(one, 1, None, (640, 360))], 640, 360)[..., 3].astype(float) / 255

    def test_dry_ink_leaves_out_some_of_the_ground_and_stays_where_it_is(self):
        full, dry = self.picture(), self.picture(rough=0.6)
        self.assertLess(dry.sum(), 0.9 * full.sum())
        self.assertGreater(dry.sum(), 0.3 * full.sum())
        self.assertTrue(np.array_equal(dry, self.picture(rough=0.6)))


class CutoutTests(unittest.TestCase):
    """A block walks to the right while the mark that should follow it stays behind."""

    def setUp(self):
        rng = np.random.default_rng(3)
        self.ground = cv2.GaussianBlur(rng.integers(0, 255, (240, 420, 3), np.uint8), (0, 0), 1.5)
        self.block = cv2.GaussianBlur(rng.integers(0, 255, (90, 60, 3), np.uint8), (0, 0), 1.5)
        self.at = [60 + 5 * n for n in range(30)]
        self.pictures = [self.put(x)[0] for x in self.at]
        self.shapes = [self.put(x)[1] for x in self.at]

    def put(self, x):
        picture, shape = self.ground.copy(), np.zeros((240, 420), np.uint8)
        picture[80:170, x : x + 60], shape[80:170, x : x + 60] = self.block, 255
        return picture, shape

    def seen(self, picture, outline):
        """Knows the block, but only where it is told to look."""
        n = next(k for k, p in enumerate(self.pictures) if p is picture)
        x, y, w, h = cv2.boundingRect(outline)
        looked = np.zeros(outline.shape, np.float32)
        looked[max(0, y - 10) : y + h + 10, max(0, x - 10) : x + w + 10] = 1
        return looked * (self.shapes[n] / 255).astype(np.float32)

    def alike(self, found, n):
        a, b = found[n] > 0.5, self.shapes[n] > 127
        return (a & b).sum() / (a | b).sum()

    def test_a_mark_that_slides_off_does_not_take_the_cutout_with_it(self):
        found = silhouette.followed(self.seen, self.pictures, [self.shapes[0]] * 30, 0)
        self.assertGreater(min(self.alike(found, n) for n in range(30)), 0.85)

    def test_a_mark_that_holds_brings_back_what_was_only_partly_seen(self):
        def half(picture, outline):
            n = next(k for k, p in enumerate(self.pictures) if p is picture)
            whole = self.seen(picture, outline)
            whole[:, : self.at[n] + 30] *= 0 if n < 10 else 1
            return whole

        found = silhouette.followed(half, self.pictures, self.shapes, 0)
        self.assertGreater(self.alike(found, 20), 0.9)

    def test_frames_between_are_laid_on_from_both_sides(self):
        some = {n: (self.shapes[n] / 255).astype(np.float32) for n in (0, 3, 6, 9)}
        found = silhouette.between(self.pictures[:10], some)
        self.assertGreater(min(self.alike(found, n) for n in range(10)), 0.9)


class PostToolsTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SkillProductionTests()
        self.f.setUp()
        self.f.real_media()
        source = Path(self.f.root) / "moving.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=640x360:rate=30:maxiter=100", "-f", "lavfi", "-i"]
            + ["sine=frequency=220:sample_rate=48000", "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
            + ["-c:a", "aac", str(source)],
            check=True,
        )
        self.f.tools.media.open = lambda *a: MediaPreview(os.open(source, os.O_RDONLY), source.stat().st_size, "video/mp4", (1,), (0,))
        self.f.cut()
        self.tools, self.call = self.f.tools, self.f.call
        self.addCleanup(self.f.tearDown)
        self.addCleanup(self.tools._close_post)

    def styles(self):
        return load_text_styles(self.tools.repository.projects, self.f.project.project_id)

    def test_drawn_words_are_changed_by_the_person(self):
        shot = self.tools._video().items[0].item_id
        self.call("draw", name="地名", item_id=shot, text="東京", size=0.3, seconds=2, summary="寫地名")
        named = lambda: post.drawn_items(self.tools._timeline())[0]  # noqa: E731
        before = named()
        self.call("edit_component", element_id=before.item_id, texts={"it": "大阪"}, sizes={"it": 0.5}, summary="改地名")
        item = named()
        profile = self.styles()[item.style_id]
        self.assertEqual((item.text, profile["component_id"], profile["settings"]["text"]), ("大阪", post.DRAWN, "東京"))
        said = edited.settings(profile)
        self.assertEqual((said["text"], said["grown"]), ("大阪", 0.5))
        self.assertGreater(self.tools._pictures(self.tools._post_recipe(), [30], 0.5)[0].max(), 200)

    def test_two_shots_are_joined_in_one_movement_across_the_cut(self):
        first = self.tools._video().items[0].item_id
        self.call("join_shots", item_id=first, seconds=0.6, zoom=2, snap=0.4, summary="推過去")
        self.assertEqual(effect(self.tools._video().items[1], post.JOIN)["zoom"], 2)
        with self.assertRaises(ProjectError):
            self.call("join_shots", item_id=self.tools._video().items[1].item_id, seconds=0.6, summary="後面沒有了")

    def test_a_join_goes_in_pieces_bends_and_is_changed_by_hand(self):
        first, second = (i.item_id for i in self.tools._video().items[:2])
        pieces = {"across": 8, "down": 5, "uneven": 1, "apart": 1, "fall": 1, "turn": 90, "vary": 1}
        self.call("join_shots", item_id=first, seconds=0.8, open="pieces", pieces=pieces, bend={"wave": 0.3}, summary="碎開")
        # One number of it, and the rest stays.
        self.call("join_shots", item_id=first, pieces={"fall": 2}, summary="掉快一點")
        kept = effect(self.tools._item(second), post.JOIN)
        self.assertEqual((kept["pieces"]["fall"], kept["pieces"]["across"], kept["bend"]), (2, 8, {"wave": 0.3}))
        # Opened another way, what only pieces know goes.
        self.call("join_shots", item_id=first, open="peel", bend={"round": 0.3, "wave": 0}, angle=200, summary="掀開")
        kept = effect(self.tools._item(second), post.JOIN)
        self.assertEqual((kept["open"], "pieces" in kept, kept["bend"]["round"]), ("peel", False, 0.3))
        for wrong in ({"open": "pieces", "pieces": {"across": 4}}, {"open": "become", "of": "沒有", "to": "也沒有"}):
            with self.assertRaises(ProjectError):
                self.call("join_shots", item_id=first, summary="不行", **wrong)
        # What a person tries is seen before it is kept, and kept as they left it.
        repository, project, run = self.tools.repository, self.f.project.project_id, self.tools.run_id
        revision = repository.current_revision(project, run).revision_id
        tried = {"item_id": first, "settings": {"seconds": 0.8, "open": "pieces", "pieces": {"y": 1}}}
        # The page's own way to the footage, which this film's sources have no files for.
        from clipen.media import MediaPreviewRepository

        with patch.object(MediaPreviewRepository, "open", lambda _, *a: self.tools.media.open(*a)):
            pictures = {still(repository, project, run, revision, 120, join=one)["image_data_url"] for one in (None, tried)}
        self.assertEqual(len(pictures), 2)
        self.assertEqual(effect(self.tools._item(second), post.JOIN)["open"], "peel")
        with self.assertRaises(ProjectError):
            still(repository, project, run, revision, 120, join={"item_id": first})

    def test_one_thing_becomes_another_in_the_next_shot(self):
        first, second = (i.item_id for i in self.tools._video().items[:2])
        self.call("draw", name="圓", item_id=first, ring={"at": [0.3, 0.4], "radius": 0.2}, solid=True, colour="#e2472f", summary="圓")
        self.call("draw", name="方", item_id=second, box={"at": [0.7, 0.6], "width": 0.2, "height": 0.35}, solid=True, colour="#2f6fe2", summary="方")
        self.call("join_shots", item_id=first, seconds=1, open="become", of="圓", to="方", snap=0, summary="圓變成方")
        recipe = self.tools._post_recipe()
        said, clips = recipe.film(0, 1)
        cut = recipe.items[0].duration_frames
        frames = [cut - 14, cut, cut + 14]
        recipe.ready(said, clips, frames)
        drawn.fonts(fonts())
        film = engine.Film(said, 1)
        where = []
        for n in frames:
            picture = film.frame(n).astype(int)
            both = np.abs(picture - [0x2F, 0x47, 0xE2]).sum(2) < 60, np.abs(picture - [0xE2, 0x6F, 0x2F]).sum(2) < 60
            where.append([(round(float(np.nonzero(m)[1].mean()) / 640, 1) if m.sum() > 900 else None) for m in both])
        self.assertEqual((where[0][0], where[2][1]), (0.3, 0.7))
        self.assertEqual((where[0][1], where[2][0]), (None, None))


    def test_what_flew_past_wiped_all_that_lies_between_its_pictures(self):
        one, other = np.zeros((90, 160), np.float32), np.zeros((90, 160), np.float32)
        one[:, 20:24], other[:, 120:124] = 1, 1
        between = engine._swept(one, other)
        self.assertEqual(between[45, 24:120].min(), 1)
        self.assertEqual(between[45, :18].max(), 0)


    def test_what_crosses_the_picture_wipes_all_of_it_also_after_it_is_lost_sight_of(self):
        def pole(x):
            mask = np.zeros((90, 160), bool)
            mask[:80, max(0, x) : max(0, x + 6)] = True
            return mask

        # Followed from the third moment to the seventh; before and after its outline stands still.
        places = [20, 20, 20, 50, 80, 110, 125, 125, 125]
        lines = engine._onward(list(range(9)), [engine._behind(pole(x)) for x in places], 8, 160)
        self.assertLess(lines[0, 1], 0)
        self.assertGreater(lines[8, 1], 160)
        self.assertAlmostEqual(lines[4, 1], 80, delta=1)

    def test_what_is_gone_into_is_the_same_place_at_every_size(self):
        # Two stems as thick as each other: the nearer to the middle, however small it is drawn.
        for k in (1, 2, 4):
            mask = np.zeros((90 * k, 160 * k), bool)
            mask[10 * k : 80 * k, 20 * k : 30 * k] = mask[10 * k : 80 * k, 70 * k : 80 * k] = True
            x, y = engine._heart(mask)
            self.assertAlmostEqual(x / k, 75, delta=2)
            self.assertAlmostEqual(y / k, 45, delta=2)


    def test_what_is_cut_out_in_a_fast_movement_takes_no_light_of_the_old_place_along(self):
        alpha = np.zeros((270, 480), np.float32)
        alpha[60:210, 200:260] = 1
        alpha = cv2.blur(alpha, (41, 1))
        # Dark in front of white, blurred together by the movement.
        picture = np.repeat((1 - alpha)[..., None], 3, 2)
        own = engine._own(picture, alpha, 270)
        self.assertLess(own[135, 185:275].max(), 0.1)

    def test_pictures_are_kept_with_the_name_of_their_colours(self):
        target = Path(self.f.root) / "raw.mp4"
        held = SimpleNamespace(renderer=SimpleNamespace(executable="ffmpeg"), _rate=lambda: "30")
        ShotFilm._write_raw(held, target, (64, 64), [np.full((64, 64, 3), (40, 40, 220), np.uint8).tobytes()] * 3, lambda k: None, 0)
        asked = ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=color_space,color_primaries,color_transfer"]
        said = subprocess.run([*asked, "-of", "csv=p=0", str(target)], capture_output=True, text=True, check=True).stdout
        self.assertEqual(said.strip(), "bt709,bt709,bt709")


if __name__ == "__main__":
    unittest.main()
