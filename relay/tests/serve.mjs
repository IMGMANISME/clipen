// The relay on this computer, with what the website does before it (its own way in added to /usage/…), for trying Clipen with it: node relay/tests/serve.mjs <database file> [{"MOST_EACH": 5000}]
// It says its address. For whoever tries it there are also /lose/<n> (keep the next n, and lose the answer), /fail/<status>,
// /slow/<ms>, /bodies (letter by letter what came) and /sums, which nobody can reach on the real one.
import { createServer } from 'node:http'
import relay from '../src/index.js'
import { question } from '../src/sums.js'
import { DOOR, environment } from './env.mjs'

const env = environment(JSON.parse(process.argv[3] ?? '{}'), process.argv[2])
const bodies = []
let lose = 0, fail = 0, slow = 0

createServer(async (asked, answer) => {
  const [, how, n] = asked.url.match(/^\/(lose|fail|slow|sums|bodies)\/?(\d*)$/) ?? []
  if (how) {
    if (how === 'lose') lose = Number(n)
    if (how === 'fail') fail = Number(n)
    if (how === 'slow') slow = Number(n)
    return answer.end(how === 'sums' ? env.DB.db.prepare(question(30)).all()[0].sums : how === 'bodies' ? JSON.stringify(bodies) : '')
  }
  const parts = []
  for await (const part of asked) parts.push(part)
  bodies.push([asked.url.split('/').at(-1), Buffer.concat(parts).toString()])
  if (slow) await new Promise((next) => setTimeout(next, slow))
  if (fail) return answer.writeHead(fail).end('{}')
  const said = await relay.fetch(new Request(`http://127.0.0.1${asked.url.replace(/^\/usage(?=\/)/, '')}`, { method: asked.method, headers: asked.url.startsWith('/usage/') ? { 'x-clipen-usage': DOOR } : {}, body: asked.method === 'POST' ? Buffer.concat(parts) : undefined }), env)
  const text = await said.text()
  if (lose > 0) {
    lose--
    return answer.destroy()
  }
  answer.writeHead(said.status, { 'Content-Type': 'application/json' }).end(text)
}).listen(0, '127.0.0.1', function () {
  console.log(`http://127.0.0.1:${this.address().port}/usage`)
})
