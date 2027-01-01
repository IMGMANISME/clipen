"""The tools for passages the AI paints itself: look at the footage closely, find things in it, write what every pixel
is, watch it move, and put the finished passage in the film. How to paint well is taught by the Skills, not here."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path


class PaintingTools:
    def _paint_rate(self):
        rate = self._timeline().frame_rate
        return Fraction(rate.numerator, rate.denominator)

    def _paint_renderer(self):
        from clipen.media import MediaPreviewRepository
        from clipen.rendering.renderer import FfmpegPreviewRenderer

        return FfmpegPreviewRenderer(getattr(self, "media", None) or MediaPreviewRepository(self.repository.projects))

    # The footage

    def _cutout_model(self):
        """The cutout model set up on this computer, as (its name, a call that follows a thing with it, a call that answers
        questions about single bodies), or None."""
        from clipen.local_models import choice

        from .cutout_setup import release_for, verified_runtime

        root = getattr(self, "local_data_root", None)
        if root is None:
            return None
        release = release_for(root)
        if verified_runtime(choice.root(root, release)) is None:
            return None
        return (
            release.release_id,
            lambda files, outline: self._cutout_shapes(root, files, outline),
            lambda asked: self._cutout_answers(root, asked),
        )

    def _cutout_answers(self, root, asked):
        import tempfile

        from .cutout import run_ask

        with tempfile.TemporaryDirectory() as folder:
            return run_ask(root, asked, Path(folder) / "answers.npz", self._cancel_event())

    def _cutout_shapes(self, root, files, outline):
        """What was outlined in the first of the files, 0 to 1 in each of them; None where it was lost."""
        import tempfile

        import cv2
        import numpy as np

        from .cutout import run_follow
        from .cutout_worker import follow_box, inside_points, outside_points

        high, wide = outline.shape
        marked = outline > 127
        x, y, w, h = cv2.boundingRect(marked.astype(np.uint8))
        box = follow_box((x, y, x + w, y + h), (wide, high))
        with tempfile.TemporaryDirectory() as folder:
            outputs = [Path(folder) / f"{n:05d}.png" for n in range(len(files))]
            told = run_follow(
                *(root, files, box, outputs, self._cancel_event()),
                include=inside_points(marked),
                exclude=outside_points(marked, box),
            )
            found = []
            for one, output in zip(told, outputs):
                picture = cv2.imdecode(np.frombuffer(output.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
                found.append(None if not one.get("bbox") else picture[..., 3].astype(np.float32) / 255)
        return found

    # The painting
