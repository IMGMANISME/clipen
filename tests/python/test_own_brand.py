"""The person's own typefaces and colours: put down once, told to whoever makes a film unless it is left out of that film, and drawn
with. Without them nothing is told that was not told before."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import test_controller_app
import test_one_film
import uharfbuzz as hb
from PIL import Image

from clipen.onefilm import faces, turn
from clipen.rendering import own_brand

CARRIED = Path(own_brand.__file__).parent / "fonts"


def typeface(path, characters="ABCDEFGHIJKLMNOPQRSTUVWXYZ", of="chenyu.ttf"):
    """A small typeface file with these characters of one that Clipen carries."""
    asked = hb.SubsetInput()
    asked.sets(hb.SubsetInputSets.UNICODE).update(map(ord, characters))
    path.write_bytes(hb.subset(hb.Face(hb.Blob((CARRIED / of).read_bytes())), asked).blob.data)
    return path


class OwnBrand:
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.brand = Path(home.name) / "brand"
        kept = mock.patch.dict(os.environ, {"CLIPEN_OWN_BRAND": str(self.brand)})
        kept.start()
        self.addCleanup(kept.stop)
        super().setUp()


class OwnBrandTests(OwnBrand, unittest.TestCase):
    def file(self, name="mine.ttf", **more):
        return typeface(self.brand.parent / name, **more)

    def test_a_typeface_is_written_anew_and_never_touched_where_it_lies(self):
        path = self.file()
        before = path.read_bytes(), path.stat().st_mtime_ns
        (family,) = own_brand.add(path)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(own_brand.add(path), [family])
        (one,) = own_brand.fonts()
        self.assertEqual((one["family"], one["chinese"]), (family, False))
        from clipen.painting.drawing import fonts as painted
        from clipen.post.recipe import fonts as posted

        self.assertEqual({str(painted()[family]), posted()[family]}, {str(self.brand / one["file"])})

    def test_what_is_no_typeface_is_refused(self):
        for n, data in enumerate((b"", b"\0\1\0\0" + b"nothing" * 90, b"wOF2" + b"\0" * 400, self.file().read_bytes()[:900])):
            path = self.brand.parent / f"{n}.ttf"
            path.write_bytes(data)
            with self.assertRaises(own_brand.NotAFont):
                own_brand.add(path)
        self.assertEqual(own_brand.public(), {"fonts": [], "colours": []})

    def test_a_name_that_is_there_stays_what_it_is(self):
        with mock.patch.object(own_brand, "_others", return_value={own_brand._write_anew(self.file(), self.brand.parent, "x")[0]["family"]}):
            (first,) = own_brand.add(self.file())
        (second,) = own_brand.add(self.file("other.ttf", characters="ABC"))
        self.assertTrue(first.endswith(" 2"))
        self.assertNotEqual(first, second)

    def test_one_that_was_taken_out_is_still_there_for_the_films_set_in_it(self):
        path = self.file()
        (family,) = own_brand.add(path)
        own_brand.remove(own_brand.fonts()[0]["id"])
        self.assertEqual(own_brand.fonts(), [])
        self.assertTrue(own_brand.drawn_with()[family].is_file())
        self.assertEqual(own_brand.add(path, again=False), [])
        self.assertEqual(own_brand.add(path), [family])

    def test_colours_are_colours(self):
        own_brand.set_colours(["#E4572E", "#e4572e", "#1b998b"])
        self.assertEqual(own_brand.colours(), ["#e4572e", "#1b998b"])
        for wrong in ("red", ["red"], ["#fff"], ["#e4572e;x"], [3], ["#e4572e"] * 13):
            with self.assertRaises(ValueError):
                own_brand.set_colours(wrong)


class OwnBrandPageTests(OwnBrand, test_controller_app.ControllerAppTests):
    """Only what is named here is run of the class it is built on."""

    def test_the_page_adds_refuses_and_takes_out(self):
        cookie = (self.connect().header("set-cookie") or "").split(";", 1)[0]
        token = self.request("GET", "/api/status", {"cookie": cookie}).json()["session"]["csrf_token"]
        plain = {"cookie": cookie, "origin": "http://localhost:4200", "sec-fetch-site": "same-origin"}

        def ask(method, query="", body=b"", kind="application/octet-stream", token=token):
            sent = {**plain, "content-type": kind, "x-clipen-csrf": token}
            return asyncio.run(test_controller_app.asgi_request(self.app, method, "/api/brand", sent, query=query.encode(), body=body))

        file = typeface(self.brand.parent / "x.ttf").read_bytes()
        self.assertEqual(ask("POST", "filename=x.ttf", file, token="wrong").status, 403)
        added = ask("POST", "filename=%E6%88%91.ttf", file)
        self.assertEqual((added.status, len(added.json()["fonts"])), (200, 1))
        shown = self.request("GET", f"/api/brand/fonts/{added.json()['fonts'][0]['id']}", {"cookie": cookie})
        self.assertEqual((shown.status, shown.header("content-type")), (200, "font/ttf"))
        self.assertEqual(self.request("GET", "/api/brand/fonts/..%2Fbrand.json", {"cookie": cookie}).status, 404)
        self.assertEqual(self.request("GET", f"/api/brand/fonts/{added.json()['fonts'][0]['id']}").status, 401)
        for name, data in (("x.ttf", b"nothing" * 90), ("x.woff2", file), ("..%2Fx", file)):
            refused = ask("POST", f"filename={name}", data)
            self.assertEqual((refused.status, refused.json()["error"]["code"]), (422, "font_unreadable"), name)
        self.assertEqual(ask("PATCH", body=b'{"colours": ["red"]}', kind="application/json").status, 400)
        self.assertEqual(ask("PATCH", body=b'{"colours": ["#e4572e"]}', kind="application/json").json()["colours"], ["#e4572e"])
        self.assertEqual(ask("DELETE", f"id={added.json()['fonts'][0]['id']}").json()["fonts"], [])


class OwnBrandFilmTests(OwnBrand, test_one_film.OneFilmTests):
    """Only what is named here is run of the class it takes its films from."""

    def folder(self):
        return Path(self.projects.get_project(self.project).directories[0].canonical_path)

    def test_a_film_is_told_of_them_and_set_in_them_unless_they_are_left_out(self):
        without = faces.told()
        self.start(("write_film", {"film": test_one_film.TWO}), test_one_film.DONE)
        self.assertNotIn("their_", self.prompts[0])
        self.assertNotIn(turn.skill("brand.md")[:12], self.prompts[0])
        # One lies among the footage, one was put down by hand.
        lying = typeface(self.folder() / "手寫.ttf")
        (self.folder() / "壞的.otf").write_bytes(b"nothing")
        self.checked(self.projects.get_project(self.project))
        own_brand.set_colours(["#e4572e"])
        said = own_brand.public(self.projects, self.project)
        family = said["fonts"][0]["family"]
        self.assertEqual((said["used"], said["unread"], said["colours"]), (True, ["壞的.otf"], ["#e4572e"]))
        self.assertEqual(faces.told(), without)
        set_in = '<layer name="t"><p style="position:absolute;left:200px;top:200px;margin:0;font-size:300px;color:#fff;font-family:\'{}\'">GMAN</p></layer>'
        film = lambda name: test_one_film.TWO.replace('seconds="1"/>', 'seconds="1">' + set_in.format(name) + "</shot>")
        self.start(("write_film", {"film": film(family)}), test_one_film.DONE)
        asked = self.prompts[-1]
        self.assertIn(json.dumps(family, ensure_ascii=False) + ': "no Chinese"', asked)
        self.assertIn("#e4572e", asked)
        self.assertIn(turn.skill("brand.md"), asked)
        mine = self.picture()
        own_brand.use_in(self.projects, self.project, False)
        self.start(("write_film", {"film": film("Noto Sans TC")}), test_one_film.DONE)
        self.assertEqual(self.prompts[-1], self.prompts[0])
        self.assertGreater(np.abs(mine - self.picture()).mean(), 4)
        self.assertEqual(lying.stat().st_size, typeface(self.brand.parent / "again.ttf").stat().st_size)

    def picture(self):
        path = self.played()
        out = self.brand.parent / "one.png"
        test_one_film.subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-i", str(path), "-frames:v", "1", str(out)], check=True)
        return np.asarray(Image.open(out).convert("L")).astype(int)


for made, of in ((OwnBrandFilmTests, test_one_film.OneFilmTests), (OwnBrandPageTests, test_controller_app.ControllerAppTests)):
    for name in dir(of):
        if name.startswith("test_") and name not in vars(made):
            setattr(made, name, None)

if __name__ == "__main__":
    unittest.main()
