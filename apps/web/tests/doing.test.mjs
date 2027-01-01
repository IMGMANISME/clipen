import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { spotsOf, stopsOf, signText, quietAfter } = createSourceLoader()('doing')
const zh = (text) => text
const shots = ['a', 'b', 'c']
const elements = [
  { id: 'b/steady', kind: 'shot', name: 'b', shot: 'two', start_frame: 30, duration_frames: 30, facts: [{ is: 'steady', by: .8 }] },
  { id: 'b/title', kind: 'words', name: 'title', text: '東京', shot: 'two', start_frame: 35, duration_frames: 10 },
  { id: 'c/title', kind: 'words', name: 'title', text: '晚安', shot: 'three', start_frame: 60, duration_frames: 10 },
]
const look = { id: 1, at: '', is: 'at', tool: 'look_closer', looks: [{ clip: 'x', from: 1, to: 2, here: [2], version_id: 'v' }, { clip: 'y', from: 1, to: 2, here: [], version_id: 'w' }] }
const edit = { id: 2, at: '', is: 'at', tool: 'change_film', edits: [
  { shot: 'three', n: 3, here: 3, changes: [{ what: 'seconds', was: 1, now: 2 }] },
  { shot: 'two', n: 2, here: 2, changes: [{ what: 'steady', was: { is: 'steady', by: .8 }, now: null }, { what: 'layer', is: 'gone', name: 'title', text: '東京' }] }] }
const made = { id: 3, at: '', is: 'made', shot: 'two', piece: 'p.mp4', seconds: 1, here: 2 }

test('what is looked at and what is changed are two things, each at its own place', () => {
  assert.deepEqual(spotsOf([look], shots, elements), { looking: ['b'], changed: [], gone: [], ready: {} })
  const spots = spotsOf([look, edit], shots, elements)
  assert.deepEqual(spots.looking, [])
  assert.deepEqual(new Set(spots.changed), new Set(['b', 'c', 'b/steady', 'b/title']))
  assert.deepEqual(new Set(spots.gone), new Set(['b/steady', 'b/title']))
})

test('a shot that is there is shown until it is changed once more', () => {
  assert.deepEqual(Object.keys(spotsOf([edit, made], shots, elements).ready), ['b'])
  assert.deepEqual(Object.keys(spotsOf([edit, made, { ...edit, id: 4 }], shots, elements).ready), [])
})

test('one call that changed many shots is told in the order of the film', () => {
  assert.deepEqual(stopsOf(edit, zh).map((stop) => [stop.here, stop.text]), [[2, '第 2 顆：拿掉：防手震 80%，還有 1 處'], [3, '第 3 顆：長度 1 → 2 秒']])
  assert.deepEqual(stopsOf(look, zh).map((stop) => [stop.here, stop.kind]), [[2, 'look']])
  assert.deepEqual(stopsOf(made, zh).map((stop) => stop.text), ['第 2 顆換上新的了'])
  // Footage that is in no shot is said to be that, and nothing is lit for it.
  assert.deepEqual(stopsOf({ ...look, looks: [look.looks[1]] }, zh).map((stop) => stop.here), [null])
})

test('its state is what its program says, with the seconds, and silence is said to be that', () => {
  const at = Date.parse('2026-12-29T00:00:00Z'), ai = (change) => ({ doing: 'thinking', since: new Date(at).toISOString(), at: new Date(at).toISOString(), speaks: true, ...change })
  assert.deepEqual(signText(ai(), at + 12_000, zh), { tone: 'working', text: 'AI 正在想 12 秒' })
  // Long thinking with signs on the way is no silence.
  assert.equal(signText(ai({ at: new Date(at + 600_000).toISOString() }), at + 610_000, zh).text, 'AI 正在想 10 分 10 秒')
  assert.equal(signText(ai(), at + 200_000, zh).tone, 'quiet')
  // One that never tells of its thinking is given longer.
  assert.equal(signText(ai({ speaks: false }), at + 200_000, zh).tone, 'working')
  assert.ok(quietAfter({ speaks: false }) > quietAfter({ speaks: true }))
  const retry = signText(ai({ doing: 'retrying', retry: { attempt: 2, most: 10, again_at: new Date(at + 9_000).toISOString(), why: 'limit' } }), at + 1_000, zh)
  assert.deepEqual(retry, { tone: 'held', text: 'AI 那邊限制了用量，8 秒後自己再試（第 2 次）' })
  assert.equal(signText(ai({ doing: 'over' }), at, zh), null)
})
