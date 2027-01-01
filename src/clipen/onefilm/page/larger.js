// Only where a film is drawn larger than it is laid out (4K). A canvas the browser keeps on the graphics side was missing from such a
// picture altogether, whatever was on it. So each keeps its pixels where a picture of the page has them. It still has as many as whoever
// wrote it asked for: what is drawn on a canvas is enlarged, where words, shapes and footage are drawn anew.
(() => {
  const made = HTMLCanvasElement.prototype, get = made.getContext, beside = new Map();
  const off = OffscreenCanvas.prototype, away = off.getContext, shaded = new WeakSet();
  off.getContext = function (kind, more) { if (kind !== '2d') shaded.add(this); return away.call(this, kind, kind === '2d' ? { ...more, willReadFrequently: true } : more) };
  made.getContext = function (kind, more) {
    if (kind === '2d') return get.call(this, kind, { ...more, willReadFrequently: true });
    if (!this.isConnected && !beside.has(this)) { shaded.add(this); return get.call(this, kind, kind === 'bitmaprenderer' ? more : { ...more, preserveDrawingBuffer: true }) }
    // WebGL draws on a canvas beside the page, and what it drew is laid on the one that is seen.
    let one = beside.get(this);
    if (!one) {
      one = document.createElement('canvas'); one.width = this.width; one.height = this.height;
      const drawn = get.call(one, kind, kind === 'bitmaprenderer' ? more : { ...more, preserveDrawingBuffer: true });
      if (!drawn) return drawn;
      beside.set(this, one); shaded.add(one);
      for (const side of ['width', 'height']) {
        const own = Object.getOwnPropertyDescriptor(made, side);
        Object.defineProperty(this, side, { configurable: true, get: () => one[side], set: (value) => { own.set.call(this, value); one[side] = value } });
      }
    }
    return get.call(one, kind);
  };
  // One canvas drawn on another: what comes from the graphics side is taken from there first.
  const plain = (what) => {
    if (!(shaded.has(what) || what instanceof ImageBitmap) || !what.width || !what.height) return what;
    const copy = Object.assign(document.createElement('canvas'), { width: what.width, height: what.height });
    const read = Object.assign(document.createElement('canvas'), { width: what.width, height: what.height });
    const from = get.call(read, '2d', { willReadFrequently: true }); put.call(from, what, 0, 0);
    get.call(copy, '2d', { willReadFrequently: true }).putImageData(from.getImageData(0, 0, what.width, what.height), 0, 0);
    return copy;
  };
  const put = CanvasRenderingContext2D.prototype.drawImage;
  for (const kind of [CanvasRenderingContext2D, OffscreenCanvasRenderingContext2D]) {
    for (const name of ['drawImage', 'createPattern']) { const own = kind.prototype[name]; kind.prototype[name] = function (what, ...rest) { return own.call(this, plain(what), ...rest) } }
  }
  /** Before the picture of a layer is taken. */
  window.clipenLarger = (el) => {
    for (const [seen, one] of beside) {
      if (!el.contains(seen) || !one.width || !one.height) continue;
      get.call(seen, '2d', { willReadFrequently: true }).clearRect(0, 0, one.width, one.height);
      put.call(get.call(seen, '2d'), plain(one), 0, 0);
    }
  };
})();
