import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { settledLines, whyLeftOut } = createSourceLoader()('linesLeftOut')
const line = (cue_id, why = 'unclear') => ({ cue_id, start_frame: 0, duration_frames: 30, text: '連聽到了', why })

test('only lines the person settled go into the film, each as one line', () => {
  const lines = [line('a'), line('b'), line('c'), line('d')]
  assert.deepEqual(settledLines(lines, { a: ' 鎌倉\n到了 ', b: '   ', c: undefined, gone: '別的' }), [{ cue_id: 'a', text: '鎌倉 到了' }])
})

test('each reason reads as a person would say it', () => {
  assert.equal(new Set(['unclear', 'two_ways', 'repeats', 'language'].map((why) => whyLeftOut(line('a', why)))).size, 4)
})
