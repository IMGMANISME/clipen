import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createSourceLoader } from './sourceLoader.mjs'

const { STORIES, StoryCover, StoryBoard } = createSourceLoader()('StoryPictures')
const skills = resolve(import.meta.dirname, '../../../src/clipen/skills/builtin')
const templates = JSON.parse(readFileSync(resolve(skills, 'templates.json'), 'utf8'))

test('every built-in template acts out each beat of its story, and no picture is left over', () => {
  assert.deepEqual(Object.keys(STORIES).sort(), templates.map((template) => template.template_id).sort())
  for (const { template_id: id, beats } of templates) assert.equal(STORIES[id].frames.length, beats.length, id)
})

test('the pictures carry no lettering, so they need no translation and promise no title card', () => {
  for (const id of Object.keys(STORIES)) {
    const drawn = renderToStaticMarkup(createElement(StoryCover, { templateId: id }))
    assert.doesNotMatch(drawn, /<text|<image|NaN|undefined/, id)
    assert.equal(drawn.replace(/<[^>]+>/g, ''), STORIES[id].frames.map((_, n) => n + 1).join(''), id)
  }
})

test('a template opened up says what each frame stands for, also one without pictures', () => {
  const words = (html) => [...html.matchAll(/<\/b>([^<]+)/g)].map((found) => found[1])
  const { template_id: templateId, beats } = templates[0]
  assert.deepEqual(words(renderToStaticMarkup(createElement(StoryBoard, { templateId, beats, label: 'x' }))), beats)
  assert.deepEqual(words(renderToStaticMarkup(createElement(StoryBoard, { templateId: 'unknown', beats: ['a', 'b'], label: 'x' }))), ['a', 'b'])
})
