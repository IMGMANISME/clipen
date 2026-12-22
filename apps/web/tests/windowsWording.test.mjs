import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const chinese = { t: (zh) => zh }

test('fields named with code words read as plain names', () => {
  const { fieldLabel } = createSourceLoader({ './i18n': chinese })('fieldLabels')
  assert.equal(fieldLabel({ key: 'title', label: 'title', value: '' }, 'texts', 0), '標題')
  assert.equal(fieldLabel({ key: 'sub', label: 'sub', value: '' }, 'texts', 1), '副標')
  assert.equal(fieldLabel({ key: 'pink', label: 'pink', value: '#ff88aa' }, 'colors', 0), '粉紅')
  assert.equal(fieldLabel({ key: 'cream', label: 'cream', value: '#fff8e7' }, 'colors', 1), '米白')
  assert.equal(fieldLabel({ key: 'ink', label: 'ink', value: '#111111' }, 'colors', 2), '文字色')
  assert.equal(fieldLabel({ key: 'line2', label: 'line2', value: '' }, 'texts', 0), '文字 1')
  assert.equal(fieldLabel({ key: 'accent-2', label: 'accent-2', value: '#000000' }, 'colors', 3), '強調色 2')
  assert.equal(fieldLabel({ key: 'zx9q', label: 'zx9q', value: '#000000' }, 'colors', 3), '顏色 4')
  // A design that names its field, or names it in the person's words, keeps that name.
  assert.equal(fieldLabel({ key: 'title', label: '主標題', value: '' }, 'texts', 0), '主標題')
  assert.equal(fieldLabel({ key: '地點', label: '地點', value: '' }, 'texts', 0), '地點')
})

test('Windows is told about File Explorer, Ctrl and the computer; a Mac keeps Finder and ⌘', () => {
  const realNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  try {
    for (const [agent, browser, machine, redo] of [
      ['Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131', '檔案總管', '電腦', 'Ctrl+Y'],
      ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131', 'Finder', 'Mac', '⇧⌘Z'],
    ]) {
      Object.defineProperty(globalThis, 'navigator', { value: { userAgent: agent }, configurable: true })
      const system = createSourceLoader({ './i18n': chinese })('system')
      assert.equal(system.fileBrowser(), browser)
      assert.equal(system.machine(), machine)
      assert.equal(system.redoKey(), redo)
    }
  } finally {
    if (realNavigator) Object.defineProperty(globalThis, 'navigator', realNavigator)
  }
})

test('a save that loads the new version keeps the live preview where it was', () => {
  const { resumeAt } = createSourceLoader()('livePlayhead')
  // A graphic from 3 s to 6 s at 30 fps: the preview runs from 2.5 s to 6.5 s.
  assert.equal(resumeAt(4.2, 90, 90, 30), 4.2)
  assert.equal(resumeAt(null, 90, 90, 30), 2.5)
  // Another graphic opened: where the last one was is no help.
  assert.equal(resumeAt(12, 90, 90, 30), 2.5)
})
