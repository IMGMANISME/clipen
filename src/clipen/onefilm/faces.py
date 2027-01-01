"""The typefaces a film is set in: those Clipen carries, and open ones that are fetched when a film names them."""

from __future__ import annotations

import re

_FAMILY = re.compile(r"""font-family\s*[:=]\s*("[^"]*"|(?:'[^']*'|[^;}<>"'])*)""", re.I)
_SHORT = re.compile(r"""(?<![\w-])font\s*:\s*[^;}<>]*?\d(?:px|r?em|v[wh]|pt|%)(?:\s*/\s*[\w.%]+)?\s+((?:"[^"]*"|'[^']*'|[^;}<>"'])*)""", re.I)
_PLAIN = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded",
    "math", "emoji", "inherit", "initial", "unset", "revert", "arial", "helvetica", "helvetica neue", "georgia", "times", "times new roman",
    "courier", "courier new", "menlo", "monaco", "-apple-system", "blinkmacsystemfont",
}  # fmt: skip


def named(film):
    """Every family the film names, in the order they come."""
    text = "\n".join([film.style, film.script, *(l.html for s in film.shots for l in s.layers), *(l.html for l in film.over)])
    found = {}
    for value in [m[1] for m in _FAMILY.finditer(text)] + [m[1] for m in _SHORT.finditer(text)]:
        value = value.strip()
        for name in value.split(","):
            name = name.replace("&quot;", "").strip().strip("\"'").strip()
            if name and name.lower() not in _PLAIN and "var(" not in name and "(" not in name and "{" not in name and "$" not in name:
                found.setdefault(name)
    for layer in [*(l for s in film.shots for l in s.layers), *film.over]:
        said = layer.said.get("type") or {}
        for one in (said, *(said.get("parts") or {}).values()):
            if one.get("font"):
                found.setdefault(one["font"])
    return list(found)


def ready(film):
    """Fetches what is not here yet; what could not be had is told."""
    from clipen.rendering import fetched_fonts

    from .drawing import fonts

    here, notes = fonts(), []
    for name in named(film):
        if name in here:
            continue
        try:
            fetched_fonts.fetch(name)
        except fetched_fonts.FontUnavailable as error:
            notes.append(f'font "{name}" is not here and could not be fetched ({error}); another stands in for it')
    return notes


def lacking(families, text):
    """The characters of a text that its own typeface does not have, and so are drawn in another."""
    from clipen.post import drawn

    from .drawing import fonts

    drawn.fonts(fonts())
    own = [n for n in (f.strip().strip("\"'") for f in families.split(",")) if n in drawn.FONTS]
    if not own:
        return None, ""
    left = [set(drawn.lacks(n, text)) for n in own]
    return own[0], "".join(c for c in dict.fromkeys(text) if all(c in one for one in left))


def told():
    """The families at hand, for whoever writes a film: those with the characters Chinese is written with come first. The person's own are
    told with what they asked for, where the film is to have them."""
    from clipen.post import drawn
    from clipen.rendering import own_brand

    from .drawing import fonts

    drawn.fonts(fonts())
    theirs = own_brand.drawn_with()
    here = [n for n in sorted(drawn.FONTS) if n not in theirs]
    chinese = [n for n in here if not drawn.lacks(n, "你說嗎吧這還沒開飯灣臺灑戲憂鬱讓")]
    others = [n for n in ("Noto Sans TC", "Noto Serif TC", "LXGW WenKai TC", "Chocolate Classical Sans", "Cactus Classical Serif") if n not in chinese]
    return (
        f"這裡有 {'、'.join(chinese)}（中）；{'、'.join(n for n in here if n not in chinese)}。其他開源的 Google Fonts 直接寫準確的名字，會自動取得"
        + (f"，中文的例如 {'、'.join(others)}" if others else "")
    )
