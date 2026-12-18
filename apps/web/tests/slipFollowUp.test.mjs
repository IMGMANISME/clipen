import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { waitingSlips, slipFollowUp, redoInstruction } = createSourceLoader()('slipFollowUp')

const timeline = {
  timeline_id: 't', frame_rate: { num: 30, den: 1 }, duration_frames: 300, canvas: { width: 1080, height: 1920 },
  tracks: [
    { track_id: 'v1', kind: 'video', items: [
      { kind: 'media', item_id: 'a', start_frame: 0, duration_frames: 90 },
      { kind: 'media', item_id: 'b', start_frame: 90, duration_frames: 120 },
      { kind: 'media', item_id: 'c', start_frame: 210, duration_frames: 90 },
    ] },
    { track_id: 'agent-subtitles', kind: 'title', items: [
      { kind: 'text', item_id: 'cap-a', start_frame: 10, duration_frames: 60, text: 'first' },
      { kind: 'text', item_id: 'cap-ab', start_frame: 80, duration_frames: 30, text: 'across' },
      { kind: 'text', item_id: 'cap-b', start_frame: 100, duration_frames: 40, text: 'second' },
    ] },
    { track_id: 'program-components-0', kind: 'graphic', items: [
      { kind: 'graphic', item_id: 'card-c', start_frame: 220, duration_frames: 30 },
      { kind: 'graphic', item_id: 'card-b', start_frame: 200, duration_frames: 20 },
    ] },
    { track_id: 'music', kind: 'audio', items: [{ kind: 'media', item_id: 'song', start_frame: 0, duration_frames: 300 }] },
  ],
}

test('what plays over a slipped shot is marked, and nothing outside it', () => {
  const follow = slipFollowUp(timeline, ['b'])
  assert.deepEqual(follow.shots, [{ id: 'b', number: 2, start: 90, end: 210 }])
  assert.deepEqual(follow.items.sort(), ['cap-ab', 'cap-b', 'card-b'])
  assert.deepEqual(slipFollowUp(timeline, []).items, [])
})

test('a slip waits for the AI until an AI version comes after it, or History undoes it', () => {
  const footage = { b: { source_start_seconds: 12.5 }, a: { source_start_seconds: 3 } }
  const records = [
    { id: 'b', source_start: 10, at: '2026-12-18T04:00:00Z' },
    { id: 'b', source_start: 12.5, at: '2026-12-18T04:05:00Z' },
    { id: 'a', source_start: 4, at: '2026-12-18T04:06:00Z' },
    { id: 'gone', source_start: 1, at: '2026-12-18T04:06:00Z' },
  ]
  assert.deepEqual(waitingSlips(records, timeline, footage, null).map((r) => r.id), ['b'])
  assert.deepEqual(waitingSlips(records, timeline, footage, '2026-12-18T04:02:00Z').map((r) => r.id), ['b'])
  assert.deepEqual(waitingSlips(records, timeline, footage, '2026-12-18T04:10:00Z'), [])
})

test('the request names each slipped shot and keeps the rest of the film', () => {
  const text = redoInstruction(timeline, slipFollowUp(timeline, ['b']), { b: { source_start_seconds: 12.5, source_end_seconds: 16.5 } })
  assert.match(text, /0:03\.0–0:07\.0/)
  assert.match(text, /12\.5–16\.5/)
  assert.match(text, /(保持原樣|as they are)/)
})

test('a redo limited to part of the film is estimated by how much of it may change', () => {
  const { scopedEstimate } = createSourceLoader()('productionEstimate')
  assert.deepEqual(scopedEstimate([10, 20], 300, 300), [10, 20])
  assert.deepEqual(scopedEstimate([10, 20], 300, 30), [5, 9])
  assert.deepEqual(scopedEstimate([1, 2], 300, 1), [1, 1])
})

test('captions a slip took out stay marked where they were, and the redo asks for them again', () => {
  const before = [
    { id: 'cap-b', start: 100, end: 140, text: 'second' },
    { id: 'cap-gone', start: 150, end: 190, text: 'left the shot' },
    { id: 'cap-gone', start: 150, end: 190, text: 'left the shot' },
  ]
  const follow = slipFollowUp(timeline, ['b'], before)
  assert.deepEqual(follow.gone, [{ id: 'cap-gone', start: 150, end: 190, text: 'left the shot' }])
  assert.deepEqual(slipFollowUp(timeline, ['a'], before).gone, [])
  assert.match(redoInstruction(timeline, follow, undefined), /left the shot/)
})
