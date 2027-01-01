// The relay as wrangler.json has it, on a database of this computer, and records that Clipen could have sent.
import { randomBytes, randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { d1 } from './d1.mjs'

const { vars } = JSON.parse(readFileSync(new URL('../wrangler.json', import.meta.url), 'utf8'))
export const DOOR = 'a'.repeat(32)
export const environment = (more = {}, file) => ({ ...structuredClone(vars), DOOR, DB: d1(file), ...more })
export const code = () => randomBytes(16).toString('hex')
export const today = (before = 0) => new Date(Date.now() - before * 24 * 3600_000).toISOString().slice(0, 10)
let seq = 0
export const record = (kind = 'exported', more = {}) => ({
  schema: 1, id: randomUUID(), seq: ++seq, kind, day: today(), clipen: '1.2.0-rc.30', app: 'app', system: 'mac', system_version: 26, chip: 'Apple M4 Pro', memory_gb: 24, ...(kind === 'exported' ? { ended: 'succeeded', side: 1080, seconds: 40 } : {}), ...more,
})
