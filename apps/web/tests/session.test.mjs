import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

test('a page whose session ended joins again and asks once more, but never twice', async () => {
  const { getPowerStatus } = createSourceLoader()('api')
  const asked = []
  let joined = false
  const answer = (status, body) => new Response(JSON.stringify(body), { status })
  const before = globalThis.fetch
  try {
    globalThis.fetch = async (path) => {
      asked.push(path)
      if (path === '/api/session/connect') { joined = true; return answer(200, { connected: true }) }
      return joined ? answer(200, { percent: 50 }) : answer(401, { error: { code: 'session_required', message: 'x' } })
    }
    assert.equal((await getPowerStatus()).percent, 50)
    assert.deepEqual(asked, ['/api/system/power', '/api/session/connect', '/api/system/power'])
    asked.length = 0
    globalThis.fetch = async (path) => { asked.push(path); return path === '/api/session/connect' ? answer(200, {}) : answer(401, { error: { code: 'session_required', message: 'x' } }) }
    await assert.rejects(getPowerStatus(), { code: 'session_required' })
    assert.equal(asked.length, 3)
  } finally { globalThis.fetch = before }
})

test('what is asked of a version Clipen has just put another in the place of is asked of that one, without a word', async () => {
  const { renderProduction, editByHand } = createSourceLoader()('api')
  const before = globalThis.fetch, answer = (status, body) => new Response(JSON.stringify(body), { status })
  const gone = { error: { code: 'revision_conflict', message: 'x' } }
  try {
    let now = 'new', asked = []
    globalThis.fetch = async (path, options = {}) => {
      if (path.endsWith('/workbench')) return answer(200, { revision: { revision_id: now } })
      const body = JSON.parse(options.body); asked.push(body)
      return body.expected_revision_id === now ? answer(200, { done: true }) : answer(409, gone)
    }
    assert.deepEqual(await renderProduction('c', 'p', 'r', 'old'), { done: true })
    assert.deepEqual(asked.map((one) => one.expected_revision_id), ['old', 'new'])
    asked = []
    await editByHand('c', 'p', 'r', 'old', [{ id: 'a', gone: true }])
    assert.deepEqual(asked.map((one) => one.changes), [[{ id: 'a', gone: true }], [{ id: 'a', gone: true }]])
    assert.notEqual(asked[0].request_id, asked[1].request_id)
    // The same version refused is said, and not asked for ever.
    asked = []; now = 'old'
    globalThis.fetch = async (path, options = {}) => path.endsWith('/workbench') ? answer(200, { revision: { revision_id: 'old' } }) : (asked.push(1), answer(409, gone))
    await assert.rejects(renderProduction('c', 'p', 'r', 'old'), { code: 'revision_conflict' })
    assert.equal(asked.length, 1)
  } finally { globalThis.fetch = before }
})
