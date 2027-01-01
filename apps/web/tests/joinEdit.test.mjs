import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { joinsOf, openJoin, knobs, read, turned, opened, seen, joinChanged, joinDraft, joinFrame, ways } = createSourceLoader()('joinEdit')

const shot = (item_id, start_frame, parameters) => ({ item_id, start_frame, duration_frames: 60, effects: parameters ? [{ effect_id: 'video.join', version: 1, parameters }] : [] })
const film = { tracks: [{ track_id: 'v', kind: 'video', items: [shot('a', 0), shot('b', 60, { seconds: 1, open: 'become', of: '他', to: '她' }), shot('c', 120), shot('d', 180, { seconds: .6, zoom: 3 })] }] }

test('a cut that has something made of it opens on the shot before it', () => {
  assert.deepEqual(joinsOf(film), [{ id: 'b', at: 60 }, { id: 'd', at: 180 }])
  assert.equal(openJoin(film, 'c'), null)
  const edit = openJoin(film, 'd')
  assert.deepEqual([edit.from, edit.to, edit.cut, joinChanged(edit)], ['c', 'd', 180, false])
  assert.deepEqual([joinFrame(edit, 30, 239), joinFrame({ ...edit, at: 0 }, 30, 239), joinFrame({ ...edit, at: 1 }, 30, 185)], [180, 171, 185])
})

test('a knob turned changes that number alone, inside pieces and bend too', () => {
  const edit = openJoin(film, 'd')
  const pieces = opened(edit.settings, 'pieces')
  const fall = knobs(pieces).find((knob) => knob.key === 'fall')
  assert.equal(read(pieces, fall), 0)
  const next = turned(pieces, fall, 1.2)
  assert.deepEqual([next.pieces.fall, next.pieces.across, next.zoom, edit.settings.pieces], [1.2, 6, 3, undefined])
  // Back to another way of opening, what only pieces know is taken off when it is saved.
  const saved = { ...edit, saved: next, settings: opened(next, 'fade') }
  assert.deepEqual(joinDraft(saved), { item_id: 'c', seconds: .6, zoom: 3, open: 'fade', take_off: ['pieces'] })
})

test('what needs a marked thing is kept where it is and never offered without one', () => {
  const plain = ways(openJoin(film, 'd')).map((way) => way.value), marked = ways(openJoin(film, 'b')).map((way) => way.value)
  assert.ok(!plain.includes('become') && !plain.includes('passed') && plain.includes('peel'))
  assert.ok(marked.includes('become') && !marked.includes('inside'))
  assert.deepEqual(opened(openJoin(film, 'b').settings, 'fade'), { seconds: 1, open: 'fade' })
})

test('a join nothing would be seen of is told apart from one that moves, bends or opens', () => {
  assert.deepEqual([{ seconds: 1 }, { zoom: 1, x: 0 }, { zoom: 2 }, { bend: { twist: 90 } }, { bend: { round: .3 } }, { open: 'sweep' }].map(seen), [false, false, true, true, false, true])
})
