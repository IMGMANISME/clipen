import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { footageMoments, lastSign, missingFirst, momentSeconds, nextUnseen, shotStills, shotsOf, shownBy, tempoAt, withStills, workBlocks } = createSourceLoader()('aiMotion')
const START = Date.parse('2026-12-27T12:00:00Z'), at = (seconds) => new Date(START + seconds * 1000).toISOString()

test('the light follows the last sign of life: bright, then dim after 90 seconds, then out after 8 minutes', () => {
  const last = lastSign({ started_at: at(0), updated_at: at(10), ai_output_at: at(60) })
  assert.equal(last, START + 60_000)
  assert.deepEqual([60, 149, 150, 539, 540].map((seconds) => tempoAt(last, START + seconds * 1000)), ['working', 'working', 'thinking', 'thinking', 'quiet'])
  assert.equal(lastSign({ started_at: null, updated_at: null }), null)
})

const clip = (name, seconds, more = {}) => ({ asset_id: `ast_${name}`, version_id: `av_${name}`, display_name: `${name}.MOV`, kind: 'video', status: 'usable', probe: { duration_seconds: seconds }, streams: [], ...more })

test('no picture of the footage comes twice, every clip has its turn before any has a second, and neighbours are kept apart', () => {
  const items = Array.from({ length: 12 }, (_, index) => clip(`c${String(index).padStart(2, '0')}`, index < 6 ? 2 : 30))
  const { clips, moments } = footageMoments('p', items)
  assert.equal(clips, 12)
  assert.equal(moments.length, 6 + 6 * 6)
  assert.equal(new Set(moments.map((moment) => moment.src)).size, moments.length)
  assert.equal(new Set(moments.slice(0, 12).map((moment) => moment.name)).size, 12)
  const first = moments.slice(0, 12).map((moment) => Number(moment.name.slice(1, 3)))
  assert.ok(first.every((value, index) => index === 0 || Math.abs(value - first[index - 1]) > 1))
})

test('footage that cannot be shown is left out: sounds, files that need attention, a clip with no version', () => {
  const { clips, moments } = footageMoments('p', [clip('a', 5), clip('song', 60, { kind: 'audio' }), clip('bad', 9, { status: 'needs_attention' }), clip('old', 9, { version_id: null }), clip('photo', null, { kind: 'image', probe: null })])
  assert.equal(clips, 2)
  assert.deepEqual([...new Set(moments.map((moment) => moment.name))].sort(), ['a.MOV', 'photo.MOV'])
  assert.deepEqual(footageMoments('p', []), { clips: 0, moments: [] })
})

test('the pictures last about as long as the AI needs, and none is rushed', () => {
  assert.equal(momentSeconds(400), 8)
  assert.equal(momentSeconds(60), 13)
  assert.equal(momentSeconds(3), 20)
})

const media = (id, version, start, frames, from) => ({ kind: 'media', item_id: id, start_frame: start, duration_frames: frames, effects: [{ effect_id: 'video.reframe', version: 1, parameters: { x: .2 } }], source: { version_id: version, start_pts: String(from * 600), end_pts: String(from * 600 + frames * 20), time_base: { num: 1, den: 600 } } })
const timeline = (items) => ({ timeline_id: 't', frame_rate: { num: 30, den: 1 }, duration_frames: 90, canvas: { width: 1920, height: 1080 }, tracks: [{ track_id: 'v1', kind: 'video', items }, { track_id: 'g', kind: 'graphic', items: [{ kind: 'graphic', item_id: 'title', start_frame: 0, duration_frames: 30 }] }] })

test('a shot is read from its place in its footage, and each has a small still', () => {
  const cut = timeline([media('b', 'av_2', 30, 60, 4), media('a', 'av_1', 0, 30, 12)])
  assert.deepEqual(shotsOf(cut).map(({ id, from, length, focus }) => ({ id, from, length, focus })), [{ id: 'a', from: 12, length: 1, focus: { x: .2, y: .5 } }, { id: 'b', from: 4, length: 2, focus: { x: .2, y: .5 } }])
  assert.deepEqual(shotStills('p', cut), { a: '/api/projects/p/media/av_1/still?at=12.5&w=240', b: '/api/projects/p/media/av_2/still?at=5.0&w=240' })
})

test('each shot of the cut is played once; laid out again in another order nothing plays twice, and only a new one is shown', () => {
  const seen = new Set(), shown = []
  const pass = (cut) => { for (let shot = nextUnseen(shotsOf(cut), seen); shot; shot = nextUnseen(shotsOf(cut), seen)) { seen.add(shot.key); shown.push(shot.id) } }
  pass(timeline([media('a', 'av_1', 0, 30, 1), media('b', 'av_2', 30, 30, 1)]))
  pass(timeline([media('b2', 'av_2', 0, 40, 1), media('c', 'av_3', 40, 30, 0), media('a2', 'av_1', 70, 20, 1), media('d', 'av_1', 90, 20, 9)]))
  assert.deepEqual(shown, ['a', 'b', 'c', 'd'])
})

test('what the AI has done is drawn as long as it took, with only what still goes on left open', () => {
  const move = (label, stage, since, until, sequence) => ({ sequence, kind: 'tool_called', label, stage, tool: null, since: at(since), created_at: at(until) })
  const progress = { updated_at: at(90), started_at: at(0), music_search: true, activity: [
    move('讀懂', 'understand', 0, 5, 1), move('找歌', 'music', 20, 22, 2), move('AI 正在操作剪輯工具', null, 40, 41, 3), move('看毛片', 'sources', 50, 90, 4)] }
  const blocks = workBlocks(progress, START + 100_000)
  assert.deepEqual(blocks.map(({ row, open }) => [row, open]), [[0, false], [1, true], [0, true]])
  assert.ok(Math.abs(blocks[0].to - 20 / 104) < 1e-9)
  assert.ok(blocks.every((block) => block.to >= block.from && block.to < 1))
  assert.deepEqual(workBlocks(null, START), [])
  assert.equal(workBlocks({ ...progress, music_search: false }, START + 100_000)[1].open, false)
})

test('a shot of a film made whole is known again in its next version, and what has no still yet gets one first', () => {
  const was = shownBy('run', timeline([media('film1-001', 'av_1', 0, 30, 0), media('film1-002', 'av_1', 30, 30, 1)]), { 'film1-001': 'c1@0', 'film1-002': 'c2@4+' })
  const is = shownBy('run', timeline([media('film2-001', 'av_2', 0, 30, 0), media('film2-002', 'av_2', 30, 30, 1), media('film2-003', 'av_2', 60, 30, 2)]), { 'film2-001': 'c1@0+', 'film2-002': 'c2@4+', 'film2-003': 'c3@1+' })
  assert.deepEqual([is['film2-001'], is['film2-002']], [was['film1-001'], was['film1-002']])
  assert.notEqual(shownBy('other', timeline([media('a', 'av_1', 0, 30, 0)]), { a: 'c1@0' }).a, was['film1-001'])
  const kept = withStills({}, { 'film1-001': 'one', [was['film1-001']]: 'one', [was['film1-002']]: 'two' }, true)
  const shots = Object.entries(is).map(([id, key], at) => ({ id, key, at }))
  assert.deepEqual(missingFirst(shots, kept).map((shot) => shot.at), [2, 0, 1])
  assert.deepEqual(withStills(kept, { 'film2-003': 'three' }, true)[was['film1-002']], 'two')
  const many = Object.fromEntries(Array.from({ length: 700 }, (_, n) => [`s${n}`, 'x']))
  assert.deepEqual(Object.keys(withStills(many, { a: 'new' }, true)), ['a'])
  assert.equal(Object.keys(withStills(many, { a: 'new' }, false)).length, 701)
})
