"""The words of a layer as a person reads them, and what a layer consists of, read from its HTML.

Words that come in letter by letter stand in it as so many tags of one letter each. They are one text: written anew, every letter gets
the tag its place has, and one more letter than there was the tag that would have followed."""

from __future__ import annotations

import functools
import html
import re
from collections import Counter

MOST = 8  # Fields shown to a person; parts told apart.
LONGEST = 200
_TOKEN = re.compile(
    r"""<!--.*?-->|<(script|style|title|defs|clippath|mask|filter)\b(?:"[^"]*"|'[^']*'|[^>"'])*?(?:/>|>.*?</\1\s*>)|<(/?)([a-zA-Z][\w:-]*)((?:"[^"]*"|'[^']*'|[^>"'])*)>""",
    re.I | re.S,
)
_VOID = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_SHAPES = {
    "path",
    "line",
    "rect",
    "circle",
    "ellipse",
    "polygon",
    "polyline",
    "image",
    "use",
    "img",
    "canvas",
    "footage",
    "clip-footage",
    "video",
    "picture",
}
_INLINE = {"span", "i", "b", "em", "strong", "a", "u", "s", "small", "tspan", "mark"}
_BLOCKS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "text"}
_CJK = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\U00020000-\U0003ffff]")
_GRAPHEME = re.compile(
    "(?:[\U0001f1e6-\U0001f1ff]{2}|.(?:[\u0300-\u036f\u20d0-\u20f0\ufe00-\ufe0f\U0001f3fb-\U0001f3ff\U000e0100-\U000e01ef]|\u200d.)*)",
    re.S,
)
_NUMBER = re.compile(r"(?<![\w#.\-])-?(?:\d+\.?\d*|\.\d+)")
_ATTRIBUTE = re.compile(r"""([\w:-]+\s*=\s*)("[^"]*"|'[^']*')""")
# Comments, regular expressions of no use here, and what is said in quotes.
_SCRIPT = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`""", re.S)


class _Text:
    __slots__ = ("a", "b", "s", "e", "says")

    def __init__(self, source, s, e):
        self.s, self.e = s, e
        raw = source[s:e]
        # What surrounds the words stays where it is: a space that keeps two words apart too.
        lead = re.match(r"(?:\s|&nbsp;|&#160;|&#xa0;)*", raw, re.I).end()
        trail = re.search(r"(?:\s|&nbsp;|&#160;|&#xa0;)*$", raw[lead:], re.I)
        self.a, self.b = s + lead, s + lead + trail.start()
        self.says = _plain(source[self.a : self.b])


class _Element:
    __slots__ = ("tag", "attributes", "s", "o", "c", "e", "kids")

    def __init__(self, tag, attributes, s, o):
        self.tag, self.attributes, self.s, self.o, self.c, self.e, self.kids = tag, attributes, s, o, o, o, []

    def of(self, name):
        found = re.search(rf"""(?<![\w-]){name}\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)""", self.attributes, re.I)
        return found[1].strip("\"'") if found else ""


def _plain(text):
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


@functools.lru_cache(maxsize=256)
def _tree(source):
    """(the elements and texts of a layer as a tree, [(from, to)] of what its scripts say)"""
    root, scripts, at = _Element("", "", 0, 0), [], 0
    open_ones = [root]

    def text(a, b):
        if b > a:
            open_ones[-1].kids.append(_Text(source, a, b))

    for m in _TOKEN.finditer(source):
        text(at, m.start())
        at = m.end()
        if m[1]:
            if m[1].lower() == "script" and (inner := re.match(r"""<script(?:"[^"]*"|'[^']*'|[^>"'])*>""", m[0], re.I)):
                scripts.append((m.start() + inner.end(), m.start() + m[0].lower().rfind("</script")))
            continue
        if not m[3]:
            continue
        tag = m[3].lower()
        if m[2]:
            if any(one.tag == tag for one in open_ones[1:]):
                while True:
                    one = open_ones.pop()
                    one.c, one.e = m.start(), m.end() if one.tag == tag else m.start()
                    if one.tag == tag:
                        break
            continue
        one = _Element(tag, m[4], m.start(), m.end())
        one.c = one.e = m.end()
        open_ones[-1].kids.append(one)
        drawn = any(o.tag == "svg" for o in open_ones) or tag in ("svg", "footage")
        if tag not in _VOID and not (m[4].rstrip().endswith("/") and drawn):
            open_ones.append(one)
    text(at, len(source))
    for one in open_ones:
        one.c = one.e = len(source)
    return root, scripts


class _Leaf:
    """Words that stand together."""

    def __init__(self, source, text):
        self.source, self.a, self.b, self.says, self.at = source, text.a, text.b, text.says, text.a
        self.s, self.e = text.a, text.b

    def anew(self, words):
        return [(self.a, self.b, html.escape(words, quote=False))]


class _Row:
    """Tags beside each other with a letter, or a word, in each."""

    def __init__(self, source, pieces, by_letter, gaps):
        self.source, self.pieces, self.by_letter = (
            source,
            pieces,
            by_letter,
        )  # [(element, what it says or None for a space)]
        self.s, self.e = pieces[0][0].s, pieces[-1][0].e
        self.at = self.s
        # Between letters a break of the line in the HTML says nothing, unless only some of them have one.
        self.apart = by_letter and any(gaps) and not all(gaps)
        self.blank = any(field is None for _, field in pieces)
        said = []
        for n, (_, field) in enumerate(pieces):
            if n and (self.apart and gaps[n - 1] or not by_letter):
                said.append(" ")
            said.append(field.says if field else " ")
        self.says = re.sub(r"\s+", " ", "".join(said)).strip()

    def anew(self, words):
        units = (
            [u if u.strip() else None for u in _GRAPHEME.findall(re.sub(r"\s+", " ", words.strip()))]
            if self.by_letter
            else words.split()
        )
        made, n = [], 0
        for unit in units:
            if unit is None and self.apart and not self.blank:
                made.append(" ")
                continue
            made.append(self._piece(n, "\u00a0" if unit is None else unit))
            n += 1
        return [(self.s, self.e, ("" if self.by_letter else " " if any(self._gaps()) else "").join(made))]

    def _gaps(self):
        return [self.source[a[0].e : b[0].s].isspace() for a, b in zip(self.pieces, self.pieces[1:])]

    def _parts(self, n):
        """What stands before and after the words of a piece."""
        element, field = self.pieces[n]
        return self.source[element.s : field.s], self.source[field.e : element.e]

    def _piece(self, n, unit):
        there = [k for k, (_, field) in enumerate(self.pieces) if field]
        if n < len(self.pieces) and (self.pieces[n][1] or unit == "\u00a0"):
            element, field = self.pieces[n]
            if field is None:
                return self.source[element.s : element.e]
            if unit == field.says:
                return self.source[element.s : element.e]
            before, after = self._parts(n)
        else:
            # The way most of them are made, with its numbers gone on with: when it comes in, where it stands.
            shape = lambda k: tuple(_NUMBER.sub("\0", part) for part in self._parts(k))
            usual = Counter(map(shape, there)).most_common(1)[0][0]
            like = [k for k in there if shape(k) == usual]
            n, field = n if n >= len(self.pieces) else n, self.pieces[like[-1]][1]
            before, after = (self._gone_on(like, part, n) for part in (0, 1))
        inner = html.escape(unit, quote=False).replace("\u00a0", "&nbsp;")
        if isinstance(field, _Row) and unit != "\u00a0":
            inner = field.anew(unit)[0][2]
        return _said_again(before, field.says, unit) + inner + after

    def _gone_on(self, like, part, n):
        text = self._parts(like[-1])[part]
        rows = [[float(v) for v in _NUMBER.findall(self._parts(k)[part])] for k in like]
        slots = iter(zip(*rows))
        return _NUMBER.sub(lambda m: f"{_next(like, next(slots), n):.6g}", text)


def _next(at, values, n):
    if len(set(values)) == 1:
        return values[0]
    steps = [(b - a) / (q - p) for a, b, p, q in zip(values, values[1:], at, at[1:])]
    if min(steps) >= 0 or max(steps) <= 0:
        return round(values[-1] + (values[-1] - values[0]) / (at[-1] - at[0]) * (n - at[-1]), 5)
    return values[n % len(values)]


def _said_again(tags, was, now):
    """Tags in which something else says the words once more, as for a shadow or a glow."""
    return _ATTRIBUTE.sub(
        lambda m: f"{m[1]}{m[2][0]}{html.escape(now)}{m[2][0]}" if _plain(m[2][1:-1]) == was and was else m[0], tags
    )


class _Script:
    """Words, or letters one after another, in the quotes of a script."""

    def __init__(self, source, found, says):
        self.source, self.found, self.says = source, found, says
        self.s, self.e = found[0][0], found[-1][1]
        self.at = self.s

    def anew(self, words):
        quote = self.source[self.s]
        put = (
            lambda text: quote
            + text.replace("\\", "\\\\")
            .replace(quote, "\\" + quote)
            .replace("${", "\\${")
            .replace("<", "\\x3c")
            .replace("\n", "\\n")
            + quote
        )
        return [(self.s, self.e, put(words) if len(self.found) == 1 else ",".join(map(put, _GRAPHEME.findall(words))))]


def _whole(source, element):
    """The one text that is all an element shows, or None."""
    if element.tag in _SHAPES:
        return None
    found = [one for one in _fields_of(source, element)]
    if len(found) != 1 or _shapes(element):
        return None
    return found[0]


def _shapes(element):
    return element.tag in _SHAPES or any(isinstance(k, _Element) and _shapes(k) for k in element.kids)


def _empty(source, element):
    return (
        not _shapes(element)
        and element.tag not in _VOID
        and not _plain(re.sub(r"<[^>]*>", "", source[element.o : element.c]))
    )


def _fields_of(source, element):
    """The texts in an element, in their order."""
    found, row, gaps, gap = [], [], [], False

    def close():
        nonlocal row, gaps
        while row and row[-1][1] is None:
            row.pop()
            gaps = gaps[: max(0, len(row) - 1)]
        while row and row[0][1] is None:
            row.pop(0)
            gaps = gaps[1:]
        found.extend(_rowed(source, row, gaps))
        row, gaps = [], []

    for kid in element.kids:
        if isinstance(kid, _Text):
            if kid.says:
                close()
                found.append(_Leaf(source, kid))
            elif row:
                gap = True
            continue
        blank = _empty(source, kid) and kid.tag in _INLINE
        whole = None if blank else _whole(source, kid)
        if whole is None and not blank or row and row[0][0].tag != kid.tag:
            close()
        if whole is None and not blank:
            found += _fields_of(source, kid)
        else:
            if row:
                gaps.append(gap)
            row.append((kid, whole))
        gap = False
    close()
    return found


def _rowed(source, row, gaps):
    full = [(one, field) for one, field in row if field]
    if len(full) > 1:
        letters = [len(_GRAPHEME.findall(field.says)) for _, field in full]
        # A comma may stand with the letter before it.
        if (
            max(letters) <= 2
            and sum(n == 1 for n in letters) >= 0.7 * len(letters)
            and any(re.match(r"\w", f.says) for _, f in full)
        ):
            return [_Row(source, row, True, gaps)]
        words = all(" " not in field.says and not _CJK.search(field.says) for _, field in full)
        if words and full[0][0].tag in _INLINE and len({one.of("class") for one, _ in full}) == 1:
            return [_Row(source, full, False, [])]
    return [field for _, field in full]


def _of_scripts(source, scripts, seen):
    found = []
    for a, b in scripts:
        singles = []

        def close():
            if len(singles) > 1:
                found.append(_Script(source, [(s, e) for s, e, _ in singles], "".join(t for *_, t in singles)))
            singles.clear()

        for m in _SCRIPT.finditer(source, a, b):
            if m[0][0] == "/":
                continue
            inner = re.sub(r"\\(['\"`\\])", r"\1", m[0][1:-1])
            text = _plain(inner)
            told = (
                bool(_CJK.search(text))
                or seen is not None
                and len(text) > 1
                and re.search(r"[^\W\d_]", text)
                and "".join(text.split()) in seen
            )
            if len(_GRAPHEME.findall(inner)) == 1 and (told or inner.isalnum() or singles):
                if singles and source[singles[-1][1] : m.start()].strip() != ",":
                    close()
                singles.append((m.start(), m.end(), inner))
                continue
            close()
            if told and not re.search(r"[<>{}\\;]|\$\{", inner) and len(text) > 1:
                found.append(_Script(source, [(m.start(), m.end())], text))
        close()
        # Letters that nobody would take for a text: arguments of something else.
        found = [
            one
            for one in found
            if len(one.found) == 1 or _CJK.search(one.says) or seen is not None and one.says in seen
        ]
    return found


def _all(source, seen=None):
    root, scripts = _tree(source)
    return sorted([*_fields_of(source, root), *_of_scripts(source, scripts, seen)], key=lambda one: one.at)


def texts(source, seen=None):
    """What it has to read, each text once, in the order it stands there. seen: all the letters its page showed, for words that only a script puts there."""
    return list(dict.fromkeys(one.says for one in _all(source, seen) if one.says))


def fields(source, seen=None):
    """What a person can write anew, or None. Letters that could not be put together again to a text are left out."""
    found = [text for text in texts(source, seen) if len(text) <= LONGEST]
    single = [text for text in found if len(_GRAPHEME.findall(text)) == 1]
    if len(single) > 1 and len(single) * 2 >= len(found):
        found = [text for text in found if text not in single]
    return found[:MOST] or None


def rewritten(source, words):
    """words: {what it says: what it is to say}."""
    put = {}
    for one in _all(source, "".join("".join(words).split())):
        if one.says in words and words[one.says] != one.says:
            for s, e, new in one.anew(words[one.says]):
                put[s, e] = new
    kept, at = [], 0
    for (s, e), new in sorted(put.items()):
        if s < at:
            continue
        kept += [_repeats(source[at:s], words), new]
        at = e
    return "".join([*kept, _repeats(source[at:], words)]) if put else source


def _repeats(source, words):
    """What says a text once more in its tag."""
    return re.sub(
        r"""<[a-zA-Z](?:"[^"]*"|'[^']*'|[^>"'])*>""",
        lambda m: functools.reduce(lambda tag, w: _said_again(tag, w, words[w]) if len(w) > 1 else tag, words, m[0]),
        source,
    )


def _parts_in(source, element):
    """[(words | graphic, [elements])] of an element that is not a part itself."""
    if any(isinstance(k, _Text) and k.says for k in element.kids):
        return None
    kids = [k for k in element.kids if isinstance(k, _Element) and k.tag not in _VOID - {"img"}]
    found, drawn = [], []
    for kid in kids:
        if _whole(source, kid) is not None:
            found.append(("words", [kid]))
        elif not _fields_of(source, kid):
            if not drawn:
                found.append(("graphic", drawn))
            drawn.append(kid)
        elif not _shapes(kid) and (kid.tag in _BLOCKS or _alike(kid)):
            found.append(("words", [kid]))
        elif (inner := _parts_in(source, kid)) is None:
            found.append(("words", [kid]))
        else:
            found += inner
    return found


def _alike(element):
    """Lines of one text: tags of one kind, none of them put at a place of its own."""
    kids = [k for k in element.kids if isinstance(k, _Element) and k.tag != "br"]
    return len({(k.tag, k.of("class")) for k in kids}) == 1 and not any(
        re.search(r"(?<![\w-])(left|right|top|bottom|x|y)\s*[:=]", k.attributes) for k in kids
    )


@functools.lru_cache(maxsize=256)
def parts(source):
    """[(words | graphic, [where a tag of it ends its name])] of a layer with more than one thing in it, each of which can be put
    elsewhere by itself; () where it is one thing, or where its words are only made by a script."""
    root, scripts = _tree(source)
    if any(isinstance(k, _Text) and k.says for k in root.kids) or not _fields_of(source, root):
        return ()
    found = _parts_in(source, root) or []
    if len(found) == 1 and len(found[0][1]) == 1:
        # Everything stands in one tag that holds a text of several lines or the like.
        return ()
    # Letters or words of one text are not things of their own.
    rows = [(one.s, one.e) for one in _fields_of(source, root) if isinstance(one, _Row)]
    if any(
        a <= el.s and el.e <= b and not (a == el.s and b == el.e) for _, els in found for el in els for a, b in rows
    ):
        return ()
    if len(found) > MOST:
        found = [
            (kind, some)
            for kind in ("words", "graphic")
            if (some := [el for k, els in found if k == kind for el in els])
        ]
    return tuple((kind, tuple(el.s + 1 + len(el.tag) for el in els)) for kind, els in found) if len(found) > 1 else ()


def texts_of(source, n):
    """The texts a person can write anew in the part of that number."""
    ats, known = parts(source)[n - 1][1], fields(source) or ()
    root, _ = _tree(source)
    spans = []

    def walk(element):
        for kid in element.kids:
            if isinstance(kid, _Element):
                if kid.s + 1 + len(kid.tag) in ats:
                    spans.append((kid.s, kid.e))
                else:
                    walk(kid)

    walk(root)
    return list(
        dict.fromkeys(one.says for one in _all(source) if one.says in known and any(a <= one.at < b for a, b in spans))
    )


def marked(source):
    """The layer with every part's tags numbered: data-part."""
    for at, n in sorted(((at, n) for n, (_, ats) in enumerate(parts(source), 1) for at in ats), reverse=True):
        source = f'{source[:at]} data-part="{n}"{source[at:]}'
    return source


# What of a style can make a box with nothing in it be seen, and what hides all that is in one.
_PAINTS = re.compile(r"background|border|outline|shadow|content|filter|mask|list-style|animation|image|var\(", re.I)
_HIDES = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*(?:0+(?:\.0*)?|\.0+)%?)\s*(?:!important\s*)?(?:;|$)", re.I)
_NONE = re.compile(r"(?:0+(?:\.0*)?|\.0+)(?:px|%)?")
# Boxes that are there for what is in them. Whatever else there is may show something by itself.
_EMPTY = _INLINE | _BLOCKS | {"div", "section", "article", "main", "header", "footer", "figure", "ul", "ol", "li", "br", "wbr", "svg", "g"}
_HIDDEN = re.compile(r"(?<![\w-])hidden(?![\w-])", re.I)


def blank(source, style="", script=""):
    """Whether nothing of a layer can be seen at any moment, as far as reading it tells: there is nothing in it, or all of it is hidden
    and nothing speaks of it that could show it. style, script: the film's own. False where it cannot be known without drawing it."""
    root, scripts = _tree(source)
    if any(_SCRIPT.sub(lambda m: "" if m[0][:2] in ("//", "/*") else m[0], source[a:b]).strip() for a, b in scripts):
        return False
    looks = style + "".join(re.findall(r"<style\b.*?</style\s*>", source, re.I | re.S))
    if "*" in re.sub(r"/\*.*?\*/", "", looks, flags=re.S) or "clipen-layer" in looks:
        return False

    def spoken_of(one):
        """Whether a style or a script may make something of it."""
        names = [n for n in (*one.of("class").split(), one.of("id")) if n]
        return any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", looks + script) for n in names) or bool(
            re.search(rf"(?<![\w.#-]){one.tag}(?![\w-])[^{{}}]*\{{[^}}]*({_PAINTS.pattern})", looks, re.I)
        )

    def unseen(one):
        if spoken_of(one):
            return False
        said = one.of("style")
        hidden = _HIDES.search(said) or _HIDDEN.search(re.sub(r"""\"[^\"]*\"|'[^']*'""", "", one.attributes)) or _NONE.fullmatch(one.of("opacity"))
        if hidden:
            return not _acts(one) and not _named(one, looks + script)
        return one.tag in _EMPTY and not _PAINTS.search(said) and all(unseen(kid) if isinstance(kid, _Element) else not kid.says for kid in one.kids)

    return all(unseen(kid) if isinstance(kid, _Element) else not kid.says for kid in root.kids)


def _acts(one):
    """Whether it, or something in it, changes by itself, or is seen though what it lies in is not."""
    return isinstance(one, _Element) and (
        one.tag in ("animate", "set", "animatetransform", "animatemotion") or bool(re.search(r"animation|transition|visibility\s*:\s*visible|var\(", one.of("style"), re.I)) or any(map(_acts, one.kids))
    )


def _named(one, looks):
    """Whether what lies in it is spoken of: a script may take it out of what hides it."""
    return isinstance(one, _Element) and (
        any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", looks) for n in (*one.of("class").split(), one.of("id")) if n) or any(_named(kid, looks) for kid in one.kids)
    )
