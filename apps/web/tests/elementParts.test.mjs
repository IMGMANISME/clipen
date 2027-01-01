import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { WHOLE, firstPart, partShift, placeOf, placedAt, putAt, putPart, rebased, shownAs, sizeOf, stoodAs, styled, tidy, toDraw, laidOut, recoloured, resized } = createSourceLoader()('elementParts')
const picture = { picture: '', picture_box: [0, 0, 1, 1] }
const look = (type = {}) => ({
  element: 'a', frame: 3, box: [100, 200, 400, 500], fills: false, others: [], type,
  parts: [{ n: 1, kind: 'graphic', texts: [], box: [300, 400, 200, 300], ...picture }, { n: 2, kind: 'words', texts: ['大'], box: [100, 200, 300, 90], ...picture }],
})

test('the words come first, and a component of one thing is taken up whole', () => {
  assert.equal(firstPart(look()), 2)
  assert.equal(firstPart({ ...look(), parts: undefined }), WHOLE)
})

test('a part goes elsewhere by itself, and back again leaves nothing', () => {
  const style = putPart(look(), undefined, 1, 310, 380)
  assert.deepEqual(style, { type: { parts: { 1: { by: [10, -20] } } } })
  const move = { by: [0, 0], from: [100, 200], style }
  assert.deepEqual(placeOf(look(), move, 1), [310, 380, 200, 300])
  assert.deepEqual(placeOf(look(), move, 2), [100, 200, 300, 90])
  assert.deepEqual(placeOf(look(), move), [100, 200, 410, 480])
  assert.equal(putPart(look(), move, 1, 300, 400), null)
  assert.equal(toDraw(look(), move), null)
})

test('all of it moved carries its parts, and what a part was moved by before counts', () => {
  const had = { size: 1.2, parts: { 1: { by: [50, 0] } } }, whole = { by: [7, 9], from: [100, 200] }
  assert.deepEqual(partShift(look(had), whole, 1), [7, 9])
  const style = putPart(look(had), whole, 1, 300, 400)
  assert.deepEqual(style, { type: { size: 1.2, parts: { 1: { by: [43, -9] } } } })
  assert.deepEqual(placeOf(look(had), { ...whole, style }, 1), [300, 400, 200, 300])
  assert.equal(toDraw(look(had), { ...whole, style }), null)
})

test('what is drawn anew is drawn where it stood', () => {
  const type = { parts: { 2: { size: 1.5, by: [40, 40] } } }, move = { by: [0, 0], from: [0, 0], style: styled(look(), type, { 大: '大大', 小: '小' }) }
  assert.deepEqual(move.style, { type, words: { 大: '大大' } })
  assert.deepEqual(toDraw(look(), move), { type: { parts: { 2: { size: 1.5 } } }, words: { 大: '大大' } })
})

test('what is not put into the film yet goes along into its next version, and what has no component any more keeps its words', () => {
  const { carried } = createSourceLoader()('elementParts')
  const moves = { a: { by: [3, 4], from: [0, 0] }, b: { by: [0, 0], from: [0, 0], style: { type: {}, words: { was: '新的字' } } }, c: { by: [1, 0], from: [0, 0] } }
  assert.deepEqual(carried(moves, [{ id: 'a' }]), { kept: { a: moves.a }, lost: ['新的字', ''] })
  assert.deepEqual(carried(moves, [{ id: 'a' }, { id: 'b' }, { id: 'c' }]), { kept: moves, lost: [] })
})

test('a change that is not in the film yet stands on what an AI made of the component meanwhile', () => {
  const was = { type: { size: 1 }, texts: ['出發'] }, move = (style, by = [0, 0]) => ({ by, from: [0, 0], ...(style ? { style } : {}) })
  const typed = move({ type: { size: 1 }, words: { 出發: '我的字' } })
  // It wrote other words there: theirs go in their place, and they are told what it says now.
  assert.deepEqual(rebased(typed, was, { type: { size: 1 }, texts: ['上路'] }), { move: move({ type: { size: 1 }, words: { 上路: '我的字' } }), now: ['上路'], lost: [] })
  // It changed how it is set, they the words: both stay.
  assert.deepEqual(rebased(typed, was, { type: { size: 2, colour: '#ff0' }, texts: ['出發'] }).move, move({ type: { size: 2, colour: '#ff0' }, words: { 出發: '我的字' } }))
  assert.deepEqual(rebased(move({ type: { size: 3 } }), was, { type: { size: 1, colour: '#ff0' }, texts: ['出發'] }).move, move({ type: { size: 3, colour: '#ff0' } }))
  // What the AI wrote as they did needs nothing more.
  assert.equal(rebased(typed, was, { type: { size: 1 }, texts: ['我的字'] }).move, null)
  // Another number of lines: what they had written has no place, and is said instead of put somewhere.
  assert.deepEqual(rebased(typed, was, { type: { size: 1 }, texts: ['一', '二'] }), { move: null, now: [], lost: ['我的字'] })
})

/** What is seen of a move that waits, once an AI has made the component anew: before and after are looks, drawn is what the style looks like then. */
const laidOver = (before, move, after, drawn) => {
  const next = rebased(move, stoodAs(before), stoodAs(after)).move, shown = shownAs(after, drawn), final = next && putAt(shown, next, placedAt(before, move))
  return { shown, final, at: (n) => placeOf(shown, final ?? undefined, n).slice(0, 2) }
}

test('where a person put a component it stands in the picture, wherever an AI put it and however large it made it', () => {
  const one = (box, type = {}) => ({ element: 'a', frame: 3, box, fills: false, others: [], type, texts: ['出發'], ...picture })
  const before = one([112, 720, 300, 150]), dragged = { by: [163, -109], from: [112, 720] }
  assert.deepEqual(placeOf(before, dragged).slice(0, 2), [275, 611])
  assert.deepEqual(laidOver(before, dragged, one([111, 1187, 220, 110])).at(), [275, 611])
  // Only one way moved, it is still the place it stood at.
  assert.deepEqual(laidOver(before, { by: [0, -109], from: [112, 720] }, one([500, 1187, 220, 110])).at(), [112, 611])
  // With other words too it is as wide as it was not: it goes by where it is with them, as the panel shows it.
  const both = { ...dragged, style: { type: {}, words: { 出發: '我的字' } } }, { final, at } = laidOver(before, both, one([500, 1187, 220, 110]), one([440, 1187, 340, 110]))
  assert.deepEqual([at(), final.style.words, final.from], [[275, 611], { 出發: '我的字' }, [440, 1187]])
  // Only the words are theirs: it stands where the AI has it. Put by the AI where they had it, nothing waits any more.
  assert.deepEqual(laidOver(before, { by: [0, 0], from: [112, 720], style: both.style }, one([500, 1187, 220, 110])).at(), [500, 1187])
  assert.equal(laidOver(before, dragged, one([275, 611, 300, 150])).final, null)
})

test('a part that was put elsewhere by itself stays there too, and the others go with the component', () => {
  const at = (n, x, y) => ({ n, kind: n === 1 ? 'graphic' : 'words', texts: n === 1 ? [] : ['大'], box: [x, y, 200, 90], ...picture })
  const pair = (a, b, type = {}) => ({ ...look(type), box: [Math.min(a[0], b[0]), Math.min(a[1], b[1]), 500, 500], parts: [at(1, ...a), at(2, ...b)] })
  const before = pair([300, 400], [100, 200]), style = putPart(before, undefined, 1, 640, 480), after = pair([350, 900], [150, 700])
  const alone = laidOver(before, { by: [0, 0], from: [100, 200], style }, after)
  assert.deepEqual([alone.at(1), alone.at(2)], [[640, 480], [150, 700]])
  // All of it moved, and one of them by itself besides.
  const whole = { by: [20, 30], from: [100, 200] }, two = laidOver(before, { ...whole, style: putPart(before, whole, 1, 640, 480) }, after)
  assert.deepEqual([two.at(1), two.at(2)], [[640, 480], [120, 230]])
  // The AI had put the same part elsewhere on its own; and one that is no longer there leaves nothing behind.
  assert.deepEqual(laidOver(before, { by: [0, 0], from: [100, 200], style }, pair([370, 960], [150, 700], { parts: { 1: { by: [20, 60] } } })).at(1), [640, 480])
  assert.equal(laidOver(before, { by: [0, 0], from: [100, 200], style }, { ...after, parts: undefined }).final, null)
})

test('made larger it grows around one place, a second time around the same one, and as large as it was nothing is left', () => {
  const plain = { ...look(), parts: undefined, moved: [0, 0] }, style = resized(plain, undefined, 1.5)
  assert.deepEqual(style.scale, [1.5, 300, 450])
  const move = { by: [10, 0], from: [100, 200], style }
  assert.deepEqual(placeOf(plain, move), [10, 75, 600, 750])
  assert.deepEqual(resized(plain, move, 0.5).scale, [0.5, 300, 450])
  assert.equal(resized(plain, move, 1), null)
  // Its picture drawn anew at that size stands where it was shown.
  const drawn = shownAs(plain, { ...plain, scale: [1.5, 300, 450], box: [0, 75, 600, 750], picture_box: [0, 75, 600, 750] })
  assert.deepEqual(placeOf(drawn, move), [10, 75, 600, 750])
  // What the film has of it larger already counts, and where it was moved to since.
  const had = { ...plain, scale: [2, 100, 200], moved: [50, 0], box: [150, 200, 800, 1000] }
  assert.deepEqual([sizeOf(had)[0], laidOut(had, { by: [0, 0], from: [0, 0], style: resized(had, undefined, 1) }, had.box)], [2, [150, 200, 400, 500]])
})

test('one colour of its design is given another, and its size, its time and its letters stay beside it', () => {
  const plain = { ...look(), recoloured: { '#ff0000': '#00ff00' } }
  assert.deepEqual(recoloured(plain, undefined, '#0000ff', '#ffffff'), { type: {}, colours: { '#ff0000': '#00ff00', '#0000ff': '#ffffff' } })
  assert.equal(recoloured(plain, undefined, '#ff0000', '#00ff00'), null)
  const move = { by: [0, 0], from: [0, 0], when: [3, 40], style: { type: {}, scale: [2, 1, 1], colours: { '#ff0000': '#111111' } } }
  assert.deepEqual(rebased(move, { type: {}, texts: [] }, { type: {}, texts: [] }).move, move)
  assert.equal(tidy({ by: [0, 0], from: [1, 1] }), null)
  assert.deepEqual(tidy({ by: [0, 0], from: [1, 1], when: [3, 40] }), { by: [0, 0], from: [1, 1], when: [3, 40] })
})
