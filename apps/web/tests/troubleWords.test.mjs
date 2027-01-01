import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { productionProblem } = createSourceLoader()('productionMessages')

test('footage that is not there is counted and named, those that are not named among them', () => {
  assert.deepEqual(productionProblem('footage_missing', 'Codex', 'a.mov'), { title: '找不到 1 個素材', next: 'a.mov。還原檔名或位置後可繼續。' })
  // A name may hold the mark that stands between them on the page.
  assert.deepEqual(productionProblem('footage_missing', 'Codex', '京都、大阪.mov / b.mov'), { title: '找不到 2 個素材', next: '京都、大阪.mov、b.mov。還原檔名或位置後可繼續。' })
  assert.equal(productionProblem('footage_missing', 'Codex', 'a.mov / b.mov / c.mov / +4').title, '找不到 7 個素材')
})

test('a disk that stopped a film is told with what is kept and what to do', () => {
  assert.deepEqual(productionProblem('footage_gone', 'Codex', 'SSD'), { title: '素材磁碟「SSD」未連接', next: '進度已保留，連接後可繼續。' })
  assert.deepEqual(productionProblem('disk_full'), { title: '磁碟空間不足', next: '進度已保留，釋出空間後可繼續。' })
  assert.deepEqual(productionProblem('workspace_gone'), { title: '作品磁碟已連接', next: '可以繼續。' })
})
