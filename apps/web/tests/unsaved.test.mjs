import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

// The page's own part, a field left before saving, needs a browser and is tried in the app.
const load = createSourceLoader()('unsaved')
const { listUnsaved, noteUnsaved, saveUnsaved } = load

test('what saves itself is saved without asking; the rest is named and saved one after another', async () => {
  const done = []
  const note = (key, item = {}) => { const back = noteUnsaved(key, { label: key, save: async () => { done.push(key); back(); return true }, ...item }) }
  note('name', { quiet: true }); note('caption'); note('look')
  assert.deepEqual(await listUnsaved(), ['caption', 'look'])
  assert.deepEqual(done, ['name'])
  assert.equal(await saveUnsaved(), true)
  assert.deepEqual(done, ['name', 'caption', 'look'])
  assert.deepEqual(await listUnsaved(), [])
})

test('a change being saved is waited for, and one that cannot be saved stays', async () => {
  const saving = noteUnsaved('shot', { label: 'shot', pending: true, save: async () => true })
  setTimeout(saving, 150)
  assert.deepEqual(await listUnsaved(), [])
  const back = noteUnsaved('caption', { label: 'caption', save: async () => false })
  assert.equal(await saveUnsaved(), false)
  assert.deepEqual(await listUnsaved(), ['caption'])
  back()
})

test('leaving asks only about what would be lost, and goes on at once otherwise', async () => {
  const { leaveSafely, onAsk } = load
  let gone = 0
  const go = () => { gone += 1 }
  const asked = []
  onAsk((question) => { asked.push(question) })
  await leaveSafely(go)
  const back = noteUnsaved('name', { label: 'name', quiet: true, save: async () => { back(); return true } })
  await leaveSafely(go)
  assert.deepEqual([gone, asked.length], [2, 0])
  const undo = noteUnsaved('caption', { label: 'caption', save: async () => false })
  await leaveSafely(go)
  assert.deepEqual([gone, asked[0].labels], [2, ['caption']])
  asked[0].go()
  assert.equal(gone, 3)
  undo()
})
