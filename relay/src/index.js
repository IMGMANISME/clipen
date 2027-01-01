// Clipen's own address for usage data. Clipen knows this and nothing behind it, so what is behind it can change without
// any Clipen that somebody has installed: point the address elsewhere, and raise PLACE's notice so everyone is told first.
//
//   POST …/records  {"schema": 1, "install": "<code>", "dropped": 0, "records": [{"id", "seq", "kind", "day", …}]}
//                   {"received": [ids it has now], "refused": [ids it will never take], "place": {…}}
//   POST …/forget   {"install": "<code>"}  everything ever sent under that code goes
//
// The website hands them over with a header only it knows, never with an address that has it: addresses stay in its logs.
// Anything else is answered the same as nothing being here: no record can be read through it. The sender's internet
// address is not read, kept or passed on, and nothing is written to a log.
import { isRecord } from './fits.js'
import { forget, keep, tidy } from './store.js'

const MOST = 512 * 1024
const CODE = /^[0-9a-f]{32}$/
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

const answer = (status, body) => Response.json(body, { status, headers: { 'Cache-Control': 'no-store' } })

/** The body, given up on as soon as it is too long, whatever length it says it has. */
async function read(request) {
  const parts = [], reader = request.body?.getReader()
  for (let size = 0, part; reader && !(part = await reader.read()).done; ) {
    size += part.value.length
    if (size > MOST) {
      await reader.cancel()
      return undefined
    }
    parts.push(part.value)
  }
  return JSON.parse(await new Blob(parts).text())
}

export default {
  async fetch(request, env) {
    const [, what] = new URL(request.url).pathname.match(/^\/(records|forget)$/) ?? []
    // The way in is known to the website alone, whose own guard against floods stands before it.
    if (!what || !env.DOOR || request.headers.get('x-clipen-usage') !== env.DOOR || request.method !== 'POST') return answer(404, {})
    let asked
    try {
      asked = await read(request)
    } catch {
      return answer(400, {})
    }
    if (asked === undefined) return answer(413, {})
    if (!CODE.test(asked?.install)) return answer(400, {})
    const now = Date.now()
    try {
      if (what === 'forget') {
        await forget(env, asked.install, now)
        return answer(200, {})
      }
      const { schema, records, dropped } = asked
      if (schema !== 1 || !Array.isArray(records) || records.length > 100) return answer(400, {})
      const good = records.filter(isRecord), left = Number.isSafeInteger(dropped) && dropped >= 0 ? Math.min(dropped, 1e9) : 0
      const refused = records.filter((one) => !good.includes(one)).map((one) => one?.id).filter((id) => UUID.test(id))
      const received = await keep(env, asked.install, good, left, refused.length, now)
      if (received === null) return answer(503, {}) // Enough for today: Clipen keeps them and comes back.
      // Where it is kept now, for the page in Clipen to say. A higher notice has everyone told again first.
      return answer(200, { received, refused, place: env.PLACE })
    } catch {
      return answer(503, {})
    }
  },

  async scheduled(_, env) {
    await tidy(env, Date.now())
  },
}
