// What a record may be: Clipen's own kinds with Clipen's own names in them (fields.js), and in those only numbers, yes or
// no, and short words without a space. Clipen sends nothing else, so a sentence can only come from somebody else.
import { FIELDS, HEAD } from './fields.js'

const NAME = /^[a-z][a-z0-9_]{0,40}$/
const WORD = /^[\w.+\-/<>]{1,64}$/
const PLACES = {
  schema: (value) => value === 1,
  id: (value) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(value),
  seq: (value) => Number.isSafeInteger(value) && value > 0 && value < 1e9,
  day: (value) => /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)),
  chip: (value) => /^(Apple M\d{1,2}( Pro| Max| Ultra)?|Intel|AMD|other)$/.test(value),
}

function fits(value, deep = 0) {
  if (typeof value === 'number') return Number.isFinite(value)
  if (typeof value === 'boolean') return true
  if (typeof value === 'string') return WORD.test(value)
  if (value === null || typeof value !== 'object' || deep > 2) return false
  if (Array.isArray(value)) return value.length <= 40 && value.every((one) => fits(one, deep + 1))
  const all = Object.entries(value)
  return all.length <= 60 && all.every(([name, one]) => NAME.test(name) && fits(one, deep + 1))
}

export function isRecord(one) {
  if (one === null || typeof one !== 'object' || !Object.hasOwn(FIELDS, one.kind)) return false
  if (!['schema', 'id', 'seq', 'day'].every((name) => Object.hasOwn(one, name))) return false
  const names = FIELDS[one.kind]
  return (
    Object.entries(one).every(([name, value]) => (HEAD.includes(name) || names.includes(name)) && (Object.hasOwn(PLACES, name) ? PLACES[name](value) : fits(value))) &&
    JSON.stringify(one).length <= 16 * 1024
  )
}
