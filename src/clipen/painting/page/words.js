// Words in a drawing that lies over the film. What they say, their typeface, size, place and colour are kept apart from
// how they are drawn, so a person can change them and the same drawing goes on: whatever the piece does with words, it
// asks here where every letter is. Lengths are in the ink canvas's own units, 1920 across its longer side.
const NOT_FIRST = /^[，。、；：！？」』）》〉】〕…‥ー～,.;:!?)\]}%’”々ぁぃぅぇぉっゃゅょァィゥェォッャュョ]/, NOT_LAST = /[「『（《〈【〔([{‘“]$/;
const TURNED = /[ー—–…‥～\-（）()「」『』《》〈〉【】]/, HANGS = /[，。、,.]/;

/** The pieces a line may be broken between: each Chinese or Japanese character, each word of other scripts. */
function pieces(text) {
  const found = text.match(/[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u30FF]|[^\s\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u30FF]+|\s+/gu) || [];
  const made = [];
  for (const one of found) { if (made.length && (NOT_FIRST.test(one) || NOT_LAST.test(made.at(-1)))) made[made.length - 1] += one; else made.push(one) }
  return made;
}

export async function words({ job, over, data, stop, inverse, through, times, W, H, FPS, P }) {
  const unit = Math.max(W, H) / 1920, wide = W / unit, high = H / unit, short = Math.min(wide, high), ruler = new OffscreenCanvas(8, 8).getContext('2d');
  const laid = [], used = new Set(); let boxes = null, warped = false;

  const face = (word) => `${word.weight || 400} 100px "${word.font}", sans-serif`;
  const width = (word, text) => { ruler.font = face(word); return ruler.measureText(text).width / 100 + (word.spacing || 0) * Math.max(0, [...text].length) };

  /** How much of its square a typeface fills with ink, its strokes thickened by `bold`. */
  function heavy(word, bold) {
    const c = new OffscreenCanvas(300, 100).getContext('2d', { willReadFrequently: true }); c.font = face(word); c.textAlign = 'center'; c.textBaseline = 'middle'; c.lineJoin = 'round'; c.lineWidth = bold * 100;
    [...'永國事'].forEach((char, k) => { if (bold) c.strokeText(char, 50 + k * 100, 50); c.fillText(char, 50 + k * 100, 50) });
    const d = c.getImageData(0, 0, 300, 100).data; let sum = 0; for (let k = 3; k < d.length; k += 4) sum += d[k]; return sum;
  }
  /** Thickened for a thin typeface, a heavy one closes up: it gets no more weight than the drawing was made with. */
  function weight(own, word) {
    if (!own.bold || word.font === own.font) return own.bold;
    const most = heavy(own, own.bold); let a = 0, b = own.bold; if (heavy(word, b) <= most) return b;
    for (let k = 0; k < 8; k++) { const m = (a + b) / 2; if (heavy(word, m) > most) b = m; else a = m }
    return a;
  }

  /** The lines a text takes within a width given in letter heights: as few as fit, as even as they come. */
  function lines(word, limit) {
    const down = Boolean(word.down), long = (text) => down ? [...text].length * (1 + (word.spacing || 0)) : width(word, text), made = [];
    for (const part of word.text.split('\n')) {
      const all = pieces(part);
      const fill = (room) => { const rows = ['']; for (const one of all) { if (rows.at(-1).trim() && long((rows.at(-1) + one).trimEnd()) > room) rows.push(one.trimStart()); else rows[rows.length - 1] += one } return rows.map((r) => r.trim()).filter(Boolean) };
      let rows = fill(limit);
      if (rows.length > 1) { let a = long(part) / rows.length * 0.9, b = limit; for (let k = 0; k < 12; k++) { const m = (a + b) / 2; if (fill(m).length <= rows.length) b = m; else a = m } rows = fill(b) }
      made.push(...rows);
    }
    return made;
  }

  /** Every letter of one text in its place. */
  function lay(word, size, shift) {
    const down = Boolean(word.down), leading = word.leading || (down ? 1.25 : 1.2), most = word.lines || 2, room = (word.wide || 0.86) * (down ? high : wide);
    let em = size * short, rows = [];
    for (let k = 0; k < 40; k++) { rows = lines(word, room / em); const long = Math.max(0, ...rows.map((r) => down ? [...r].length * (1 + (word.spacing || 0)) : width(word, r))) * em; if (rows.length <= Math.max(most, word.text.split('\n').length) && long <= room * 1.001) break; em *= 0.95 }
    const across = rows.length * leading * em - (leading - 1) * em, lengths = rows.map((r) => (down ? [...r].length * (1 + (word.spacing || 0)) - (word.spacing || 0) : width(word, r) - (word.spacing || 0)) * em), longest = Math.max(0, ...lengths);
    const [w, h] = down ? [across, longest] : [longest, across], align = word.align || 'center';
    let x0 = (word.x + shift[0]) * wide, y0 = (word.y + shift[1]) * high;
    x0 -= align === 'left' ? 0 : align === 'right' ? w : w / 2; y0 -= h / 2;
    const letters = []; let of = 0; for (const r of rows) of += [...r].length;
    rows.forEach((row, line) => {
      let before = '';
      [...row].forEach((char, place) => {
        const from = width(word, before) - (before ? 0 : 0), wideness = down ? 1 : width(word, before + char) - from - (word.spacing || 0); before += char;
        const free = down ? 0 : align === 'left' ? 0 : align === 'right' ? longest - lengths[line] : (longest - lengths[line]) / 2;
        const cx = down ? x0 + w - (line * leading + 0.5) * em : x0 + free + (from + wideness / 2) * em, cy = down ? y0 + (place * (1 + (word.spacing || 0)) + 0.5) * em : y0 + (line * leading + 0.5) * em;
        letters.push({ char, x: cx, y: cy, width: down ? em : wideness * em, height: em, line, place, n: letters.length, of, turned: down && TURNED.test(char), hangs: down && HANGS.test(char) });
      });
    });
    return { letters, x: x0, y: y0, width: w, height: h, size: em, rows };
  }

  const inside = (b) => b.x >= 0 && b.y >= 0 && b.x + b.width <= wide && b.y + b.height <= high;
  function dressed(variant) {
    const shift = variant.shift || [0, 0], made = {}, colours = {};
    for (const [key, own] of Object.entries(over.words)) {
      const given = (variant.words || {})[key] || {}, word = { ...own, ...given }; word.color = (variant.colors || {})[key] ?? word.color; word.bold = weight(own, word);
      const scale = given.scale || 1, first = lay({ ...own }, own.size, [0, 0]);
      let box = lay(word, own.size * scale, shift);
      // Words that stood inside the picture as they were designed stay inside it, whatever they say now.
      if (inside(first) && !inside(box)) {
        for (let k = 0, s = scale; k < 40 && (box.width > wide * 0.97 || box.height > high * 0.97); k++) box = lay(word, own.size * (s *= 0.95), shift);
        const dx = box.x < 0 ? wide * 0.015 - box.x : box.x + box.width > wide ? wide * 0.985 - box.x - box.width : 0, dy = box.y < 0 ? high * 0.015 - box.y : box.y + box.height > high ? high * 0.985 - box.y - box.height : 0;
        box = { ...box, x: box.x + dx, y: box.y + dy, letters: box.letters.map((l) => ({ ...l, x: l.x + dx, y: l.y + dy })) };
      }
      made[key] = { ...word, ...box, text: word.text, middle: [(box.x + box.width / 2) / wide, (box.y + box.height / 2) / high], box: [box.x / wide, box.y / high, box.width / wide, box.height / high] };
    }
    for (const [key, own] of Object.entries(over.colors)) colours[key] = (variant.colors || {})[key] ?? own.value;
    return { made, colours, shift };
  }

  const rgb = (hex) => [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16) / 255);
  const now = { which: 0 };
  data.color = (key) => { const v = laid[now.which].colours[key] ?? laid[now.which].made[key]?.color; if (!v) stop(`data.color("${key}"): the colours are ${[...Object.keys(over.colors), ...Object.keys(over.words)].join(', ')}`); used.add(`color ${key}`); return rgb(v) };
  data.rest = job.duration / FPS / 2;
  /** Draws one text where it belongs, letter by letter. each(c, letter) may move, turn, scale or fade a letter about its own middle first. */
  data.write = (c, key, each, how) => {
    const word = data.words[key]; c.save(); c.font = `${word.weight || 400} ${word.size}px "${word.font}", sans-serif`; c.textAlign = 'center'; c.textBaseline = 'alphabetic'; c.fillStyle = word.color; c.strokeStyle = word.color; c.lineJoin = 'round';
    const m = ruler; m.font = face(word); const sample = m.measureText('永國Hg'), up = (sample.actualBoundingBoxAscent - sample.actualBoundingBoxDescent) / 200 * word.size;
    for (const letter of word.letters) {
      c.save(); c.translate(letter.x, letter.y); if (each) each(c, letter); if (letter.turned) c.rotate(Math.PI / 2); if (letter.hangs) c.translate(word.size * 0.55, -word.size * 0.55);
      if (boxes) { const t = c.getTransform(), [a, b] = [letter.width / 2, letter.height * 0.42], q = [[-a, -b], [a, -b], [a, b], [-a, b]].map(([x, y]) => [(t.a * x + t.c * y + t.e) / W, (t.b * x + t.d * y + t.f) / H]); if (letter.char.trim()) boxes.push([letter.char, Math.min(...q.map((v) => v[0])), Math.min(...q.map((v) => v[1])), Math.max(...q.map((v) => v[0])), Math.max(...q.map((v) => v[1]))]) }
      if (how === 'path') { c.restore(); continue }
      if (word.bold) { c.lineWidth = word.bold * word.size; c.strokeText(letter.char, 0, up) }
      c.fillText(letter.char, 0, up); c.restore();
    }
    c.restore();
  };
  /** The shot on screen at t: { shot, item, clip, time (its own second), view }. */
  data.film = (t) => {
    const k = Math.max(0, Math.min(over.film.rows.length - 1, Math.floor(t * FPS + 1e-6) - over.film.first)), clip = over.film.rows[k], { time, view } = data.shown(clip, t);
    return { clip, shot: over.clips[clip].shot, item: job.clips[clip].item, time, view };
  };
  const followed = (call, name) => {
    const track = data.tracks[name]; if (!track) stop(`data.${call}("${name}"): the tracks are ${Object.keys(data.tracks).join(', ') || 'none; mark one with mark_footage'}`);
    warped = true; const clip = Object.keys(over.clips).find((c) => job.clips[c].item === track.item); if (!clip) stop(`"${name}" was marked in a shot that is not on screen during this drawing`);
    return { track, clip };
  };
  /** Where a place on the screen, as it was at the moment `from` (the middle of the drawing), is at t: a matrix. */
  data.follow = (name, t, from = data.rest) => {
    const { track, clip } = followed('follow', name);
    const at = (s) => { const { time, view } = data.shown(clip, s); return { m: over.clips[clip].timed ? track.mixed(time) : track.at(time).matrix, view } }, a = at(from), b = at(t);
    return times(inverse(b.view), times(times(b.m, inverse(a.m)), a.view));
  };
  /** How far what was marked has gone on the screen since `from`, [across, down], without its trembling: for words that
      stand beside something rather than on it. It goes by the middle of what was marked, never by its turning or size. */
  const ways = {};
  data.beside = (name, t, from = data.rest) => {
    const last = job.duration;
    ways[name] ??= (() => {
      const { track, clip } = followed('beside', name);
      return Array.from({ length: last + 1 }, (_, k) => {
        const { time, view } = data.shown(clip, k / FPS), points = track.about(time).map((p) => through(inverse(view), p));
        return [0, 1].map((i) => points.reduce((sum, p) => sum + p[i], 0) / points.length);
      });
    })();
    // Around each moment, the line its neighbours lie on: as a person holding the words would go along.
    const calm = (s) => {
      const n = s * FPS, reach = 0.3 * FPS, sums = [0, 0, 0]; let ax = 0, ay = 0, bx = 0, by = 0;
      ways[name].forEach(([x, y], k) => { const d = (k - n) / reach, w = Math.exp(-0.5 * d * d); sums[0] += w; sums[1] += w * d; sums[2] += w * d * d; ax += w * x; ay += w * y; bx += w * d * x; by += w * d * y });
      const den = sums[0] * sums[2] - sums[1] * sums[1]; return [(ax * sums[2] - bx * sums[1]) / den, (ay * sums[2] - by * sums[1]) / den];
    };
    const [a, b] = [calm(Math.max(0, Math.min(last / FPS, t))), calm(from)]; return [a[0] - b[0], a[1] - b[1]];
  };
  /** The matrix that lays the whole picture (0,0 to 1,1) onto four corners, clockwise from the top left. */
  data.onto = (corners) => {
    warped = true; const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = corners, dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3, dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3;
    const den = dx1 * dy2 - dx2 * dy1, a = (dx3 * dy2 - dx2 * dy3) / den, b = (dx1 * dy3 - dx3 * dy1) / den;
    return [x1 - x0 + a * x1, x3 - x0 + b * x3, x0, y1 - y0 + a * y1, y3 - y0 + b * y3, y0, a, b, 1];
  };

  return {
    async fonts() {
      const wanted = new Set(over.variants.flatMap((v) => Object.entries(over.words).map(([key, w]) => (v.words || {})[key]?.font || w.font)));
      for (const family of wanted) if (Object.hasOwn(job.fonts, family) && !(P.fonts || []).includes(family)) { const f = new FontFace(family, `url("${job.fonts[family]}")`, { weight: '1 1000' }); await f.load(); document.fonts.add(f) }
      for (const v of over.variants) laid.push(dressed(v));
      this.dress(0);
    },
    dress(which) { now.which = which; data.words = new Proxy(laid[which].made, { get: (all, key) => typeof key !== 'string' ? all[key] : key in all ? (used.add(`word ${key}`), all[key]) : stop(`data.words.${key}: the words are ${Object.keys(all).join(', ')}`) }); data.shift = laid[which].shift },
    /** What Clipen needs to know of the words as they stand: how large they came out, and where each letter was drawn. */
    told() {
      const c = new OffscreenCanvas(W, H).getContext('2d'); this.dress(0); boxes = [];
      if (typeof P.ink === 'function' && Object.keys(over.words).length) { c.scale(unit, unit); try { P.ink(c, data.rest, data) } catch { /* Said when it was drawn. */ } }
      const made = Object.fromEntries(Object.entries(laid[0].made).map(([k, w]) => [k, { size: w.size / short, box: w.box, lines: w.rows.length, rows: w.rows }])), drawn = boxes; boxes = null;
      return { made, letters: warped ? [] : drawn, unused: [...Object.keys(over.words).filter((k) => !used.has(`word ${k}`)).map((k) => `words.${k}`), ...Object.keys(over.colors).filter((k) => !used.has(`color ${k}`)).map((k) => `colors.${k}`)], follows: warped };
    },
  };
}
