import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { expected, expectedText, percentText, minutesText } = createSourceLoader()('productionEstimate')
const window = { kind: 'five_hour' }
const account = { provider: { id: 'codex' }, selected_model: 'a', selected_effort: 'medium', model: { id: 'b', effort: 'low' } }
const round = (percent, watch, more = {}) => ({ provider: 'codex', model: 'a', effort: 'medium', change: false, used: { five_hour: percent, weekly: 1 }, seconds: { ai: 100, watch, all: watch + 60 }, film_seconds: 60, ...more })
// The newest first, as real films took them.
const films = [round(5, 186), round(5, 215), round(4, 158), round(6, 326)]

test('the next film is told from the last ones made here with the same AI', () => {
  const next = expected(films, account, false, window)
  assert.deepEqual([next.percent, next.seconds, next.rough, next.of], [[4, 6], [158, 326], false, 4])
  assert.equal(expectedText(next), '約 3–5 分鐘 · 額度 4–6%')
})

test('films of another model, effort or AI say nothing of it', () => {
  const other = [round(40, 3000, { model: 'z' }), round(40, 3000, { effort: 'high' }), round(40, 3000, { provider: 'claude' })]
  assert.equal(expected(other, account, false, window).rough, true)
  assert.deepEqual(expected([...other, ...films], account, false, window).percent, [4, 6])
})

test('changes are told from changes, and before there is one from what films took', () => {
  const guess = expected(films, account, true, window)
  assert.ok(guess.rough && guess.percent[1] === 6 && guess.percent[0] < 1)
  assert.equal(expectedText(guess), '約 1–5 分鐘 · 額度 1–6%')
  const own = expected([round(2, 60, { change: true }), ...films], account, true, window)
  assert.deepEqual([own.rough, own.percent, own.seconds], [false, [1.5, 2.5], [45, 75]])
})

test('nothing is made up for a plan that was never measured', () => {
  const claude = { ...account, provider: { id: 'claude' } }
  assert.equal(expected([], claude, false, window).percent, null)
  assert.equal(expected([], null, false, window), null)
  assert.equal(expectedText(null), null)
  assert.equal(expected([], account, false, window).rough, true)
})

test('a share under one percent is said as that', () => {
  assert.deepEqual([percentText([0, 0]), percentText([0.2, 2]), percentText([5, 5]), minutesText([20, 40])], ['1% 以內', '2% 以內', '5%', '約 1 分鐘'])
})
