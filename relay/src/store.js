// What is kept. `env.DB` is Cloudflare's D1, which is SQLite: the tests run the same statements on Node's own SQLite, and
// so could another host.
const DAY = 24 * 3600_000
const day = (time) => new Date(time).toISOString().slice(0, 10)
const run = (env, sql, ...values) => env.DB.prepare(sql).bind(...values).run()
const all = async (env, sql, ...values) => (await env.DB.prepare(sql).bind(...values).all()).results

const MB = 1024 * 1024
// The free database holds 500 MB and takes nothing more once full. Well before that the oldest go.
export const LOW = 350 * MB
export const FULL = 400 * MB
/** What a record takes, with its place in the index. The database's own size does not go down when records go. */
export const BYTES = 'coalesce(sum(length(body) + 300), 0)'
const FORGOTTEN = 10_000

/** The ids that are here now, of those that came: one that was here before counts too. Null when there is no more room
 *  today, for everyone or for this code: nobody can push out a year of records in an afternoon. */
export async function keep(env, install, records, dropped, refused, now) {
  const today = day(now)
  await run(env, 'INSERT OR IGNORE INTO days (day, first) SELECT ?1, coalesce((SELECT max(n) FROM records), 0) + 1', today)
  const [{ came, each, gone }] = await all(
    env,
    `SELECT (SELECT came FROM days WHERE day = ?1) AS came, (SELECT count(*) FROM records WHERE install = ?2 AND received = ?1) AS each,
       (SELECT count(*) FROM forgotten WHERE install = ?2) AS gone`,
    today, install,
  )
  if (gone) return []
  if (records.length && (came + records.length > env.MOST_A_DAY || each + records.length > env.MOST_EACH)) {
    // What came before is answered for all the same; only new ones have to wait.
    const known = await here(env, install, records)
    return known.length === records.length ? known : null
  }
  const [added] = await env.DB.batch([
    env.DB.prepare(
      `INSERT OR IGNORE INTO records (install, id, seq, kind, day, received, body)
       SELECT ?1, value->>'id', value->>'seq', value->>'kind', value->>'day', ?2, json_remove(value, '$.id', '$.seq', '$.kind', '$.day', '$.schema')
       FROM json_each(?3) WHERE NOT EXISTS (SELECT 1 FROM forgotten WHERE install = ?1)`,
    ).bind(install, today, JSON.stringify(records)),
    env.DB.prepare(
      `INSERT INTO installs (install, dropped, received) SELECT ?1, ?2, ?3 WHERE EXISTS (SELECT 1 FROM records WHERE install = ?1)
       ON CONFLICT (install) DO UPDATE SET dropped = max(dropped, excluded.dropped), received = excluded.received`,
    ).bind(install, dropped, today),
  ])
  if (added.meta.changes || refused) await run(env, 'UPDATE days SET came = came + ?2, refused = refused + ?3 WHERE day = ?1', today, added.meta.changes, refused)
  return here(env, install, records)
}

const here = async (env, install, records) =>
  (await all(env, 'SELECT id FROM records WHERE install = ?1 AND id IN (SELECT value FROM json_each(?2))', install, JSON.stringify(records.map((one) => one.id)))).map((one) => one.id)

/** Everything under a code goes at once, and what is on its way from it is not taken any more. */
export async function forget(env, install, now) {
  await env.DB.batch([
    // A code nobody ever sent anything under takes up room only so long as there is plenty of it.
    env.DB.prepare(
      `INSERT OR IGNORE INTO forgotten (install, asked) SELECT ?1, ?2
       WHERE EXISTS (SELECT 1 FROM records WHERE install = ?1) OR (SELECT count(*) FROM forgotten) < ${FORGOTTEN}`,
    ).bind(install, day(now)),
    env.DB.prepare('DELETE FROM records WHERE install = ?1').bind(install),
    env.DB.prepare('DELETE FROM installs WHERE install = ?1').bind(install),
  ])
}

/** By the hour. Nothing is kept longer than people were told, and there is always room for the new. */
export async function tidy(env, now) {
  const oldest = 'DELETE FROM records WHERE n IN (SELECT n FROM records ORDER BY n LIMIT ?1)', year = day(now - env.KEEP_DAYS * DAY)
  // As much as can come in an hour of a full day, and a little more.
  const most = Math.ceil(env.MOST_A_DAY / 8)
  await run(env, `${oldest} AND received < ?2`, most, year)
  await run(env, 'DELETE FROM installs WHERE received < ?1', year)
  await run(env, 'DELETE FROM days WHERE day < ?1', year)
  await run(env, 'DELETE FROM forgotten WHERE asked < ?1', day(now - 2 * DAY))
  const [{ bytes }] = await all(env, `SELECT ${BYTES} AS bytes FROM records`)
  if (bytes > FULL) await run(env, oldest, most)
  await run(env, 'UPDATE room SET bytes = ?1', bytes)
}
