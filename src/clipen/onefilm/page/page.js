// Shows one layer of the film at one moment, for whoever takes its picture. The page is sealed: it reads the files of
// its job and reaches nothing else. Its clock is the film's: nothing moves unless the moment asked for is another.
(() => {
  const trouble = [], tell = (what, error) => { const m = `${what}: ${error?.message ?? error}`; if (!trouble.includes(m)) trouble.push(m) };
  let now = 0, seed = 1, waiting = [], serial = 0, where = 'script';
  const drawnNow = window.requestAnimationFrame.bind(window), later = window.setTimeout.bind(window);
  Date.now = () => now; performance.now = () => now;
  Math.random = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646 };
  window.requestAnimationFrame = (f) => { waiting.push([++serial, f]); return serial };
  window.cancelAnimationFrame = (n) => { waiting = waiting.filter(([k]) => k !== n) };
  for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'WebTransport', 'WebSocket', 'EventSource', 'Worker', 'SharedWorker']) { try { Object.defineProperty(window, name, { value: undefined }) } catch { /* Kept from it by the page's policy. */ } }
  addEventListener('error', (e) => { e.preventDefault(); tell(where, `${e.message}${e.lineno ? ` (line ${e.lineno} of the script)` : ''}`) });
  addEventListener('unhandledrejection', (e) => { e.preventDefault(); tell(where, e.reason) });

  let job, layers = [], shown = null;
  const turn = async (list) => { for (const f of list) await f() };

  window.clipenBegin = async () => {
    job = await (await fetch('job.json')).json();
    const faces = Object.entries(job.fonts).map(([family, file]) => `@font-face{font-family:"${family}";src:url("${file}");font-weight:1 1000}`);
    document.head.append(Object.assign(document.createElement('style'), { textContent: faces.join('\n') }));
    document.head.append(Object.assign(document.createElement('style'), { textContent: job.style }));
    if (job.larger) document.body.append(Object.assign(document.createElement('script'), { textContent: job.larger }));
    if (job.script) document.body.append(Object.assign(document.createElement('script'), { textContent: job.script }));
    layers = job.layers.map((one) => {
      const el = document.createElement('div');
      el.className = `clipen-layer ${one.name}`; el.id = one.name; el.style.width = `${one.width}px`; el.style.height = `${one.height}px`;
      el.innerHTML = one.html; document.body.append(el);
      return { ...one, el, scripts: [...el.querySelectorAll('script')].map((s) => { s.remove(); return s.textContent }), frames: [], begun: false };
    });
    return true;
  };

  async function begin(layer) {
    layer.begun = true;
    layer.films = [...layer.el.querySelectorAll('clip-footage')].map((el) => {
      const named = el.getAttribute('clip'), clip = job.clips[named ?? layer.own?.[0]], img = new Image(); el.append(img);
      return { img, clip, own: named === null ? layer.own?.[1] : null, from: Number(el.getAttribute('from') || 0), speed: Number(el.getAttribute('speed') || 1), loop: !['0', 'false', 'no', null].includes(el.getAttribute('loop')), last: -1 };
    });
    seed = 1 + [...layer.name].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 99991, 7); waiting = []; now = 0;
    where = layer.name;
    for (const text of layer.scripts) {
      try { new Function('layer', 'frame', 'seconds', 'W', 'H', 'picture', text)(layer.el, (f) => layer.frames.push(f), layer.designed ?? layer.seconds, layer.width, layer.height, (n = 0) => layer.films[n]?.img) } catch (error) { tell(where, error) }
    }
    layer.moving = layer.el.getAnimations({ subtree: true });
    for (const a of layer.moving) a.pause();
    layer.drawn = [...layer.el.querySelectorAll('svg')].filter((s) => s.pauseAnimations && s.querySelector('animate,animateTransform,animateMotion,set'));
    for (const s of layer.drawn) s.pauseAnimations();
    const families = new Set([...layer.el.querySelectorAll('*'), layer.el].flatMap((e) => { const s = getComputedStyle(e); return s.fontFamily.split(',').map((f) => `${s.fontWeight} 20px ${f.trim()}`) }));
    await Promise.all([...families].map((f) => document.fonts.load(f, layer.el.textContent || 'a').catch(() => {})));
    await document.fonts.ready;
    await Promise.all([...layer.el.querySelectorAll('img')].filter((i) => i.src).map((i) => i.decode().catch(() => tell(layer.name, `a picture could not be read: ${i.getAttribute('src')}`))));
  }

  /** The second of its design a layer is at: one that a person made longer or shorter comes in and goes out as it did, and what is between takes longer or less long. */
  const designed = (layer, t) => {
    const long = layer.designed, now = layer.seconds;
    if (!long) return t;
    const edge = Math.min(1, long / 3, now / 3);
    return t <= edge ? t : t >= now - edge ? long - now + t : edge + (t - edge) * (long - 2 * edge) / (now - 2 * edge);
  };

  /** The layer as it is at a second of its own. */
  window.clipenShow = async (n, t) => {
    const layer = layers[n]; if (shown !== layer) { shown?.el.classList.remove('now'); layer.el.classList.add('now'); shown = layer }
    where = layer.name;
    if (!layer.begun) await begin(layer);
    const own = designed(layer, t); now = own * 1000;
    for (const a of layer.moving) { try { a.currentTime = now } catch (error) { tell(where, error) } }
    for (const s of layer.drawn) s.setCurrentTime(own);
    // The footage first: a script may draw with what it shows.
    for (const f of layer.films) {
      if (!f.clip) continue;
      const at = f.own ? f.own[Math.max(0, Math.min(f.own.length - 1, Math.round(t * job.rate)))] : f.from + (f.loop ? (t * f.speed) % Math.max(1 / f.clip.rate, f.clip.frames / f.clip.rate - f.from) : t * f.speed);
      const k = Math.max(0, Math.min(f.clip.frames - 1, Math.floor(at * f.clip.rate + 0.01)));
      if (k !== f.last) { f.last = k; f.img.src = `clip/${f.clip.key}/${String(k + 1).padStart(5, '0')}.${f.clip.clear ? 'png' : 'jpg'}`; await f.img.decode().catch(() => tell(where, `footage at ${at.toFixed(1)} s could not be read`)) }
    }
    const due = waiting; waiting = [];
    try { await turn(due.map(([, f]) => () => f(now))); await turn(layer.frames.map((f) => () => f(own, own / (layer.designed ?? layer.seconds)))) } catch (error) { tell(where, error) }
    window.clipenLarger?.(layer.el);
    // What a script puts on a canvas is only seen once the browser has drawn it; whoever takes the picture waits for that.
    if (layer.canvas ??= Boolean(layer.el.querySelector('canvas'))) await seen();
    const stands = standing(layer); layer.still = stands !== null && stands === layer.stands; layer.stands = stands;
    return said(layer);
  };

  /** Whether the layer that is shown looks just as it did when it was shown before. */
  window.clipenStill = () => Boolean(shown?.still);

  /** All that a layer's picture hangs on, where that can be told: when it is what it was the last time, so is the picture. */
  function standing(layer) {
    if (layer.canvas || layer.drawn.length) return null;
    const moved = layer.moving.map((a) => { const at = a.effect?.getComputedTiming?.(); return at ? `${at.progress}/${at.currentIteration}` : `${now}` });
    return JSON.stringify([moved, layer.films.map((f) => f.last), layer.frames.length || layer.scripts.length ? [layer.el.outerHTML, document.documentElement.getAttribute('style'), document.body.getAttribute('style')] : null]);
  }

  const seen = () => new Promise((done) => { drawnNow(() => drawnNow(done)); later(done, 8000) });
  /** After the page got another size: a canvas drawn before the browser is through with that can be missing from the picture. */
  window.clipenSettled = async () => { shown?.el.classList.remove('now'); shown = null; await seen(); await seen(); return true };

  /** Where its words stand and how large they are, for what is told of the film. */
  function said(layer) {
    const found = [], walk = document.createTreeWalker(layer.el, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const text = node.nodeValue.trim(); if (!text || found.length > (layer.el.querySelector('[data-part]') ? 400 : 40)) continue;
      const own = node.parentElement, style = getComputedStyle(own), range = document.createRange(); range.selectNodeContents(node);
      const r = range.getBoundingClientRect(); if (!r.width || !r.height || style.visibility === 'hidden') continue;
      let see = 1, scale = 1; for (let e = own; e && e !== layer.el.parentElement; e = e.parentElement) { const s = getComputedStyle(e); see *= Number(s.opacity); if (s.transform !== 'none') { const m = new DOMMatrix(s.transform); scale *= Math.sqrt(Math.abs(m.a * m.d - m.b * m.c)) || 1 } }
      found.push([text.slice(0, 40), r.left / layer.width, r.top / layer.height, r.width / layer.width, r.height / layer.height, parseFloat(style.fontSize) * scale / layer.height, see, style.fontFamily, style.webkitTextFillColor, style.fontWeight, parseFloat(style.fontSize), own.closest('[data-part]')?.dataset.part ?? null]);
    }
    if (layer.el.clipenTells) found.push(...layer.el.clipenTells());
    return found;
  }

  window.clipenTrouble = () => trouble;
})();
