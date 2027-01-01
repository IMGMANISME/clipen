"""What an AI's program makes of nested arguments on the way, and what Clipen still understands."""

import json
import unittest

from clipen.editing.sent_shapes import fitted, painting, shape
from clipen.onefilm.table import listed
from clipen.projects import ProjectError

WANTED = {
    "painting_id": "door",
    "start_frame": 3,
    "duration_frames": 30,
    "clips": {"a": "#1", "b": "#2"},
    "files": {"piece.mjs": "P", "paint.glsl": "S"},
}
PLACE = {"painting_id": "door", "start_frame": 3, "duration_frames": 30}


class SentShapesTests(unittest.TestCase):
    def test_every_wrapping_of_a_painting_is_the_same_painting(self):
        for sent in (
            {"clips": "a=#1, b=#2", "piece": "P", "paint": "S"},
            {"clips": {"a": "#1", "b": "#2"}, "files": {"piece.mjs": "P", "paint.glsl": "S"}},
            {"clips": {'"a"': "#1", '"b"': "#2"}, "files": {'"piece.mjs"': "P", "`paint.glsl`": "S"}},
            {"clips": {"a": "#1", "b": "#2"}, "files": {"piece": "P", "paint_glsl": "S"}},
            {
                "clips": [{"name": "a", "shot": "#1"}, {"name": "b", "item_id": "#2"}],
                "files": [{"name": "piece.mjs", "text": "P"}, {"name": "./paint.glsl", "content": "S"}],
            },
            {"clips": '{"a": "#1", "b": "#2"}', "files": json.dumps(WANTED["files"])},
            {"clips": ["a=#1", "b: #2"], "piece.mjs": "P", "paint.glsl": "S"},
            {"clips": "a=#1, b=#2", "materials": None, "files": None, "piece": "P", "paint": "S"},
        ):
            with self.subTest(sent=sent):
                self.assertEqual(painting({**PLACE, **sent}), WANTED)

    def test_what_cannot_be_read_is_answered_with_what_came_and_a_call_that_works(self):
        for sent in ({"clips": [None]}, {"clips": [0, 1]}, {"files": [-1]}, {"files": 3}, {"piece": {"a": 1}}):
            with self.subTest(sent=sent), self.assertRaises(ProjectError) as caught:
                painting({**PLACE, **sent})
            self.assertEqual(caught.exception.code, "painting_input_shape")
            self.assertIn('"clips": "a=#1, b=#2"', caught.exception.message)
        self.assertEqual(
            shape({"files": {"piece.mjs": "secret words"}, "n": [1, 2]}),
            "{files: {piece.mjs: text of 12}, n: [number] ×2}",
        )

    def test_points_and_numbers_in_other_wrappings(self):
        point = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
        fields = {
            "item_id": {"type": "string"},
            "points": {"type": "array", "items": point},
            "at": {"type": "number"},
            "kind": {"type": "string"},
        }
        schema = {"type": "object", "properties": fields, "required": ["item_id"]}
        for points in (
            [[0.1, 0.2], [0.3, 0.4]],
            [{"x": 0.1, "y": 0.2}, {"x": 0.3, "y": 0.4}],
            [0.1, 0.2, 0.3, 0.4],
            "[[0.1, 0.2], [0.3, 0.4]]",
            [["0.1", "0.2"], [0.3, 0.4]],
        ):
            made = fitted({"item_id": "x", "points": points, "at": "1.5", "kind": None}, schema)
            self.assertEqual(made, {"item_id": "x", "points": [[0.1, 0.2], [0.3, 0.4]], "at": 1.5})

    def test_no_tool_asks_for_names_it_makes_up_as_an_object(self):
        """Names an AI invents as keys, dots and all, are what some programs lose on the way."""

        def look(tool, value):
            if isinstance(value, dict):
                extra = value.get("additionalProperties")
                self.assertFalse(isinstance(extra, dict), tool)
                for inner in value.values():
                    look(tool, inner)
            elif isinstance(value, list):
                for inner in value:
                    look(tool, inner)

        for tool in listed():
            look(tool["name"], tool["inputSchema"])


if __name__ == "__main__":
    unittest.main()
