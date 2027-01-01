import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const { factName, factText, editText, editPlace, changedHere, noteSeed, onlySeed } = load('filmFacts')
const { elementSpans } = load('timelineTracks')
const { reportLead } = load('reportLead')
const zh = (text) => text

test('what a shot does is told apart, with how much', () => {
  assert.equal(factText({ is: 'zoom', from: 1, to: 1.15, least: 1, most: 1.15 }, zh), '從 1 推近到 1.15 倍')
  assert.equal(factName({ is: 'zoom', from: 1.2, to: 1, least: 1, most: 1.2 }, zh), '拉遠')
  assert.equal(factText({ is: 'steady', by: 0.8 }, zh), '防手震 80%')
  assert.equal(factText({ is: 'speed', from: 0.5, to: 0.5, least: 0.5, most: 0.5 }, zh), '速度 0.5 倍')
  assert.equal(factText({ is: 'slide', x: [0.59, 0.5], y: [0.5, 0.5] }, zh), '平移 左右 9%')
  assert.equal(factText({ is: 'closer', by: 1.12 }, zh), '放大 1.12 倍，不動')
})

test('a shot that is only steadied is not called a camera move', () => {
  const [one] = elementSpans([{ id: 'x', kind: 'shot', name: '', shot: 'a', start_frame: 0, duration_frames: 30, does: ['camera'], facts: [{ is: 'steady', by: 1 }] }], zh).spans
  assert.equal(one.label, '防手震')
  assert.deepEqual(one.facts, ['防手震 100%'])
  // A film whose version was read by an earlier Clipen has no facts.
  assert.equal(elementSpans([{ id: 'x', kind: 'shot', name: '', shot: 'a', start_frame: 0, duration_frames: 30, does: ['camera', 'speed'] }], zh).spans[0].label, '運鏡、變速')
  // In English it is one line of speech: only the first keeps its capital.
  assert.match(elementSpans([{ id: 'x', kind: 'shot', name: '', shot: 'a', start_frame: 0, duration_frames: 30, does: ['camera', 'speed'] }], (_, en) => en).spans[0].label, /^[A-Z][^A-Z]*, [a-z][^A-Z]*$/)
})

test('a change is from what it was to what it is', () => {
  assert.equal(editText({ what: 'steady', was: { is: 'steady', by: 1 }, now: null }, zh), '拿掉：防手震 100%')
  assert.equal(editText({ what: 'steady', was: { is: 'steady', by: 1 }, now: { is: 'steady', by: 0.4 } }, zh), '防手震 100% → 防手震 40%')
  assert.equal(editText({ what: 'footage', was: ['c1', 3.2], now: ['c1', 7.5] }, zh), '同一段毛片，從 3.2 秒改成 7.5 秒開始')
  assert.equal(editText({ what: 'layer', is: 'changed', name: 'title', text: '午安', was: '早安', of: ['words'] }, zh), '「早安」 → 「午安」')
  assert.equal(editText({ what: 'layer', is: 'changed', name: 'leaf', text: '', of: ['from', 'seconds', 'drawing'] }, zh), '改了「leaf」的時間、畫法')
  assert.equal(editPlace({ shot: 'a', n: 6, changes: [] }, zh), '第 6 顆')
  assert.equal(editPlace({ shot: null, n: null, changes: [] }, zh), '整支')
})

test('each thing on the timeline knows what the last change did to it, and what a note about it is about', () => {
  const edits = [{ shot: 'a', n: 1, changes: [{ what: 'steady', was: { is: 'steady', by: 1 }, now: null }, { what: 'layer', is: 'changed', name: 'leaf', text: '', of: ['drawing'] }, { what: 'join', was: false, now: true }] }, { shot: null, n: null, changes: [{ what: 'music' }] }]
  const at = { start_frame: 0, duration_frames: 30 }
  const { spans, captions, music } = elementSpans([
    { id: 'fx', kind: 'shot', name: '', shot: 'a', does: ['camera'], facts: [{ is: 'closer', by: 1.1 }], ...at }, { id: 'join', kind: 'join', name: '', shot: 'a', ...at },
    { id: 'leaf', kind: 'graphic', name: 'leaf', shot: 'a', held: 'follows', ...at }, { id: 'sign', kind: 'words', name: 'sign', text: '店', shot: 'b', held: 'surface', ...at },
    { id: 'inset', kind: 'footage', name: 'inset', shot: 'b', at: 9, lacking: true, ...at }, { id: 'say', kind: 'caption', name: '', ...at }, { id: 'song', kind: 'music', name: 's', ...at }], zh, edits)
  const by = Object.fromEntries([...spans, ...captions, ...music].map((one) => [one.id, one]))
  assert.deepEqual(by.fx.changed, ['拿掉：防手震 100%'])
  assert.deepEqual(by.join.changed, ['加了接法'])
  assert.deepEqual(by.leaf.changed, ['改了「leaf」的畫法'])
  assert.deepEqual(by.sign.changed, [])
  assert.deepEqual(Object.fromEntries(Object.entries(by).map(([id, one]) => [id, one.about])), { fx: 'picture', join: 'picture', leaf: 'picture', sign: 'picture', inset: 'picture', say: 'picture', song: 'music' })
  // What did not come out is pressed to be made again, not to be moved.
  assert.ok(by.inset.fixed && by.inset.lacking && !by.inset.movable)
  assert.deepEqual(changedHere(undefined, { kind: 'shot', shot: 'a', name: '' }), [])
})

test('a note says which shot, what and when, and is not sent with only that', () => {
  const note = noteSeed({ label: '防手震', start: 15, end: 18, shot: 6 }, (s) => `0:${s}`, zh)
  assert.equal(note, '第 6 顆鏡頭（0:15–0:18）的「防手震」：')
  assert.ok(onlySeed(note))
  assert.ok(!onlySeed(`${note}拿掉`))
})

test('the first words of an account do not end inside a number', () => {
  const said = `我把第六顆的橫移從 .59 改成 .5，讓招牌留在中間${'，很穩'.repeat(20)}。第二句也在。第三句不在。`
  assert.ok(reportLead(said).startsWith('我把第六顆的橫移從 .59 改成 .5，讓招牌'))
  assert.ok(!reportLead(said).includes('第三句'))
})
