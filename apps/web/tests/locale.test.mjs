import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

// A page that remembers where it is: switching language must never reload it or lose the address.
function fakePage(href) {
  const page = { href, replaced: [], reloaded: false, lang: '' }
  globalThis.window = {
    location: { get href() { return page.href }, search: new URL(href).search, reload() { page.reloaded = true }, replace() { page.reloaded = true }, assign() { page.reloaded = true } },
    history: { state: { kept: true }, replaceState(state, _title, url) { page.replaced.push({ state, url: String(url) }); page.href = String(url) } },
  }
  globalThis.document = { documentElement: { set lang(value) { page.lang = value }, get lang() { return page.lang } } }
  globalThis.localStorage = { store: {}, getItem(key) { return this.store[key] ?? null }, setItem(key, value) { this.store[key] = value } }
  return page
}

test('switching language happens in place: no reload, same address, tables and listeners follow', () => {
  const page = fakePage('http://127.0.0.1:8765/?project=p1&lang=zh-TW')
  try {
    const i18n = createSourceLoader({ react: { useSyncExternalStore: (_s, read) => read() } })('i18n')
    assert.equal(i18n.locale, 'zh-TW')
    const table = i18n.localized(() => [['a', i18n.t('甲', 'A')], ['b', i18n.t('乙', 'B')]])
    const derived = i18n.localized(() => Object.fromEntries(table))
    assert.equal(derived.a, '甲')
    let heard = 0
    const stop = i18n.subscribeLocale(() => { heard += 1 })

    i18n.setLocale('en')

    assert.equal(page.reloaded, false)
    assert.equal(heard, 1)
    assert.equal(i18n.locale, 'en')
    assert.equal(i18n.english, true)
    assert.equal(i18n.intl, 'en-US')
    assert.equal(i18n.t('中', 'Mid'), 'Mid')
    assert.equal(page.lang, 'en')
    assert.deepEqual(table.map(([, label]) => label), ['A', 'B'])
    assert.equal(Array.isArray(table), true)
    assert.deepEqual(Object.keys(derived), ['a', 'b'])
    assert.equal(derived.b, 'B')
    // The project stays in the address and the history entry keeps its state.
    assert.equal(page.replaced.length, 1)
    assert.deepEqual(page.replaced[0].state, { kept: true })
    assert.equal(new URL(page.href).searchParams.get('project'), 'p1')
    assert.equal(localStorage.getItem('clipen:locale'), 'en')

    i18n.setLocale('en')
    assert.equal(heard, 1, 'choosing the language already shown does nothing')
    stop()
    i18n.setLocale('zh-TW')
    assert.equal(heard, 1)
    assert.equal(derived.a, '甲')
  } finally {
    delete globalThis.window; delete globalThis.document; delete globalThis.localStorage
  }
})

test('the hand-off dialog agrees in number: one note goes, notes and words go', () => {
  fakePage('http://127.0.0.1:8765/?project=p1&lang=en')
  const load = createSourceLoader({ react: { useSyncExternalStore: (_s, read) => read() } })
  load('i18n').setLocale('en')
  const { handoffText } = load('reviewModel')
  assert.match(handoffText(1, false, 'Codex'), /^Your 1 note goes to Codex, /)
  assert.match(handoffText(2, false, 'Codex'), /^Your 2 notes go to Codex, /)
  assert.match(handoffText(1, true, 'Codex'), /^Your 1 note and your words go to Codex, /)
  assert.match(handoffText(0, true, 'Codex'), /^Your words go to Codex, /)
  load('i18n').setLocale('zh-TW')
  assert.match(handoffText(1, false, 'Codex'), /^1 筆注記會交給 Codex，/)
})
