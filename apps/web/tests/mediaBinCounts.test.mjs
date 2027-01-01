import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { binCounts } = createSourceLoader()('mediaBinCounts')

const item = (n, kind, status = 'usable') => ({ asset_id: `a${n}`, display_name: `${n}.mov`, kind, status })

test('the media bin counts the whole folder, not the first 100 items it has loaded', () => {
  // A folder of 340 files: the first page holds 100 videos, the counts cover everything.
  const page = {
    items: Array.from({ length: 100 }, (_, n) => item(n, 'video')),
    counts: { video: 300, audio: 12, image: 20, unknown: 0, ignored: 5, hidden: 3 },
  }
  assert.deepEqual(binCounts(page), { media: 332, video: 300, audio: 12, image: 20, ignored: 5, hidden: 3 })
})

test('a page from an older Clipen without counts falls back to the loaded items', () => {
  const page = {
    items: [item(1, 'video'), item(2, 'audio', 'needs_attention'), item(3, 'image'),
      { asset_id: 'x', display_name: 'notes.txt', kind: 'unknown', status: 'ignored' },
      { asset_id: 'y', display_name: '._A001.mov', kind: 'unknown', status: 'ignored' }],
  }
  assert.deepEqual(binCounts(page), { media: 3, video: 1, audio: 1, image: 1, ignored: 1, hidden: 1 })
  assert.deepEqual(binCounts(null), { media: 0, video: 0, audio: 0, image: 0, ignored: 0, hidden: 0 })
})
