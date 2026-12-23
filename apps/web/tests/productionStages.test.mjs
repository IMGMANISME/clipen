import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { stageOf, latestMove, elapsedLabel } = createSourceLoader()('productionStages')
const move = (label) => ({ sequence: 1, kind: 'tool_called', label, tool: null, created_at: '2026-12-21T00:00:00Z' })

test('before the AI saves a change, the picture says what it is doing and which step it is on', () => {
  const progress = { updated_at: null, activity: [move('開始製作'), move('正在看素材')], stages: ['understand', 'sources', 'edit'], reached: 1, started_at: '2026-12-21T00:00:00Z' }
  assert.deepEqual(stageOf(progress), { planned: ['understand', 'sources', 'edit'], step: 1 })
  assert.equal(latestMove(progress), '正在看素材')
  assert.match(elapsedLabel(progress.started_at, Date.parse('2026-12-21T00:04:05Z')), /4.*05/)
})

test('a move that only says the work started is not shown, and no step reached reads as before the first', () => {
  const progress = { updated_at: null, activity: [move('開始製作')], reached: -1 }
  assert.equal(latestMove(progress), null)
  assert.equal(stageOf(progress).step, -1)
  assert.ok(stageOf(progress).planned.length > 0)
  assert.equal(latestMove(null), null)
})
