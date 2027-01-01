import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

test('the same missing graphics are told once, and others again', () => {
  const { untold } = createSourceLoader({})('notDrawn')
  const two = { key: 'a,b', said: '0:01、0:12' }
  assert.equal(untold(two, ''), two)
  assert.equal(untold(two, 'a,b'), null)
  assert.equal(untold({ key: 'a' }, 'a,b'), null)
  assert.notEqual(untold({ key: 'a,c' }, 'a,b'), null)
  assert.equal(untold(undefined, ''), null)
})
