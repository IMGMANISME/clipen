import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import { createSourceLoader } from './sourceLoader.mjs'

const { shownAs } = createSourceLoader()('look')
const at = (name) => readFileSync(new URL(name, import.meta.url), 'utf8')

test('the look follows the computer until one is picked, and what stands before the page says the same', () => {
  const early = at('../public/look.js')
  for (const light of [true, false]) {
    for (const pick of ['system', 'light', 'dark']) {
      const dataset = {}
      vm.runInNewContext(early, {
        localStorage: { getItem: () => (pick === 'system' ? null : pick) }, matchMedia: () => ({ matches: light }), document: { documentElement: { dataset } },
      })
      assert.equal(dataset.look, shownAs(pick, light))
      assert.equal(shownAs(pick, light), pick === 'system' ? (light ? 'light' : 'dark') : pick)
    }
  }
  const dataset = {}
  vm.runInNewContext(early, { localStorage: { getItem() { throw new Error('no storage') } }, matchMedia: () => ({ matches: false }), document: { documentElement: { dataset } } })
  assert.equal(dataset.look, 'dark')
})

test('the light look only gives other colours to names the dark one has', () => {
  const css = at('../src/index.css')
  const block = (start) => css.slice(css.indexOf('{', start) + 1, css.indexOf('\n}', start))
  const names = (text) => [...text.matchAll(/^\s*(--[\w-]+):/gm)].map((one) => one[1])
  const start = css.indexOf(":root[data-look='light'] {")
  assert.ok(start > 0)
  const dark = new Set(names(css.slice(0, start)))
  const light = names(block(start))
  assert.ok(light.length > 30)
  assert.deepEqual(light.filter((name) => !dark.has(name)), [])
})
