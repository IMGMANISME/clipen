// Run in the page: every piece of text that shows, with what it stands on, where the two are too alike. Text on a film or a still of one is
// left out (its ground cannot be told from the styles). Answers [{text, ratio, ink, ground, where}], the least first.
(() => {
  const parse = (c) => {
    const srgb = c.match(/^color\(srgb ([\d.e-]+) ([\d.e-]+) ([\d.e-]+)(?: \/ ([\d.]+))?/)
    if (srgb) return [srgb[1] * 255, srgb[2] * 255, srgb[3] * 255, srgb[4] === undefined ? 1 : +srgb[4]]
    const v = (c.match(/[\d.]+/g) ?? [0, 0, 0, 0]).map(Number)
    return [v[0], v[1], v[2], v[3] === undefined ? 1 : v[3]]
  }
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1)
  const light = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4 }); return .2126 * r + .7152 * g + .0722 * b }
  const ratio = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + .05) / (y + .05) }
  const picture = (el) => el.matches('img, video, canvas, iframe, .is-shot .nle-clip, .template-cover, .rv-stage')
  const ground = (el) => {
    const rows = []; let faint = 1
    for (let at = el; at; at = at.parentElement) {
      if (picture(at)) return null
      const style = getComputedStyle(at); const own = parse(style.backgroundColor)
      if (own[3] > 0) { rows.push(own); if (own[3] === 1) break }
      faint *= +style.opacity
    }
    let base = parse(getComputedStyle(document.documentElement).backgroundColor)
    for (const own of rows.reverse()) base = over(own, base)
    return [base, faint]
  }
  const found = []
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  while (walk.nextNode()) {
    const text = walk.currentNode.data.trim(); const el = walk.currentNode.parentElement
    if (!text || !el || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue
    const box = el.getBoundingClientRect(); if (box.width < 2 || box.height < 2) continue
    const g = ground(el); if (!g) continue
    const style = getComputedStyle(el); const ink = parse(style.color)
    const r = ratio(over(ink, g[0]), g[0]); const big = parseFloat(style.fontSize) >= 24 || (parseFloat(style.fontSize) >= 18.7 && +style.fontWeight >= 700)
    const off = el.closest(':disabled, [aria-disabled=true], .is-disabled')
    if (r < (off ? 3 : big ? 3 : 4.5)) found.push({ text: text.slice(0, 24), ratio: +r.toFixed(2), ink: ink.map(Math.round).join(), ground: g[0].slice(0, 3).map(Math.round).join(), where: `${el.tagName.toLowerCase()}.${el.className?.baseVal ?? el.className}`.slice(0, 60) })
  }
  const lines = []
  for (const el of document.querySelectorAll('input:not([type=range],[type=checkbox],[type=radio],[type=hidden]), textarea, select, [aria-checked=true], [aria-pressed=true], [aria-selected=true], .nle-playhead, .nle-marker, .nle-clip')) {
    if (!el.checkVisibility() || el.closest('.is-shot')) continue
    const style = getComputedStyle(el); const g = el.parentElement && ground(el.parentElement); if (!g) continue
    const edge = parseFloat(style.borderTopWidth) ? parse(style.borderTopColor) : parse(style.backgroundColor); if (!edge[3]) continue
    const r = ratio(over(edge, g[0]), g[0]); if (r < 3) lines.push({ line: +r.toFixed(2), edge: edge.map(Math.round).join(), ground: g[0].slice(0, 3).map(Math.round).join(), where: `${el.tagName.toLowerCase()}.${el.className}`.slice(0, 60) })
  }
  const once = (rows) => [...new Map(rows.map((row) => [row.where + (row.ink ?? row.edge), row])).values()]
  return JSON.stringify({ text: once(found).sort((a, b) => a.ratio - b.ratio), lines: once(lines).sort((a, b) => a.line - b.line).slice(0, 12) }, null, 1)
})()
