import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { countdown, clockText, isFar, moment } = createSourceLoader()('usageClock')

const plan = { run_id: 'r', enabled: true, exact: true, resets_at: 10_000, resume_at: 10_060, next_check_at: null, stopped_at: 6_400, counting_from: 6_400 }

test('the clock reads hours only when there are some', () => {
  assert.equal(clockText(65), '01:05')
  assert.equal(clockText(3 * 3600 + 5 * 60 + 9), '3:05:09')
  assert.equal(clockText(14 * 60 + 49, true), '0:14:49')
  assert.equal(clockText(0.2), '00:01')
  assert.equal(clockText(-5), '00:00')
})

test('a named reset counts down to that moment, and the ring fills from the stop', () => {
  const half = countdown(plan, 8_200 * 1000)
  assert.equal(half.mode, 'reset')
  assert.equal(half.clock, '30:00')
  assert.equal(half.fraction, 0.5)
  assert.equal(countdown(plan, 10_001 * 1000).mode, 'due')
})

test('with no named reset it counts to the next look, never a made-up reset', () => {
  const check = { ...plan, exact: false, resets_at: null, resume_at: null, next_check_at: 7_000, counting_from: 6_400 }
  const value = countdown(check, 6_700 * 1000)
  assert.equal(value.mode, 'check')
  assert.equal(value.clock, '05:00')
  assert.equal(countdown({ ...check, next_check_at: null }, 0), null)
})

test('a moment within a day is told by its time, one further off by its date too', () => {
  const now = new Date(2027, 0, 3, 22, 7).getTime(), at = (...when) => new Date(2027, 0, ...when).getTime() / 1000
  assert.equal(moment(at(4, 1, 38), now), '01:38')
  assert.equal(isFar(at(4, 1, 38), now), false)
  assert.equal(moment(at(6, 14, 30), now), '1/6 14:30')
})
