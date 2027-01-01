"""What a person changes by hand of the words of a layer: what they say, their typeface, size, colour and weight, and where one part
of it stands beside the others.

It stands in the layer's own tag, type="font: Noto Serif TC; size: 1.2; colour: #ffd34d; weight: 700 | 2 by: 40 -20; size: 1.1", and is
laid over whatever the design says once the layer is on its page: the design itself is not rewritten, so it can be taken off again.
After a | comes what holds for one part of the layer only (written.py, parts)."""

from __future__ import annotations

import functools
import json
import re
import struct
from pathlib import Path

from clipen.post.ways import Unclear

from . import written as words_of
from .written import fields, rewritten

__all__ = ["fields", "rewritten"]
KEYS = ("font", "size", "colour", "weight")
PART_KEYS = (*KEYS, "by")
SMALLEST, LARGEST = 0.1, 10.0
FARTHEST = 20_000
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_FONT = re.compile(r"[^;:\"'<>{}\\]{1,60}")

# Laid over every element that holds words, as they stand when the design is through with them, at every moment that is drawn:
# a script may have set them anew. What a layer has none of its own scripts for is done once.
_OVER = """
const all = %s, KEYS = ['font-family', 'color', '-webkit-text-fill-color', 'fill', 'font-weight', 'font-size', 'line-height'];
let laid = new Map();
const lay = () => {
  for (const [el, was] of laid) for (const [k, [value, how, mine]] of Object.entries(was)) if (el.style.getPropertyValue(k) === mine) { if (value) el.style.setProperty(k, value, how); else el.style.removeProperty(k) }
  laid = new Map();
  const some = [...layer.querySelectorAll('*'), layer].filter((el) => !/^(style|script|title|defs)$/i.test(el.tagName) && [...el.childNodes].some((c) => c.nodeType === 3 && c.nodeValue.trim()));
  const now = some.map((el) => { const s = getComputedStyle(el); return [parseFloat(s.fontSize), parseFloat(s.lineHeight)] });
  some.forEach((el, n) => {
    const own = all.parts?.[el.closest('[data-part]')?.dataset.part] ?? {}, wants = { ...all, ...own, size: (all.size ?? 1) * (own.size ?? 1) };
    const set = {}, was = {}, [size, line] = now[n];
    if (wants.font) set['font-family'] = `"${wants.font}", ${getComputedStyle(el).fontFamily}`;
    if (wants.colour) { set.color = wants.colour; set['-webkit-text-fill-color'] = wants.colour; if (el.namespaceURI.endsWith('svg')) set.fill = wants.colour }
    if (wants.weight) set['font-weight'] = String(wants.weight);
    if (wants.size !== 1 && size) { set['font-size'] = `${size * wants.size}px`; if (line) set['line-height'] = String(line / size) }
    for (const k of KEYS) if (k in set) { const value = el.style.getPropertyValue(k), how = el.style.getPropertyPriority(k); el.style.setProperty(k, set[k], 'important'); was[k] = [value, how, el.style.getPropertyValue(k)] }
    laid.set(el, was);
  });
};
// A part is put elsewhere by so many pixels of the picture, whatever it stands in is turned or drawn larger by.
const put = () => {
  for (const [part, { by }] of Object.entries(all.parts ?? {})) if (by) for (const el of layer.querySelectorAll(`[data-part="${part}"]`)) {
    el.style.removeProperty('translate');
    let m = new DOMMatrix();
    const drawn = el.ownerSVGElement && el.parentNode.getScreenCTM?.();
    if (drawn) m = new DOMMatrix([drawn.a, drawn.b, drawn.c, drawn.d, 0, 0]);
    else for (let e = el.parentElement; e && e !== layer; e = e.parentElement) { const t = getComputedStyle(e).transform; if (t !== 'none') { const n = new DOMMatrix(t); m = new DOMMatrix([n.a, n.b, n.c, n.d, 0, 0]).multiply(m) } }
    const { x, y } = Math.abs(m.a * m.d - m.b * m.c) > 0.02 ? m.inverse().transformPoint(new DOMPoint(...by)) : { x: by[0], y: by[1] };
    const s = getComputedStyle(el), [a = '0px', b = '0px'] = s.translate === 'none' ? [] : s.translate.split(' ');
    if (s.display === 'inline' && !drawn) el.style.setProperty('display', 'inline-block', 'important');
    el.style.setProperty('translate', `calc(${a} + ${x}px) calc(${b} + ${y}px)`, 'important');
  }
};
lay(); put();
"""


def read(text, what="type"):
    """{"font", "size", "colour", "weight", "parts": {"2": {"by": [right, down], ...}}}, as far as they are said."""
    whole, *rest = text.split("|")
    found, parts = _read(whole, KEYS, what), {}
    for one in rest:
        number, _, more = one.strip().partition(" ")
        if not number.isdigit():
            raise Unclear(f'{what}: "{one.strip()}" does not begin with the number of a part', "not_read")
        said = _read(more, PART_KEYS, what)
        if "by" in said:
            said["by"] = said["by"].split()
        parts[number] = said
    return checked({**found, **({"parts": parts} if parts else {})}, what)


def _read(text, keys, what):
    found = {}
    for part in filter(str.strip, text.split(";")):
        key, colon, value = part.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not colon or key not in keys:
            raise Unclear(f'{what}: "{part.strip()}" cannot be read. Write {"; ".join(f"{k}: ..." for k in KEYS)}', "not_read")
        found[key] = value
    return found


def checked(said, what="type", part=False):
    made = {}
    for key, value in said.items():
        if key == "font":
            if not isinstance(value, str) or not _FONT.fullmatch(value.strip()):
                raise Unclear(f"{what} font: the name of one typeface", "not_read")
            made[key] = value.strip()
        elif key == "colour":
            if not isinstance(value, str) or not _COLOUR.fullmatch(value):
                raise Unclear(f"{what} colour: write #rrggbb", "not_read")
            made[key] = value.lower()
        elif key in ("size", "weight"):
            low, high = (SMALLEST, LARGEST) if key == "size" else (1, 1000)
            if not low <= (number := _number(value)) <= high:
                raise Unclear(f"{what} {key}: {low:g} to {high:g}", "too_much")
            made[key] = round(number, 4) if key == "size" else round(number)
        elif key == "by" and part:
            if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(abs(_number(v)) <= FARTHEST for v in value):
                raise Unclear(f"{what} by: so many pixels to the right and down", "not_read")
            if any(by := [round(_number(v), 1) for v in value]):
                made[key] = by
        elif key == "parts" and not part:
            if not isinstance(value, dict) or any(not str(n).isdigit() or not isinstance(v, dict) for n, v in value.items()):
                raise Unclear(f"{what}: parts are told by their numbers", "not_read")
            if parts := {str(int(n)): one for n, v in sorted(value.items(), key=lambda p: int(p[0])) if (one := checked(v, f"{what} | {n}", True))}:
                made[key] = parts
        else:
            raise Unclear(f"{what} does not know {key}. It takes: {', '.join(KEYS)}", "not_known")
    return made


def _number(value):
    try:
        return float(value) if not isinstance(value, bool) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def written(said):
    put = lambda v: " ".join(f"{n:g}" for n in v) if isinstance(v, list) else f"{v:g}" if isinstance(v, (int, float)) else v
    line = lambda some: "; ".join(f"{k}: {put(some[k])}" for k in PART_KEYS if k in some)
    return " | ".join([line({k: v for k, v in said.items() if k != "parts"}), *(f"{n} {line(v)}" for n, v in (said.get("parts") or {}).items())]).strip()


def over(layer_html, said, only=None):
    """The HTML of a layer with this laid over its words. only, for a person who takes it apart (placing.py): the number of the one part
    that is to be seen, 0 for what is no part of it, -1 for all of it."""
    if only is not None:
        shown = f"[data-only='{only}'] [data-part='{only}'],[data-only='{only}'] [data-part='{only}'] *{{visibility:visible!important}}"
        hidden = f"[data-only='{only}'] *{{visibility:hidden!important}}" if only else "[data-only='0'] [data-part],[data-only='0'] [data-part] *{visibility:hidden!important}"
        more = f"<style>{hidden}{shown if only else ''}</style><script>layer.dataset.only='{only}'</script>" if only >= 0 else ""
        return _laid(words_of.marked(layer_html), said) + more
    if not said:
        return layer_html
    return _laid(words_of.marked(layer_html) if said.get("parts") else layer_html, said)


def _laid(layer_html, said):
    if not said:
        return layer_html
    parts = said.get("parts") or {}
    # What moves by a rule of the page moves on under it; what a script sets is set anew.
    again = "frame(lay);" if re.search(r"<script\b", layer_html, re.I) else ""
    again += "frame(put);" if any("by" in one for one in parts.values()) else ""
    return f"{layer_html}<script>{_OVER % json.dumps(said)}{again}</script>"


@functools.lru_cache(maxsize=128)
def weights(path):
    """(lightest, heaviest) of a typeface with more than one weight in its file, otherwise None."""
    data = Path(path).read_bytes()
    if data[:4] == b"wOF2":
        return None
    count = struct.unpack(">H", data[4:6])[0]
    for n in range(count):
        tag, _, offset, _ = struct.unpack(">4sLLL", data[12 + 16 * n : 28 + 16 * n])
        if tag == b"fvar":
            axes, _, number, size = struct.unpack(">HHHH", data[offset + 4 : offset + 12])
            for k in range(number):
                at = offset + axes + k * size
                if data[at : at + 4] == b"wght":
                    least, _, most = struct.unpack(">lll", data[at + 4 : at + 16])
                    return round(least / 65536), round(most / 65536)
    return None
