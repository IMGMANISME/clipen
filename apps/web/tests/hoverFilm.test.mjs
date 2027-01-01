import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import test from 'node:test'

const src = new URL('../src/', import.meta.url)

// It once looked for its card by the name of a style, and played nothing any more, without a word, once the styles were renamed.
test('every page that shows a HoverFilm says which card it plays on', () => {
  const pages = readdirSync(src).filter((name) => name.endsWith('.tsx')).map((name) => [name, readFileSync(new URL(name, src), 'utf8')])
    .filter(([, text]) => text.includes('<HoverFilm '))
  assert.deepEqual(pages.map(([name]) => name).sort(), ['App.tsx', 'Footage.tsx'])
  for (const [name, text] of pages) assert.match(text, /<article [^\n]*\bdata-plays\b/, name)
})
