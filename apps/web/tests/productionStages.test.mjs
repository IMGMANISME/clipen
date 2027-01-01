import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createSourceLoader } from './sourceLoader.mjs'

const { stageOf, stepClass, latestMove, elapsedLabel, settlesSoon, finishingAlone, previewProblem, needsTheBar, opening, STAGE_NAMES } = createSourceLoader()('productionStages')
const move = (label) => ({ sequence: 1, kind: 'tool_called', label, tool: null, created_at: '2026-12-21T00:00:00Z' })

test('before the AI saves a change, the picture says what it is doing and which step it is on', () => {
  const progress = { updated_at: null, activity: [move('開始製作'), move('正在看素材')], stages: ['understand', 'sources', 'edit'], reached: 1, started_at: '2026-12-21T00:00:00Z' }
  assert.deepEqual(stageOf(progress), { planned: ['understand', 'sources', 'edit'], reached: 1, step: 1 })
  assert.equal(latestMove(progress), '正在看素材')
  assert.match(elapsedLabel(progress.started_at, Date.parse('2026-12-21T00:04:05Z')), /4.*05/)
})

test('an AI that goes back to an earlier step is shown there, with the steps it has been to still marked', () => {
  const progress = { updated_at: null, activity: [move('畫鏡頭之間的動作與畫面')], stages: ['understand', 'sources', 'music', 'edit', 'graphics', 'render', 'review'], reached: 5, now: 4 }
  const { step, reached, planned } = stageOf(progress)
  assert.deepEqual([step, reached], [4, 5])
  assert.deepEqual(planned.map((_, index) => stepClass(index, step, reached)), ['is-done', 'is-done', 'is-done', 'is-done', 'is-now', 'is-done', ''])
})

test('a move that only says the work started is not shown, and no step reached reads as before the first', () => {
  const progress = { updated_at: null, activity: [move('開始製作')], reached: -1 }
  assert.equal(latestMove(progress), null)
  assert.equal(stageOf(progress).step, -1)
  assert.ok(stageOf(progress).planned.length > 0)
  assert.equal(latestMove(null), null)
})

test('the page keeps looking while Clipen measures a held-back draft whose preview was just made', () => {
  const now = Date.parse('2026-12-25T16:54:30Z')
  const status = (state, code, preview) => ({ latest_run: { state, error_code: code }, production: { preview } })
  const made = { state: 'succeeded', completed_at: '2026-12-25T16:54:26Z' }
  assert.equal(settlesSoon(status('failed', 'delivery_blocked', made), now), true)
  assert.equal(settlesSoon(status('succeeded', null, made), now), false)
  assert.equal(settlesSoon(status('failed', 'delivery_blocked', { ...made, state: 'failed' }), now), false)
  assert.equal(settlesSoon(status('failed', 'delivery_blocked', { ...made, completed_at: '2026-12-25T15:54:26Z' }), now), false)
})

test('a film the AI finished cutting is not called unfinished while Clipen makes its preview', () => {
  const now = Date.parse('2026-12-25T16:54:30Z')
  const status = (preview, codes = ['mix_review_required'], run = {}) => ({
    latest_run: { state: 'failed', error_code: 'delivery_blocked', ...run },
    production: { draft: { revision_id: 'r2' }, validation: { valid: false, issues: codes.map((code) => ({ code })) }, preview: preview && { revision_id: 'r2', ...preview } },
  })
  // Not begun, begun, cut short by closing Clipen (it begins again).
  for (const preview of [null, { state: 'queued' }, { state: 'running' }, { state: 'interrupted' }, { state: 'failed', revision_id: 'r1' }]) assert.equal(finishingAlone(status(preview), now), 'making')
  for (const state of ['failed', 'cancelled']) assert.equal(finishingAlone(status({ state }), now), 'not_made')
  // Made, and being measured: however long that takes, and also once its sound has passed.
  assert.equal(finishingAlone(status({ state: 'succeeded', completed_at: '2026-12-25T16:54:26Z' }), now), 'checking')
  for (const codes of [['mix_review_required'], []]) {
    const long = status({ state: 'succeeded', completed_at: '2026-12-25T16:20:00Z' }, codes)
    assert.equal(finishingAlone({ ...long, production: { ...long.production, checking: true } }, now), 'checking')
  }
  // Something in the film itself is left to mend, or it is no such film.
  assert.equal(finishingAlone(status({ state: 'running' }, ['mix_review_required', 'program_subtitles_missing']), now), null)
  assert.equal(finishingAlone(status({ state: 'running' }, []), now), null)
  assert.equal(finishingAlone(status({ state: 'running' }, undefined, { error_code: 'provider_usage_limit' }), now), null)
  assert.equal(finishingAlone(status({ state: 'running' }, undefined, { state: 'succeeded' }), now), null)
  assert.equal(finishingAlone(status({ state: 'succeeded', completed_at: '2026-12-25T10:00:00Z' }), now), null)
})

test('a preview that was not made says what the person can do about it', () => {
  assert.match(previewProblem('disk_full'), /磁碟空間不足/)
  assert.match(previewProblem('media_offline'), /磁碟/)
  assert.match(previewProblem('sound_mix_failed'), /配樂/)
  assert.match(previewProblem(null), /再試/)
})

test('a film that was stopped with only its making left offers to go on beside the cut it already shows', () => {
  assert.deepEqual([needsTheBar('cancelled', true), needsTheBar('cancelled', false), needsTheBar('succeeded', false), needsTheBar(undefined, undefined)], [true, false, false, false])
  assert.ok(['queued', 'running', 'failed', 'interrupted'].every((state) => needsTheBar(state, false)))
})

test('what the AI is at begins with a capital where it stands by itself, whatever it is called within a sentence', () => {
  assert.equal(opening('looking at what is to change'), 'Looking at what is to change')
  assert.equal(opening('看要改的地方'), '看要改的地方')
  assert.equal(opening(''), '')
  for (const page of ['ProductionStatusPanel.tsx', 'AiWorking.tsx']) {
    const source = readFileSync(new URL(`../src/${page}`, import.meta.url), 'utf8')
    // The name of a step within “Stopped before …” stays as it is; everywhere else it is the opening of a line.
    for (const line of source.split('\n').filter((one) => one.includes('STAGE_NAMES[') && !one.includes('stoppedBefore'))) assert.ok(line.includes('opening(') || line.includes('const doingNow'), line)
    assert.ok(!source.includes('<strong>{doingNow ??'), 'the headline opens with a capital')
  }
  assert.ok(Object.keys(STAGE_NAMES).length > 0)
})
