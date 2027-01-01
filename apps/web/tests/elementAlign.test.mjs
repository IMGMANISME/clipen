import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const { align } = load('elementAlign')
const { elementSpans, groupComponentTracks } = load('timelineTracks')
const canvas = { width: 1920, height: 1080 }

test('what is near a line is pulled to it, what is not stays', () => {
  assert.deepEqual(align([805, 300, 300, 100], canvas, [], 12), { x: 810, y: 300, guides: [{ axis: 'x', at: 960, kind: 'middle' }] })
  assert.deepEqual(align([700, 300, 300, 100], canvas, [], 12), { x: 700, y: 300, guides: [] })
  assert.deepEqual(align([805, 300, 300, 100], canvas, [], 0), { x: 805, y: 300, guides: [] })
})

test('edges meet the picture, its safe area and the edges of other things; middles meet middles', () => {
  assert.equal(align([5, 60, 300, 100], canvas, [], 12).x, 0)
  assert.deepEqual(align([100, 60, 300, 100], canvas, [], 12), { x: 96, y: 54, guides: [{ axis: 'x', at: 96, kind: 'safe' }, { axis: 'y', at: 54, kind: 'safe' }] })
  // Its right edge against another's left one, and its middle on another's middle.
  const to = align([395, 498, 200, 40], canvas, [[600, 500, 100, 30]], 12)
  assert.deepEqual([to.x, to.y], [400, 500])
  assert.equal(align([400, 700, 200, 100], canvas, [[600, 740, 100, 30]], 12).y, 705)
})

test('what is drawn into a film lies on tracks by what it is, and only what stands by itself can be taken up', () => {
  const at = { start_frame: 0, duration_frames: 30 }
  const { spans, captions, music } = elementSpans([
    { id: 'a', kind: 'words', name: 'title', text: '光影 轉場', at: 12, ...at }, { id: 'b', kind: 'graphic', name: 'sun', held: 'follows', ...at },
    { id: 'c', kind: 'join', name: '', ...at }, { id: 'd', kind: 'shot', name: '', does: ['camera', 'speed'], ...at },
    { id: 'e', kind: 'caption', name: '', text: '走吧', ...at }, { id: 'f', kind: 'music', name: 'one', text: 'Song', ...at }], (zh) => zh)
  assert.deepEqual(groupComponentTracks(spans, (zh) => zh).map((track) => [track.category, track.spans.map((span) => span.label)]),
    [['transition', ['轉場']], ['title_card', ['光影 轉場']], ['graphic', ['圖形']], ['shot_fx', ['運鏡、變速']]])
  assert.deepEqual(spans.map((span) => [Boolean(span.movable), Boolean(span.fixed)]), [[true, false], [false, true], [false, true], [false, true]])
  assert.deepEqual([captions[0].label, music[0].label], ['走吧', 'Song'])
})
