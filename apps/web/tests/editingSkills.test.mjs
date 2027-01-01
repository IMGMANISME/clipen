import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { editingChoices } = createSourceLoader({ react: {}, 'react/jsx-runtime': { jsx: () => null, jsxs: () => null, Fragment: 'fragment' } })('EditingSkills')

test("the person's own editing Skills come first, then any the film has that the library lost, each once", () => {
  const own = [{ skill_id: 'paper-cut', name: '剪紙拼貼', description: '紙片' }]
  const onFilm = [{ skill_id: 'paper-cut', name: 'dup' }, { skill_id: 'removed-look', name: '舊的' }]
  assert.deepEqual(editingChoices(own, onFilm).map((each) => each.skill_id), ['paper-cut', 'removed-look'])
  assert.deepEqual(editingChoices([]).map((each) => each.skill_id), [])
})
