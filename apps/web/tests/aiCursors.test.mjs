import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { place, stateOf } = createSourceLoader()('AiCursors')
const page = { left: 0, top: 0, right: 1000, bottom: 600 }
const box = (left, top, width, height) => ({ left, top, right: left + width, bottom: top + height })
const over = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom
const tag = (spot, wide = 100) => box(spot.x + spot.tag.x, spot.y + spot.tag.y, spot.small ? 24 : wide, 24)

test('the name stands on no words where there is room for it somewhere', () => {
  const tip = { x: 500, y: 300 }
  for (const words of [[box(515, 300, 200, 40)], [box(515, 260, 200, 90)], [box(300, 260, 180, 90), box(515, 300, 200, 60)]]) {
    const spot = place([tip], 100, words, page)
    assert.equal(spot.small, false)
    assert.ok(words.every((one) => !over(tag(spot), one)), JSON.stringify(spot))
  }
})

test('with words all around it only the mark of the AI is left', () => {
  const words = [box(300, 200, 190, 200), box(545, 200, 300, 200)]
  assert.equal(place([{ x: 500, y: 300 }], 100, words, page).small, true)
})

test('it stays inside the page', () => {
  for (const tip of [{ x: 985, y: 300 }, { x: 990, y: 590 }, { x: 5, y: 5 }, { x: 4, y: 590 }]) {
    const at = tag(place([tip], 100, [], page))
    assert.ok(at.left >= 0 && at.right <= 1000 && at.top >= 0 && at.bottom <= 600, JSON.stringify(at))
  }
})

test('it breathes only while the AI thinks, and dims once it is silent', () => {
  const at = Date.parse('2026-12-29T00:00:00Z'), ai = (doing) => ({ doing, since: new Date(at).toISOString(), at: new Date(at).toISOString(), speaks: true })
  assert.equal(stateOf(ai('thinking'), at + 5000), 'thinking')
  assert.equal(stateOf(ai('tool'), at + 5000), 'working')
  assert.equal(stateOf(ai('thinking'), at + 400_000), 'quiet')
})
