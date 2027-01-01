"""What an AI is sent of a sheet of frames can be looked at: every frame of it, not only the sheet."""

import base64
import io
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from clipen.editing.agent_models import ToolResult
from clipen.mcp_editing import EditingMcpServer


class SheetTests(unittest.TestCase):
    def sent(self, wide, high, name="watch-1.jpg"):
        rng = np.random.default_rng(1)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            # As full of detail as footage: smooth shapes and some grain.
            small = Image.fromarray(rng.integers(0, 255, (high // 24, wide // 24, 3), np.uint8)).resize((wide, high))
            grain = rng.integers(-12, 12, (high, wide, 1))
            Image.fromarray((np.asarray(small, np.int16) + grain).clip(0, 255).astype(np.uint8)).save(path, quality=88)
            page = EditingMcpServer._content(ToolResult({}, (path,)))["content"][1]
        data = base64.b64decode(page["data"])
        with Image.open(io.BytesIO(data)) as image:
            return image.size, len(data), page["mimeType"]

    def test_a_page_of_frames_comes_as_large_as_it_was_made(self):
        for wide, high in ((1736, 1834), (1920, 1080)):
            size, sent, kind = self.sent(wide, high)
            self.assertEqual((size, kind), ((wide, high), "image/jpeg"))
            self.assertLessEqual(sent, 400 * 1024)

    def test_one_still_is_no_larger_than_it_needs_to_be(self):
        size, sent, _ = self.sent(960, 540, "still.png")
        self.assertEqual(size, (960, 540))
        self.assertLessEqual(sent, 256 * 1024)


if __name__ == "__main__":
    unittest.main()
