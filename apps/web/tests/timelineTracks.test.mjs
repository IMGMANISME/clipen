import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const {
  clipLabel, elementLabels, elementSpans,
  classifyComponent,
  groupComponentTracks,
  categoryBaseName,
  labelBehind,
} = load('timelineTracks')

const zh = (z) => z
const en = (_, e) => e

test('classifyComponent routes graphics into the five semantic categories', () => {
  assert.equal(classifyComponent({ label: '轉場 閃白拉鏡' }), 'transition')
  assert.equal(classifyComponent({ label: '地點標籤：淺草雷門' }), 'location')
  assert.equal(classifyComponent({ label: '冰雪粒子（冰雪奇緣光暈）' }), 'light_fx')
  assert.equal(classifyComponent({ label: '金粉飄落' }), 'light_fx')
  assert.equal(classifyComponent({ label: '通緝星星 ★2 迪士尼海洋' }), 'sticker')
  assert.equal(classifyComponent({ label: '通緝星星 ★3 七里ヶ浜' }), 'sticker')
  assert.equal(classifyComponent({ label: '通緝星星 ★4 晴空塔' }), 'sticker')
  assert.equal(classifyComponent({ label: '通緝星星 ★5 回程·滿星' }), 'sticker')
  assert.equal(classifyComponent({ label: '開場標題：東京週末散步' }), 'title_card')
  assert.equal(classifyComponent({ label: '未知舊版元件' }), 'title_card')
})

test('same-category non-overlapping clips from legacy lanes merge into one track', () => {
  const legacySpans = [
    { id: 'tr-1', start: 30, end: 60, label: '轉場 1', sourceLane: 3 },
    { id: 'tr-2', start: 120, end: 150, label: '轉場 2', sourceLane: 1 },
    { id: 'tr-3', start: 210, end: 240, label: '轉場 3', sourceLane: 0 },
    { id: 'loc-1', start: 10, end: 90, label: '地點：表參道', sourceLane: 2 },
    { id: 'loc-2', start: 100, end: 180, label: '取景：晴空塔', sourceLane: 0 },
  ]
  const grouped = groupComponentTracks(legacySpans, zh)
  assert.equal(grouped.length, 2)
  assert.equal(grouped[0].defaultName, '轉場')
  assert.deepEqual(grouped[0].spans.map((s) => s.id), ['tr-1', 'tr-2', 'tr-3'])
  assert.equal(grouped[1].defaultName, '地點標籤')
  assert.deepEqual(grouped[1].spans.map((s) => s.id), ['loc-1', 'loc-2'])
})

test('overlapping clips of the same category open numbered overflow tracks', () => {
  const spans = [
    { id: 'c1', start: 0, end: 100, label: '開場主標題', sourceLane: 0 },
    { id: 'c2', start: 40, end: 120, label: '手寫補充資訊', sourceLane: 1 },
    { id: 'c3', start: 100, end: 180, label: '行程小卡', sourceLane: 2 },
    { id: 'c4', start: 50, end: 90, label: '第三層同時字卡', sourceLane: 3 },
  ]
  const grouped = groupComponentTracks(spans, zh)
  assert.equal(grouped.length, 3)
  assert.deepEqual(grouped.map((g) => g.defaultName), ['字幕／字卡', '字幕／字卡 2', '字幕／字卡 3'])
  // c3 starts at 100 === c1.end, so it packs cleanly into lane 1 without opening lane 4.
  assert.deepEqual(grouped[0].spans.map((s) => s.id), ['c1', 'c3'])
  assert.deepEqual(grouped[1].spans.map((s) => s.id), ['c2'])
  assert.deepEqual(grouped[2].spans.map((s) => s.id), ['c4'])
})

test('legacy multi-track project regroups cleanly with zero clip loss and preserves sourceLane', () => {
  const input = [
    { id: 'a', start: 0, end: 60, label: '開場標題', sourceLane: 0 },
    { id: 'b', start: 30, end: 90, label: '轉場 拉鏡', sourceLane: 3 },
    { id: 'c', start: 45, end: 120, label: '通緝星星 ★2 迪士尼海洋', sourceLane: 2 },
    { id: 'd', start: 50, end: 110, label: '冰雪粒子特效', sourceLane: 1 },
    { id: 'e', start: 130, end: 200, label: '地點：晴空塔城', sourceLane: 0 },
    { id: 'f', start: 140, end: 210, label: '通緝星星 ★3 七里ヶ浜', sourceLane: 4 },
    { id: 'g', start: 150, end: 220, label: '金粉光暈', sourceLane: 2 },
    { id: 'h', start: 230, end: 300, label: '', sourceLane: 1 },
  ]
  const grouped = groupComponentTracks(input, en)
  const outSpans = grouped.flatMap((g) => g.spans)
  assert.equal(outSpans.length, input.length)
  assert.deepEqual(
    outSpans.map((s) => [s.id, s.sourceLane]).sort(),
    input.map((s) => [s.id, s.sourceLane]).sort(),
  )
  assert.equal(categoryBaseName('shot', zh), '主畫面')
  assert.equal(categoryBaseName('music', zh), '配樂')
})

test('a narrow clip says as much of its name as fits, a shot its number', () => {
  // A shot says its whole name where it fits, else its number.
  assert.equal(clipLabel('鏡頭 14', 200, true), '鏡頭 14')
  assert.equal(clipLabel('鏡頭 14', 40, true), '14')
  assert.equal(clipLabel('Shot 3', 30, true), '3')
  assert.equal(clipLabel('鏡頭 14', 20, true), '')
  // Measured, two digits fit a 31px shot.
  const real = (text) => Array.from(text).length * 8.5
  assert.equal(clipLabel('鏡頭 11', 31, true, real), '11')
  // Anything else keeps its name, cut short with "…", while a letter and the "…" fit, as before.
  assert.equal(clipLabel('文字｜會場介紹', 60), '文字｜會場介紹')
  assert.equal(clipLabel('特效｜爐火', 88), '特效｜爐火')
  // Narrower still, it says its first letter; a 22px caption still says one.
  assert.equal(clipLabel('市場歇腳', 22), '市')
  // English says its first letters: a caption with words in it never looks empty.
  assert.equal(clipLabel('the market', 18), 't')
  assert.equal(clipLabel('the market', 30), 'th')
  assert.equal(clipLabel('the market', 40), 'the market')
  assert.equal(clipLabel('市場歇腳', 14), '')
  assert.equal(clipLabel('', 100), '')
})

test('what is painted into the picture lies on a track of its own, whatever its name says', () => {
  const spans = [
    { id: 'p', start: 11374, end: 11422, label: '轉場｜江之電掃過', sourceLane: 0, painted: true },
    { id: 'g', start: 11000, end: 11060, label: '轉場 閃白', sourceLane: 0 },
  ]
  const tracks = groupComponentTracks(spans, zh)
  assert.deepEqual(tracks.map((track) => [track.category, track.spans.map((span) => span.id)]), [['transition', ['g']], ['painted', ['p']]])
  assert.equal(tracks[1].defaultName, '畫筆特效')
})

test('a clip too short for its name has it written behind, only in the room it has', () => {
  // 48 frames of a 10 minute film, the whole film on screen: 4 pixels wide.
  assert.ok(labelBehind('轉場｜江之電掃過', 4, 500) > 100)
  assert.equal(labelBehind('轉場｜江之電掃過', 4, 60), 52)
  assert.equal(labelBehind('轉場｜江之電掃過', 4, 20), 0)
  assert.equal(labelBehind('轉場｜江之電掃過', 200, 500), 0)
  assert.equal(labelBehind('', 4, 500), 0)
})

test('a component is called by its words, a name a person can read, or what it is', () => {
  const one = (id, kind, name, text) => ({ id, kind, name, ...(text ? { text } : {}), start_frame: 0, duration_frames: 10 })
  const elements = [one('a', 'words', 'tag', '第一站'), one('b', 'graphic', 'sun'), one('c', 'graphic', '黃色圓點'), one('d', 'graphic', 'rays'), one('e', 'footage', 'small')]
  assert.deepEqual(elementLabels(elements, zh), { a: '第一站', b: '圖形 1', c: '黃色圓點', d: '圖形 2', e: '影片' })
  assert.deepEqual(elementLabels(elements, en), { a: '第一站', b: 'sun', c: '黃色圓點', d: 'rays', e: 'small' })
})

test('a picture laid over the film is called by its file, in either language, and lies on tracks of pictures', () => {
  const row = (id, more) => ({ id, kind: 'footage', name: 'logo', start_frame: 0, duration_frames: 90, at: 1, ...more })
  const elements = [row('a', { file: '小山Logo' }), row('b', { file: '小山Logo', start_frame: 200 }), row('c', { name: '' })]
  assert.deepEqual(elementLabels(elements, zh), { a: '小山Logo', b: '小山Logo', c: '影片' })
  assert.deepEqual(elementLabels(elements, en), { a: '小山Logo', b: '小山Logo', c: 'Inset' })
  assert.deepEqual(elementSpans(elements, zh).spans.map((span) => span.category), ['picture', 'picture', 'inset'])
})
