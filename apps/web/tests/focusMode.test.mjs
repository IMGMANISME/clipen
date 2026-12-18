import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { fullscreenElement, lockEscape, unlockEscape, windowFullscreenKey } = createSourceLoader()('focusMode')

test('Escape is locked only where the browser offers Keyboard Lock', async () => {
  const calls = []
  const chromium = { keyboard: { lock: async (codes) => { calls.push(['lock', codes]) }, unlock: () => calls.push(['unlock']) } }
  assert.equal(lockEscape(chromium), true)
  unlockEscape(chromium)
  assert.deepEqual(calls, [['lock', ['Escape']], ['unlock']])
  assert.equal(lockEscape({}), false)
  assert.doesNotThrow(() => unlockEscape({}))
  // A refused lock (not full screen yet, say) is ignored rather than thrown.
  assert.equal(lockEscape({ keyboard: { lock: () => Promise.reject(new Error('no')) } }), true)
})

test('the full-screen element is read prefixed or not', () => {
  const film = {}
  assert.equal(fullscreenElement({ fullscreenElement: film }), film)
  assert.equal(fullscreenElement({ fullscreenElement: null, webkitFullscreenElement: film }), film)
  assert.equal(fullscreenElement({ fullscreenElement: null }), null)
})

test('the window full-screen key follows the computer', () => {
  assert.equal(windowFullscreenKey('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'), '⌃⌘F')
  assert.equal(windowFullscreenKey('Mozilla/5.0 (Windows NT 10.0; Win64; x64)'), 'F11')
})
