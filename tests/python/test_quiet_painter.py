"""Drawing without the app's icon in the Dock: the open app is asked, tried once, used where it draws, and given up without a film noticing."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from clipen import beside, places
from clipen.onefilm import drawing as film_drawing
from clipen.onefilm import elements
from clipen.painting import drawing, quiet

# Draws what quiet.py tries it with: five stripes.
DRAWS = """#!{python}
import json, sys
from pathlib import Path
import cv2, numpy as np
folder = Path(sys.argv[sys.argv.index("--clipen-film") + 1])
with Path(__file__).with_suffix(".log").open("a") as log: log.write("x")
picture = np.zeros((64, 80, 4), np.uint8)
for n, (r, g, b, a) in enumerate({colours}): picture[:, 16 * n : 16 * n + 16] = (b, g, r, a)
for one in json.loads((folder / "job.json").read_text())["wanted"]: cv2.imencode(".png", picture)[1].tofile(one["file"])
(folder / "result.json").write_text(json.dumps({{"trouble": [], "said": {{}}}}))
"""


class Room:
    """Stands in for the app that is open. how: draws, dull (other colours), dies (hangs up without an answer), full (once)."""

    def __init__(self, root, program):
        self.how, self.asked, self.program = "draws", 0, program
        self.where = root / "room"
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.where))
        self.server.listen()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                line, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(line,), daemon=True).start()

    def one(self, line):
        with line:
            job = json.loads(line.makefile().readline())
            if job.get("hello"):
                line.sendall(b'{"here":true}\n')
            elif self.how == "full":
                self.how = "draws"
                line.sendall(b'{"full":true}\n')
            else:
                self.asked += 1
                if self.how != "dies":
                    subprocess.run([sys.executable, str(self.program[self.how]), "--clipen-film", job["folder"]], check=True)
                    line.sendall(b'{"over":true}\n')

    def close(self):
        self.server.close()
        self.where.unlink()


@unittest.skipIf(os.name == "nt", "only a Mac has a Dock")
class QuietPainterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        colours = list(quiet._COLOURS.values())
        self.app = self.stand_in("app", colours)
        self.room = Room(self.root, {"draws": self.stand_in("draws", colours), "dull": self.stand_in("dull", [(r // 2, g, b, a) for r, g, b, a in colours])})
        for one in (
            mock.patch.dict(os.environ, {"CLIPEN_PAINTER": str(self.app), "CLIPEN_DRAWING_ROOM": str(self.room.where)}),
            mock.patch("clipen.bootstrap.clipen_data_root", lambda: self.root / "data"),
            mock.patch.object(places, "desktop_app", lambda: True),  # Only the app draws this way, whatever number this Clipen bears.
        ):
            one.start()
            self.addCleanup(one.stop)
        os.environ.pop("CLIPEN_FILM_PAINTER", None)
        beside.keep_in(self.root / "beside.log")
        self.addCleanup(beside.keep_in, None)

    def stand_in(self, name, colours):
        path = self.root / f"{name}.py"
        path.write_text(DRAWS.format(python=sys.executable, colours=colours))
        path.chmod(0o755)
        return path

    def runs(self):
        """How often the app was started once more, each time an icon in the Dock."""
        log = self.app.with_suffix(".log")
        return len(log.read_text()) if log.is_file() else 0

    def draw(self, name="sheets"):
        film = elements.read(quiet._FILM)
        sheets = film_drawing.Sheets(self.root / name, film, {}, 30, 1)
        where = sheets.add(film.shots[0].layers[0], (80, 64), 1.0)
        sheets.draw({0: [0]})
        return (where / "00000.png").is_file()

    def test_it_is_tried_once_and_then_draws(self):
        self.assertIsNone(quiet.room())
        quiet.settle()
        quiet.settle()
        self.assertEqual((self.room.asked, self.runs(), quiet.room()), (1, 0, self.room.where))
        self.assertTrue(self.draw())
        self.assertEqual((self.room.asked, self.runs()), (2, 0))
        # The AI's own tools run without the environment of the app.
        with mock.patch.dict(os.environ):
            del os.environ["CLIPEN_DRAWING_ROOM"], os.environ["CLIPEN_PAINTER"]
            self.assertEqual((quiet.room(), drawing.painter()), (self.room.where, [str(self.app)]))

    def test_one_that_does_not_draw_as_it_should_is_never_used(self):
        for how in ("dies", "dull"):
            self.room.how = how
            (self.root / "data" / "quiet-painter.json").unlink(missing_ok=True)
            quiet.settle()
            self.assertIsNone(quiet.room())
        self.assertTrue(self.draw())
        self.assertEqual(self.runs(), 1)
        self.assertIn("runs of the app draw", (self.root / "beside.log").read_text())

    def test_one_that_stops_later_costs_the_film_nothing(self):
        quiet.settle()
        self.room.how = "dies"
        self.assertTrue(self.draw())
        self.assertEqual((quiet.room(), self.runs()), (None, 1))

    def test_an_app_that_was_closed_is_asked_again_once_it_is_open(self):
        quiet.settle()
        self.room.close()
        self.assertTrue(self.draw())
        self.assertEqual(self.runs(), 1)
        self.room = Room(self.root, self.room.program)
        self.assertTrue(self.draw("others"))
        self.assertEqual((quiet.room(), self.runs()), (self.room.where, 1))

    def test_one_that_is_busy_is_asked_again(self):
        quiet.settle()
        self.room.how = "full"
        self.assertTrue(self.draw())
        self.assertEqual((self.room.asked, self.runs()), (2, 0))

    def test_a_new_version_is_tried_again_and_without_one_nothing_changes(self):
        self.room.how = "dull"
        quiet.settle()
        self.app.write_text(self.app.read_text() + "\n")
        self.room.how = "draws"
        quiet.settle()
        self.assertEqual(quiet.room(), self.room.where)
        with mock.patch.dict(os.environ, {"CLIPEN_DRAWING_ROOM": ""}):
            self.assertIsNone(quiet.room())


if __name__ == "__main__":
    unittest.main()
