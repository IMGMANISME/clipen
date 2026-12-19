import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { ZOOM_MAX, clampZoom, stepZoom, wheelZoom, pinchZoom, anchoredScroll, zoomFactor } = createSourceLoader()('timelineZoom')

test('zoom stays between the whole film and its largest step', () => {
  assert.equal(clampZoom(-1), 0)
  assert.equal(clampZoom(99), ZOOM_MAX)
  assert.equal(clampZoom(Number.NaN), 0)
})

test('+ and − move to the next whole step, even from between steps', () => {
  assert.equal(stepZoom(0, 1), 1)
  assert.equal(stepZoom(1.4, 1), 2)
  assert.equal(stepZoom(1.4, -1), 1)
  assert.equal(stepZoom(2, -1), 1)
  assert.equal(stepZoom(0, -1), 0)
  assert.equal(stepZoom(ZOOM_MAX, 1), ZOOM_MAX)
})

test('a wheel with Cmd/Ctrl and a pinch zoom in and out', () => {
  assert.ok(wheelZoom(2, -50) > 2)
  assert.ok(wheelZoom(2, 50) < 2)
  assert.equal(wheelZoom(2, 3, 1), clampZoom(2 - 48 / 100))
  assert.equal(pinchZoom(1, 2), 2)
  assert.equal(pinchZoom(1, .5), 0)
  assert.equal(pinchZoom(5, 8), ZOOM_MAX)
})

test('zooming keeps the playhead where it was on screen', () => {
  // The playhead at 10 s, 20 px/s, scrolled 100 px: it sits 100 px in. At 40 px/s it should still sit 100 px in.
  assert.equal(anchoredScroll(10, 20, 40, 100, 10000), 300)
  // Never past either end of the scroll.
  assert.equal(anchoredScroll(2, 20, 10, 0, 10000), 0)
  assert.equal(anchoredScroll(100, 20, 40, 0, 500), 500)
})

test('the toolbar names the enlargement', () => {
  assert.equal(zoomFactor(1), '2')
  assert.equal(zoomFactor(1.5), '2.8')
  assert.equal(zoomFactor(6), '64')
})
