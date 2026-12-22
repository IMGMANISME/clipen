import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { shapeAfterTemplateChange } = createSourceLoader()('templateShape')

test('choosing a template takes its shape, and switching follows each template', () => {
  // Short highlights are made vertical; the form starts landscape.
  assert.equal(shapeAfterTemplateChange('16:9', false, '9:16'), '9:16')
  // Another template, and then no template at all, bring theirs: landscape when none is given.
  assert.equal(shapeAfterTemplateChange('9:16', false, '16:9'), '16:9')
  assert.equal(shapeAfterTemplateChange('9:16', false, undefined), '16:9')
  // A template made for several shapes still starts from its own default.
  assert.equal(shapeAfterTemplateChange('9:16', false, '4:5'), '4:5')
})

test('a shape picked by hand for this film stays through any template switch', () => {
  assert.equal(shapeAfterTemplateChange('1:1', true, '9:16'), '1:1')
  assert.equal(shapeAfterTemplateChange('16:9', true, '9:16'), '16:9')
  assert.equal(shapeAfterTemplateChange('9:16', true, undefined), '9:16')
})
