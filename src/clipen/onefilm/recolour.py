"""What a person makes of the colours of a layer by hand: any colour its design draws with, whatever draws it, given another.

It stands in the layer's own tag, colours="#ff4d4d: #2b8a3e; #ffffff: #ffd34d", and is laid over the design once the layer is on its page:
its words, shapes, grounds, borders and shadows, and what its scripts put on a canvas. The design itself is not rewritten. A photo or
footage has the colours it has."""

from __future__ import annotations

import json
import re

from clipen.post.ways import Unclear

__all__ = ["TOLD", "checked", "over", "read", "written"]
MOST = 24
_COLOUR = re.compile(r"#[0-9a-f]{6}")
TOLD = "\0colours"  # What the page tells of them stands among what it says of the words under this name.

# "seen" is {a colour of the design: how much of the picture it covers, about}, for who asks.
_BEGIN = """
const map = %s, seen = {}, pen = document.createElement('canvas').getContext('2d');
const hex = (text) => { pen.fillStyle = '#010203'; pen.fillStyle = text; const s = pen.fillStyle; if (s[0] === '#') return [s, 1]; const n = s.match(/[\\d.]+/g).map(Number); return ['#' + n.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, '0')).join(''), n[3] ?? 1] };
const anew = (text, much = 0) => text.replace(/(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\\((?:[^()]|\\([^()]*\\))*\\)|#[0-9a-f]{3,8}\\b/gi, (one) => {
  const [own, a] = hex(one); if (a > .04 && much) seen[own] = (seen[own] ?? 0) + much * a;
  const to = map[own]; if (!to) return one;
  return a >= 1 ? to : `rgba(${parseInt(to.slice(1, 3), 16)}, ${parseInt(to.slice(3, 5), 16)}, ${parseInt(to.slice(5, 7), 16)}, ${a})` });
const named = (value) => typeof value === 'string' && !/^url/i.test(value) ? anew(hex(value)[1] >= 1 ? hex(value)[0] : value, 1000) : value;
// What a script draws on a canvas is drawn in the other colour at once.
const on = (canvas) => { const get = canvas.getContext; canvas.getContext = function (...how) { const c = get.apply(this, how); if (!c || c.clipenAnew || !('fillStyle' in c)) return c;
  c.clipenAnew = true; const own = Object.getPrototypeOf(c);
  for (const k of ['fillStyle', 'strokeStyle', 'shadowColor']) { const is = Object.getOwnPropertyDescriptor(own, k); Object.defineProperty(c, k, { configurable: true, get() { return is.get.call(c) }, set(v) { is.set.call(c, named(v)) } }) }
  for (const k of ['createLinearGradient', 'createRadialGradient', 'createConicGradient']) c[k] = (...at) => { const g = own[k].apply(c, at), add = g.addColorStop; g.addColorStop = (n, v) => add.call(g, n, named(v)); return g };
  return c } };
for (const canvas of layer.querySelectorAll('canvas')) on(canvas);
layer.clipenColours = { map, seen, anew };
"""
_END = """
const { map, seen, anew } = layer.clipenColours, any = Object.keys(map).length > 0, asked = %s;
const KEYS = ['color', '-webkit-text-fill-color', '-webkit-text-stroke-color', 'fill', 'stroke', 'stop-color', 'flood-color', 'lighting-color', 'background-color', 'background-image', 'border-top-color', 'border-right-color', 'border-bottom-color', 'border-left-color', 'outline-color', 'text-decoration-color', 'box-shadow', 'text-shadow', 'filter', 'border-image-source'];
const sheet = document.createElement('style'); let laid = [];
const words = (el) => [...el.childNodes].some((c) => c.nodeType === 3 && c.nodeValue.trim());
// How much of the picture a colour takes there, about: enough to tell which of them are worth showing.
const much = (el, s, k, value) => {
  const r = el.getBoundingClientRect(), all = r.width * r.height, edge = 2 * (r.width + r.height), drawn = Boolean(el.ownerSVGElement);
  if (s.visibility === 'hidden' || s.display === 'none') return 0;
  if (k === 'color' || k === '-webkit-text-fill-color') return words(el) && !drawn && (k === 'color') !== (s.webkitTextFillColor !== s.color) ? all * .3 : 0;
  if (k === 'fill') return drawn && /^(path|rect|circle|ellipse|polygon|polyline|text|tspan)$/i.test(el.tagName) ? all * .5 + 1 : 0;
  if (k === 'stroke') return drawn && /^(path|line|rect|circle|ellipse|polygon|polyline|text|tspan)$/i.test(el.tagName) ? (edge || 1) * (parseFloat(s.strokeWidth) || 0) * .5 : 0;
  if (k === 'stop-color') return el.tagName.toLowerCase() === 'stop' ? 2000 : 0;
  if (k === 'background-color' || k === 'background-image') return all;
  if (k.startsWith('border-')) return k.endsWith('-color') && s.getPropertyValue(k.replace('-color', '-style')) !== 'none' ? edge / 4 * (parseFloat(s.getPropertyValue(k.replace('-color', '-width'))) || 0) : 0;
  if (k === '-webkit-text-stroke-color') return parseFloat(s.webkitTextStrokeWidth) > 0 && words(el) ? all * .1 : 0;
  if (k === 'box-shadow' || k === 'text-shadow' || k === 'filter') return value === 'none' ? 0 : edge;
  return 0;
};
const lay = () => {
  for (const [el, k, value, how, mine] of laid) if (el.style.getPropertyValue(k) === mine) { if (value) el.style.setProperty(k, value, how); else el.style.removeProperty(k) }
  laid = []; sheet.textContent = ''; for (const k of Object.keys(seen)) if (asked) delete seen[k];
  const put = [], rules = [];
  [layer, ...layer.querySelectorAll('*')].forEach((el, n) => {
    if (/^(style|script|title|clip-footage|img|canvas)$/i.test(el.tagName)) return;
    const s = getComputedStyle(el);
    for (const k of KEYS) { if (el.style.getPropertyPriority(k) === 'important') continue; const was = s.getPropertyValue(k); if (!was || was === 'none') continue; const is = anew(was, asked ? much(el, s, k, was) : 0); if (is !== was) put.push([el, k, is]) }
    for (const side of ['::before', '::after']) { const s = getComputedStyle(el, side); if (s.content === 'none' || s.content === 'normal') continue; const set = [];
      for (const k of KEYS) { const was = s.getPropertyValue(k); if (!was || was === 'none') continue; const is = anew(was, asked && /^(background-|color)/.test(k) ? (parseFloat(s.width) || 9) * (parseFloat(s.height) || 9) : 0); if (is !== was) set.push(`${k}:${is}!important`) }
      if (set.length) { el.dataset.anew = n; rules.push(`#${CSS.escape(layer.id)} [data-anew="${n}"]${side}{${set.join(';')}}`) } }
  });
  for (const [el, k, is] of put) { const value = el.style.getPropertyValue(k), how = el.style.getPropertyPriority(k); el.style.setProperty(k, is, 'important'); laid.push([el, k, value, how, el.style.getPropertyValue(k)]) }
  if (rules.length) { sheet.textContent = rules.join('\\n'); if (!sheet.isConnected) layer.append(sheet) }
};
if (any || asked) { lay(); frame(lay) }
if (asked) layer.clipenTells = () => [['%s', Object.entries(seen).sort((a, b) => b[1] - a[1]).map(([own]) => own)]];
"""


def read(text, what="colours"):
    """{a colour of the design: the one in its place}"""
    found = {}
    for part in filter(str.strip, text.split(";")):
        own, colon, to = part.partition(":")
        if not colon:
            raise Unclear(f'{what}: "{part.strip()}" cannot be read. Write "#rrggbb: #rrggbb; ...", the one of the design first', "not_read")
        found[own.strip()] = to.strip()
    return checked(found, what)


def checked(said, what="colours"):
    if not isinstance(said, dict) or len(said) > MOST:
        raise Unclear(f'{what}: write "#rrggbb: #rrggbb; ...", at most {MOST}', "too_much")
    made = {}
    for own, to in said.items():
        own, to = (v.lower() if isinstance(v, str) else "" for v in (own, to))
        if not _COLOUR.fullmatch(own) or not _COLOUR.fullmatch(to):
            raise Unclear(f'{what}: write "#rrggbb: #rrggbb; ...", the one of the design first', "not_read")
        if own != to:
            made[own] = to
    return made


def written(said):
    return "; ".join(f"{own}: {to}" for own, to in said.items())


def over(layer_html, said, asked=False):
    """The HTML of a layer with its colours made anew. asked: its page tells which ones the design has, the largest first."""
    if not said and not asked:
        return layer_html
    # What moves by a rule of the page may change its colour as it goes, and a script may set it: it is looked at in every picture.
    return f"<script>{_BEGIN % json.dumps(said or {})}</script>{layer_html}<script>{_END % ('true' if asked else 'false', TOLD.replace(chr(0), chr(92) + '0'))}</script>"
