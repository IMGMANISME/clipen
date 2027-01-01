import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

test('a program that is gone is known at once, one that is stuck after a while, and an answer ends it', () => {
  const { answered, isSilent, refused, SILENT_AFTER_MS, unanswered } = createSourceLoader()('answering')
  answered(1000)
  unanswered(1000 + SILENT_AFTER_MS - 1)
  assert.equal(isSilent(), false)
  unanswered(1000 + SILENT_AFTER_MS)
  assert.equal(isSilent(), true)
  answered(2000 + SILENT_AFTER_MS)
  assert.equal(isSilent(), false)
  refused()
  assert.equal(isSilent(), true)
})

test('what is read is asked again by itself; what changes something is sent once and the person told', async (t) => {
  const [before, wait] = [globalThis.fetch, globalThis.setTimeout]
  t.after(() => { globalThis.fetch = before; globalThis.setTimeout = wait })
  globalThis.setTimeout = (done) => wait(done, 0)
  const load = createSourceLoader()
  const { request } = load('api')
  let asked = 0
  globalThis.fetch = async () => { asked += 1; if (asked < 3) throw new TypeError('Failed to fetch'); return new Response('{"there":1}', { status: 200, headers: { 'Content-Type': 'application/json' } }) }
  assert.deepEqual(await request('/api/x'), { there: 1 })
  assert.deepEqual([asked, load('answering').isSilent()], [3, false])
  asked = 0
  await assert.rejects(request('/api/x', { method: 'POST', body: '{}' }), (error) => error.status === 0 && !/fetch/.test(error.message))
  assert.deepEqual([asked, load('answering').isSilent()], [1, true])
})
