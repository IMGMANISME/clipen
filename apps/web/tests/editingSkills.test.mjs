import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { editingChoices } = createSourceLoader({ react: {}, 'react/jsx-runtime': { jsx: () => null, jsxs: () => null, Fragment: 'fragment' } })('EditingSkills')

test("the person's own editing Skills come first, then Clipen's techniques, each once", () => {
  const own = [{ skill_id: 'paper-cut', name: '剪紙拼貼', description: '紙片' }]
  const techniques = [{ skill_id: 'freeze-pop', name: '定格彈出', description: '定住' }, { skill_id: 'paper-cut', name: 'dup', description: '' }]
  const onFilm = [{ skill_id: 'freeze-pop', name: '定格彈出' }, { skill_id: 'retired-look', name: '舊的' }]
  assert.deepEqual(editingChoices(own, techniques, onFilm).map((each) => each.skill_id), ['paper-cut', 'freeze-pop', 'retired-look'])
  assert.deepEqual(editingChoices([], techniques).map((each) => each.skill_id), ['freeze-pop', 'paper-cut'])
})
