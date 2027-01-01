"""Whether an AI that opens pictures itself really saw every one of them.

An AI handed pictures as files opens them one after another with a tool of its own, and may open only some, or have lost
the first ones by the time it answers. Its answer then speaks of a film it did not see, and nothing in the answer shows
it. So every picture carries a number that is nowhere else, and the answer has to give each number back with what that
picture showed, written down before the next one is opened.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from .errors import ProviderPicturesUnseen

FIELD = "pictures"


def number(attempt_id: str, page: int) -> str:
    """The number on one picture: the same each time it is asked for, and not to be guessed."""
    return str(1000 + int(hashlib.sha256(f"{attempt_id}:{page}".encode()).hexdigest()[:8], 16) % 9000)


def numbered(images, attempt_id, folder) -> list[Path]:
    """Copies of the pictures, each with its page and number in a strip above it."""
    from PIL import Image, ImageDraw, ImageFont

    made = []
    for page, image in enumerate(images, 1):
        with Image.open(image) as opened:
            few = opened.mode == "P"
            picture = opened.convert("RGB")
        high = max(24, round(max(picture.size) * 0.028))
        sheet = Image.new("RGB", (picture.width, picture.height + high), "white")
        sheet.paste(picture, (0, high))
        words = f"PAGE {page} OF {len(images)}    NUMBER {number(attempt_id, page)}"
        ImageDraw.Draw(sheet).text((8, 1), words, fill="black", font=ImageFont.load_default(size=high * 0.72))
        target = Path(folder) / f"page-{page}-{attempt_id}.png"
        (sheet.quantize(256) if few else sheet).save(target)
        made.append(target)
    return made


def asked(schema: dict, count: int) -> dict:
    """The answer's schema with what each picture showed in front of everything else."""
    one = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "page": {"type": "integer"},
            "number": {
                "type": "string",
                "description": "The four digits printed after NUMBER at the top of this picture.",
            },
            "shows": {"type": "string", "description": "What is in this picture, in a sentence or two."},
        },
        "required": ["page", "number", "shows"],
    }
    pictures = {"type": "array", "items": one, "minItems": count, "maxItems": count}
    return {
        **schema,
        "properties": {FIELD: pictures, **schema.get("properties", {})},
        "required": [FIELD, *schema.get("required", ())],
    }


def instructions(paths) -> str:
    listed = "\n".join(f"- page {n}: {path}" for n, path in enumerate(paths, 1))
    return (
        f"There are {len(paths)} local PNG images. Open every one of them with view_file, one at a time and in this order. "
        "Right after opening one, before you open the next, write down its page, the four digits after NUMBER in the strip at "
        "its top, and what happens in it, close enough that you could answer from your notes alone: an image you opened "
        "earlier may no longer be in front of you later. The strip is not part of the picture. Answer only after the last "
        f"one, from all of them, and give each page back in `{FIELD}`. If one cannot be opened, leave its number empty; "
        "never answer as if a page you did not see had nothing in it.\n" + listed
    )


def check(payload: dict, attempt_id: str, count: int) -> dict:
    """The answer without the numbers; raises when a picture was not seen."""
    told = {}
    for row in payload.get(FIELD) or ():
        if isinstance(row, dict):
            told[row.get("page")] = "".join(c for c in str(row.get("number") or "") if c.isdigit())
    unseen = [page for page in range(1, count + 1) if told.get(page) != number(attempt_id, page)]
    if unseen:
        raise ProviderPicturesUnseen(unseen, count)
    return {key: value for key, value in payload.items() if key != FIELD}
