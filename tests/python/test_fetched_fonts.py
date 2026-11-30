"""Open fonts the AI fetches by name from Google Fonts, kept on this Mac and served to sealed pages."""

import io
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from clipen.rendering import custom_components, custom_render, fetched_fonts

METADATA = b"""name: "Noto Serif TC"
license: "OFL"
fonts {
  name: "Noto Serif TC"
  style: "normal"
  weight: 400
  filename: "NotoSerifTC[wght].ttf"
}
fonts {
  name: "Noto Serif TC"
  style: "italic"
  weight: 400
  filename: "NotoSerifTC-Italic[wght].ttf"
}
"""


class FakeGoogleFonts:
    def __init__(self, files):
        self.files, self.asked = files, []

    def __call__(self, url, timeout):
        self.asked.append(url)
        for suffix, body in self.files.items():
            if url.endswith(suffix):
                return io.BytesIO(body)
        raise urllib.error.HTTPError(url, 404, "not found", None, None)


class FetchedFontTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"CLIPEN_FONT_CACHE": self.temp.name})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def test_an_open_font_is_fetched_once_and_offered_to_every_page(self):
        google = FakeGoogleFonts({"ofl/notoseriftc/METADATA.pb": METADATA, "NotoSerifTC[wght].ttf": b"font-bytes"})
        entry = fetched_fonts.fetch("Noto Serif TC", urlopen=google)
        # The upright variable face, with its open licence.
        self.assertEqual(
            (entry["family"], entry["path"], entry["license"], entry["variable"]),
            ("Noto Serif TC", "notoseriftc/NotoSerifTC[wght].ttf", "OFL-1.1", True),
        )
        self.assertEqual((Path(self.temp.name) / entry["path"]).read_bytes(), b"font-bytes")
        asked = len(google.asked)
        self.assertEqual(fetched_fonts.fetch("Noto Serif TC", urlopen=google), entry)
        self.assertEqual(len(google.asked), asked)
        css = custom_components.page_css(None)
        self.assertIn(
            'font-family: "Noto Serif TC"; src: url(https://clipen.local/fonts/fetched/notoseriftc/NotoSerifTC[wght].ttf); font-weight: 1 1000;',
            css,
        )
        self.assertIn("chenyu.ttf", css)

    def test_unknown_or_unreachable_fonts_say_why(self):
        with self.assertRaises(fetched_fonts.FontUnavailable) as missing:
            fetched_fonts.fetch("Comic Sans of Doom", urlopen=FakeGoogleFonts({}))
        self.assertIn("找不到開源授權", str(missing.exception))

        def offline(url, timeout):
            raise urllib.error.URLError("no network")

        with self.assertRaises(fetched_fonts.FontUnavailable) as unreachable:
            fetched_fonts.fetch("Noto Serif TC", urlopen=offline)
        self.assertIn("連不上", str(unreachable.exception))
        self.assertEqual(fetched_fonts.available(), {})

    def test_the_sealed_page_gets_fetched_fonts_and_nothing_else_from_disk(self):
        folder = Path(self.temp.name) / "notoseriftc"
        folder.mkdir()
        (folder / "Font.ttf").write_bytes(b"font-bytes")
        (Path(self.temp.name) / "secret.txt").write_text("no")

        class Route:
            def __init__(self, url):
                self.request = type("R", (), {"url": url})()
                self.result = None

            def fulfill(self, **kwargs):
                self.result = kwargs

            def abort(self):
                self.result = "aborted"

        job = {"html": "<p>x</p>", "fetched_fonts": self.temp.name}
        served = Route(custom_render.FONT_ORIGIN + "fetched/notoseriftc/Font.ttf")
        custom_render._route(served, job)
        self.assertEqual(served.result["body"], b"font-bytes")
        for url in ("fetched/../secret.txt", "fetched/notoseriftc/../../secret.txt", "fetched/missing/Font.ttf"):
            refused = Route(custom_render.FONT_ORIGIN + url)
            custom_render._route(refused, job)
            self.assertEqual(refused.result, "aborted")


if __name__ == "__main__":
    unittest.main()


class ColourGradeTests(unittest.TestCase):
    def test_every_part_of_a_grade_becomes_a_filter_only_when_set(self):
        from types import SimpleNamespace

        from clipen.rendering.production_effects import grade_filters

        clip = lambda **p: SimpleNamespace(effects=(SimpleNamespace(effect_id="video.grade", parameters=p),))
        plain = grade_filters(clip(contrast=1.1, saturation=1, brightness=0))
        self.assertEqual(plain, ",eq=contrast=1.100000:saturation=1.000000:brightness=0.000000:gamma=1.000000")
        full = grade_filters(
            clip(
                contrast=1,
                saturation=1,
                brightness=0,
                temperature=1,
                tint=-0.5,
                shadows=0.5,
                highlights=-1,
                vignette=0.5,
                grain=0.25,
            )
        )
        self.assertIn("colorbalance=rm=0.1800:gm=0.0900:bm=-0.1800", full)
        self.assertIn("curves=all='0/0 0.25/0.3100 0.75/0.6300 1/1'", full)
        self.assertIn("vignette=a=0.4500", full)
        self.assertIn("noise=alls=10:allf=t", full)
        with self.assertRaises(ValueError):
            grade_filters(clip(contrast=1, saturation=1, brightness=0, temperature=3))
