// What the page of charts is drawn from: one question to the database, answered with sums. No record is read out, and no
// computer's code either. Everything goes by computer: one that makes a hundred films counts as much as one that makes one.
import { BYTES } from './store.js'

const rows = (sql) => `json((SELECT json_group_array(json(line)) FROM (${sql})))`

/** `from` gives (name, install, v). First the middle of what one computer had, then the middle of the computers, and what
 *  the slowest tenth of them starts at. */
const middle = (from, more = '') => `
  SELECT json_object('name', name, 'computers', count(*), 'times', sum(c), 'middle', avg(CASE WHEN at IN ((every + 1) / 2, (every + 2) / 2) THEN v END),
    'slow', min(CASE WHEN at * 10 >= every * 9 THEN v END)) AS line
  FROM (SELECT name, v, c, row_number() OVER (PARTITION BY name ORDER BY v) AS at, count(*) OVER (PARTITION BY name) AS every
    FROM (SELECT name, install, avg(v) AS v, max(c) AS c
      FROM (SELECT name, install, v, row_number() OVER (PARTITION BY name, install ORDER BY v) AS at, count(*) OVER (PARTITION BY name, install) AS c FROM (${from}))
      WHERE at IN ((c + 1) / 2, (c + 2) / 2) GROUP BY name, install))
  GROUP BY name ${more}`

export const TIMES = ['seconds', 'seconds_ai', 'seconds_tools', 'seconds_render', 'seconds_measure', 'to_ai', 'to_rough_cut', 'to_delivery', 'to_watchable']
const COSTS = ['seconds', 'seconds_ai', 'changes', 'changed_again', 'thrown_away', 'missing', 'seconds_bare', 'longest_bare', 'film_seconds', 'shots']
const list = (names) => names.map((name) => `'${name}'`).join(', ')
// A number of a small record inside another. Whatever came, it is made sure of that it is one.
const inside = (name) => `CASE WHEN type = 'object' THEN value->>'${name}' ELSE 0 END`
const who = "'ai', ai, 'model', model, 'effort', effort, 'clipen', clipen"

export function question(days) {
  return `WITH
  recent AS (SELECT n, install, seq, kind, day, body FROM records WHERE n >= coalesce((SELECT first FROM days WHERE day >= date('now', '-${Number(days)} days') ORDER BY day LIMIT 1), 0)),
  begun AS (SELECT install, day, body->>'run' AS run, body->>'film' AS film, body->>'round' AS round, body->>'nth' AS nth, body->>'ai' AS ai FROM recent WHERE kind = 'round_started'),
  ended AS (SELECT recent.install AS install, body->>'run' AS run, body->>'film' AS film, body->>'ended' AS ended, body, round, nth, ai, body->>'model' AS model, body->>'effort' AS effort, body->>'clipen' AS clipen
    FROM recent LEFT JOIN begun ON begun.install = recent.install AND begun.run = body->>'run' WHERE kind = 'film_round'),
  made AS (SELECT * FROM ended WHERE round = 'new_film' AND ended = 'finished'),
  called AS (SELECT install, key AS tool, ${inside('times')} AS times, ${inside('seconds')} AS seconds, ${inside('refused')} AS refused, ${inside('recovered')} AS recovered, ${inside('broke')} AS broke
    FROM ended, json_each(body, '$.tools')),
  firsts AS (SELECT DISTINCT install, film FROM made WHERE nth = 1),
  changed AS (SELECT install, film, 'ask_ai' AS what FROM begun WHERE round = 'change'
    UNION SELECT install, body->>'film', key FROM recent, json_each(body) WHERE kind = 'hand_changes' AND type = 'integer' AND value > 0 AND key NOT IN ('system_version', 'memory_gb')),
  before AS (SELECT install, max(seq) AS last FROM records WHERE n < coalesce((SELECT min(n) FROM recent), 0) GROUP BY install),
  numbers AS (SELECT recent.install, max(seq) - coalesce(max(last), 0) AS given, count(DISTINCT seq) AS came FROM recent LEFT JOIN before USING (install) GROUP BY recent.install)
  SELECT json_object(
    'computers', (SELECT count(*) FROM numbers),
    'rounds', (SELECT count(*) FROM begun),
    'given', (SELECT sum(given) FROM numbers),
    'came', (SELECT sum(came) FROM numbers),
    'open', json((SELECT json_array(count(*), coalesce(sum(run NOT IN (SELECT run FROM ended WHERE run IS NOT NULL)), 0)) FROM begun WHERE day < date('now', '-1 day'))),
    'dropped', (SELECT coalesce(sum(dropped), 0) FROM installs),
    'refused', (SELECT coalesce(sum(refused), 0) FROM days WHERE day >= date('now', '-${Number(days)} days')),
    'times', ${rows(middle(`SELECT key AS name, install, value + 0.0 AS v FROM made, json_each(body) WHERE key IN (${list(TIMES)}) AND type IN ('integer', 'real')`))},
    'slow', ${rows(middle("SELECT tool AS name, install, seconds + 0.0 AS v FROM (SELECT m.install AS install, key AS tool, " + inside('seconds') + " AS seconds FROM made AS m, json_each(m.body, '$.tools'))"))},
    'ends', ${rows("SELECT json_object('name', ended, 'computers', count(DISTINCT install), 'times', count(*)) AS line FROM ended GROUP BY ended")},
    'stops', ${rows("SELECT json_object('name', body->>'stopped_at', 'computers', count(DISTINCT install), 'times', count(*)) AS line FROM ended WHERE body->>'stopped_at' IS NOT NULL GROUP BY body->>'stopped_at' ORDER BY count(DISTINCT install) DESC, count(*) DESC")},
    'stopcodes', ${rows("SELECT json_object('name', body->>'error_code', 'computers', count(DISTINCT install), 'times', count(*)) AS line FROM ended WHERE body->>'error_code' IS NOT NULL GROUP BY body->>'error_code' ORDER BY count(DISTINCT install) DESC, count(*) DESC LIMIT 6")},
    'tools', ${rows(`SELECT json_object('name', tool, 'computers', count(*), 'times', sum(times), 'refused', avg(1.0 * refused / times), 'recovered', 1.0 * sum(recovered) / nullif(sum(refused), 0), 'broke', sum(broke)) AS line
      FROM (SELECT install, tool, sum(times) AS times, sum(refused) AS refused, sum(recovered) AS recovered, sum(broke) AS broke FROM called GROUP BY install, tool HAVING sum(times) > 0)
      GROUP BY tool ORDER BY avg(1.0 * refused / times) DESC`)},
    'mistakes', ${rows(`SELECT json_object('tool', value->>0, 'tag', value->>1, 'why', value->>2, 'computers', count(DISTINCT install), 'ais', count(DISTINCT ai), 'times', sum(value->>3)) AS line
      FROM ended, json_each(body, '$.mistakes') WHERE type = 'array' GROUP BY value->>0, value->>1, value->>2 ORDER BY count(DISTINCT install) DESC, sum(value->>3) DESC LIMIT 10`)},
    'features', ${rows(`SELECT json_object('name', name, 'computers', count(*), 'seen', sum(seen), 'used', sum(used)) AS line
      FROM (SELECT install, key AS name, max(value->>'seen') AS seen, max(value->>'used') AS used FROM recent, json_each(body) WHERE kind = 'feature_day' AND type = 'object' GROUP BY install, key) GROUP BY name`)},
    'days', (SELECT count(DISTINCT install) FROM recent WHERE kind = 'feature_day'),
    'firsts', json((SELECT json_object('computers', count(*), 'films', sum(films), 'kept', avg(1.0 * kept / films)) FROM
      (SELECT install, count(*) AS films, sum(NOT EXISTS (SELECT 1 FROM changed WHERE changed.install = firsts.install AND changed.film = firsts.film)) AS kept FROM firsts GROUP BY install))),
    'changes', ${rows("SELECT json_object('name', what, 'computers', count(DISTINCT install), 'times', count(DISTINCT install || film)) AS line FROM changed JOIN firsts USING (install, film) GROUP BY what ORDER BY count(DISTINCT install) DESC")},
    'exports', ${rows("SELECT json_object('name', body->>'ended', 'computers', count(DISTINCT install), 'times', count(*)) AS line FROM recent WHERE kind = 'exported' GROUP BY body->>'ended'")},
    'exportcodes', ${rows("SELECT json_object('name', body->>'error_code', 'computers', count(DISTINCT install), 'times', count(*)) AS line FROM recent WHERE kind = 'exported' AND body->>'error_code' IS NOT NULL GROUP BY body->>'error_code' ORDER BY count(DISTINCT install) DESC LIMIT 5")},
    'ai', ${rows("SELECT json_object('name', state, 'computers', count(*)) AS line FROM (SELECT body->>'ai_state' AS state, max(n) FROM recent WHERE kind = 'opened' GROUP BY install) GROUP BY state ORDER BY count(*) DESC")},
    'errors', ${rows(`SELECT json_object('error', body->>'error', 'code', body->>'error_code', 'at', body->>'$.places[#-1][0]', 'line', body->>'$.places[#-1][1]', 'stage', max(body->>'stage'),
      'clipen', body->>'clipen', 'computers', count(DISTINCT install), 'times', sum(body->>'times')) AS line FROM recent WHERE kind = 'error'
      GROUP BY body->>'error', body->>'error_code', body->>'$.places[#-1][0]', body->>'$.places[#-1][1]', body->>'clipen' ORDER BY count(DISTINCT install) DESC, sum(body->>'times') DESC LIMIT 12`)},
    'use', ${rows(`SELECT json_object(${who}, 'computers', count(*), 'films', sum(films), 'right_first', avg(1.0 * right / nullif(tried, 0)), 'not_again', avg(1.0 - 1.0 * again / nullif(kinds, 0)),
      'looked', avg(looked), 'warning_answered', avg(max(0.0, 1.0 - 1.0 * left / nullif(warned, 0)))) AS line
      FROM (SELECT install, ai, model, effort, clipen, count(DISTINCT film) AS films, sum(body->>'$.use.tried') AS tried, sum(body->>'$.use.right') AS right, sum(body->>'$.use.kinds') AS kinds, sum(body->>'$.use.again') AS again,
        avg(body->>'$.use.looked') AS looked, sum(body->>'$.use.warned') AS warned, sum(body->>'$.use.left') AS left FROM ended WHERE ai IS NOT NULL AND json_type(body, '$.use') = 'object' GROUP BY install, ai, model, effort, clipen)
      GROUP BY ai, model, effort, clipen LIMIT 300`)},
    'facts', ${rows(`SELECT json_object(${who}, 'films', count(*), 'tokens', avg(coalesce(body->>'tokens_in', 0) + body->>'tokens_out'), 'joins', avg((SELECT count(*) FROM json_each(body, '$.joins'))),
      ${COSTS.map((name) => `'${name}', avg(body->>'${name}')`).join(', ')}) AS line FROM made WHERE ai IS NOT NULL GROUP BY ai, model, effort, clipen LIMIT 300`)},
    'kit', ${rows(`SELECT json_object(${who}, 'name', key, 'films', count(*), 'many', sum(value)) AS line FROM made, json_each(body, '$.kit') WHERE ai IS NOT NULL AND type = 'integer' GROUP BY ai, model, effort, clipen, key LIMIT 2000`)},
    'bytes', (SELECT ${BYTES} FROM records),
    'oldest', (SELECT received FROM records ORDER BY n LIMIT 1)
  ) AS sums`
}
