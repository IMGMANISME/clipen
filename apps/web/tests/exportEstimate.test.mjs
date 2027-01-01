import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const { sizeRange } = createSourceLoader()('filmNames')

test('two sizes read as one range, with the unit once when both share it', () => {
  assert.equal(sizeRange(15_200_000, 19_400_000), '15–19 MB')
  assert.equal(sizeRange(3_640_000, 12_600_000), '3.6–13 MB')
  assert.equal(sizeRange(820_000_000, 1_240_000_000), '820 MB–1.2 GB')
})
