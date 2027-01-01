import assert from 'node:assert/strict'
import test from 'node:test'
import { length, said, tooMuch } from '../../scripts/words.mjs'

test('the words of the pages are counted as they are read, and only more than was agreed to is told', () => {
  assert.equal(length('約 ${n} 分鐘 · 4K'), 5)
  assert.deepEqual(said("t('取消', 'Cancel') + t(`第 ${n} 顆`, `Shot ${n}`) + t('Skill', 'Skill')"), ['取消', '第 ${n} 顆'])
  const now = { 'A.tsx': { sum: 104, long: [] }, 'B.tsx': { sum: 30, long: ['說好的長句'] } }
  assert.deepEqual(tooMuch(now, { files: { 'A.tsx': 100, 'B.tsx': 30 }, long: ['說好的長句'] }), [])
  assert.equal(tooMuch({ ...now, 'C.tsx': { sum: 60, long: ['新的長句'] } }, { files: { 'A.tsx': 60, 'B.tsx': 30 }, long: ['說好的長句'] }).length, 3)
})
