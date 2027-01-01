import unittest

from clipen.editing import as_shown
from clipen.onefilm.elements import listed, read
from clipen.onefilm.kept import mended, missed, named, put_back
from clipen.onefilm.paper import moved
from clipen.onefilm.written import blank

FILM = """<film size="1920x1080" look="contrast: .1"><style>.a{color:red}</style><music song="one" at="1"/>
<shot name="a" clip="c1" camera="zoom: 1 -> 1.1"><layer name="title" from=".5" seconds="1"><style>b{}</style><b>東京</b><br>散步 &amp; 夜</layer>
<mark name="wall" kind="surface" points="0 0 1 0 1 1 0 1"/><layer name="sign" on="wall"><i>店</i></layer></shot>
<join seconds=".4" zoom="2"/><shot name="b" clip="c2" seconds="2"><layer name="rays"><svg><path d="M0 0h9"/></svg></layer><layer name="small"><footage clip="c3"/></layer></shot>
<over name="corner" from="1"><p>TOKYO</p></over></film>"""


class ElementsTest(unittest.TestCase):
    def test_what_is_drawn_into_a_film_is_listed_with_its_time(self):
        found = listed(FILM, [0, 60, 120], 30)
        said = [(e["kind"], e["name"], e.get("text"), e["start_frame"], e["duration_frames"]) for e in found]
        self.assertEqual(
            said,
            [
                ("shot", "", None, 0, 60),
                ("words", "title", "東京 散步 & 夜", 15, 30),
                ("words", "sign", "店", 0, 60),
                ("join", "", None, 54, 12),
                ("graphic", "rays", None, 60, 60),
                ("footage", "small", None, 60, 60),
                ("words", "corner", "TOKYO", 30, 90),
                ("shot", "", None, 0, 120),
                ("music", "one", None, 30, 90),
            ],
        )
        self.assertEqual((found[2]["held"], found[2]["on"]), ("surface", "wall"))

    def test_a_camera_told_to_do_nothing_is_no_effect_on_the_timeline(self):
        shot = lambda name, camera: f'<shot name="{name}" clip="c1" seconds="1" camera="{camera}"/>'
        found = listed(f'<film size="1920x1080">{shot("a", "zoom: 1")}{shot("b", "zoom: 1 -> 1.1")}</film>', [0, 30, 60], 30)
        self.assertEqual([(e["kind"], e["shot"], e["facts"][0]["is"]) for e in found], [("shot", "b", "zoom")])

    def test_things_are_found_again_and_what_a_person_moved_goes_back(self):
        layer = lambda name, words, more="": f'<layer name="{name}"{more}><b style="left:9px">{words}</b></layer>'
        shot = lambda name, inner: f'<shot name="{name}" clip="c1" seconds="1">{inner}</shot>'
        film = lambda *shots: f"<film>{''.join(shots)}</film>"
        before = film(shot("a", layer("x", "一", ' move="40 -20"') + layer("y", "二")), shot("b", layer("z", "三", ' move="5 5"')))
        # Reordered, one renamed, one reworded: all of it is the same thing still.
        after = film(shot("b2", layer("zz", "三")), shot("a", layer("y", "二") + layer("x", "壹")))
        text, back, gone, elsewhere = mended(before, after, read)
        self.assertEqual((sorted(back), gone, elsewhere), (["x", "zz"], [], []))
        self.assertEqual(text, film(shot("b2", layer("zz", "三").replace("<layer", '<layer move="5 5"')), shot("a", layer("y", "二") + layer("x", "壹").replace("<layer", '<layer move="40 -20"'))))
        # Another place the AI gave it on purpose stands, and is told; what is gone is told too.
        text, back, gone, elsewhere = mended(before, film(shot("a", layer("x", "一", ' move="1 1"'))), read)
        self.assertEqual((back, gone, elsewhere), ([], [("a", "y"), ("b", "z")], [("a", "x")]))

    def test_a_move_is_written_into_its_tag_alone(self):
        text = "<film><shot name='a' clip='c1' seconds='1'><layer  from='.2' name='t'>x</layer></shot><over><p>o</p></over></film>"
        said = {e["name"]: e["at"] for e in listed(text, [0, 30], 30)}
        once = moved(text, {said["t"]: (10, -5.5), said["over1"]: (3, 0)})
        self.assertEqual(once, text.replace("<layer  ", '<layer move="10 -5.5"  ').replace("<over>", '<over move="3 0">'))
        again = {e["name"]: e["at"] for e in listed(once, [0, 30], 30)}
        self.assertEqual(moved(once, {again["t"]: (-10, 5.5), again["over1"]: (-3, 0)}), text)
        self.assertEqual(named(text, read), text.replace("<over>", '<over name="over1">'))

    def test_a_layer_in_which_nothing_is_drawn_is_none(self):
        picture = '<svg viewBox="0 0 9 9"><path d="M0 0h9"/></svg>'
        style = ".in{animation:a 1s forwards} .sun{background:red}"
        for inner in (
            "", "<!-- taken out -->", "<span></span>", '<div style="position:absolute;inset:0"></div>', '<svg viewBox="0 0 9 9"><g></g></svg>', '<div class="gone"></div>',
            f'<div style="display:none">{picture}</div>', f'<div style="opacity:0"><b>字</b>{picture}</div>', f'<div hidden>{picture}</div>', "<script> // nothing\n</script><i></i>",
        ):  # fmt: skip
            self.assertTrue(blank(inner, style), inner)
        for inner in (
            picture, "<b>字</b>", '<div class="sun"></div>', '<div style="background:red"></div>', "<canvas></canvas>", "<script>frame(t => {})</script>", '<footage clip="c1"/>',
            f'<div class="in" style="opacity:0">{picture}</div>', f'<div style="opacity:0;animation:a 1s forwards">{picture}</div>', f'<div style="opacity:0">{picture}</div><b>字</b>',
            '<div style="visibility:hidden"><b style="visibility:visible">字</b></div>',
        ):  # fmt: skip
            self.assertFalse(blank(inner, style), inner)
        self.assertFalse(blank('<div id="k"></div>', "", "document.querySelector('#k')"))

    def test_what_was_taken_out_is_not_listed_and_what_nobody_touched_is(self):
        plane, sun = "<svg><path d='M0 0h9'/></svg>", "<svg><circle r='3'/></svg>"
        film = lambda a, b: f'<film><shot name="a" clip="c1" seconds="1"><layer name="plane">{a}</layer>\n<layer name="sun" move="3 4">{b}</layer></shot></film>'
        names = lambda text, **more: [e["name"] for e in listed(text, [0, 30], 30, **more)]
        self.assertEqual(names(film(plane, sun)), ["plane", "sun"])
        self.assertEqual(names(film("<i></i>", sun)), ["sun"])
        self.assertEqual(as_shown.cleaned(film("<i></i>", sun)), '<film><shot name="a" clip="c1" seconds="1">\n<layer name="sun" move="3 4">' + sun + "</layer></shot></film>")
        self.assertEqual(mended(film(plane, sun), film("<i></i>", sun), read)[2], [("a", "plane")])
        # Not to be seen, and that only drawing it tells: taken out where something else was there before, seen to be missing where not.
        now = film("<div class='off'>x</div>", sun)
        self.assertEqual(as_shown.taken_out(now, [("a", "plane", 0)], [], [film(plane, sun)]), [("a", "plane", 0)])
        self.assertEqual(as_shown.taken_out(now, [("a", "plane", 0)], ["plane: x is not defined"], [film(plane, sun)]), [])
        self.assertEqual(as_shown.taken_out(now, [("a", "plane", 0)], [], [now]), [])
        self.assertEqual(names(now, out=[("a", "plane", 0)]), ["sun"])

    def test_of_two_that_bear_one_name_only_the_one_that_is_not_there_goes(self):
        sun, hidden = "<svg><circle r='3'/></svg>", "<div class='off'>x</div>"
        film = lambda *inner: '<film><shot name="a" clip="c1" seconds="1"/>' + "".join(f'<over name="sun">{one}</over>' for one in inner) + "</film>"
        before, now, none = film("<b>old</b>"), film(hidden, sun), [("", "sun", 0)]
        self.assertEqual(mended(before, now, read)[2], [])
        self.assertEqual(as_shown.taken_out(now, none, [], [before]), none)
        self.assertEqual(as_shown.cleaned(now, out=none), film(sun))
        self.assertEqual([e["id"] for e in listed(now, [0, 30], 30, out=none)], ["in-layer/over/sun"])
        self.assertEqual([e.get("undrawn") for e in listed(now, [0, 30], 30, undrawn=none)], [True, None])
        # The one that is left is told as it stands in what is left.
        self.assertEqual(as_shown.undrawn([*none, ("", "sun", 1)], ["sun: x is not defined"], none), [["", "sun", 0, "x is not defined"]])

    def test_what_was_to_be_drawn_anew_and_was_not_is_no_such_thing_as_taken_out(self):
        film = lambda inner: f'<film><shot name="a" clip="c1" seconds="1"><layer name="sun">{inner}</layer></shot></film>'
        old, now, sun = film("<div class='off'>1</div>"), film("<div class='off'>2</div>"), [("a", "sun", 0)]
        go = lambda text, handed=(), **more: as_shown.meant_to_go(text, sun, more.pop("trouble", []), {"once_gone": handed}, before=old, **more)
        self.assertEqual(go(now), [])
        self.assertEqual(go(now, ["sun"]), sun)
        self.assertEqual(go(now, ["sun"], again=["sun"]), [])
        self.assertEqual(go(now, ["sun"], trouble=["sun: x"]), [])
        # It was hollow in the film already: nobody touched it, or somebody did.
        self.assertEqual((go(old, hollow=[["a", "sun", 0]]), go(now, hollow=[["a", "sun", 0]])), (sun, []))

    def test_what_is_gone_and_nobody_said_why_is_back_unless_something_new_stands_there(self):
        shot = lambda name, inner: f'<shot name="{name}" clip="c1" seconds="2">{inner}</shot>'
        layer = lambda name, more="": f'<layer name="{name}"{more}><b>{name}</b></layer>'
        film = lambda a, b, over="": f"<film>{shot('a', a)}{shot('b', b)}{over}</film>"
        before = film(layer("one", ' from="0" seconds=".5"') + layer("two", ' move="3 4"'), layer("three"), '<over name="four" from="3">4</over>')
        names = lambda after, but=(): [one.name for _, one in missed(before, after, read, but)]
        self.assertEqual(names(film("", "")), ["one", "two", "three", "four"])
        self.assertEqual(names(film("", ""), ["two", "four"]), ["one", "three"])
        # What is new stands over the second half of the first shot: what was there may be what it is now.
        self.assertEqual(names(film(layer("new", ' from="1"'), "")), ["one", "three", "four"])
        self.assertEqual(names(f"<film>{shot('b', '')}</film>"), ["three", "four"])
        back = put_back(before, film("", ""), missed(before, film("", ""), read), read)
        self.assertEqual({l.name: l.said.get("move") for s in read(back).shots for l in s.layers}, {"one": None, "two": [3.0, 4.0], "three": None})
        self.assertEqual([(l.name, l.start, l.html) for l in read(back).over], [("four", 3.0, "4")])
        # One that hangs on what is not there any more stays out.
        lead = film('<mark name="lead" at="0" box="0 0 1 1"/>' + layer("hat", ' follow="lead"'), "")
        self.assertEqual(put_back(lead, film("", ""), missed(lead, film("", ""), read), read), film("", ""))

    def test_a_steadying_that_does_nothing_is_not_listed(self):
        shot = lambda name, camera: f'<shot name="{name}" clip="c1" seconds="1" camera="{camera}"/>'
        text = f'<film size="1920x1080">{shot("a", "steady: .8")}{shot("b", "zoom: 1 -> 1.1; steady: 1")}</film>'
        does = lambda text, **more: {e["shot"]: [f["is"] for f in e["facts"]] for e in listed(text, [0, 30, 60], 30, **more)}
        self.assertEqual(does(text), {"a": ["steady"], "b": ["zoom", "steady"]})
        self.assertEqual(does(text, idle=["a", "b"]), {"b": ["zoom"]})
        self.assertEqual(as_shown.cleaned(text, ["a", "b"]), text.replace(' camera="steady: .8"', "").replace("; steady: 1", ""))

    def test_a_document_of_another_cut_lists_nothing(self):
        self.assertEqual(listed(FILM, [0, 120], 30), [])


if __name__ == "__main__":
    unittest.main()
