"""What the AI is told of the tools for what is done to a film after it is cut, and how it may say a number.

Every number that can change is said in the same words everywhere, as text: programs between the AI and Clipen have lost
or bent nested lists of numbers on the way, and none has ever lost a line of text."""

from __future__ import annotations

import json

WAY_WORDS = (
    'A number, or its way through time as text: "0: 1, 0.8: 1.4, 2: 1.1" (second: value, …; smooth through all of them), '
    '"0: 1, 0.8: 1.4 out" (how it gets there: smooth, line, in, out, inout, spring, hold), or "1 -> 1.3" over the whole '
    'time. Seconds count from the start of the shot, or of the drawn thing, and may be "end", "end-0.4" or "middle".'
)
_ID = {"type": "string", "minLength": 1, "maxLength": 160}
_NAME = {"type": "string", "minLength": 1, "maxLength": 40}
_SUMMARY = {"type": "string", "minLength": 1, "maxLength": 500}
_SECOND = {"type": "number", "minimum": -36000, "maximum": 36000}
_MARK = {**_NAME, "description": "The name of a mark in this shot."}


def _way(words):
    return {"type": "string", "minLength": 1, "maxLength": 1500, "description": "~ " + words}


def _number(words, low=None, high=None):
    said = {"type": "number", "description": words}
    if low is not None:
        said["minimum"] = low
    if high is not None:
        said["maximum"] = high
    return said


_COLOUR = {"type": "string", "minLength": 7, "maxLength": 7, "description": "#rrggbb"}
_PLACE = {"type": "array", "items": {"type": "number", "minimum": -2, "maximum": 3}, "minItems": 2, "maxItems": 2}
_PLACES = {"type": "array", "items": _PLACE, "minItems": 1, "maxItems": 200}
_TAKE_OFF = {
    "type": "array",
    "items": {"type": "string", "minLength": 1, "maxLength": 40},
    "maxItems": 40,
    "description": "Names of fields set before that are no longer wanted.",
}
_REMOVE = {"type": "boolean", "description": "true takes all of it off."}


def _tool(name, description, properties, required):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


_CAMERA = {
    "zoom": _way("1 the whole picture, 1.5 half as much again closer; never below 1"),
    "x": _way("where across the footage it looks, 0 left to 1 right"),
    "y": _way("where down the footage it looks, 0 top to 1 bottom"),
    "turn": _way("degrees"),
    "steady": _number("0 to 1: how much of the hand's own shake is taken out", 0, 1),
    "hold": {**_NAME, "description": "A mark, or scene: that stays in its place and size while everything else moves."},
    "hold_amount": _number("0 to 1", 0, 1),
    "shake": _way("0 to 1: a hand, an impact"),
    "shake_speed": _number("1 is a hand's", 0.05, 6),
    "depth": _way("0 to 0.3: how much nearer the marked thing comes than what is behind it"),
    "depth_of": _MARK,
}
_LOOK = {
    "exposure": _way("stops, -4 to 4"),
    "contrast": _way("-1 to 1"),
    "saturation": _way("0 grey, 1 as it is, up to 3"),
    "warmth": _way("-1 cold to 1 warm"),
    "tint": _way("-1 green to 1 magenta"),
    "fade": _way("0 to 1: blacks that are not black"),
    "split": _way("0 to 1: how far dark and bright parts lean to the colours below"),
    "shadows": _way("a colour like #1d3a5f for the dark parts"),
    "highlights": _way("a colour for the bright parts"),
    "glow": _way("0 to 2: light spills over from what is bright"),
    "glow_size": _number("0 to 1", 0, 1),
    "glow_colour": _way("a colour"),
    "rays": _way("0 to 2: light through haze, away from the place below"),
    "rays_x": _way("0 to 1"),
    "rays_y": _way("0 to 1"),
    "soft": _way("0 to 1: out of focus"),
    "vignette": _way("0 to 1: darker corners"),
    "grain": _way("0 to 1"),
    "fringe": _way("0 to 1: colours part toward the edges"),
    "sharp": _way("0 to 1"),
    "dark": _way("0 to 1: 1 is black, as at a fade in or out"),
    "only": {"type": "array", "items": _MARK, "maxItems": 6, "description": "Just within these marks (one shot only)."},
    "except": {"type": "array", "items": _MARK, "maxItems": 6, "description": "Everywhere but there (one shot only)."},
}
_JOIN = {
    "seconds": _number("how long it takes, half of it on either side of the cut", 0.1, 4),
    "zoom": _number("what the camera does across the cut: 3 goes in, 0.4 goes out, 1 neither", 0.05, 20),
    "x": _number("1 is one whole picture to the side: the next shot lies beside this one", -4, 4),
    "y": _number("the same, downward", -4, 4),
    "turn": _number("degrees", -360, 360),
    "snap": _number("0 an even movement, 1 almost all of it at the cut", 0, 1),
    "open": {
        "enum": ["cut", "fade", "sweep", "light", "inside", "behind", "passed", "pieces", "peel", "become"],
        "description": "How the next shot comes to be seen. cut: at the fastest moment. fade: one through the other, or with "
        "colour through that colour. sweep: a soft edge that crosses (angle, soft). light: through what is bright first. "
        "inside: within the outline of `of`. behind: all around `of`, which stays in front. passed: wherever `of` has "
        "gone over since the join began; something as high as the picture that comes in from one side and goes out at the other "
        "wipes all of it. pieces: the first goes away divided (pieces). peel: it is lifted off like a sheet towards angle "
        "(bend.round, bend.back). become: `of` moves and changes its outline into `to`, while everything round them goes along. "
        "All of them go together with zoom, x, y, turn and bend.",
    },
    "of": {
        **_NAME,
        "description": "For inside, behind, passed, become: a mark in the first shot, or the name of something drawn in it.",
    },
    "to": {
        **_NAME,
        "description": "For become: a mark in the next shot, or the name of something drawn in it. Alike in shape is best.",
    },
    "pieces": {
        "type": "object",
        "description": "For open pieces. How the picture is divided and where each piece goes; all of them together make the look.",
        "properties": {
            "across": _number("how many side by side, 6 if left out", 1, 40),
            "down": _number("how many one below another, 4 if left out", 1, 40),
            "uneven": _number("0 straight, 1 all shapes, as something broken", 0, 1),
            "x": _number("how far each goes across, in pictures", -4, 4),
            "y": _number("and down", -4, 4),
            "apart": _number("away from the middle: 1 twice as far, below 0 together", -1, 6),
            "fall": _number("gathering speed downward, in pictures", -4, 4),
            "turn": _number("degrees, flat", -1080, 1080),
            "tip_x": _number(
                "degrees about its own lying axis: 90 edge on and gone; over 120 its back is the next shot, 180 all of it",
                -180,
                180,
            ),
            "tip_y": _number("the same about its standing axis", -180, 180),
            "size": _number("to what size; 0 to nothing", 0, 6),
            "order": {
                "enum": ["forward", "back", "middle", "edges", "random"],
                "description": "Who goes first; forward is along angle.",
            },
            "each": _number("0 all at once, 0.9 one after another", 0, 0.9),
            "vary": _number("0 all alike, 1 each its own way", 0, 1),
            "arrive": {
                "type": "boolean",
                "description": "true: the next shot comes in like this instead of the first going.",
            },
        },
        "additionalProperties": False,
    },
    "bend": {
        "type": "object",
        "description": "The picture is not flat while it changes: most at the cut, flat again at both ends. Goes with any open.",
        "properties": {
            "wave": _number("0 to 1: how high the waves are, running along angle", 0, 1),
            "waves": _number("how many in a picture's height", 0.25, 16),
            "twist": _number("degrees the middle is turned round", -720, 720),
            "bulge": _number("-1 drawn in to 1 blown up", -1, 1),
            "round": _number(
                "peel: how wide it rolls, in heights of the picture: 0.05 thin paper, 0.6 a heavy cloth", 0.02, 2
            ),
            "back": {**_COLOUR, "description": "peel: the colour of its back, #rrggbb"},
        },
        "additionalProperties": False,
    },
    "colour": _COLOUR,
    "angle": _number(
        "degrees, 0 to the right, 90 down: the way a sweep, a peel, waves and pieces in order go", -360, 360
    ),
    "soft": _number("0 to 1", 0, 1),
    "follow": _number("0 to 1: how much of the movement the next shot takes on", 0, 1),
    "flash": _number("0 to 1", 0, 1),
}
_END = {
    "type": "object",
    "properties": {
        "by": {
            "enum": ["whole", "letter", "word", "line", "draw"],
            "description": "draw: as if a pen drew its outline.",
        },
        "seconds": _number("how long each takes", 0.01, 20),
        "each": _number("seconds between one and the next", 0, 5),
        "order": {"enum": ["forward", "back", "middle", "random"]},
        "ease": {"enum": ["smooth", "line", "in", "out", "inout", "spring", "hold"]},
        "x": _number("from how far across, in letters (a shape: in heights of the picture)"),
        "y": _number("from how far down"),
        "scale": _number("from what size", 0, 20),
        "turn": _number("from what angle, degrees"),
        "blur": _number("from how blurred, in letters", 0, 5),
        "opacity": _number("from how visible; left out 0, it fades. 1: it is there at once and only moves", 0, 1),
        "wide": _number("from how much further apart", -1, 10),
        "clip": {"type": "boolean", "description": "true: out of its own line, as from behind an edge."},
    },
    "additionalProperties": False,
}
_DRAW = {
    "text": {"type": "string", "minLength": 1, "maxLength": 400, "description": "Words. A line break is kept."},
    "font": {
        "type": "string",
        "minLength": 1,
        "maxLength": 60,
        "description": "A typeface that is here, or that get_font fetched.",
    },
    "weight": _number("100 thin to 900 black, where the typeface has them", 1, 1000),
    "size": _way("height of a letter as a share of the picture's height"),
    "spacing": _way("between letters, in letters; 0 as the typeface has it"),
    "leading": _number("from line to line, in letters", 0.3, 6),
    "align": {"enum": ["left", "center", "right"], "description": "Which part of the words stands at x."},
    "vertical": {"type": "boolean"},
    "outline": _number("letters as lines this thick, in letters (0.01 is thin); 0 filled", 0, 0.5),
    "line": {
        "type": "object",
        "properties": {
            "points": _PLACES,
            "curve": {"type": "boolean", "description": "true: a curve through the points."},
        },
        "required": ["points"],
        "additionalProperties": False,
    },
    "ring": {
        "type": "object",
        "properties": {"at": _PLACE, "radius": _number("share of the height", 0.001, 4)},
        "required": ["at", "radius"],
        "additionalProperties": False,
    },
    "box": {
        "type": "object",
        "properties": {
            "at": _PLACE,
            "width": _number("share of the width", 0.001, 4),
            "height": _number("share of the height", 0.001, 4),
            "round": _number("corners, share of the height", 0, 2),
        },
        "required": ["at", "width", "height"],
        "additionalProperties": False,
    },
    "path": {
        "type": "object",
        "properties": {
            "d": {
                "type": "string",
                "minLength": 4,
                "maxLength": 6000,
                "description": "Any SVG path, in its own units.",
            },
            "at": _PLACE,
            "size": _number("its longer side, share of the height", 0.001, 6),
        },
        "required": ["d", "at", "size"],
        "additionalProperties": False,
    },
    "thick": _way("a line's thickness, share of the height; 0.004 is fine"),
    "solid": {"type": "boolean", "description": "A shape filled rather than drawn as a line."},
    "trim": _way("0 to 1: up to where a line is there"),
    "trim_from": _way("0 to 1: from where"),
    "x": _way("words: where they stand, 0 to 1. A shape: how far it is moved from where it was given, 0 not at all"),
    "y": _way("the same, downward"),
    "scale": _way("1 as given"),
    "turn": _way("degrees"),
    "opacity": _way("0 to 1"),
    "colour": _way("a colour like #f4efe4"),
    "stick": {
        **_NAME,
        "description": "A mark, or scene: it goes where that goes. On a surface it lies in it, and x, y and size are shares of the surface.",
    },
    "behind": {
        "type": "array",
        "items": _MARK,
        "maxItems": 6,
        "description": "What hides it: subject or passing marks. Only where the shot is one for it: the lead large, nobody against "
        "them, nothing to see through between their arms and body where the words are. Checked; where it is not, nothing is drawn "
        "and the answer says why and what else to do.",
    },
    "blend": _way("0 to 1: takes on the light, shadows and grain of what it lies on, like paint"),
    "rough": _way("0 to 1: uneven like dry ink or chalk instead of clean"),
    "light": _way("0 to 3: gives light, like neon; 0.3 is much on what is already bright"),
    "glow": _way("0 to 2"),
    "shadow": _way("0 to 1: a soft shadow under it"),
    "fill": {
        "type": "object",
        "properties": {
            "item_id": {**_ID, "description": "The shot whose footage shows inside it."},
            "candidate_id": {**_ID, "description": "Or footage that is not in the film: a registered source range."},
            "start": {
                **_SECOND,
                "description": "From which second of that footage; 0 is the first frame of that shot or range.",
            },
            "speed": _way("1 as filmed"),
            "zoom": _way("1 or more"),
            "x": _way("0 to 1"),
            "y": _way("0 to 1"),
            "exposure": _way("stops"),
        },
        "required": [],
        "additionalProperties": False,
    },
    "enter": {
        **_END,
        "description": "How it comes: from where, letter by letter or whole. Left out, it is simply there.",
    },
    "leave": {**_END, "description": "How it goes: the same, the other way."},
}
KINDS = ["subject", "people", "passing", "surface", "point"]
_FIX = {
    "type": "array",
    "maxItems": 8,
    "items": {
        "type": "object",
        "properties": {
            "points": _PLACES,
            "at": {**_SECOND, "description": "The second you outlined it in."},
            "from_seconds": {**_SECOND, "description": "Only from here; left out, as long as the mark."},
            "to_seconds": _SECOND,
        },
        "required": ["points", "at"],
        "additionalProperties": False,
    },
}
TOOLS = (
    _tool(
        "mark",
        "Find something in a shot's footage, for the other tools to follow, hold, stand behind or go through. subject: one "
        "person or thing, by its rough outline (points, or box) at second `at`; cut out and followed; what they hold goes in holding. people: "
        "everybody in the picture, cut out together, only to change their light; words cannot stand behind them. passing: whatever comes through (a train, a car), with empty_at, a second "
        "when it is not there; cut out. surface: a flat place (wall, ground, sign), its corners top left, top right, bottom right, "
        "bottom left; followed in perspective. point: one spot. scene needs no mark: it is the place itself under a hand-held "
        "camera. Seconds are the footage's, 0 the shot's first frame, as see shows them. Returns pictures: bright is what was "
        "found, yellow what you marked, carried along. One spot of a cut-out wrong: the same name again with add (a hand, a foot, what "
        "they hold) or leave_out (a post, a piece of ground), outlined in one second; it goes along by itself and the rest stays.",
        {
            "item_id": _ID,
            "name": {**_NAME, "description": "How the other tools call it. Given again, it is found anew."},
            "kind": {"enum": KINDS},
            "points": {**_PLACES, "description": "[x, y] in shares of the footage's picture, 0,0 top left."},
            "box": {
                "type": "array",
                "items": {"type": "number", "minimum": -1, "maximum": 2},
                "minItems": 4,
                "maxItems": 4,
                "description": "[x, y, width, height] instead of points.",
            },
            "at": {**_SECOND, "description": "The second you marked it in."},
            "from_seconds": {**_SECOND, "description": "Only from here; left out, all that the film shows of it."},
            "to_seconds": _SECOND,
            "empty_at": {**_SECOND, "description": "passing: a second when it is not in the picture."},
            "aspect": _number("surface: its real width by height, when seen at a slant", 0.02, 60),
            "fine": _number("0 to 1: leaves out sky or light between its own parts (branches, hair, a fence)", 0, 1),
            "holding": {
                "type": "array",
                "maxItems": 4,
                "items": _PLACES,
                "description": "subject: what they hold, carry or pull (an umbrella, a bag, a suitcase), each roughly outlined in "
                "the same second; cut out with them.",
            },
            "add": {**_FIX, "description": "Places that belong to it and were left out, each roughly outlined."},
            "leave_out": {**_FIX, "description": "Places that do not belong to it."},
            "remove": _REMOVE,
        },
        ["item_id", "name"],
    ),
    _tool(
        "set_speed",
        "How fast a shot's footage runs, constant or changing: 1 as filmed, 0.5 slow, 4 fast. The shot keeps its place and "
        "length in the film; it uses more or less of its footage, and so never lasts longer than its footage does. Missing frames are made up, what runs fast is blurred by itself. "
        "The shot falls silent. " + WAY_WORDS,
        {
            "item_id": _ID,
            "speed": _way("0.1 to 8"),
            "start_offset_seconds": {**_SECOND, "description": "Moves where in the footage it starts."},
            "summary": _SUMMARY,
        },
        ["item_id", "speed", "summary"],
    ),
    _tool(
        "set_camera",
        "A camera of your own over one shot, on top of how it was filmed: closer, across, turned, steadied, shaken, held to "
        "something, or with one thing coming nearer than the rest. Never shows past the footage's edge. Given again, only what is "
        "named changes. Fields with ~: " + WAY_WORDS,
        {"item_id": _ID, **_CAMERA, "take_off": _TAKE_OFF, "remove": _REMOVE, "summary": _SUMMARY},
        ["item_id", "summary"],
    ),
    _tool(
        "join_shots",
        "How a shot becomes the next one: both move as if it were one movement of the camera, and it blurs as a camera would. "
        "Most cuts need none of it. Given again, only what is named changes.",
        {
            "item_id": {**_ID, "description": "The first of the two shots."},
            **_JOIN,
            "take_off": _TAKE_OFF,
            "remove": _REMOVE,
            "summary": _SUMMARY,
        },
        ["item_id", "summary"],
    ),
    _tool(
        "set_look",
        "Light, colour and texture: of one shot's footage (what is drawn on it stays as it is), or without item_id over the "
        "whole film, words and shapes too. Given again, only what is named changes. Fields with ~: " + WAY_WORDS,
        {"item_id": _ID, **_LOOK, "take_off": _TAKE_OFF, "remove": _REMOVE, "summary": _SUMMARY},
        ["summary"],
    ),
    _tool(
        "draw",
        "Words and shapes, drawn into the film's own picture: exactly one of text, line, ring, box, path. In a shot (item_id) it can "
        "stick to things, lie in a wall or on the ground, stand behind the shot's lead, and goes along when the shot is joined to the next. "
        "Without item_id it lies over the film from film_seconds, across cuts. A person can change its words, place, colour and time "
        "afterwards. Given again by the same name, only what is named changes. Fields with ~: " + WAY_WORDS,
        {
            "name": {**_NAME, "description": "What this is, so that it can be changed, and gone through by a join."},
            "item_id": {**_ID, "description": "The shot it is in."},
            "from_seconds": {**_SECOND, "description": "When it begins, from the start of the shot; left out, 0."},
            "film_seconds": {
                **_SECOND,
                "description": "When it begins, from the start of the film, for what lies over the film.",
            },
            "seconds": _number("How long; left out, to the end of the shot", 0.1, 600),
            "captions": {
                "type": "boolean",
                "description": "true: not one thing, but how every caption of the film is set, words left out (replace_subtitles puts "
                "them in). Takes font, weight, size, spacing, leading, colour, x, y (0.9 is the last line's place), shadow, outline, "
                "opacity, enter, leave, and width, strong, edge, edge_colour. Each caption can take another design by its design_id.",
            },
            "room": {
                "type": "array",
                "items": {"type": "number", "minimum": 0, "maximum": 1},
                "minItems": 4,
                "maxItems": 4,
                "description": "Words: [x, y, width, height], the free place they are to fill, in shares of the picture (of the surface they "
                "stick to). As large as fits, in its middle: size, x and y are worked out and need not be given.",
            },
            "beside": {
                "type": "object",
                "properties": {
                    "name": {**_NAME, "description": "Another drawn thing that is there at the same time."},
                    "side": {"enum": ["below", "above", "left", "right"]},
                    "gap": _number("free space between them, share of the height; left out 0.02", 0, 1),
                    "line_up": {"enum": ["middle", "start", "end"], "description": "left out middle"},
                },
                "required": ["name", "side"],
                "additionalProperties": False,
                "description": "Words: placed by another drawn thing, never on it; x and y are worked out.",
            },
            "width": _number("captions: the longest line, share of the picture's width", 0.2, 1),
            "strong": {**_COLOUR, "description": "captions: the colour of a stressed word"},
            "edge": _number("captions: a border round the letters, in letters (0.05)", 0, 0.3),
            "edge_colour": _COLOUR,
            **_DRAW,
            "take_off": _TAKE_OFF,
            "remove": _REMOVE,
            "summary": _SUMMARY,
        },
        ["name", "summary"],
    ),
    _tool(
        "see",
        "Pictures of the film as it is now, with everything done to it, at these moments; one or two come large, to look at edges "
        "and letters. zoom enlarges a part. With footage_of: one shot's own footage instead, whole and untouched, with the seconds "
        "and places mark takes (0 the shot's first frame; grid draws lines at tenths).",
        {
            "at": {"type": "array", "items": _SECOND, "minItems": 1, "maxItems": 24},
            "from_seconds": _SECOND,
            "to_seconds": _SECOND,
            "count": {"type": "integer", "minimum": 1, "maximum": 24},
            "footage_of": {**_ID, "description": "A shot."},
            "grid": {"type": "boolean"},
            "zoom": {
                "type": "array",
                "items": {"type": "number", "minimum": 0, "maximum": 1},
                "minItems": 4,
                "maxItems": 4,
                "description": "[x, y, width, height] in shares of the picture.",
            },
        },
        [],
    ),
)
_KNOWN = {t["name"]: t["inputSchema"]["properties"] for t in TOOLS}
FIELDS = {"set_camera": tuple(_CAMERA), "set_look": tuple(_LOOK), "join_shots": tuple(_JOIN), "draw": tuple(_DRAW)}


def _is_way(schema):
    return str(schema.get("description", "")).startswith("~ ")


def tidy(name, arguments):
    """The arguments with every way said as text, however it was sent, and a list where one name was sent alone."""
    from .sent_shapes import unpacked

    def one(value, schema):
        if _is_way(schema):
            return value if isinstance(value, str) or value is None else json.dumps(value)
        if schema.get("type") == "array" and isinstance(value, str) and not value.strip().startswith("["):
            return [v.strip() for v in value.split(",") if v.strip()]
        if schema.get("type") == "object" and schema.get("properties"):
            value = unpacked(value)
            if isinstance(value, list) and "points" in schema["properties"]:
                value = {"points": value}
            if isinstance(value, dict):
                return {k: one(v, schema["properties"].get(k, {})) for k, v in value.items()}
        return value

    if not isinstance(arguments, dict):
        return arguments
    renamed = {
        "color": "colour",
        "rotate": "turn",
        "rotation": "turn",
        "glow_color": "glow_colour",
        "element_id": "name",
    }
    known, made = _KNOWN[name], {}
    for key, value in arguments.items():
        key = str(key).strip().strip("\"'`")
        key = renamed[key] if key in renamed and renamed[key] in known and key not in known else key
        made[key] = one(value, known.get(key, {}))
    if name == "mark":
        # The others take one; a mark is nothing anybody sees, so there is nothing to sum up.
        made.pop("summary", None)
    return made


def check(name, arguments):
    """Refuses settings outside what each may be."""
    from jsonschema import Draft202012Validator

    from clipen.projects import ProjectError

    known = {k: _KNOWN[name][k] for k in FIELDS[name]}
    for error in Draft202012Validator(
        {"type": "object", "properties": known, "additionalProperties": False}
    ).iter_errors(arguments):
        field = ".".join(str(p) for p in error.absolute_path) or name
        raise ProjectError("post_not_done", f"沒有做，片子還是原來的：{field} 的值不行。", status_code=422)
