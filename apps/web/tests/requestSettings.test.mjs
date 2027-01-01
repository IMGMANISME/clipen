import assert from 'node:assert/strict'
import test, { beforeEach } from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const { readRequest } = load('requestReading')
const { chosenFromFilm, forgetSetup, settle, storeSetup, storedSetup, withStored } = load('requestSettings')
const { keepMusicChoice, keptMusicChoice } = load('musicWay')

const QUICK = [20, 30, 45, 60, 90, 120, 180]
const untouched = { length: { seconds: '', custom: false, by: 'default' }, shape: { value: '16:9', by: 'default' }, captions: null, music: { touched: false, none: false }, kept: {} }
const hand = { length: (seconds) => ({ seconds: String(seconds), custom: !QUICK.includes(seconds), by: 'hand' }), shape: (value) => ({ value, by: 'hand' }) }
const look = (text, change = {}) => settle(readRequest(text), { ...untouched, ...change }, QUICK)

beforeEach(() => {
  const kept = new Map()
  globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, String(value)), removeItem: (key) => kept.delete(key) }
})

test('a request that says nothing of the settings leaves everything as it was', () => {
  const plain = look('節奏輕快，結尾停在海邊')
  assert.deepEqual(plain, { length: { seconds: '', custom: false, written: false }, shape: { value: '16:9', written: false }, captions: { value: 'free', written: false }, music: { none: false, written: false }, differences: [], overruled: [] })
})

test('settings nobody touched follow the request, and go on following it as it is rewritten', () => {
  const first = look('10 分鐘的直式影片，不要字幕，不要配樂')
  assert.deepEqual(first.length, { seconds: '600', custom: true, written: true })
  assert.deepEqual(first.shape, { value: '9:16', written: true })
  assert.deepEqual(first.captions, { value: 'none', written: true })
  assert.deepEqual(first.music, { none: true, written: true })
  assert.deepEqual([first.differences, first.overruled], [[], []])
  // A length with a button of its own is shown on the button.
  assert.deepEqual(look('60 秒的影片').length, { seconds: '60', custom: false, written: true })
  // The words gone, the settings go back to what they were.
  assert.deepEqual(look('輕快的影片').length, { seconds: '', custom: false, written: false })
  const template = { shape: { value: '9:16', by: 'default' } }
  assert.equal(look('橫式影片', template).shape.value, '16:9')
  assert.equal(look('輕快的影片', template).shape.value, '9:16')
})

test('a setting chosen by hand is never changed by the request; the difference is asked about', () => {
  const both = look('剪一支 10 分鐘的影片，直式', { length: hand.length(20), shape: hand.shape('16:9') })
  assert.equal(both.length.seconds, '20')
  assert.equal(both.shape.value, '16:9')
  assert.deepEqual(both.differences.map(({ setting, words, written, set }) => [setting, words, written, set]), [['length', '10 分鐘', 600, 20], ['shape', '直式', '9:16', '16:9']])
  // Auto pressed by hand is a choice as well.
  assert.deepEqual(look('10 分鐘的影片', { length: { seconds: '', custom: false, by: 'hand' } }).differences.map((d) => d.set), [null])
})

test('a hand-picked setting that agrees with the request is not asked about', () => {
  assert.deepEqual(look('10 分鐘的影片', { length: hand.length(600) }).differences, [])
  assert.deepEqual(look('直式影片', { shape: hand.shape('4:5') }).differences, [])
  assert.deepEqual(look('60 秒左右的影片', { length: hand.length(62) }).differences, [])
  assert.deepEqual(look('2 到 3 分鐘的影片', { length: hand.length(120) }).differences, [])
  assert.deepEqual(look('不要超過 1 分鐘', { length: hand.length(45) }).differences, [])
  assert.deepEqual(look('不要超過 1 分鐘', { length: { seconds: '', custom: false, by: 'hand' } }).differences, [])
  const over = look('不要超過 1 分鐘', { length: hand.length(180) }).differences
  assert.deepEqual([over.length, over[0].written], [1, null])
  // A number half typed is not a choice yet.
  assert.deepEqual(look('10 分鐘的影片', { length: { seconds: '6', custom: true, by: 'hand' } }).differences, [])
})

test('an answer is kept until either side changes', () => {
  const chosen = { length: hand.length(20) }
  const [asked] = look('10 分鐘的影片', chosen).differences
  const kept = { ...chosen, kept: { length: asked.key } }
  const after = look('10 分鐘的影片', kept)
  assert.deepEqual([after.differences, after.overruled], [[], [{ setting: 'length', words: '10 分鐘' }]])
  // The same length in other words is the same question.
  assert.deepEqual(look('十分鐘的影片，節奏快', kept).differences, [])
  assert.equal(look('5 分鐘的影片', kept).differences.length, 1)
  assert.equal(look('10 分鐘的影片', { ...kept, length: hand.length(30) }).differences.length, 1)
  // Words taken out again leave nothing set aside.
  assert.deepEqual(look('輕快的影片', kept).overruled, [])
})

test('music the person took is theirs; the request asks before taking it away', () => {
  const [asked] = look('不要配樂', { music: { touched: true, none: false } }).differences
  assert.deepEqual([asked.setting, asked.written, asked.set], ['music', 'none', 'wanted'])
  assert.deepEqual(look('加上輕快的配樂', { music: { touched: true, none: true } }).differences.map((d) => [d.written, d.set]), [['wanted', 'none']])
  assert.deepEqual(look('加上輕快的配樂', { music: { touched: true, none: false } }).differences, [])
  assert.deepEqual(look('加上輕快的配樂').music, { none: false, written: false })
})

test('the captions control answers for itself, and the words it goes against are named to the AI', () => {
  const other = look('不要字幕', { captions: 'wanted' })
  assert.deepEqual(other.captions, { value: 'wanted', written: false })
  assert.deepEqual([other.differences, other.overruled], [[], [{ setting: 'captions', words: '不要字幕' }]])
  assert.deepEqual(look('不要字幕', { captions: 'none' }).overruled, [])
})

test('a template\'s own length gives way to the request, also to a limit in it', () => {
  const learnt = { length: { seconds: '90', custom: false, by: 'default' } }
  assert.equal(look('輕快一點', learnt).length.seconds, '90')
  assert.deepEqual(look('3 分鐘的影片', learnt).length, { seconds: '180', custom: false, written: true })
  assert.equal(look('不要超過 1 分鐘', learnt).length.seconds, '')
})

test('another film from an earlier one asks nothing that was settled for it', () => {
  const from = (film) => { const reading = readRequest(film.brief); return settle(reading, chosenFromFilm(film, reading, QUICK), QUICK) }
  // Made as its request said: it goes on following the request.
  const followed = { brief: '10 分鐘的直式影片，不要字幕，不要配樂', target_duration_seconds: 600, aspect_ratio: '9:16', captions: 'none', music_choice: { mode: 'none' } }
  const again = from(followed)
  assert.deepEqual([again.length.written, again.shape.written, again.captions.written, again.music.written, again.differences], [true, true, true, true, []])
  // The person kept their settings over the words then; they are not asked again.
  const kept = { brief: '10 分鐘的直式影片，不要字幕', target_duration_seconds: 20, aspect_ratio: '16:9', brief_overruled: [{ setting: 'length', words: '10 分鐘' }, { setting: 'shape', words: '直式' }, { setting: 'captions', words: '不要字幕' }] }
  const same = from(kept)
  assert.deepEqual([same.length.seconds, same.shape.value, same.captions.value, same.differences], ['20', '16:9', 'free', []])
  assert.equal(same.overruled.length, 3)
  // Kept on Auto.
  const auto = from({ brief: '10 分鐘的影片', aspect_ratio: '16:9', brief_overruled: [{ setting: 'length', words: '10 分鐘' }] })
  assert.deepEqual([auto.length.seconds, auto.differences], ['', []])
})

test('a film made before this version is asked about once where its settings and request differ', () => {
  const film = { brief: '剪一支 10 分鐘的旅遊精華。', target_duration_seconds: 20, aspect_ratio: '16:9', music_choice: null }
  const reading = readRequest(film.brief)
  const again = settle(reading, chosenFromFilm(film, reading, QUICK), QUICK)
  assert.deepEqual([again.length.seconds, again.differences.map((d) => d.setting)], ['20', ['length']])
})

test('settings from an earlier film are a choice for a request written now', () => {
  const chosen = chosenFromFilm({ target_duration_seconds: 60, aspect_ratio: '9:16', music_choice: { mode: 'user' } }, {}, QUICK)
  const now = settle(readRequest('3 分鐘，橫式，不要配樂'), chosen, QUICK)
  assert.deepEqual(now.differences.map((d) => d.setting), ['length', 'shape', 'music'])
  // Landscape and Auto are where every form starts: they follow.
  const start = settle(readRequest('3 分鐘，直式'), chosenFromFilm({ aspect_ratio: '16:9' }, {}, QUICK), QUICK)
  assert.deepEqual([start.length.seconds, start.shape.value, start.differences], ['180', '9:16', []])
})

test('choices made by hand outlive a restart, and what only follows the request is not kept', () => {
  storeSetup('p', { ...untouched, length: hand.length(20), captions: 'free', kept: { length: 'k' } })
  assert.deepEqual(storedSetup('p'), { length: { seconds: '20', custom: false }, captions: 'free', kept: { length: 'k' } })
  const reopened = withStored(untouched, storedSetup('p'))
  assert.equal(reopened.length.by, 'hand')
  assert.equal(settle(readRequest('10 分鐘的影片'), reopened, QUICK).differences.length, 1)
  storeSetup('p', untouched)
  assert.equal(localStorage.getItem('clipen:setup-choice:p'), null)
  storeSetup('p', { ...untouched, shape: hand.shape('1:1') })
  forgetSetup('p')
  assert.deepEqual(storedSetup('p'), {})
  for (const broken of ['nonsense', 'null', '{"shape":"2:1","length":5,"captions":"x"}']) {
    localStorage.setItem('clipen:setup-choice:p', broken)
    assert.deepEqual(storedSetup('p'), {})
  }
})

test('music put back or taken out by hand is remembered beside the way it is found', () => {
  keepMusicChoice('p', { none: false })
  assert.deepEqual(keptMusicChoice('p'), { none: false })
  keepMusicChoice('p', { musicId: 'song', none: undefined })
  assert.deepEqual(keptMusicChoice('p'), { musicId: 'song' })
  keepMusicChoice('p', { musicId: undefined })
  assert.equal(localStorage.getItem('clipen:music-choice:p'), null)
})
