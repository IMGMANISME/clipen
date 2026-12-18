import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { deliveryIssues, deliveryFixRequest } = createSourceLoader()('productionMessages')
const rate = { num: 30, den: 1 }

test('each failed check is its own line, each uncaptioned line with its time', () => {
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: [
    { code: 'program_subtitles_missing', ranges: [{ start_frame: 540 }, { start_frame: 90 }] },
    { code: 'subtitle_coverage_incomplete', ranges: [{ start_frame: 540 }] },
    { code: 'production_music_required' },
    { code: 'production_music_required' },
    { code: 'something_internal' },
  ] }, rate)
  assert.deepEqual(issues.map((issue) => issue.seconds), [3, 18, null])
  assert.equal(new Set(issues.map((issue) => issue.key)).size, 3)
  const request = deliveryFixRequest(issues)
  assert.ok(request.includes('0:03') && request.includes('0:18'))
})

test('a passed draft has nothing to fix', () => {
  assert.deepEqual(deliveryIssues({ revision_id: 'r', valid: true, issues: [] }, rate), [])
  assert.equal(deliveryFixRequest([]), null)
})

test('collisions, gaps, silent music and an uncut film are each said plainly', () => {
  const codes = ['text_layout_collision', 'program_component_collision', 'video_gap_or_overlap', 'music_effectively_silent', 'production_editing_required']
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: codes.map((code) => ({ code })) }, rate)
  assert.deepEqual(issues.map((issue) => issue.key), codes)
  assert.ok(issues.every((issue) => issue.what && issue.fix))
})
