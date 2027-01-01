import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { tipPlace } = createSourceLoader()('Tip.tsx')
const box = (left, top, width, height) => ({ left, top, right: left + width, bottom: top + height })
const view = { width: 1280, height: 760 }, size = { width: 120, height: 24 }
const meets = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom
const at = (place) => box(place.left, place.top, size.width, size.height)

test('a tip never lies on the bar its button is in, nor on the tabs under that bar', () => {
  const bar = box(0, 0, 1280, 48), tabs = box(980, 80, 260, 36)
  for (const x of [4, 300, 1000, 1244]) {
    const place = tipPlace(box(x, 8, 32, 32), bar, size, [tabs], view)
    assert.ok(!meets(at(place), bar) && !meets(at(place), tabs))
    assert.ok(place.left >= 8 && place.left + size.width <= view.width - 8)
  }
})

test('a tip goes to the side where nothing is pressed or written into', () => {
  const field = box(400, 340, 400, 60), button = box(560, 300, 60, 32)
  assert.equal(tipPlace(button, null, size, [field], view).place, 'above')
  assert.equal(tipPlace(box(560, 730, 60, 28), null, size, [], view).place, 'above')
  assert.equal(tipPlace(button, null, size, [field, box(400, 240, 400, 50)], view).place, 'right')
})
