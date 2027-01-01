import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { rulerTicks } = createSourceLoader()('reviewLayout')
const LABEL = 48

test('no two labels on the ruler overlap, and none passes the end, whatever the length and the zoom', () => {
  for (let seconds = 1; seconds <= 700; seconds += 0.7) {
    for (const width of [420, 868, 1228, 2400, 9000]) {
      const perSecond = width / seconds
      let until = -1
      for (const { at, end, labelled } of rulerTicks(seconds, perSecond, width)) {
        if (!labelled) continue
        const from = end ? at * perSecond - LABEL : at * perSecond
        assert.ok(from >= until, `${seconds}s at ${width}px: ${at}s runs into the label before it`)
        assert.ok(from + LABEL <= width + 1, `${seconds}s at ${width}px: ${at}s passes the end`)
        until = from + LABEL
      }
    }
  }
})

test('a 20.1 second film keeps 0:19 readable and only marks 0:20', () => {
  const ticks = rulerTicks(20.1, 66, 20.1 * 66)
  assert.deepEqual(ticks.slice(-2), [{ at: 19, end: false, labelled: true }, { at: 20, end: true, labelled: false }])
})
