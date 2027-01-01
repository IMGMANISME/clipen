import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const kept = new Map()
globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value), removeItem: (key) => kept.delete(key) }
const { filmShare, firstToRunOut, mainWindow, markRunStart, roundSpent, runSpent, spentShare, windowName } = createSourceLoader()('useQuota')
const five = (used_percent) => ({ kind: 'five_hour', minutes: 300, used_percent, resets_at: null })
const week = (used_percent, model) => ({ kind: 'weekly', minutes: 10080, used_percent, resets_at: null, ...(model ? { model } : {}) })
const account = (windows, model, observed_at = 1000) => ({ provider: { id: 'claude', name: 'Claude' }, model: { id: model, name: model }, quota: { source: 'live', windows, observed_at } })

test('the limit that is shown is the one that stops this model first', () => {
  const windows = [five(10), week(60), week(91, 'fable')]
  assert.equal(windowName(firstToRunOut(account(windows, 'claude-fable-5-2'))), 'Fable 每週額度')
  // Another model is not held back by it.
  assert.equal(windowName(firstToRunOut(account(windows, 'claude-opus-5'))), '每週額度')
  assert.equal(firstToRunOut({ provider: { id: 'claude', name: 'Claude' }, quota: null }), undefined)
})

test('what a round used is told only from a figure read since it began', () => {
  markRunStart('r', mainWindow(account([five(20)], 'x', 1000).quota))
  assert.equal(runSpent('r', mainWindow(account([five(20)], 'x', 1000).quota)), null)
  assert.equal(runSpent('r', mainWindow(account([five(20)], 'x', 1030).quota)), null)
  assert.deepEqual(runSpent('r', mainWindow(account([five(20)], 'x', 1200).quota)), { percent: 0, late: false })
  assert.deepEqual(runSpent('r', mainWindow(account([five(24)], 'x', 1200).quota)), { percent: 4, late: false })
})

test('a round says what it took of the shortest window, the others in its tip, and never 0 where that is not known', () => {
  const said = (used, more) => { const { text, tip } = spentShare({ used, least: false, waits: false, ...more }); return [text, tip] }
  assert.deepEqual(said({ five_hour: 3, weekly: 0 }), ['3%', '5 小時 3%，每週 不到 1%'])
  assert.deepEqual(said({ five_hour: 3 }, { least: true }), ['3%+', '5 小時 3%+'])
  assert.deepEqual(said({ five_hour: null, weekly: 1 }), ['讀不到', '5 小時 讀不到，每週 1%'])
  assert.deepEqual(said({ weekly: 2 }), ['2%', '每週 2%'])
  assert.deepEqual(said({}), ['讀不到', '額度讀不到'])
  assert.deepEqual(said({ five_hour: null }, { waits: true }), ['…', '額度讀取中'])
  assert.equal(spentShare(null), null)
})

test('what an AI took of a film shows where rounds are not in it, and the tip how many', () => {
  const film = (used, more) => { const { text, tip } = filmShare({ provider: 'claude', pool: null, seconds: 60, rounds: 4, waits: false, used, ...more }); return [text, tip] }
  const one = (percent, missing, least = false) => ({ percent, missing, least })
  assert.deepEqual(film({ five_hour: one(12, 0), weekly: one(2, 0) }), ['12%', '5 小時 12%，每週 2%'])
  assert.deepEqual(film({ five_hour: one(4, 1), weekly: one(2, 0) }), ['4%+', '5 小時 4%+，每週 2%，1 次讀不到'])
  // The week is not shown for the five hours.
  assert.deepEqual(film({ five_hour: one(null, 4), weekly: one(1, 3) }), ['讀不到', '5 小時 讀不到，每週 1%+，4 次讀不到'])
  assert.equal(filmShare({ provider: 'claude', pool: null, seconds: 60, rounds: 0, waits: false, used: {} }), null)
})

test('what an earlier Clipen kept of a round is not told of the version after it', () => {
  kept.set('clipen:run-rounds:f', JSON.stringify([{ since: '2026-12-01T10:00:00Z', percent: 5 }]))
  assert.equal(roundSpent('f', undefined, '2026-12-01T10:04:00Z'), 5)
  assert.equal(roundSpent('f', '2026-12-01T10:04:00Z', '2026-12-01T11:00:00Z'), null)
})

test('a window that began anew is not the one that runs out first', () => {
  const over = { ...five(100), resets_at: 1 }
  assert.equal(firstToRunOut(account([over, week(20)], 'x')).kind, 'weekly')
})
