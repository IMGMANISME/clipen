"""Seeing what was painted: frames side by side with their times, and what the eye would take for a fault in how it
moves, measured from frame to frame. Only facts: whether a passage is good is for whoever made it to judge."""

from __future__ import annotations

import cv2
import numpy as np

from clipen import on_disk


def read(path, grey=False):
    """A picture file, wherever it is: OpenCV itself cannot open a path with Chinese in it on Windows."""
    data = np.frombuffer(path.read_bytes(), np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE if grey else cv2.IMREAD_COLOR)


def write(path, picture, quality=()):
    ok, data = cv2.imencode(path.suffix, picture, list(quality))
    on_disk.write(path, data.tobytes())
