// Draws the frames a job asks for from what the AI wrote: shaders say what each pixel is, piece.mjs says which second
// of each clip and which numbers they get. The page is sealed: it reads the job's files, hands back drawn frames, and
// reaches nothing else. A frame is kept under everything it was made of, so an unchanged one is never drawn twice.
const { save, need, say, done } = window.clipenPaint;
for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCDataChannel', 'WebTransport', 'WebSocket', 'EventSource', 'Worker', 'SharedWorker', 'clipenPaint']) {
  try { Object.defineProperty(window, name, { value: undefined, writable: false, configurable: false }) } catch { /* Kept from the page by its policy. */ }
}
console.log = (...parts) => say(parts.map((part) => typeof part === 'string' ? part : JSON.stringify(part)).join(' '));

class Told extends Error {}
const stop = (message) => { throw new Told(message) };
const read = async (name, as) => { const answer = await fetch(name); if (!answer.ok) stop(`${name} could not be read`); return answer[as]() };
const job = await read('job.json', 'json');
const { width: W, height: H, fps: FPS } = job;
// Drawn over the film rather than in its place: what is drawn keeps its see-through parts, and a person may change its
// words, colours and place afterwards (words.js lays the words out).
const over = job.layer || null, SUFFIX = over ? 'png' : 'jpg';

const inverse = (m) => { const [a, b, c, d, e, f, g, h, i] = m, A = e * i - f * h, B = f * g - d * i, C = d * h - e * g, D = a * A + b * B + c * C; return [A, c * h - b * i, b * f - c * e, B, a * i - c * g, c * d - a * f, C, b * g - a * h, a * e - b * d].map((v) => v / D) };
const through = (m, p) => { const [x, y] = p, w = m[6] * x + m[7] * y + m[8]; return [(m[0] * x + m[1] * y + m[2]) / w, (m[3] * x + m[4] * y + m[5]) / w] };
const times = (a, b) => [0, 1, 2].flatMap((r) => [0, 1, 2].map((c) => a[3 * r] * b[c] + a[3 * r + 1] * b[3 + c] + a[3 * r + 2] * b[6 + c]));

// The seconds asked for in the middle of the frame being drawn. The moments of one frame that lie within the same few
// footage frames all use the middle's: two neighbouring footage frames laid over each other show everything twice.
const middle = { asked: {}, held: false, note(name, x) { (this.asked[name] ??= []).push(x) } };
const steady = (name, x) => {
  if (!middle.held) { middle.note(name, x); return Math.round(x) }
  let near = null; for (const y of middle.asked[name] || []) if (near === null || Math.abs(y - x) < Math.abs(near - x)) near = y;
  return Math.round(near !== null && Math.abs(near - x) < 2 ? near : x);
};

/** Where a followed place is at any second of the clip it was marked in. */
function track(name, d) {
  if (!d.matrices.some(Boolean)) stop(`track "${name}" has no positions at all`);
  const nearest = (n) => { let k = n; while (k > 0 && !d.matrices[k]) k--; while (k < d.matrices.length - 1 && !d.matrices[k]) k++; return k };
  const inRange = (n) => Math.max(0, Math.min(d.matrices.length - 1, n));
  return { item: d.item, from: d.first / d.fps, to: (d.first + d.matrices.length - 1) / d.fps, marked: d.points,
    /** Where what was marked is between two footage frames too, for a way worked out over the whole time. */
    about(time) {
      const x = time * d.fps - d.first, n = inRange(Math.floor(x)), part = Math.max(0, Math.min(1, x - n)), marked = d.points.length ? d.points : [[0.5, 0.5]];
      const [a, b] = [n, inRange(n + 1)].map((v) => marked.map((p) => through(d.matrices[nearest(v)], p)));
      return a.map((p, i) => [p[0] + (b[i][0] - p[0]) * part, p[1] + (b[i][1] - p[1]) * part]);
    },
    /** The matrix between two footage frames, for a shot whose own picture is drawn between them. */
    mixed(time) {
      const x = time * d.fps - d.first, n = inRange(Math.floor(x)), part = Math.max(0, Math.min(1, x - n)), [a, b] = [n, inRange(n + 1)].map((v) => d.matrices[nearest(v)]);
      return a.map((v, i) => v + (b[i] - v) * part);
    },
    at(time) {
      let n = steady(`track ${name}`, time * d.fps) - d.first; const inside = n >= 0 && n < d.matrices.length;
      n = inRange(n); const k = nearest(n);
      const m = d.matrices[k];
      return { matrix: m, inverse: inverse(m), points: d.points.map((p) => through(m, p)), seen: inside && Boolean(d.matrices[n]) };
    } };
}

const typeOf = (name, v) => {
  if (typeof v === 'number') return ['float', '']; if (typeof v === 'boolean') return ['bool', ''];
  if (Array.isArray(v) || ArrayBuffer.isView(v)) {
    if (Array.isArray(v[0])) { const w = v[0].length; if (w < 2 || w > 4) stop(`uniform "${name}": a list of points must hold [x,y], [x,y,z] or [x,y,z,w] each`); return [`vec${w}`, `[${v.length}]`] }
    const t = { 2: 'vec2', 3: 'vec3', 4: 'vec4', 9: 'mat3' }[v.length]; if (t) return [t, '']; return ['float', `[${v.length}]`];
  }
  return stop(`uniform "${name}" is ${v === undefined ? 'undefined' : JSON.stringify(v)}: give a number, true/false, a list of 2, 3, 4 or 9 numbers, or a list of points`);
};
const finite = (name, v, t) => { for (const x of [v].flat(2)) if (typeof x === 'number' && !Number.isFinite(x)) stop(`uniform "${name}" is ${x} at t=${t.toFixed(3)}`) };
const hash = async (text) => [...new Uint8Array(await crypto.subtle.digest('SHA-1', new TextEncoder().encode(text)))].map((b) => b.toString(16).padStart(2, '0')).join('');

/** piece.mjs as a module; what is wrong with its wording is told with the line, which import() alone does not say. */
async function piece() {
  const wrong = await new Promise((resolve) => {
    const tag = Object.assign(document.createElement('script'), { type: 'module', src: 'piece/piece.mjs' });
    const heard = (event) => { event.preventDefault(); resolve(event) };
    addEventListener('error', heard, { once: true });
    tag.onload = () => { removeEventListener('error', heard); resolve(null) };
    tag.onerror = () => resolve({ message: 'piece.mjs could not be read' });
    document.body.append(tag);
  });
  if (wrong) stop(`piece.mjs cannot be read: ${wrong.message}${wrong.lineno ? `\n${shown(wrong.lineno, wrong.colno)}` : ''}`);
  return import('./piece/piece.mjs');
}
let source = '';
const shown = (line, column) => { const lines = source.split('\n'); return `  piece.mjs line ${line}, column ${column}\n` + [line - 1, line, line + 1].filter((k) => k > 0 && k <= lines.length).map((k) => `   ${k === line ? '>' : ' '} ${k} | ${lines[k - 1]}`).join('\n') };

async function run() {
  source = await read('piece/piece.mjs', 'text');
  const P = await piece();
  if (typeof P.frame !== 'function') stop('piece.mjs must export function frame(t, data)');
  const { clips } = job, hidden = new Set(over ? Object.keys(over.clips) : []), masks = {}, flows = {}, data = { tracks: {}, through, times, inverse, width: W, height: H, fps: FPS, seconds: job.duration / FPS };
  for (const [name, m] of Object.entries(job.materials)) {
    if (m.kind === 'track') data.tracks[name] = track(name, m); else if (m.kind === 'flow') flows[name] = m; else masks[name] = m;
  }
  // Which second of a clip the film itself shows at t, and which part of the clip's picture fills the frame then.
  data.shown = (name, t) => {
    const c = clips[name]; if (!c) stop(`data.shown("${name}"): the clips are ${Object.keys(clips).join(', ')}`);
    const at = t * FPS - c.shown.first, last = c.shown.rows.length - 1, k = Math.max(0, Math.min(last - 1, Math.floor(at))), part = at - k;
    const [a, b] = [c.shown.rows[k], c.shown.rows[Math.min(last, k + 1)]], mix = (x, y) => x + (y - x) * part;
    const still = Math.max(0, Math.min(1, part));
    return { time: mix(a[0], b[0]), view: a[1].map((v, i) => v + (b[1][i] - v) * still) };
  };
  // The footage has its own number of frames: how far, in seconds, the asked second lies from the frame that is shown.
  data.between = (name, time) => {
    const c = clips[name]; if (!c) stop(`data.between("${name}"): the clips are ${Object.keys(clips).join(', ')}`);
    return time - steady(`clip ${name}`, time * c.fps) / c.fps;
  };
  const words = over ? await (await import('./words.js')).words({ job, over, data, stop, inverse, through, times, W, H, FPS, P }) : null;
  const passes = P.passes || [{ shader: 'paint.glsl' }];
  const wanted = P.samples || 1, samples = job.samples ? Math.min(job.samples, wanted) : wanted, shutter = P.shutter === undefined ? 0.5 : P.shutter;
  if (!Number.isInteger(wanted) || wanted < 1 || wanted > 64) stop('samples must be a whole number from 1 to 64');

  const canvas = new OffscreenCanvas(W, H), g = canvas.getContext('webgl2', { antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
  if (!g) throw new Error('no drawing surface');
  let lost = false; canvas.addEventListener('webglcontextlost', () => { lost = true });
  if (!g.getExtension('EXT_color_buffer_float')) throw new Error('no drawing surface with enough precision');
  g.getExtension('OES_texture_float_linear');
  const about = g.getExtension('WEBGL_debug_renderer_info'), card = about ? String(g.getParameter(about.UNMASKED_RENDERER_WEBGL)) : 'unknown';
  if (job.probe) return { card };

  const tex = (filter = g.LINEAR) => { const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); for (const [k, v] of [[g.TEXTURE_MIN_FILTER, filter], [g.TEXTURE_MAG_FILTER, filter], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, k, v); return t };
  const target = (inner = g.RGBA16F, type = g.HALF_FLOAT, w = W, h = H) => { const t = tex(); g.texImage2D(g.TEXTURE_2D, 0, inner, w, h, 0, g.RGBA, type, null); const f = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, f); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, t, 0); return { t, f, w, h } };
  const kept = new Map();
  const once = async (name, make) => { let t = kept.get(name); if (t) kept.delete(name); else t = await make(); kept.set(name, t); return t };
  // stand: a clip shown lighter, darker or blank, to find out where in the picture it is (see layers.py).
  const picture = (name, stand) => once(stand ? `${name} ${stand}` : name, async () => {
    let b = await createImageBitmap(await read(name, 'blob'), { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
    if (stand) { const c = new OffscreenCanvas(b.width, b.height), d = c.getContext('2d'); d.fillStyle = `rgb(${stand[1]} ${stand[1]} ${stand[1]})`; d.fillRect(0, 0, b.width, b.height); d.globalAlpha = stand[0]; d.drawImage(b, 0, 0); b.close(); b = c.transferToImageBitmap() }
    const t = tex(); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, b); g.generateMipmap(g.TEXTURE_2D); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR); b.close(); return t;
  });
  const movement = (name, m) => once(name, async () => { const t = tex(); g.texImage2D(g.TEXTURE_2D, 0, g.RG32F, m.width, m.height, 0, g.RG, g.FLOAT, new Float32Array(await read(name, 'arrayBuffer'))); return t });
  const empty = tex(); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, 1, 1, 0, g.RGBA, g.UNSIGNED_BYTE, new Uint8Array(4));
  const notes = new Set(), five = (n) => String(n).padStart(5, '0');
  const clipFrame = (name, time) => {
    const c = clips[name];
    if (!c) stop(`frame() returned a clip "${name}"; the clips are: ${Object.keys(clips).join(', ')}`);
    if (typeof time !== 'number' || !Number.isFinite(time)) stop(`frame() must return clips.${name} as the second of that clip to show; it was ${time}`);
    let n = steady(`clip ${name}`, time * c.fps) - c.first;
    if (n < 0 || n >= c.frames) { notes.add(`clip "${name}" was asked for ${n < 0 ? 'before its start' : 'past its end'} (it runs ${(c.first / c.fps).toFixed(2)} to ${((c.first + c.frames - 1) / c.fps).toFixed(2)} s): its ${n < 0 ? 'first' : 'last'} frame is held there`); n = Math.max(0, Math.min(c.frames - 1, n)) }
    return n;
  };

  // A drawing surface for type and shapes, 1920 across its longer side whatever size the film is drawn at.
  const ink = typeof P.ink === 'function' ? new OffscreenCanvas(W, H) : null, inkT = ink ? tex() : null, unit = Math.max(W, H) / 1920;
  data.ink = { width: W / unit, height: H / unit };
  for (const family of P.fonts || []) {
    if (!Object.hasOwn(job.fonts, family)) stop(`fonts: there is no "${family}" here; there are: ${Object.keys(job.fonts).join(', ')}. A typeface installed on the computer needs no entry`);
    const face = new FontFace(family, `url("${job.fonts[family]}")`, { weight: '1 1000' }); await face.load(); document.fonts.add(face);
  }

  if (words) await words.fonts();
  const uses = (name) => sources.some((text) => new RegExp(`\\b${name}\\b`).test(text));
  const sources = await Promise.all(passes.map((p) => Object.hasOwn(job.shaders, p.shader) ? read(`piece/${p.shader}`, 'text') : ''));
  const onFilm = Boolean(over && over.variants.some((v) => v.on_film)), filmed = onFilm || Boolean(over && uses('film')), edged = Boolean(over && ink && uses('edge'));
  const filmT = filmed ? target(g.RGBA8, g.UNSIGNED_BYTE) : null;
  if (filmT) { g.bindTexture(g.TEXTURE_2D, filmT.t); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR) }
  const first = await P.frame(job.start, data);
  if (!first || typeof first !== 'object') stop('frame() must return { clips: {...}, uniforms: {...} }');
  const uni = first.uniforms || {}, samplers = [...Object.keys(clips).filter((n) => !hidden.has(n)), ...Object.keys(masks), ...Object.keys(flows), ...(ink ? ['ink'] : []), ...(filmed ? ['film'] : []), ...(edged ? ['edge'] : [])];
  for (const name of Object.keys(uni)) if (!/^[A-Za-z]\w*$/.test(name) || samplers.includes(name) || ['t', 'size', 'p', 'film', 'edge'].includes(name)) stop(`uniform "${name}": that name is taken or cannot be used in a shader`);
  const targets = {}; for (const p of passes) if (p.to && !targets[p.to]) targets[p.to] = target();
  const out = target(), sum = target(), own = { t: 'float', size: 'vec2' };
  const head = ['#version 300 es', 'precision highp float;', 'precision highp int;', 'precision highp sampler2D;', 'out vec4 made_;',
    ...Object.entries(own).map(([n, t]) => `uniform ${t} ${n};`), ...[...samplers, ...Object.keys(targets)].map((n) => `uniform sampler2D ${n};`),
    ...Object.entries(uni).map(([n, v]) => { const [t, a] = typeOf(n, v); return `uniform ${t} ${n}${a};` }),
    'vec3 toLinear(vec3 c){return pow(max(c,0.),vec3(2.2));}', 'vec3 toScreen(vec3 c){return pow(max(c,0.),vec3(1./2.2));}'].join('\n') + '\n';
  const headLines = head.split('\n').length - 1;
  const compile = (type, text, file) => {
    const s = g.createShader(type); g.shaderSource(s, text); g.compileShader(s); if (g.getShaderParameter(s, g.COMPILE_STATUS)) return s;
    if (g.isContextLost()) throw new Error('drawing surface lost');
    const lines = text.split('\n'), log = (g.getShaderInfoLog(s) || '').replace(/\0/g, '').trim().split('\n').slice(0, 8);
    return stop(`${file} does not compile:\n` + log.map((l) => {
      const m = l.match(/^(ERROR|WARNING): \d+:(\d+): (.*)/); if (!m) return l;
      const n = +m[2] - headLines, there = n > 0 ? [n - 1, n, n + 1].filter((k) => k > 0 && lines[k + headLines - 1] !== undefined).map((k) => `   ${k === n ? '>' : ' '} ${k} | ${lines[k + headLines - 1]}`).join('\n') : '';
      const use = /undeclared identifier/.test(m[3]) ? `\n     (names it can use here: ${[...Object.keys(own), ...samplers, ...Object.keys(targets), ...Object.keys(uni)].join(', ')})` : '';
      return `${file} line ${n}: ${m[3]}${use}\n${there}`;
    }).join('\n'));
  };
  const vertex = compile(g.VERTEX_SHADER, '#version 300 es\nvoid main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.-1.,0,1);}', '(vertex)');
  const program = (text, file) => {
    const f = compile(g.FRAGMENT_SHADER, text, file), p = g.createProgram(); g.attachShader(p, vertex); g.attachShader(p, f); g.linkProgram(p);
    if (!g.getProgramParameter(p, g.LINK_STATUS)) stop(`${file}: ${g.getProgramInfoLog(p)}`);
    const at = {}, n = g.getProgramParameter(p, g.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const u = g.getActiveUniform(p, i); at[u.name.replace('[0]', '')] = g.getUniformLocation(p, u.name) }
    return { p, at };
  };
  // Over the film, a colour counts as much as it covers; only the last pass is the picture.
  const foot = (last) => `\nvoid main(){vec4 c=paint(gl_FragCoord.xy/size);if(any(isnan(c))||any(isinf(c)))c=vec4(1,0,1,-9);${over && last ? 'else{c.a=clamp(c.a,0.,1.);c.rgb=clamp(c.rgb,0.,1.)*c.a;}' : ''}made_=c;}\n`;
  const texts = {}; for (const p of passes) texts[p.shader] ??= Object.hasOwn(job.shaders, p.shader) ? await read(`piece/${p.shader}`, 'text') : stop(`there is no ${p.shader}`);
  const progs = passes.map((p) => {
    if (!/vec4\s+paint\s*\(\s*(in\s+)?vec2/.test(texts[p.shader])) stop(`${p.shader} must define  vec4 paint(vec2 p)`);
    return { ...program(head + texts[p.shader] + foot(!p.to), p.shader), to: p.to, shader: p.shader };
  });
  if (passes.at(-1).to) stop('the last of passes must have no "to": it is the picture');
  const small = '#version 300 es\nprecision highp float;uniform sampler2D x;uniform vec2 size;out vec4 o;';
  const addP = program(`${small}uniform float k;void main(){vec4 c=texture(x,gl_FragCoord.xy/size);bool bad=c.a<-1.;o=vec4(bad?vec3(1,0,1):clamp(c.rgb,0.,1.),${over ? 'bad?1.:c.a' : 'bad?1.:0.'})*k;}`, 'add');
  const lastP = program(`${small}${over ? 'uniform sampler2D f;uniform float on;' : ''}float r(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}void main(){vec4 c=texture(x,gl_FragCoord.xy/size);${over ? `if(on>.5){o=vec4(c.rgb+texture(f,gl_FragCoord.xy/size).rgb*(1.-c.a),1.);return;}o=c.a<.002?vec4(0):vec4(c.rgb/c.a+(r(gl_FragCoord.xy)-.5)/255.,c.a);` : 'o=vec4(c.rgb+(r(gl_FragCoord.xy)-.5)/255.,c.a>0.?0.:1.);'}}`, 'last');
  // The film's own picture at this moment, as it lies under the drawing.
  const filmP = filmed ? program(`${small}uniform mat3 v;void main(){vec2 p=(v*vec3(gl_FragCoord.xy/size,1.)).xy;o=vec4(texture(x,p).rgb,1.);}`, 'film') : null;
  const edging = edged ? edgeOf() : null;
  /** How far every place lies from the edge of what ink() drew, in shares of the picture's width, above 0 inside it:
   * seeds on the edge itself, handed on in ever smaller steps. */
  function edgeOf() {
    const s = Math.min(1, 1280 / Math.max(W, H)), w = Math.max(2, Math.round(W * s)), h = Math.max(2, Math.round(H * s));
    const near = [target(g.RGBA32F, g.FLOAT, w, h), target(g.RGBA32F, g.FLOAT, w, h)], result = target(g.RGBA16F, g.HALF_FLOAT, w, h);
    for (const one of near) { g.bindTexture(g.TEXTURE_2D, one.t); for (const k of [g.TEXTURE_MIN_FILTER, g.TEXTURE_MAG_FILTER]) g.texParameteri(g.TEXTURE_2D, k, g.NEAREST) }
    const seed = program(`${small}float a(vec2 c){return texture(x,c/size).a;}void main(){vec2 c=gl_FragCoord.xy;float m=a(c);vec2 d=vec2(a(c+vec2(1,0))-a(c-vec2(1,0)),a(c+vec2(0,1))-a(c-vec2(0,1)))*.5;float l=length(d);bool on=false;for(int i=0;i<4;i++){vec2 e=i==0?vec2(1,0):i==1?vec2(-1,0):i==2?vec2(0,1):vec2(0,-1);on=on||(a(c+e)>=.5)!=(m>=.5);}o=on?vec4(c+(l>1e-4?d/l*clamp((.5-m)/l,-1.,1.):vec2(0)),1,1):vec4(-1e5,-1e5,0,0);}`, 'edge');
    const hand = program(`${small}uniform float k;void main(){vec2 c=gl_FragCoord.xy;vec4 b=vec4(-1e5,-1e5,0,0);float m=1e20;for(int i=-1;i<2;i++)for(int j=-1;j<2;j++){ivec2 q=ivec2(c)+ivec2(i,j)*int(k);if(q.x<0||q.y<0||q.x>=int(size.x)||q.y>=int(size.y))continue;vec4 n=texelFetch(x,q,0);float d=dot(n.xy-c,n.xy-c);if(n.z>0.&&d<m){m=d;b=n;}}o=b;}`, 'edge');
    const far = program(`${small}uniform sampler2D y;void main(){vec2 c=gl_FragCoord.xy;vec4 n=texture(x,c/size);float d=n.z>0.?length(n.xy-c)/size.x:9.;o=vec4(texture(y,c/size).a>=.5?d:-d);}`, 'edge');
    const step = (p, from, into, k = 0) => { g.useProgram(p.p); g.bindFramebuffer(g.FRAMEBUFFER, into.f); g.viewport(0, 0, w, h); g.disable(g.BLEND); g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, from); g.uniform1i(p.at.x, 0); g.uniform2f(p.at.size, w, h); if ('k' in p.at) g.uniform1f(p.at.k, k); g.drawArrays(g.TRIANGLES, 0, 3) };
    return () => {
      step(seed, inkT, near[0]); let a = 0;
      for (let k = 2 ** Math.ceil(Math.log2(Math.max(w, h))) / 2; k >= 1; k /= 2) { step(hand, near[a].t, near[1 - a], k); a = 1 - a }
      g.useProgram(far.p); g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, inkT); g.uniform1i(far.at.y, 1); step(far, near[a].t, result); return result.t;
    };
  }
  const final = target(g.RGBA8, g.UNSIGNED_BYTE), unused = Object.keys(uni).filter((n) => !progs.some((p) => n in p.at));
  if (unused.length) notes.add(`no shader uses: ${unused.join(', ')}`);

  const [rx, ry, rw, rh] = job.region ? (([x, y, w, h]) => { const a = Math.max(0, Math.floor(x * W)), b = Math.max(0, Math.floor(y * H)); return [a, b, Math.min(W - a, Math.ceil(w * W)), Math.min(H - b, Math.ceil(h * H))] })(job.region) : [0, 0, W, H];
  const px = new Uint8ClampedArray(rw * rh * 4), nan = [], paper = new OffscreenCanvas(rw, rh), sheet = paper.getContext('2d');
  const usesT = progs.some((p) => 't' in p.at) || Boolean(ink);
  // The same moments may be asked for several times over, each time with other clips standing out.
  const stands = over ? over.variants.map((v) => v.stand || null) : job.stands || [null];
  const fixedFor = (stand, at) => JSON.stringify([3, W, H, FPS, rx, ry, rw, rh, samples, shutter, head, passes.map((p) => [p.to || '', texts[p.shader]]), samplers.map((n) => clips[n]?.key ?? job.materials[n]?.id ?? n), ink ? [source, P.fonts || []] : '', ...(stand ? [stand] : []), ...(over ? [over.variants[at], over.key, filmed, edged] : [])]), fixed = stands.map(fixedFor);
  const cells = target(g.RGBA8, g.UNSIGNED_BYTE, Math.max(1, Math.ceil(rw / 8)), Math.max(1, Math.ceil(rh / 8))), cell = new Uint8Array(cells.w * cells.h * 4), other = samples > 2 ? target() : null;
  const diffP = program(`${small}uniform sampler2D y;uniform vec4 r;void main(){vec3 m=vec3(0);vec2 c=r.xy+floor(gl_FragCoord.xy)*8.;for(int i=0;i<4;i++)for(int j=0;j<4;j++){vec2 p=(c+vec2(i,j)*2.+.5)/size;m=max(m,abs(clamp(texture(x,p).rgb,0.,1.)-clamp(texture(y,p).rgb,0.,1.)));}o=vec4(m*8.,1.);}`, 'diff');
  const timing = new Map(), slow = []; let reused = 0, spent = 0;

  // A clip whose speed does not take the same number of its frames each time moves in unequal steps.
  if (job.times.length > 8) for (const n of Object.keys(clips)) {
    if (hidden.has(n)) continue;
    const c = clips[n], odd = []; let past = null;
    for (const T of job.times) {
      const x = ((await P.frame(T, data)).clips || {})[n], now = typeof x === 'number' && Number.isFinite(x) ? x * c.fps : null;
      if (now !== null && past) { const step = Math.round(now) - Math.round(past[0]), want = now - past[0]; if (past[1] !== null && Math.abs(want - past[2]) < 0.08 * Math.abs(want) && want > 0.2 && step !== past[1]) odd.push([T, step, past[1]]); past = [now, step, want] } else past = now === null ? null : [now, null, 0];
    }
    if (odd.length > 4) notes.add(`clip "${n}" does not take the same number of its frames each time (${odd[0][2]} then ${odd[0][1]}, ${odd.length} changes from t=${odd[0][0].toFixed(2)} to ${odd.at(-1)[0].toFixed(2)}), so what moves in it goes in unequal steps: with ${c.fps.toFixed(2)} frames a second it takes the same number at speeds that are multiples of ${(FPS / c.fps).toFixed(2)}, or make up the rest from its flow`);
  }

  // The film's own clock beside the piece's: footage slowed to a stop before the cut or the end, where the film goes on
  // at its own speed, stops and sets off again however smoothly the piece itself eases.
  if (job.times.length > 8 && job.times.at(-1) - job.times[0] < job.times.length / FPS) for (const n of Object.keys(clips)) {
    if (hidden.has(n)) continue;
    const pace = []; let past = null;
    for (const T of [...job.times, job.duration / FPS, (job.duration + 1) / FPS]) {
      const own = data.shown(n, T).time, over = T > job.times.at(-1), x = over ? (past ? own : null) : ((await P.frame(T, data)).clips || {})[n];
      if (typeof x !== 'number' || !Number.isFinite(x)) { past = null; continue }
      if (over && job.times.at(-1) < (job.duration - 1.5) / FPS) break;
      if (past) pace.push([T, (x - past[0]) / Math.max(1e-6, own - past[1])]);
      past = [x, own];
    }
    for (let k = 1; k < pace.length - 1; k++) {
      const [T, now] = pace[k], next = (pace[k + 1][1] + (pace[k + 2] ?? pace[k + 1])[1]) / 2;
      if (now < 0.4 && now >= 0 && next > 0.75 && pace[k - 1][1] < 0.6) { notes.add(`clip "${n}" itself is slowed to ${now.toFixed(2)} of the film's speed at t=${T.toFixed(2)} and runs at ${next.toFixed(2)} right after: what moves in it stops and sets off again. Let its seconds run on at the film's speed (data.shown) and ease only what you add`); break }
      if (next > 4 && next > 3 * Math.max(1, now)) { notes.add(`clip "${n}" jumps ahead in its own time at t=${pace[k + 1][0].toFixed(2)}`); break }
    }
  }

  // Everything the script says is asked first: its mistakes show before anything is drawn, and only the footage frames
  // that will be read are taken out of the footage.
  const left = [], reads = Object.fromEntries(Object.keys(clips).map((n) => [n, new Set()])), used = (n) => hidden.has(n) ? filmed : progs.some((p) => n in p.at);
  for (let which = 0; which < (over ? stands.length : 1); which++) for (let i = 0; i < job.times.length; i++) {
    if (words) words.dress(which);
    const T = job.times[i], moments = [], at = (s) => T + (samples > 1 ? ((s + 0.5) / samples - 0.5) * shutter / FPS : 0);
    // Footage run so fast that a frame passes over several of its frames blends them as a shutter does; slower than
    // that, one footage frame is shown for the whole frame and only what the piece moves is blurred.
    middle.asked = {}; middle.held = false;
    if (samples > 1) {
      const [a, b, mid] = [await P.frame(at(0), data), await P.frame(at(samples - 1), data), (middle.asked = {}, await P.frame(T, data))].map((f) => f?.clips || {});
      const fast = Object.keys(mid).some((n) => [a[n], b[n], mid[n]].every(Number.isFinite) && Math.abs(b[n] - a[n]) * clips[n]?.fps >= 3);
      for (const [n, x] of Object.entries(mid)) if (Number.isFinite(x) && clips[n]) middle.note(`clip ${n}`, x * clips[n].fps);
      middle.held = !fast;
    }
    for (let s = 0; s < samples; s++) {
      const t = at(s), f = await P.frame(t, data), u = f.uniforms || {};
      for (const n of Object.keys(uni)) if (!(n in u)) stop(`frame() did not return uniform "${n}" at t=${t.toFixed(3)}, but did at the start: return the same names every time`);
      for (const [n, v] of Object.entries(u)) { if (!(n in uni)) stop(`uniform "${n}" appears at t=${t.toFixed(3)} but not at the start: return the same names every time`); finite(n, v, t); if (typeOf(n, v).join() !== typeOf(n, uni[n]).join()) stop(`uniform "${n}" changes its kind or length at t=${t.toFixed(3)}: from ${typeOf(n, uni[n]).join('')} to ${typeOf(n, v).join('')}`) }
      const frames = {}; for (const [n, x] of Object.entries(f.clips || {})) if (x !== undefined && x !== null) frames[n] = clipFrame(n, x);
      // The film under it is the same for every moment of the frame.
      let view; if (over) { const now = data.film(T); frames[now.clip] = clipFrame(now.clip, now.time); view = now.view }
      moments.push({ t, frames, u, ...(over ? { view } : {}) });
    }
    const said = JSON.stringify(moments.map(({ t, frames, u, view }) => [usesT ? t : 0, frames, u, ...(filmed ? [view] : [])]));
    for (const [v, stand] of stands.entries()) {
      if (over && v !== which) continue;
      const place = v * job.times.length + i, id = await hash(fixed[v] + said);
      if ((await fetch(`kept/${id}.${SUFFIX}`, { method: 'HEAD' })).ok) { reused++; await save(place, id, new ArrayBuffer(0)); continue }
      left.push({ i: place, T, moments, id, stand, v });
      for (const { frames } of moments) for (const [n, k] of Object.entries(frames)) if (used(n)) reads[n].add(k);
    }
  }
  const wants = Object.fromEntries(Object.entries(reads).filter(([, all]) => all.size).map(([n, all]) => [n, [...all].sort((a, b) => a - b)]));
  if (Object.keys(wants).length) { const brought = await need(wants); if (brought.error) stop(brought.error) }

  for (const { i, T, moments, id, stand, v } of left) {
    const began = performance.now();
    if (words) words.dress(v);
    if (filmed) {
      const [{ frames, view }] = moments, n = Object.keys(frames).find((name) => hidden.has(name));
      g.useProgram(filmP.p); g.bindFramebuffer(g.FRAMEBUFFER, filmT.f); g.viewport(0, 0, W, H); g.disable(g.BLEND); const shown = await picture(`clip/${n}/${five(frames[n] + 1)}.jpg`, (stand || {})[n]);
      g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, shown); g.uniform1i(filmP.at.x, 0); g.uniform2f(filmP.at.size, W, H); g.uniformMatrix3fv(filmP.at.v, true, view); g.drawArrays(g.TRIANGLES, 0, 3);
      g.bindTexture(g.TEXTURE_2D, filmT.t); g.generateMipmap(g.TEXTURE_2D);
    }
    const draw = async ({ t, frames, u }, into) => {
      const bound = filmed ? { film: filmT.t } : {};
      for (const n of Object.keys(clips)) if (!hidden.has(n)) bound[n] = n in frames && used(n) ? await picture(`clip/${n}/${five(frames[n] + 1)}.jpg`, (stand || {})[n]) : empty;
      for (const [n, m] of [...Object.entries(masks), ...Object.entries(flows)]) {
        bound[n] = empty; if (!used(n)) continue;
        const c = Object.keys(clips).find((x) => clips[x].item === m.item && x in frames); if (c === undefined) continue;
        const k = Math.round((frames[c] + clips[c].first) / clips[c].fps * m.fps) - m.first;
        if (k < 0 || k >= m.count) { notes.add(`"${n}" covers ${(m.first / m.fps).toFixed(2)} to ${((m.first + m.count - 1) / m.fps).toFixed(2)} s of clip "${c}"; outside that it is all 0`); continue }
        bound[n] = m.kind === 'flow' ? await movement(`material/${n}/${five(k)}.f32`, m) : await picture(`material/${n}/${five(k)}.png`, (stand || {})[n]);
      }
      if (ink) { const c = ink.getContext('2d'); c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, W, H); c.scale(unit, unit); c.save(); P.ink(c, t, data); c.restore(); g.bindTexture(g.TEXTURE_2D, inkT); g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, ink); g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); bound.ink = inkT; if (edging) bound.edge = edging() }
      for (const p of progs) {
        const to = p.to ? targets[p.to] : into; g.useProgram(p.p); g.bindFramebuffer(g.FRAMEBUFFER, to.f); g.viewport(0, 0, W, H); g.disable(g.BLEND);
        if (p.to && p.to in p.at) stop(`${p.shader} reads "${p.to}" while drawing into it: draw into another name`);
        let slot = 0; for (const n of [...samplers, ...Object.keys(targets)]) { if (!(n in p.at)) continue; g.activeTexture(g.TEXTURE0 + slot); g.bindTexture(g.TEXTURE_2D, bound[n] || targets[n].t); g.uniform1i(p.at[n], slot++) }
        g.activeTexture(g.TEXTURE0); if ('t' in p.at) g.uniform1f(p.at.t, t); g.uniform2f(p.at.size, W, H);
        for (const [n, v] of Object.entries(u)) { if (!(n in p.at)) continue; const [type, list] = typeOf(n, v), l = p.at[n]; if (type === 'bool') g.uniform1i(l, v ? 1 : 0); else if (type === 'float') { if (list) g.uniform1fv(l, v); else g.uniform1f(l, v) } else if (type === 'mat3') g.uniformMatrix3fv(l, true, v); else g[`uniform${type[3]}fv`](l, Array.from(v).flat()) }
        if (!p.to && job.region) { g.enable(g.SCISSOR_TEST); g.scissor(rx, ry, rw, rh) }
        const from = timing.has(p) ? 0 : performance.now(); g.drawArrays(g.TRIANGLES, 0, 3); g.disable(g.SCISSOR_TEST);
        if (from) { g.readPixels(0, 0, 1, 1, g.RGBA, g.FLOAT, new Float32Array(4)); timing.set(p, performance.now() - from) }
      }
    };
    const lay = (from, share) => { g.useProgram(addP.p); g.bindFramebuffer(g.FRAMEBUFFER, sum.f); g.viewport(0, 0, W, H); g.enable(g.BLEND); g.blendFunc(g.ONE, g.ONE); g.bindTexture(g.TEXTURE_2D, from.t); g.uniform1i(addP.at.x, 0); g.uniform1f(addP.at.k, share); g.uniform2f(addP.at.size, W, H); g.drawArrays(g.TRIANGLES, 0, 3); g.disable(g.BLEND) };
    g.bindFramebuffer(g.FRAMEBUFFER, sum.f); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT);
    if (samples < 3) for (const m of moments) { await draw(m, out); lay(out, 1 / samples) }
    else { // Where the first and the last moment look the same, those between do too.
      await draw(moments[0], out); await draw(moments[samples - 1], other);
      g.useProgram(diffP.p); g.bindFramebuffer(g.FRAMEBUFFER, cells.f); g.viewport(0, 0, cells.w, cells.h); g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, other.t); g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, out.t);
      g.uniform1i(diffP.at.x, 0); g.uniform1i(diffP.at.y, 1); g.uniform4f(diffP.at.r, rx, ry, rw, rh); g.uniform2f(diffP.at.size, W, H); g.drawArrays(g.TRIANGLES, 0, 3); g.readPixels(0, 0, cells.w, cells.h, g.RGBA, g.UNSIGNED_BYTE, cell);
      let most = 0; for (let k = 0; k < cell.length; k++) if (k % 4 < 3 && cell[k] > most) most = cell[k];
      if (most / 8 <= 3) { lay(out, 0.5); lay(other, 0.5) } else { lay(out, 1 / samples); lay(other, 1 / samples); for (let k = 1; k < samples - 1; k++) { await draw(moments[k], out); lay(out, 1 / samples) } }
    }
    g.useProgram(lastP.p); g.bindFramebuffer(g.FRAMEBUFFER, final.f); g.viewport(0, 0, W, H); g.bindTexture(g.TEXTURE_2D, sum.t); g.uniform1i(lastP.at.x, 0); g.uniform2f(lastP.at.size, W, H); if (over) { g.uniform1f(lastP.at.on, over.variants[v].on_film ? 1 : 0); g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, filmT ? filmT.t : empty); g.uniform1i(lastP.at.f, 1); g.activeTexture(g.TEXTURE0) } g.drawArrays(g.TRIANGLES, 0, 3);
    g.readPixels(rx, ry, rw, rh, g.RGBA, g.UNSIGNED_BYTE, new Uint8Array(px.buffer));
    const error = g.getError(); if (error || lost || g.isContextLost()) throw new Error(`the graphics card gave up at t=${T.toFixed(3)} (GL ${error})`);
    let bad = 0; if (over) { for (let k = 0; k < px.length; k += 4) if (px[k + 3] === 255 && px[k] === 255 && px[k + 1] < 2 && px[k + 2] === 255) bad++ } else for (let k = 3; k < px.length; k += 4) if (px[k] === 0) { bad++; px[k] = 255 }
    if (bad) nan.push([T, bad / (rw * rh)]);
    sheet.putImageData(new ImageData(px, rw, rh), 0, 0);
    await save(i, id, await (await paper.convertToBlob(over ? { type: 'image/png' } : { type: 'image/jpeg', quality: 0.97 })).arrayBuffer());
    while (kept.size > 30) { const [k, o] = kept.entries().next().value; kept.delete(k); g.deleteTexture(o) }
    const took = performance.now() - began; spent += took; slow.push([took, T]);
  }
  if (nan.length) notes.add(`the shader made values that are not numbers (dividing by 0, sqrt or pow of a negative) at t=${nan.slice(0, 5).map(([t, b]) => `${t.toFixed(2)} s (${(b * 100).toFixed(1)}% of the picture)`).join(', ')}${nan.length > 5 ? ` and ${nan.length - 5} more frames` : ''}; those pixels are magenta`);
  return { ok: true, ...(words ? { words: words.told() } : {}), card, notes: [...notes], reused, drawn: slow.length, ms: slow.length ? spent / slow.length : 0, slowest: slow.sort((a, b) => b[0] - a[0])[0] || null, passes: [...timing].map(([p, ms]) => [p.shader, ms]) };
}

run().then(done, (error) => {
  if (error instanceof Told) return done({ error: error.message });
  const at = (error?.stack || '').match(/piece\.mjs[^:\s)]*:(\d+):(\d+)/);
  return at ? done({ error: `${error.name}: ${error.message}\n${shown(+at[1], +at[2])}` }) : done({ error: String(error?.message ?? error), broke: true });
});
