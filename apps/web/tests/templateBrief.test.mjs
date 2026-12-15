import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { briefAfterTemplateChange } = createSourceLoader()('templateBrief')

const generic = '用素材剪出一支有清楚故事的影片。'
const templates = [
  { template_id: 'food-review', default_brief: '用素材剪出一支探店影片。' },
  { template_id: 'product-unboxing', default_brief: '用素材剪出一支開箱影片。' },
  { template_id: 'travel-vlog', default_brief: '用素材剪出一支旅遊 vlog。' },
]

test('choosing a template brings its own request while the field still holds a default', () => {
  assert.equal(briefAfterTemplateChange(generic, 'food-review', templates, generic, generic), '用素材剪出一支探店影片。')
  // Switching again follows the new template; going back to no template restores the general request.
  assert.equal(briefAfterTemplateChange('用素材剪出一支探店影片。', 'product-unboxing', templates, generic, generic), '用素材剪出一支開箱影片。')
  assert.equal(briefAfterTemplateChange('用素材剪出一支開箱影片。', '', templates, generic, generic), generic)
  // An emptied field is filled again; the same template changes nothing.
  assert.equal(briefAfterTemplateChange('  ', 'travel-vlog', templates, generic, generic), '用素材剪出一支旅遊 vlog。')
  assert.equal(briefAfterTemplateChange('用素材剪出一支旅遊 vlog。', 'travel-vlog', templates, generic, generic), null)
})

test('words the person typed, or the brief they gave the project, are never replaced by a template switch', () => {
  assert.equal(briefAfterTemplateChange('剪我在京都吃的三家拉麵，要有價格', 'food-review', templates, generic, generic), null)
  assert.equal(briefAfterTemplateChange('用素材剪出一支探店影片。只要第二家', 'product-unboxing', templates, generic, generic), null)
  const projectBrief = '幫我剪成一支好看的東京 Reels'
  assert.equal(briefAfterTemplateChange(projectBrief, 'food-review', templates, projectBrief, generic), null)
})
