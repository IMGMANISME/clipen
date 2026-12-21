import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { deliveryIssues, deliveryFixRequest, deliveryHint, aiCanFix } = createSourceLoader()('productionMessages')
const rate = { num: 30, den: 1 }

test('each failed check is its own line, each uncaptioned line with its time', () => {
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: [
    { code: 'program_subtitles_missing', ranges: [{ start_frame: 540 }, { start_frame: 90 }] },
    { code: 'subtitle_coverage_incomplete', ranges: [{ start_frame: 540 }] },
    { code: 'production_music_required' },
    { code: 'production_music_required' },
    { code: 'something_internal' },
  ] }, rate)
  assert.deepEqual(issues.map((issue) => issue.seconds), [3, 18, null, null])
  assert.equal(new Set(issues.map((issue) => issue.key)).size, 4)
  // A check with no plain wording is still said, on one last line.
  assert.equal(issues.at(-1).key, 'others')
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

test('every check a draft can be held back by is said plainly, with a fix', () => {
  const codes = ['video_required', 'multiple_video_tracks_unsupported', 'graphics_delivery_unsupported', 'video_end_mismatch',
    'item_out_of_bounds', 'unsupported_effect', 'source_speech_evidence_missing', 'subtitle_muted_source',
    'retimed_speech_mapping_unavailable', 'subtitle_source_changed', 'mix_review_required', 'hdr_preview_unsupported',
    'text_style_missing', 'audio_out_of_bounds', 'agent_audio_out_of_bounds', 'title_cards_disabled', 'program_subtitle_style_required',
    'subtitle_draft_unreliable', 'component_too_short', 'component_too_long', 'component_anchor_missing',
    'component_anchor_out_of_bounds', 'component_retired', 'component_still_missing', 'custom_component_render_failed',
    'preview_title_font_missing', 'preview_text_overflow', 'program_subtitle_overflow', 'preview_title_limit_exceeded',
    'text_limit_96', 'production_text_limit', 'production_duration_below_target', 'user_music_mismatch']
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: codes.map((code) => ({ code })) }, rate)
  assert.deepEqual(issues.map((issue) => issue.key), codes)
  assert.ok(issues.every((issue) => issue.what && issue.fix))
})

test('a limit says which one was passed', () => {
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: [{ code: 'production_limits_exceeded', field: 'effects' }] }, rate)
  assert.equal(issues.length, 1)
  assert.match(issues[0].what, /effects|效果/)
})

test('checks with no plain wording are counted on one line', () => {
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: [{ code: 'mystery_one' }, { code: 'mystery_two' }, { code: 'mystery_one' }] }, rate)
  assert.equal(issues.length, 1)
  assert.match(issues[0].what, /2/)
  assert.ok(deliveryFixRequest(issues))
})

test('the status line names a check even when it has no plain wording', () => {
  const { deliveryHint } = createSourceLoader()('productionMessages')
  assert.ok(deliveryHint({ revision_id: 'r', valid: false, issues: [{ code: 'mystery_one' }] }, rate))
  assert.equal(deliveryHint({ revision_id: 'r', valid: true, issues: [] }, rate), null)
})

test('captions whose timing is unchecked are not called missing captions', () => {
  const issues = deliveryIssues({ revision_id: 'r', valid: false, issues: [
    { code: 'subtitle_alignment_required', item_ids: ['a', 'b', 'c'], alignment_supported: true },
  ] }, rate)
  assert.equal(issues.length, 1)
  assert.ok(!issues[0].what.includes('沒有字幕') && !issues[0].what.includes('without a caption'))
  assert.ok(issues[0].what.includes('3'))
  assert.ok(aiCanFix(issues[0]))
  assert.ok(deliveryFixRequest(issues))
})

test('where this computer cannot check caption timing, nothing is handed to the AI', () => {
  const validation = { revision_id: 'r', valid: false, issues: [
    { code: 'subtitle_alignment_required', item_ids: Array.from({ length: 13 }, (_, i) => `s${i}`), alignment_supported: false },
  ] }
  const issues = deliveryIssues(validation, rate)
  assert.equal(issues.length, 1)
  assert.ok(issues[0].what.includes('13'))
  assert.equal(aiCanFix(issues[0]), false)
  assert.equal(deliveryFixRequest(issues), null)
  const hint = deliveryHint(validation, rate)
  assert.ok(!hint.includes('交給 AI') && !hint.includes('hand it to the AI'))
  // Alongside a check the AI can fix, only that one goes in the request.
  const mixed = deliveryIssues({ ...validation, issues: [...validation.issues, { code: 'production_music_required' }] }, rate)
  const request = deliveryFixRequest(mixed)
  assert.ok(request && !request.includes('核對') && !request.includes('timing'))
})
