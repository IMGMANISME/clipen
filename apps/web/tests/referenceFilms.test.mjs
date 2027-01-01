import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { askingText, clock, shortName } = createSourceLoader()('referenceFilmData')

test('a long file name keeps how it begins, how it ends and its kind', () => {
  assert.equal(shortName('旅行.mp4'), '旅行.mp4')
  const long = shortName('SaveClip.App_AQMBrlyvPu9NTQQqqJ2iW7oYmaZWyAj0JOH1cROJWITztq2M4a6Zx.mp4')
  assert.equal(long, 'SaveClip.App_AQMBrl…a6Zx.mp4')
  assert.ok([...long].length <= 28)
  for (const name of ['a'.repeat(200), '😀'.repeat(60) + '.mov', '.' + 'x'.repeat(90), 'a.' + 'b'.repeat(90)]) assert.ok([...shortName(name)].length <= 28, name)
  assert.equal(shortName('剛好二十八個字的檔名不用縮短.mp4'), '剛好二十八個字的檔名不用縮短.mp4')
})
test('time spent reads as a clock', () => assert.deepEqual([0, 9.9, 75, 3600].map(clock), ['0:00', '0:09', '1:15', '60:00']))

test('while the AI writes only what is out of the ordinary is said', () => {
  const zh = (a) => a, now = Date.parse('2026-12-31T10:00:00Z')
  const sign = (more) => ({ doing: 'thinking', since: '2026-12-31T09:59:00Z', at: '2026-12-31T09:59:00Z', speaks: false, ...more })
  assert.equal(askingText({ asking: sign(), usually: null }, 'Codex', 60, now, zh), null)
  assert.equal(askingText({ asking: sign(), usually: 72 }, 'Codex', 60, now, zh), '平常約 1:12')
  assert.match(askingText({ asking: sign({ doing: 'retrying', retry: { attempt: 2, most: 5, again_at: null, why: 'network' } }), usually: 72 }, 'Codex', 60, now, zh), /^連不上 AI，正在再試（第 2 次）$/)
  assert.equal(askingText({ asking: sign(), usually: 72 }, 'Codex', 179, now, zh), '平常約 1:12')
  assert.match(askingText({ asking: sign(), usually: 72 }, 'Codex', 181, now, zh), /^Codex 執行時間較長/)
  assert.equal(askingText({ asking: sign(), usually: null }, 'Codex', 299, now, zh), null)
})
