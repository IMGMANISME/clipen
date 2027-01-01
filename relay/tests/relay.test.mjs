// What Clipen sends is kept once and nothing else is; it is gone when asked; and nobody can fill it up or read it.
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { beforeEach, test } from 'node:test'
import relay from '../src/index.js'
import { BYTES, FULL, tidy } from '../src/store.js'
import { code, DOOR, environment, record, today } from './env.mjs'

const DAY = 24 * 3600_000
let env
beforeEach(() => { env = environment() })

const post = (what, body, { headers = {}, door = DOOR, method = 'POST' } = {}) =>
  relay.fetch(new Request(`https://relay.example/${what}`, { method, headers: { 'x-clipen-usage': door, ...headers }, body: method === 'GET' ? undefined : typeof body === 'string' ? body : JSON.stringify(body) }), env)
const send = async (install, records, dropped = 0) => {
  const answer = await post('records', { schema: 1, install, dropped, records })
  return { status: answer.status, ...(await answer.json()) }
}
const rows = (sql) => env.DB.db.prepare(sql).all()
const kept = () => rows('SELECT * FROM records ORDER BY n')

test('what came is said to be there, and an answer that got lost makes no second one', async () => {
  const mine = code(), one = record(), two = record()
  assert.deepEqual(await send(mine, [one]), { status: 200, received: [one.id], refused: [], place: env.PLACE })
  assert.deepEqual((await send(mine, [one, two])).received.sort(), [one.id, two.id].sort())
  assert.equal(kept().length, 2)
  const { schema, id, seq, kind, day, ...rest } = one
  assert.deepEqual([JSON.parse(kept()[0].body), kept()[0].seq, kept()[0].received], [rest, seq, today()])
  // The same id from another computer is another record.
  await send(code(), [one])
  assert.equal(kept().length, 3)
})

test('how many were thrown away is kept once for each computer, and never goes down', async () => {
  const mine = code()
  await send(mine, [record()], 7)
  await send(mine, [record()], 3)
  await send(code(), [record()], 'many')
  assert.deepEqual(rows('SELECT dropped FROM installs ORDER BY dropped').map((one) => one.dropped), [0, 7])
})

test('only what Clipen has a name and a place for is taken; the rest is refused for good', async () => {
  const bad = [
    record('exported', { note: 1 }), record('told', {}), record('exported', { error_code: '把片頭剪短一點' }), record('exported', { error_code: 'please cut the opening shorter' }),
    record('exported', { error_code: 'https://example.com' }), record('exported', { chip: 'Dawen MacBook' }), record('exported', { seconds: [[[[1]]]] }), record('exported', { seq: 0 }), record('exported', { day: '2026-99-99' }),
    record('film_round', { tools: { 'See Footage': { times: 1 } } }), record('exported', { schema: 2 }),
  ]
  const good = [record('film_round', { tools: { see_footage: { times: 3 } }, mistakes: [['write_film', 'layer', 'not_known', 2]], use: { looked: true } }), record('error', { error: 'ValueError', places: [['onefilm/table.py', 10, '<module>']] })]
  const said = await send(code(), [...bad, ...good, { kind: 'exported' }, null, 3])
  assert.deepEqual([said.received.sort(), said.refused.sort()], [good.map((one) => one.id).sort(), bad.map((one) => one.id).sort()])
  assert.equal(kept().length, 2)
  assert.equal(rows('SELECT refused FROM days')[0].refused, bad.length)
})

test('asked to be forgotten: gone at once, and what was still on its way is not taken', async () => {
  const mine = code(), other = code(), late = record()
  await send(mine, [record(), record()], 4)
  await send(other, [record()])
  assert.equal((await post('forget', { install: mine })).status, 200)
  assert.deepEqual(kept().map((row) => row.install), [other])
  assert.deepEqual((await send(mine, [late])).received, [])
  await post('forget', { install: mine }) // asked again, as Clipen does when it heard no answer
  assert.deepEqual([kept().length, rows('SELECT * FROM installs').length], [1, 1])
  await tidy(env, Date.now() + 3 * DAY)
  assert.equal(JSON.stringify([kept(), rows('SELECT * FROM installs'), rows('SELECT * FROM forgotten'), rows('SELECT * FROM days')]).includes(mine), false)
})

test('codes nobody ever sent anything under cannot fill it up', async () => {
  env.DB.db.exec("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 10000) INSERT INTO forgotten SELECT 'made-up-' || x, '2026-01-01' FROM n")
  await post('forget', { install: code() })
  assert.equal(rows('SELECT count(*) AS n FROM forgotten')[0].n, 10000)
  const mine = code()
  await send(mine, [record()])
  await post('forget', { install: mine })
  assert.deepEqual([kept().length, rows('SELECT count(*) AS n FROM forgotten')[0].n], [0, 10001])
})

test('a day takes only so much, of one computer and of all, and Clipen comes back with the rest', async () => {
  env.MOST_EACH = 5
  env.MOST_A_DAY = 8
  const mine = code(), five = Array.from({ length: 5 }, () => record())
  assert.equal((await send(mine, five)).status, 200)
  assert.equal((await send(mine, [record()])).status, 503)
  assert.equal((await send(mine, five)).received.length, 5) // An answer that got lost is still given.
  assert.equal((await send(code(), five)).status, 503)
  assert.equal((await send(code(), five.slice(0, 3))).status, 200)
  assert.equal(kept().length, 8)
  env.DB.db.exec("UPDATE days SET day = '2026-01-01'; UPDATE records SET received = '2026-01-01'")
  assert.equal((await send(mine, [record()])).status, 200)
})

test('nothing is kept longer than a year, and when it is nearly full the oldest go', async () => {
  await send(code(), [record(), record(), record()])
  env.DB.db.exec(`UPDATE records SET received = '${today(366)}' WHERE n = 1`)
  await tidy(env, Date.now())
  assert.deepEqual(kept().map((row) => row.n), [2, 3])
  const big = JSON.stringify('x'.repeat(1024 * 1024))
  env.DB.db.exec(`WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 402) INSERT INTO records (install, id, seq, kind, day, received, body) SELECT 'b', x, x, 'exported', '${today()}', '${today()}', '${big}' FROM n`)
  env.MOST_A_DAY = 80
  await tidy(env, Date.now())
  assert.equal(kept()[0].n, 12)
  assert.ok(rows(`SELECT ${BYTES} AS n FROM records`)[0].n < FULL)
})

test('there is no way in without the door, and nothing to read behind it', async () => {
  const body = { schema: 1, install: code(), dropped: 0, records: [record()] }
  for (const how of [{ door: 'usage' }, { door: 'b'.repeat(32) }, { method: 'GET' }, { method: 'PUT' }]) assert.equal((await post('records', body, how)).status, 404)
  for (const what of ['', 'room', 'sums', 'records/x']) assert.equal((await post(what, body)).status, 404)
  // Not in the address either, where it would stay in logs.
  assert.equal((await post(`${DOOR}/records`, body)).status, 404)
  assert.equal((await relay.fetch(new Request('https://relay.example/records', { method: 'POST', body: JSON.stringify(body) }), env)).status, 404)
  env.DOOR = ''
  assert.equal((await post('records', body, { door: '' })).status, 404)
  assert.equal(kept().length, 0)
})

test('what is no request of Clipen’s is turned away', async () => {
  const install = code()
  for (const body of ['', 'no', 'null', '[]', { install: 'x' }, { install, schema: 2, records: [] }, { install, schema: 1 }, { install, schema: 1, records: Array(101).fill(record()) }]) assert.equal((await post('records', body)).status, 400, JSON.stringify(body))
  assert.equal((await post('forget', {})).status, 400)
  assert.equal((await post('records', 'x'.repeat(600_000))).status, 413)
  env.DB = { prepare() { throw new Error('away') } }
  assert.equal((await post('records', { schema: 1, install, dropped: 0, records: [record()] })).status, 503)
})

test('the internet address and the time of day are nowhere: not kept, not written down', async () => {
  const lines = [], own = { ...console }
  for (const name of ['log', 'info', 'warn', 'error', 'debug']) console[name] = (...all) => lines.push(all)
  try {
    const headers = { 'cf-connecting-ip': '203.0.113.9', 'x-forwarded-for': '203.0.113.9', 'x-real-ip': '203.0.113.9', 'x-vercel-ip-city': 'Taipei' }, install = code()
    await post('records', { schema: 1, install, dropped: 1, records: [record()] }, { headers })
    await post('forget', { install: randomUUID().replaceAll('-', '') }, { headers })
    await tidy(env, Date.now())
    const everything = JSON.stringify(['records', 'installs', 'days', 'forgotten', 'room'].map((name) => rows(`SELECT * FROM ${name}`)))
    assert.doesNotMatch(everything, /203\.0\.113\.9|Taipei|T\d\d:\d\d/)
    assert.deepEqual(lines, [])
  } finally {
    Object.assign(console, own)
  }
})
