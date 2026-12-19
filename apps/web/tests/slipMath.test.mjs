import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const slip = createSourceLoader()('slipMath')
const { slipFromDrag, clampSlip, slipEdge, slipLabel, slippedSource } = slip

test('dragging right brings in earlier footage, left later footage, as with an editing app', () => {
  // 100px a second at 30 fps: 50px is half a second, 15 frames.
  assert.equal(slipFromDrag(0, 50, 100, 30), -15)
  assert.equal(slipFromDrag(0, -50, 100, 30), 15)
  assert.equal(slipFromDrag(10, -100, 100, 30), 40)
  assert.equal(slipFromDrag(7, 0, 100, 30), 7)
  assert.equal(slipFromDrag(7, 50, 0, 30), 7)
})

test('a slip stays inside the footage and lands on whole frames', () => {
  assert.equal(clampSlip(-80, 30, 60), -30)
  assert.equal(clampSlip(80, 30, 60), 60)
  assert.equal(clampSlip(12.6, 30, 60), 13)
  assert.equal(clampSlip(5, 0, 0), 0)
  assert.equal(clampSlip(-5, -3, 10), 0)
  assert.ok(Object.is(clampSlip(-0.2, 30, 60), 0))
})

test('the slip says when it reaches either end of the footage', () => {
  assert.equal(slipEdge(-30, 30, 60), 'start')
  assert.equal(slipEdge(60, 30, 60), 'end')
  assert.equal(slipEdge(0, 30, 60), null)
  assert.equal(slipEdge(0, 0, 0), 'both')
  assert.equal(slipEdge(0, 0, 60), 'start')
})

test('the offset reads as signed minutes, seconds and frames', () => {
  assert.equal(slipLabel(35, 30), '+0:01:05')
  assert.equal(slipLabel(-35, 30), '−0:01:05')
  assert.equal(slipLabel(0, 30), '±0:00:00')
  assert.equal(slipLabel(60 * 24 + 3, 24), '+1:00:03')
  assert.equal(slipLabel(30, 29.97), '+0:01:00')
})

test('the shot keeps its length and reads a moved stretch of its footage', () => {
  assert.deepEqual(slippedSource(12, 30, 90, 30), [13, 16])
  assert.deepEqual(slippedSource(12, -60, 90, 30), [10, 13])
})

test('the film-shaped part of a source frame matches the export crop', () => {
  // A 16:9 source in a 9:16 film: full height, a centred upright slice.
  const middle = slip.coverCrop(1920, 1080, { aspect: 9 / 16, x: .5, y: .5 })
  assert.equal(middle.height, 1080)
  assert.ok(Math.abs(middle.width - 607.5) < 1e-6)
  assert.ok(Math.abs(middle.x - (1920 - 607.5) / 2) < 1e-6)
  // Kept to the left edge, and an upright source in a wide film kept at the top.
  assert.equal(slip.coverCrop(1920, 1080, { aspect: 9 / 16, x: 0, y: .5 }).x, 0)
  const top = slip.coverCrop(1080, 1920, { aspect: 16 / 9, x: .5, y: 0 })
  assert.equal(top.y, 0); assert.equal(top.width, 1080)
  // No shape: the whole frame.
  assert.deepEqual(slip.coverCrop(640, 480), { x: 0, y: 0, width: 640, height: 480 })
})
