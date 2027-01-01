import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { reportLead } = createSourceLoader()('reportLead')

test('a short summary is said whole', () => {
  assert.equal(reportLead('從清早的街口開始，最後停在河邊。'), '從清早的街口開始，最後停在河邊。')
})

test('a long one gives its first sentences, and a number with a point in it is not the end of one', () => {
  const long = `已完成一支 28.5 秒的片，從街口走到河邊。中間在店裡停了一下。${'後面還有很多很多的說明。'.repeat(12)}`
  assert.equal(reportLead(long), '已完成一支 28.5 秒的片，從街口走到河邊。中間在店裡停了一下。')
  assert.equal(reportLead(`A 12.5 s film. It opens at dawn. ${'More of it. '.repeat(40)}`), 'A 12.5 s film. It opens at dawn.')
  assert.equal(reportLead('一'.repeat(300)).length, 300)
})
