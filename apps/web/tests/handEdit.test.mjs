import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const { SHORTEST, clipsAhead, dragged, may, reordered } = load('handEdit')
const { handFacts, handNote, handNoteId, tunable } = load('handNote')
const free = (frame) => frame, zh = (said) => said

test('what is dragged keeps its length, stays in the film or in its shot, and is never too short to be seen', () => {
  const held = { mode: 'move', start: 30, end: 90 }
  assert.deepEqual(dragged(held, 20, 300, free), { start: 50, end: 110 })
  assert.deepEqual(dragged(held, -200, 300, free), { start: 0, end: 60 })
  assert.deepEqual(dragged(held, 900, 300, free), { start: 240, end: 300 })
  assert.deepEqual(dragged({ ...held, within: [20, 100] }, 50, 300, free), { start: 40, end: 100 })
  assert.deepEqual(dragged({ ...held, mode: 'right' }, -500, 300, free), { start: 30, end: 30 + SHORTEST })
  assert.deepEqual(dragged({ ...held, mode: 'left' }, 500, 300, free), { start: 90 - SHORTEST, end: 90 })
})

test('a sound is pulled no longer than its file goes, and may go on past the end of the film', () => {
  const held = { mode: 'left', start: 30, end: 90, room: [10, 5] }
  assert.deepEqual(dragged(held, -25, 300, free), { start: 20, end: 90 })
  assert.deepEqual(dragged({ ...held, mode: 'right' }, 25, 300, free), { start: 30, end: 95 })
  assert.deepEqual(dragged({ ...held, mode: 'move' }, 250, 300, free), { start: 280, end: 300 })
})

test('the end that is nearer a cut is pulled there', () => {
  const cut = (frame) => Math.abs(frame - 100) < 6 ? 100 : frame
  assert.deepEqual(dragged({ mode: 'move', start: 30, end: 90 }, 8, 300, cut), { start: 40, end: 100 })
  assert.deepEqual(dragged({ mode: 'move', start: 30, end: 90 }, 67, 300, cut), { start: 100, end: 160 })
})

test('a shot goes between the shots the pointer is at, and where it was is where it was', () => {
  const shots = [{ id: 'a', start: 0, end: 60 }, { id: 'b', start: 60, end: 120 }, { id: 'c', start: 120, end: 180 }]
  assert.deepEqual(reordered(shots, 'a', 100), { order: ['b', 'a', 'c'], at: 120 })
  assert.deepEqual(reordered(shots, 'a', 170), { order: ['b', 'c', 'a'], at: 180 })
  assert.deepEqual(reordered(shots, 'c', 10), { order: ['c', 'a', 'b'], at: 0 })
  assert.deepEqual(reordered(shots, 'b', 70), { order: ['a', 'b', 'c'], at: 60 })
})

test('the timeline shows what was done before the film is made: the same clips by the names the film has for them', () => {
  const clips = [{ item_id: '1', start_frame: 0, duration_frames: 60, effects: [] }, { item_id: '2', start_frame: 60, duration_frames: 30 }]
  assert.deepEqual(clipsAhead(clips, { 1: 'a', 2: 'b' }, { elements: [], duration_frames: 90, shots: [{ name: 'b', start_frame: 0, duration_frames: 30 }, { name: 'a', start_frame: 30, duration_frames: 60 }] }),
    [{ item_id: '2', start_frame: 0, duration_frames: 30 }, { item_id: '1', start_frame: 30, duration_frames: 60, effects: [] }])
  assert.equal(may({ can: ['gone'], lacking: true }, 'gone'), false)
  assert.equal(may({ can: ['gone'] }, 'gone'), true)
})

test('the note for the AI says from what to what, stays one for each component, and keeps what the person wrote under it', () => {
  const one = { name: 'sun', shot: 's1', text: '', start_frame: 30, duration_frames: 75, from: [1446, 130], to: [1552, 236], style: { scale: [1.15, 1606, 290], colours: { '#eb5757': '#3366ff' } }, when: [[15, 75], [30, 75]] }
  const facts = handFacts(one, 30, zh)
  assert.deepEqual(facts, ['位置 X 1446, Y 130 → X 1528, Y 212', '縮放 100% → 115%', '顏色 #eb5757 → #3366ff', '開始 0.5 → 1 秒'])
  const first = handNote('太陽', facts, undefined, zh)
  assert.match(first, /^我調了「太陽」：位置 .*以這個為準再微調，不要改回去。$/)
  assert.equal(handNote('太陽', ['縮放 100% → 90%'], `${first}\n邊緣柔一點`, zh), '我調了「太陽」：縮放 100% → 90%。以這個為準再微調，不要改回去。\n邊緣柔一點')
  assert.equal(handNote('太陽', [], undefined, zh), '「太陽」：以現在的樣子為準再微調。')
  assert.equal(handNoteId(one), handNoteId({ name: 'sun', shot: 's1' }))
  assert.notEqual(handNoteId(one), handNoteId({ name: 'sun', shot: 's2' }))
  assert.match(handNoteId({ name: '紙飛機繞東京' }), /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/)
  assert.deepEqual([tunable(one), tunable({ ...one, gone: true }), tunable({ name: 'x', order: ['a'] })], [true, false, false])
})
