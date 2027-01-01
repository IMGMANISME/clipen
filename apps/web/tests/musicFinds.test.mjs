import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { language: 'zh-TW', languages: ['zh-TW'] } })
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => null, setItem() {}, removeItem() {} } })
const load = createSourceLoader({ './api': { musicListenUrl: (project, asset) => `/${project}/${asset}` } })

function nodes(tree, predicate, found = []) {
  if (Array.isArray(tree)) tree.forEach((node) => nodes(node, predicate, found))
  else if (tree && typeof tree === 'object') { if (predicate(tree)) found.push(tree); nodes(tree.props?.children, predicate, found) }
  return found
}

test('feelings are pressed on and off and stop at four', () => {
  const { withFeeling } = load('musicFinds')
  assert.deepEqual(withFeeling(['calm'], 'piano'), ['calm', 'piano'])
  assert.deepEqual(withFeeling(['calm', 'piano'], 'calm'), ['piano'])
  assert.deepEqual(withFeeling(['a', 'b', 'c', 'd'], 'e'), ['a', 'b', 'c', 'd'])
})

test('the page says why no song came from the web', () => {
  const { noneFromTheAi } = load('musicFinds')
  const say = (more = {}) => noneFromTheAi({ ai: 'Antigravity', without_ai: null, pages_named: 9, why_none: null, ...more })
  assert.equal(say(), '沒找到能用的歌。')
  assert.equal(say({ pages_named: 0 }), '沒找到歌。')
  assert.equal(say({ pages_named: null, without_ai: 'AI 的額度用完了' }), '只找了公開音樂庫：AI 的額度用完了')
  assert.equal(say({ pages_named: null, ai: null }), '')
})

test('a licence reads as credits write it', () => {
  const { licenceName } = load('musicFinds')
  assert.equal(licenceName('by', '4.0'), 'CC BY 4.0')
  assert.equal(licenceName('cc0', '1.0'), 'CC0')
})

test('the songs the AI kept can take the place of the one it chose', () => {
  const { MusicPick } = load('MusicPick')
  const pick = { asset_id: 'a', name: '港口', why: '開頭安靜。', alternates: [{ asset_id: 'b', name: '山路', why: '更輕快。' }] }
  const swaps = []
  const draw = (musicId, disabled = false) => MusicPick({ pick, projectId: 'p', musicId, disabled, onSwap: (...swap) => swaps.push(swap) })
  const button = (tree) => nodes(tree, (node) => node.type === 'button')[0]
  button(draw('')).props.onClick()
  assert.deepEqual(swaps, [['b', '山路']])
  assert.equal(button(draw('')).props.disabled, false)
  assert.equal(button(draw('b')).props.disabled, true)
  assert.equal(button(draw('', true)).props.disabled, true)
  assert.equal(nodes(draw(''), (node) => node.props?.role === 'status').length, 0)
  assert.equal(nodes(draw('b'), (node) => node.props?.role === 'status').length, 1)
  assert.match(load('musicFinds').swapRequest('山路'), /山路/)
})

test('a song whose terms nobody could confirm says so wherever it is shown', () => {
  const { licenceName, unconfirmedMusic } = load('musicFinds')
  assert.equal(licenceName('unconfirmed', ''), '授權狀態未確認')
  const used = (name, license) => ({ name, provenance: { license, source_url: `https://example.org/${name}` } })
  assert.deepEqual(unconfirmedMusic([used('港口', 'unconfirmed'), used('山路', 'by'), used('港口', 'unconfirmed')]), [{ name: '港口', url: 'https://example.org/港口' }])
  const { MusicPick } = load('MusicPick')
  const page = { license_confirmed: false, source_url: 'https://example.org/song' }
  const draw = (pick) => MusicPick({ pick, projectId: 'p', musicId: '', disabled: false, onSwap() {} })
  const marks = (pick) => nodes(draw(pick), (node) => typeof node.type === 'function').map((node) => node.type(node.props)).filter(Boolean)
  const other = { asset_id: 'b', name: '山路', why: '更輕快。' }
  assert.equal(marks({ asset_id: 'a', name: '港口', why: '開頭安靜。', alternates: [other] }).length, 0)
  assert.deepEqual(marks({ asset_id: 'a', name: '港口', why: '開頭安靜。', ...page, alternates: [{ ...other, ...page }] }).map((node) => node.props.href), [page.source_url, page.source_url])
})

test('waiting says how far it is', () => {
  const { searchingText } = load('musicFinds')
  assert.match(searchingText({ stage: { stage: 'ai' }, tracks: [], ai: 'Claude' }), /正在找/)
  assert.match(searchingText({ stage: { stage: 'ai', again: true }, tracks: [], ai: 'Claude' }), /還在找/)
  assert.match(searchingText({ stage: { stage: 'reading', pages: 6 }, tracks: [], ai: 'Claude' }), /確認授權/)
  assert.match(searchingText({ stage: { stage: 'fetching' }, tracks: [{}, {}], ai: null }), /2 首/)
})

test('how the music is to be found is remembered for each project until its film is started', () => {
  const kept = new Map()
  const before = globalThis.localStorage
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) } })
  try {
    const { keepMusicChoice, keptMusicChoice, forgetMusicChoice } = load('musicWay')
    assert.deepEqual(keptMusicChoice('p'), {})
    keepMusicChoice('p', { way: 'find' })
    keepMusicChoice('p', { musicId: 'fa_1' })
    assert.deepEqual(keptMusicChoice('p'), { way: 'find', musicId: 'fa_1' })
    assert.deepEqual(keptMusicChoice('other'), {})
    // Back to the AI's choice: nothing is left behind.
    keepMusicChoice('p', { way: undefined })
    keepMusicChoice('p', { musicId: undefined })
    assert.equal(kept.size, 0)
    keepMusicChoice('p', { way: 'upload' })
    forgetMusicChoice('p')
    assert.deepEqual(keptMusicChoice('p'), {})
    kept.set('clipen:music-choice:p', 'not json')
    assert.deepEqual(keptMusicChoice('p'), {})
  } finally { Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: before }) }
})
