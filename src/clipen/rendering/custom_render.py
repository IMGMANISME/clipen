"""Draw frames of an Agent-designed web page in a sealed headless Chrome.

Runs as its own process (``python -m clipen.rendering.custom_render``) so a page
that hangs or crashes can be killed without touching Clipen. It reads one JSON
job on stdin and writes one transparent PNG per requested frame. The page gets
no network: every request is refused except Clipen's own bundled fonts, served
from ``https://clipen.local/fonts/``, and the film's stills it was given, from
``https://clipen.local/stills/``. Time is Clipen's to set, so the same frame
always draws the same picture.
"""

import json
import os
import sys
from importlib.resources import files
from pathlib import Path

FONT_ORIGIN = "https://clipen.local/fonts/"
# Freeze frames of the film a page may show as pictures: https://clipen.local/stills/<key>.jpg, or .png for a cutout
STILL_ORIGIN = "https://clipen.local/stills/"
FONTS = {
    entry["file"]
    for entry in json.loads(
        files("clipen.rendering").joinpath("fonts", "manifest.json").read_text(encoding="utf-8")
    ).values()
}

# Runs before the page's own scripts: a fixed clock and random sequence.
_PRELUDE = """
(() => {
  let seed = 1, now = 0;
  Math.random = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  performance.now = () => now;
  const epoch = 1767225600000;
  Date.now = () => epoch + now;
  window.__clipenTime = (ms) => { now = ms; };
  window.clipen = Object.freeze(__INFO__);
  // A person's changes to the words and colours the page marked as editable. Words are set as the
  // parser adds each marked element, before the page's own scripts read them; colours win over :root.
  const edits = __EDITS__;
  const texts = edits.texts || {}, colors = edits.colors || {};
  const word = (node) => {
    if (node.nodeType !== 1) return;
    const apply = (el) => { const key = el.getAttribute('data-clipen-text'); if (key in texts && !el.__clipenSet) { el.textContent = texts[key]; el.__clipenSet = true; } };
    if (node.hasAttribute && node.hasAttribute('data-clipen-text')) apply(node);
    node.querySelectorAll && node.querySelectorAll('[data-clipen-text]').forEach(apply);
  };
  // A caption design gets the caption's words (emphasis already marked as <em>) and how it is delivered.
  const caption = edits.caption;
  const fill = (node) => {
    if (!caption || node.nodeType !== 1) return;
    const apply = (el) => { if (!el.__clipenSet) { el.innerHTML = caption.html; el.__clipenSet = true; } };
    if (node.hasAttribute && node.hasAttribute('data-clipen-caption')) apply(node);
    node.querySelectorAll && node.querySelectorAll('[data-clipen-caption]').forEach(apply);
  };
  if (Object.keys(texts).length || caption) {
    new MutationObserver((records) => records.forEach((r) => r.addedNodes.forEach((n) => { word(n); fill(n); }))).observe(document, { childList: true, subtree: true });
  }
  // A run of Chinese or Japanese text is drawn in one face: when the first face a page asks for cannot
  // draw every character that text shows, all of it moves to the first face in its list that can, instead
  // of the browser swapping single characters (藍瓶咖啡 with 啡 in another face). Faces that draw none of
  // them, such as a Latin display face, stay first for the Latin letters. Fonts the Mac has draw them all.
  const { missing = {}, fallbacks = {} } = __FACES__;
  const cjk = /[\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f]/g;
  const seen = new Map();
  const generic = /^(serif|sans-serif|monospace|cursive|fantasy|system-ui|ui-[a-z-]+)$/;
  window.__clipenOneFace = () => {
    if (!Object.keys(missing).length || !document.body) return;
    const groups = new Map();
    document.querySelectorAll('body *').forEach((el) => {
      const own = Array.from(el.childNodes).filter((n) => n.nodeType === 3).map((n) => n.textContent).join('');
      const chars = own.match(cjk);
      if (!chars) return;
      if (el.__clipenStack === undefined) el.__clipenStack = getComputedStyle(el).fontFamily;
      if (!groups.has(el.__clipenStack)) groups.set(el.__clipenStack, []);
      groups.get(el.__clipenStack).push(el);
      // What a stack has shown so far stays counted, so text written over time keeps one face.
      if (!seen.has(el.__clipenStack)) seen.set(el.__clipenStack, new Set());
      chars.forEach((c) => seen.get(el.__clipenStack).add(c));
    });
    groups.forEach((els, stack) => {
      const chars = seen.get(stack);
      // Each carried face is followed by faces of its own feel before the page's next choice.
      const named = stack.split(',').map((f) => f.trim().replace(/^["']|["']$/g, ''));
      const chain = [...new Set(named.flatMap((face) => [face, ...(fallbacks[face] || [])]))];
      const lacks = (face) => [...chars].filter((c) => (missing[face] || '').includes(c)).length;
      const index = chain.findIndex((face) => !lacks(face));
      if (index <= 0) return;
      const kept = chain.slice(0, index).filter((face) => lacks(face) === chars.size);
      const value = [...kept, ...chain.slice(index)].map((face) => generic.test(face) ? face : JSON.stringify(face)).join(', ');
      els.forEach((el) => el.style.setProperty('font-family', value, 'important'));
    });
  };
  // A person's move of a design that shows pieces of the film (a still or a cutout): only the design's own
  // text and shapes move, and the film's pieces stay where they are in the picture beneath, so a cutout
  // building never shows up twice. Every largest part of the page that holds no piece of film moves.
  // The live page gets the move with each frame it is asked for (window.__clipenShiftBy), as it is dragged.
  let shifted = false;
  window.__clipenShift = () => {
    const [dx, dy] = window.__clipenShiftBy || window.clipen.shift || [0, 0];
    if ((!dx && !dy && !shifted) || !document.body) return;
    shifted = true;
    const origin = window.clipen.stillOrigin;
    const film = (el) => el.hasAttribute('data-clipen-follow') || (el.tagName === 'IMG' && (el.currentSrc || el.getAttribute('src') || '').startsWith(origin))
      || (getComputedStyle(el).backgroundImage || '').includes(origin);
    const holds = new Set();
    document.body.querySelectorAll('*').forEach((el) => {
      if (!film(el)) return;
      for (let up = el; up && up !== document.body; up = up.parentElement) holds.add(up);
    });
    const place = (parent) => Array.from(parent.children).forEach((el) => {
      if (!holds.has(el)) el.style.setProperty('translate', `${dx}px ${dy}px`);
      else if (!film(el)) place(el);
    });
    place(document.body);
  };
  // Followed objects without frame-by-frame code: an <img data-clipen-follow="key"> shows the object as
  // it is in this frame (laid over the page's text, the text is behind it), and an element with
  // data-clipen-pin="key" is placed on it each frame at data-clipen-anchor (center, top, bottom, left,
  // right or a pair such as top-left), its position smoothed over neighbouring frames so it does not
  // shake. A pinned element also gets --follow-x/y/w/h in pixels. Both hide while the object is not there.
  const box = (f, n) => {
    const near = [];
    for (let k = n - 2; k <= n + 2; k++) if (k >= 0 && k < f.count && f.bboxes[k]) near.push(f.bboxes[k]);
    if (!f.bboxes[n] || !near.length) return null;
    return [0, 1, 2, 3].map((i) => near.reduce((sum, b) => sum + b[i], 0) / near.length);
  };
  window.__clipenFollow = async (frame) => {
    const follow = (window.clipen && window.clipen.follow) || {};
    const loading = [];
    document.querySelectorAll('img[data-clipen-follow]').forEach((img) => {
      const key = img.getAttribute('data-clipen-follow'), f = follow[key], n = f ? frame - f.first : -1;
      // The person's browser editing the page live has no stills to show.
      const origin = window.clipen.stillOrigin;
      if (!origin || !f || n < 0 || n >= f.count || !f.bboxes[n]) { img.style.visibility = 'hidden'; return; }
      const url = origin + key + '/' + n + '.png';
      img.style.visibility = 'visible';
      if (img.getAttribute('src') !== url) { img.src = url; loading.push(img.decode().catch(() => {})); }
    });
    document.querySelectorAll('[data-clipen-pin]').forEach((el) => {
      const f = follow[el.getAttribute('data-clipen-pin')], n = f ? frame - f.first : -1;
      const b = f && n >= 0 && n < f.count ? box(f, n) : null;
      if (!b) { el.style.visibility = 'hidden'; return; }
      const w = innerWidth, h = innerHeight, anchor = el.getAttribute('data-clipen-anchor') || 'center';
      const x = anchor.includes('left') ? b[0] * w : anchor.includes('right') ? b[2] * w : (b[0] + b[2]) / 2 * w;
      const y = anchor.includes('top') ? b[1] * h : anchor.includes('bottom') ? b[3] * h : (b[1] + b[3]) / 2 * h;
      el.style.visibility = 'visible';
      if (getComputedStyle(el).position === 'static') el.style.position = 'absolute';
      el.style.left = x + 'px';
      el.style.top = y + 'px';
      [['x', x], ['y', y], ['w', (b[2] - b[0]) * w], ['h', (b[3] - b[1]) * h]].forEach(([k, v]) => el.style.setProperty('--follow-' + k, v + 'px'));
    });
    await Promise.all(loading);
  };
  // Held places: a layer drawn over one frame of a shot stays on what it was drawn over. window.clipen.hold[key]
  // has, for each frame, how the held place moved since the frame it was marked in (fractions of the picture).
  // data-clipen-on="key": a full-picture layer, drawn as if over the marked frame, moves with the place.
  // data-clipen-face="key": a flat sheet, drawn as if seen straight on, is laid into the four marked corners.
  // data-clipen-behind="key": whatever stands in front of the held surface, or a followed object, hides it.
  const times = (a, b) => [0, 1, 2].map((r) => [0, 1, 2].map((c) => a[r][0] * b[0][c] + a[r][1] * b[1][c] + a[r][2] * b[2][c]));
  const css = (m) => 'matrix3d(' + [m[0][0], m[1][0], 0, m[2][0], m[0][1], m[1][1], 0, m[2][1], 0, 0, 1, 0, m[0][2], m[1][2], 0, m[2][2]].map((v) => v.toFixed(9)).join(',') + ')';
  // The movement that lays the unit square on four corners (top left, top right, bottom right, bottom left).
  const laid = ([a, b, c, d]) => {
    const dx1 = b[0] - c[0], dx2 = d[0] - c[0], sx = a[0] - b[0] + c[0] - d[0];
    const dy1 = b[1] - c[1], dy2 = d[1] - c[1], sy = a[1] - b[1] + c[1] - d[1];
    const k = dx1 * dy2 - dx2 * dy1, g = (sx * dy2 - dx2 * sy) / k, h = (dx1 * sy - sx * dy1) / k;
    return [[b[0] - a[0] + g * b[0], d[0] - a[0] + h * d[0], a[0]], [b[1] - a[1] + g * b[1], d[1] - a[1] + h * d[1], a[1]], [g, h, 1]];
  };
  window.__clipenHold = async (frame) => {
    const hold = (window.clipen && window.clipen.hold) || {}, follow = (window.clipen && window.clipen.follow) || {};
    const w = innerWidth, h = innerHeight, loading = [];
    const at = (key) => { const f = hold[key], n = f ? frame - f.first : -1; return f && n >= 0 && n < f.count && f.matrices[n] ? [f, n] : null; };
    const place = (el, m) => {
      el.style.position = 'absolute'; el.style.left = '0'; el.style.top = '0'; el.style.margin = '0';
      el.style.transformOrigin = '0 0'; el.style.transform = css(m); el.style.visibility = 'visible';
    };
    document.querySelectorAll('[data-clipen-on]').forEach((el) => {
      const now = at(el.getAttribute('data-clipen-on'));
      if (!now) { el.style.visibility = 'hidden'; return; }
      const m = times([[w, 0, 0], [0, h, 0], [0, 0, 1]], times(now[0].matrices[now[1]], [[1 / w, 0, 0], [0, 1 / h, 0], [0, 0, 1]]));
      el.style.width = w + 'px'; el.style.height = h + 'px';
      place(el, m);
    });
    document.querySelectorAll('[data-clipen-face]').forEach((el) => {
      const now = at(el.getAttribute('data-clipen-face'));
      if (!now || !now[0].corners) { el.style.visibility = 'hidden'; return; }
      const sheet = times(laid(now[0].corners), [[1 / el.offsetWidth, 0, 0], [0, 1 / el.offsetHeight, 0], [0, 0, 1]]);
      place(el, times([[w, 0, 0], [0, h, 0], [0, 0, 1]], times(now[0].matrices[now[1]], sheet)));
    });
    document.querySelectorAll('[data-clipen-behind]').forEach((el) => {
      const urls = el.getAttribute('data-clipen-behind').split(' ').filter(Boolean).map((key) => {
        const f = hold[key] || follow[key], n = f ? frame - f.first : -1;
        const there = f && n >= 0 && n < f.count && (hold[key] ? f.front && f.front[n] : f.bboxes[n]);
        return there && window.clipen.stillOrigin ? window.clipen.stillOrigin + key + '/' + n + '.png' : null;
      }).filter(Boolean);
      el.style.position = 'absolute'; el.style.inset = '0';
      const mask = [...urls.map((u) => 'url("' + u + '")'), 'linear-gradient(#000 0 0)'].join(',');
      if (el.style.maskImage !== mask) {
        el.style.maskImage = mask; el.style.maskSize = '100% 100%'; el.style.maskRepeat = 'no-repeat';
        el.style.maskComposite = [...urls.map(() => 'exclude'), 'add'].join(',');
        urls.forEach((u) => { const i = new Image(); i.src = u; loading.push(i.decode().catch(() => {})); });
      }
    });
    await Promise.all(loading);
  };
  const paint = () => document.documentElement && Object.entries(colors).forEach(([key, value]) => document.documentElement.style.setProperty('--clipen-' + key, value));
  // The page is the picture: no default margins, though the page may set its own. The look it uses
  // (shared fonts and colours as --look-* variables) comes first, so the page's own rules build on it.
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-clipen-text]').forEach(word);
    document.querySelectorAll('[data-clipen-caption]').forEach(fill);
    // How long the picture shows, so an exit can be timed to its end.
    document.documentElement.style.setProperty('--clipen-duration', (window.clipen.durationFrames / window.clipen.fps) + 's');
    if (caption) document.documentElement.dataset.delivery = caption.delivery;
    paint();
    const base = document.createElement('style');
    base.textContent = ':where(html, body) { margin: 0; padding: 0; background: transparent; } html { overflow: hidden; }\\n' + __LOOK__;
    document.head.prepend(base);
  });
})();
"""

# What the page marked as editable: words in [data-clipen-text] elements, colours in --clipen-* variables.
_FIELDS = """
() => {
  const probe = document.createElement('i');
  document.body.appendChild(probe);
  const hex = (value) => {
    probe.style.color = '';
    probe.style.color = value.trim();
    if (!probe.style.color) return null;
    const m = getComputedStyle(probe).color.match(/rgba?\\(([^)]+)\\)/);
    if (!m) return null;
    const [r, g, b] = m[1].split(',').map((v) => Math.round(parseFloat(v)));
    return '#' + [r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('');
  };
  const texts = [], seen = new Set();
  document.querySelectorAll('[data-clipen-text]').forEach((el) => {
    const key = el.getAttribute('data-clipen-text');
    if (!key || seen.has(key)) return;
    seen.add(key);
    texts.push({ key, label: el.getAttribute('data-clipen-label') || key, value: el.textContent.trim() });
  });
  const colors = [], names = new Set();
  for (const sheet of document.styleSheets) {
    let rules;
    try { rules = sheet.cssRules; } catch { continue; }
    for (const rule of rules) {
      if (!rule.style) continue;
      for (const name of rule.style) if (name.startsWith('--clipen-')) names.add(name);
    }
  }
  const root = getComputedStyle(document.documentElement);
  // A colour's name for people: --clipen-label-<key>: "粉紅"; without one the editor names it.
  const named = (key) => root.getPropertyValue('--clipen-label-' + key).trim().replace(/^(['"])(.*)\\1$/, '$2').slice(0, 24) || key;
  names.forEach((name) => {
    if (name.startsWith('--clipen-label-')) return;
    const value = hex(root.getPropertyValue(name));
    if (value) colors.push({ key: name.slice(9), label: named(name.slice(9)), value });
  });
  probe.remove();
  // The typeface each piece of visible text asks for first (fallbacks for missing glyphs are not counted).
  const fonts = new Set();
  document.querySelectorAll('body *').forEach((el) => {
    if (!Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim())) return;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    fonts.add(style.fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, ''));
  });
  return { texts, colors, fonts: Array.from(fonts) };
}
"""

# The words each typeface is asked to draw right now, keyed by the face asked for first.
_SHOWN = """
() => {
  const shown = {};
  document.querySelectorAll('body *').forEach((el) => {
    const own = Array.from(el.childNodes).filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    if (!own) return;
    const first = getComputedStyle(el).fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, '');
    shown[first] = (shown[first] || '') + own;
  });
  return shown;
}
"""


# The words a viewer can read right now: text that is displayed, visible and not fully transparent.
_VISIBLE_TEXT = """
() => {
  const seen = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const text = node.textContent.trim();
    const el = node.parentElement;
    if (!text || !el || ['SCRIPT', 'STYLE', 'TEMPLATE'].includes(el.tagName)) continue;
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    seen.push(text);
  }
  return seen.join(' ');
}
"""


# Where each character a viewer can read is drawn, as fractions of the picture: turned, leaning and moved as shown.
_WORD_BOXES = """
() => {
  const boxes = [], w = innerWidth, h = innerHeight;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node && boxes.length < 300; node = walk.nextNode()) {
    const el = node.parentElement;
    if (!node.textContent.trim() || !el || ['SCRIPT', 'STYLE', 'TEMPLATE'].includes(el.tagName)) continue;
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    let at = 0;
    for (const letter of node.textContent) {
      const range = document.createRange();
      range.setStart(node, at); at += letter.length; range.setEnd(node, at);
      const b = range.getBoundingClientRect();
      if (letter.trim() && b.width > 0 && b.height > 0) boxes.push([letter, b.left / w, b.top / h, b.right / w, b.bottom / h]);
    }
  }
  return boxes;
}
"""


def one_face_per_role(page, plan, duration, fps, sample=False):
    """Give each look role one face for the Chinese and Japanese it shows anywhere in the graphic, before drawing.

    Text a page writes over time is read at a few fixed moments, so every run of the same graphic decides alike.
    sample reads those moments even without a look, for the faces the page names itself (each seek counts them)."""
    from clipen.rendering.custom_components import one_face

    if not plan and not sample:
        return
    shown = {}
    for frame in sorted({0, duration // 4, duration // 2, duration * 3 // 4, duration - 1}):
        page.evaluate(_SEEK, [frame, fps])
        for family, words in page.evaluate(_SHOWN).items():
            shown.setdefault(family, []).append(words)
    if not plan:
        return
    stacks = {role["key"]: one_face(role, shown.get(role["chain"][0], [])) for role in plan}
    stacks = {key: stack for key, stack in stacks.items() if stack}
    if stacks:
        page.evaluate(
            "(stacks) => Object.entries(stacks).forEach(([key, stack]) =>"
            " document.documentElement.style.setProperty('--look-font-' + key, stack))",
            stacks,
        )


_SEEK = """
async ([frame, fps]) => {
  const ms = frame / fps * 1000;
  window.__clipenTime(ms);
  const hold = () => document.getAnimations().forEach((a) => { a.pause(); a.currentTime = ms; });
  hold();
  if (window.__clipenFollow) await window.__clipenFollow(frame);
  if (window.__clipenHold) await window.__clipenHold(frame);
  if (typeof window.clipenFrame === 'function') await window.clipenFrame(frame, ms / 1000);
  hold();
  if (window.__clipenOneFace) window.__clipenOneFace();
  if (window.__clipenShift) window.__clipenShift();
  await document.fonts.ready;
  await new Promise((done) => requestAnimationFrame(() => done()));
}
"""


def fail(code, detail=""):
    sys.stderr.write(json.dumps({"code": code, "detail": detail[:400]}, ensure_ascii=False))
    sys.exit(2)


def _browser(playwright):
    # Playwright's own headless Chromium first: it is a plain program, so nothing shows on screen.
    # Google Chrome also draws, but each launch puts its icon in the Dock for a moment.
    from clipen.painting.browser import launched

    try:
        return launched(playwright, ["--disable-gpu", "--no-first-run"])
    except RuntimeError as error:
        fail("custom_component_renderer_missing", str(error))


PAGE = "https://clipen.local/component.html"


def _route(route, job):
    url = route.request.url
    if url == PAGE:
        return route.fulfill(status=200, body=job["html"], headers={"content-type": "text/html; charset=utf-8"})
    # Fonts the AI fetched by name, from Clipen's own font folder and nowhere else.
    fetched = FONT_ORIGIN + "fetched/"
    if url.startswith(fetched) and job.get("fetched_fonts"):
        base = Path(job["fetched_fonts"]).resolve()
        path = (base / url[len(fetched) :]).resolve()
        if path.is_relative_to(base) and path.is_file() and path.suffix.lower() in {".ttf", ".otf"}:
            return route.fulfill(
                status=200,
                body=path.read_bytes(),
                headers={"content-type": "font/ttf", "access-control-allow-origin": "*"},
            )
    # Freeze frames of the film the page was given, and no other file. A cutout is asked for as .png and
    # may be kept as WebP.
    if url.startswith(STILL_ORIGIN) and url.endswith((".jpg", ".png")):
        key, suffix = url[len(STILL_ORIGIN) : -4], url[-4:]
        path = (job.get("stills") or {}).get(key)
        kept = Path(path).suffix if path else None
        if kept in ({".png", ".webp"} if suffix == ".png" else {suffix}) and Path(path).is_file():
            kind = {".png": "image/png", ".webp": "image/webp"}.get(kept, "image/jpeg")
            return route.fulfill(status=200, body=Path(path).read_bytes(), headers={"content-type": kind})
    if url.startswith(FONT_ORIGIN) and url[len(FONT_ORIGIN) :] in FONTS:
        path = Path(str(files("clipen.rendering").joinpath("fonts", url[len(FONT_ORIGIN) :])))
        return route.fulfill(
            status=200, body=path.read_bytes(), headers={"content-type": "font/ttf", "access-control-allow-origin": "*"}
        )
    return route.abort()


def render(job):
    """One page, or with "pages" many pages of the same design (one per caption) in one Chrome run."""
    from playwright.sync_api import sync_playwright

    from clipen.painting.browser import sealed

    width, height = int(job["width"]), int(job["height"])
    with sync_playwright() as playwright:
        browser = _browser(playwright)
        try:
            # A fresh context is a fresh, throw-away profile: nothing of the user's Chrome is visible.
            context = sealed(
                browser,
                viewport={"width": width, "height": height},
                # Above 1 when an export is larger than the page was designed for.
                device_scale_factor=float(job.get("scale", 1)),
                java_script_enabled=True,
            )
            context.route("**/*", lambda route: _route(route, job))
            for one in job.get("pages") or [job]:
                _draw_page(context, job, one)
        finally:
            browser.close()


def _draw_page(context, job, one):
    from playwright.sync_api import Error, TimeoutError

    out = Path(one["out"])
    fps = float(job["fps"])
    info = {
        "width": int(job["width"]),
        "height": int(job["height"]),
        "fps": fps,
        "durationFrames": int(one["duration"]),
        "follow": job.get("follow") or {},
        "hold": job.get("hold") or {},
        "stillOrigin": STILL_ORIGIN,
        "shift": job.get("shift") or [0, 0],
    }
    page = context.new_page()
    page.set_default_timeout(float(job.get("frame_timeout", 10)) * 1000)
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.add_init_script(
        _PRELUDE.replace("__INFO__", json.dumps(info))
        .replace("__EDITS__", json.dumps(one.get("edits") or {}, ensure_ascii=False))
        .replace("__LOOK__", json.dumps(job.get("look") or "", ensure_ascii=False))
        .replace("__FACES__", json.dumps(one.get("face_rules") or {}, ensure_ascii=False))
    )
    try:
        page.goto(PAGE, wait_until="load")
        page.evaluate("document.fonts.ready.then(() => true)")
        # A picture the sealed page could not fetch is hidden instead of drawn as a broken icon.
        page.evaluate(
            "document.querySelectorAll('img').forEach((i) => { if (!i.complete || !i.naturalWidth) i.style.visibility = 'hidden' })"
        )
    except TimeoutError:
        fail("custom_component_load_timeout")
    except Error as error:
        fail("custom_component_load_failed", str(error))
    if one.get("describe"):
        (out / "fields.json").write_text(json.dumps(page.evaluate(_FIELDS), ensure_ascii=False), encoding="utf-8")
    if one["frames"]:
        try:
            one_face_per_role(
                page,
                one.get("faces"),
                int(one["duration"]),
                fps,
                sample=bool((one.get("face_rules") or {}).get("missing")),
            )
        except TimeoutError:
            fail("custom_component_frame_timeout", "faces")
        except Error as error:
            fail("custom_component_script_error", problems[0] if problems else str(error))
    for frame in one["frames"]:
        try:
            page.evaluate(_SEEK, [int(frame), fps])
            if problems:
                fail("custom_component_script_error", problems[0])
            data = page.screenshot(omit_background=True, type="png", animations="allow")
        except TimeoutError:
            fail("custom_component_frame_timeout", f"frame {frame}")
        except Error as error:
            fail("custom_component_script_error", problems[0] if problems else str(error))
        if frame == one.get("words_frame"):
            try:
                boxes = page.evaluate(_WORD_BOXES)
            except (TimeoutError, Error):
                boxes = []  # Only a note for the designer; the graphic itself drew.
            target = out / "words.json"
            temporary = target.with_suffix(".part")
            temporary.write_text(json.dumps(boxes, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, target)
        target = out / f"f{int(frame):05d}.png"
        temporary = target.with_suffix(".part")
        temporary.write_bytes(data)
        os.replace(temporary, target)
    if one.get("shown_frame") is not None:
        # A caption's line as the viewer reads it, which a page may draw from other text than it was given.
        try:
            page.evaluate(_SEEK, [int(one["shown_frame"]), fps])
            text = page.evaluate(_VISIBLE_TEXT)
        except TimeoutError:
            fail("custom_component_frame_timeout", "shown text")
        except Error as error:
            fail("custom_component_script_error", problems[0] if problems else str(error))
        target = out / "shown.json"
        temporary = target.with_suffix(".part")
        temporary.write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, target)
    page.close()


if __name__ == "__main__":
    try:
        render(json.load(sys.stdin))
    except SystemExit:
        raise
    except ImportError as error:
        fail("custom_component_renderer_missing", str(error))
    except Exception as error:
        fail("custom_component_render_failed", f"{type(error).__name__}: {error}")
