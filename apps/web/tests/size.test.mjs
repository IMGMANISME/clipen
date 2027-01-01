// One line of index.css says how large the page is drawn; every other length goes along with it.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { inRem, rem } from '../inRem.ts'
import { createSourceLoader } from './sourceLoader.mjs'

test('a length follows the size of the page, a hairline and what is inside a url() do not', () => {
  assert.equal(rem('12px -8px 0 2px'), '0.75rem -0.5rem 0 0.125rem')
  assert.equal(rem('1px solid var(--line)'), '1px solid var(--line)')
  assert.equal(rem(`url("data:image/svg+xml,%3Csvg width='12px'%3E") right 10px center / 12px`), `url("data:image/svg+xml,%3Csvg width='12px'%3E") right 0.625rem center / 0.75rem`)
})

test('how narrow a part is to be laid out another way goes along too, so the tools under an upright film stay in view on a large screen', () => {
  const part = { name: 'container', params: '(max-width: 385px)' }, page = { name: 'media', params: '(max-width: 960px)' }
  inRem.AtRule(part); inRem.AtRule(page)
  assert.deepEqual([part.params, page.params], ['(max-width: 24.0625rem)', '(max-width: 960px)'])
})

test('a page is as large as its window allows: laid out for a 14-inch screen, larger on a large one, never smaller than it was', () => {
  const css = readFileSync(new URL('../src/index.css', import.meta.url), 'utf8')
  const [, least, w0, wide, h0, high, most] = css.match(/:root \{ font-size: clamp\((\S+)px, min\((\S+)px \+ (\S+)vw, (\S+)px \+ (\S+)vh\), (\S+)px\); \}/).map(Number)
  const at = (w, h) => Math.max(least, Math.min(most, w0 + wide * w / 100, h0 + high * h / 100))
  for (const [w, h, size] of [[1512, 945, 17], [1512, 850, 17], [2560, 1440, 22.72], [1100, 760, 16], [1280, 800, 16], [960, 640, 16]]) assert.ok(Math.abs(at(w, h) - size) < .15, `${w}x${h}: ${at(w, h)}`)
})

test('what is reckoned in the code goes along: the column beside an upright film keeps room for the larger tools', () => {
  const at = (size) => createSourceLoader({ './size': { px: (length) => length * size } })('reviewLayout').uprightStageWidth(1500, 3000, 9, 16)
  assert.equal(at(1) - at(1.5), 330)
})

test('what was dragged on a large screen is as large the next time', () => {
  const { parseReviewLayout } = createSourceLoader()('reviewLayout')
  assert.equal(parseReviewLayout(JSON.stringify({ portrait: { timelineHeight: 984, timelineByHand: true } })).portrait.timelineHeight, 984)
})

test('a shot that is chosen shows the same pictures in the timeline as before', () => {
  const css = readFileSync(new URL('../src/index.css', import.meta.url), 'utf8')
  assert.match(css, /\.is-shot \.nle-clip\.is-selected \{ background-size: auto 100%; background-repeat: repeat-x; \}/)
})
