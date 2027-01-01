import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { shapeAfterTemplateChange } = createSourceLoader()('templateShape')
const through = (shape, ...templates) => templates.reduce((now, brings) => shapeAfterTemplateChange(now, brings), shape).value
const start = { value: '16:9', by: 'default' }

test('choosing a template takes its shape, and switching follows each template', () => {
  // Short highlights are made vertical; the form starts landscape.
  assert.equal(through(start, '9:16'), '9:16')
  assert.equal(through(start, '9:16', '16:9'), '16:9')
  // A template made for several shapes still starts from its own default.
  assert.equal(through(start, '9:16', '4:5'), '4:5')
})

test('a template that says nothing of a shape leaves the film the one it had', () => {
  const vertical = { value: '9:16', by: 'film' }
  assert.deepEqual(shapeAfterTemplateChange(vertical, undefined), vertical)
  assert.equal(through(start, undefined), '16:9')
  // What another template had brought goes with that template.
  assert.equal(through(start, '9:16', undefined), '16:9')
  assert.equal(through(vertical, '16:9', '4:5', undefined), '9:16')
})

test('a shape picked by hand for this film stays through any template switch', () => {
  const by = 'hand'
  assert.equal(through({ value: '1:1', by }, '9:16'), '1:1')
  assert.equal(through({ value: '16:9', by }, '9:16'), '16:9')
  assert.equal(through({ value: '9:16', by }, undefined), '9:16')
})
