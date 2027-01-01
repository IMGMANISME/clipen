// The charts on a thousand made-up records whose answer is known.
import assert from 'node:assert/strict'
import { before, test } from 'node:test'
import { FEW, page } from '../src/page.js'
import { score, scored } from '../src/score.js'
import { question } from '../src/sums.js'
import { code, environment, today } from './env.mjs'
import { ANSWER, sample } from './sample.mjs'

const made = { days: 30, made: today() }
const middle = (all) => {
  const sorted = all.toSorted((a, b) => a - b), at = sorted.length >> 1
  return sorted.length % 2 ? sorted[at] : (sorted[at - 1] + sorted[at]) / 2
}
let found
before(async () => { found = await sample() })

test('the slowest part, the tool turned away most, where it stops and what nobody uses are all found', () => {
  const { sums, known } = found, html = page(sums, made)
  assert.ok(known.records >= 1000, `${known.records}`)
  const parts = sums.times.filter((one) => ['seconds_ai', 'seconds_tools', 'seconds_render', 'seconds_measure'].includes(one.name)).sort((a, b) => b.middle - a.middle)
  assert.equal(parts[0].name, ANSWER.slowest)
  assert.equal(sums.slow.toSorted((a, b) => b.middle - a.middle)[1].name === ANSWER.slowest_tool || sums.slow.toSorted((a, b) => b.middle - a.middle)[0].name === ANSWER.slowest_tool, true)
  assert.equal(sums.tools[0].name, ANSWER.refused)
  assert.deepEqual([sums.mistakes[0].tool, sums.mistakes[0].tag, sums.mistakes[0].why], ANSWER.mistake)
  assert.equal(sums.stops[0].name, ANSWER.stop)
  assert.equal(sums.features.find((one) => one.name === ANSWER.unused).used, 0)
  assert.equal(sums.changes[0].name, ANSWER.changed)
  for (const said of ['最久的是「AI 自己」', '「寫整支片」平均每用 100 次', '最多停在「AI 在兩次工具之間」', '1 個功能還沒有人用過：自己的 Skill', '寫整支片，圖層：沒有這種寫法']) assert.ok(html.includes(said), said)
})

test('the middle and the slowest tenth go by computer, however many films one makes', () => {
  const { sums, known } = found, whole = sums.times.find((one) => one.name === 'seconds'), each = known.seconds.map(middle).sort((a, b) => a - b)
  assert.ok(Math.abs(whole.middle - middle(each)) < 0.01)
  assert.ok(Math.abs(whole.slow - each[Math.ceil(each.length * 0.9) - 1]) < 0.01)
  assert.deepEqual([whole.computers, whole.times], [each.length, known.seconds.flat().length])
})

test('the three numbers beside the charts: what is missing, what never ended, and what was thrown away', () => {
  const { sums, known } = found
  assert.deepEqual([sums.computers, sums.rounds, sums.given, sums.came, sums.dropped], [known.computers, known.rounds, known.given, known.records, known.dropped])
  assert.deepEqual(sums.open, [known.begun, known.open])
  assert.ok(page(sums, made).includes('下面的圖可以看'))
  assert.ok(page({ ...sums, came: sums.came / 2 }, made).includes('先不要信'))
})

test('with fewer than a hundred computers every chart says that it is a first hint', async () => {
  assert.equal(page(found.sums, made).match(/<h2>哪裡最慢.*?<\/section>/s)[0].includes('先參考'), false === (found.sums.times.find((one) => one.name === 'seconds').computers >= FEW))
  const few = await sample({ computers: 40 }), html = page(few.sums, made)
  for (const title of ['哪裡最慢', '停在哪裡', '哪個工具常被退回', '哪些功能沒人用', '第一版合不合意', '匯出', '卡在 AI 的電腦']) assert.match(html.match(new RegExp(`<h2>${title}</h2>.*?</section>`, 's'))[0], /先參考/, title)
})

test('no computer’s code is read out, and what is in a record is written as text', () => {
  const { env, sums } = found, html = page({ ...sums, errors: [{ ...sums.errors[0], error: '<script>alert(1)</script>' }] }, made)
  const [{ install }] = env.DB.db.prepare('SELECT install FROM records LIMIT 1').all()
  assert.equal(JSON.stringify(sums).includes(install) || html.includes(install), false)
  assert.equal(html.includes('<script'), false)
  assert.match(html, /default-src 'none'/)
})

test('records after a year of others count from where the last ones ended', async () => {
  const env = environment(), mine = code(), add = (seq, day) => env.DB.db.prepare("INSERT INTO records (install, id, seq, kind, day, received, body) VALUES (?, ?, ?, 'opened', ?, ?, '{}')").run(mine, String(seq), seq, day, day)
  for (const seq of [1, 2, 3]) add(seq, today(60))
  for (const seq of [5, 6]) add(seq, today(1))
  env.DB.db.exec(`INSERT INTO days (day, first) VALUES ('${today(60)}', 1), ('${today(1)}', 4)`)
  const sums = JSON.parse(env.DB.db.prepare(question(30)).all()[0].sums)
  assert.deepEqual([sums.given, sums.came], [3, 2])
})

test('with nothing there yet the page says so', () => {
  const sums = JSON.parse(environment().DB.db.prepare(question(30)).all()[0].sums), html = page(sums, made)
  for (const said of ['還沒有剪完的新片', '還沒有人剪過', '還沒有人匯出', '還沒有紀錄']) assert.ok(html.includes(said), said)
  assert.doesNotMatch(html, /NaN|undefined|null|Infinity/)
  assert.doesNotMatch(page(found.sums, made), /NaN|undefined|null|Infinity/)
})

test('the score is there from the first film, of what came up, and stands apart for each AI, model, effort and version', () => {
  assert.equal(score({ right_first: 0.8 }).points, 80)
  assert.equal(score({ right_first: 0.8, not_again: 1, looked: 1, warning_answered: 0 }).points, Math.round((100 * (35 * 0.8 + 10 + 5)) / 55))
  assert.equal(score({ looked: 1, warning_answered: 1 }).points, null)
  assert.equal(score({ right_first: null }).points, null)
  const { sums } = found, all = scored(sums)
  assert.deepEqual([...new Set(all.map((one) => one.name))].sort(), ['Claude', 'Codex', 'Gemini'])
  assert.equal(all.length, 6)
  assert.equal(all[0].clipen, '1.2.1')
  assert.ok(all.every((one) => one.points > 60 && one.points <= 100 && one.kit.length))
})
