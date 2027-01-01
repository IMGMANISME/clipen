// A thousand records and more with a known answer, sent the real way: what the charts have to find (report.test.mjs), and
// what the page looks like: node relay/tests/sample.mjs <folder>
import { createHash } from 'node:crypto'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import relay from '../src/index.js'
import { page } from '../src/page.js'
import { question } from '../src/sums.js'
import { DOOR, environment, today } from './env.mjs'

/** What it was made to say. */
export const ANSWER = { slowest: 'seconds_ai', slowest_tool: 'write_film', refused: 'write_film', mistake: ['write_film', 'layer', 'not_known'], stop: 'thinking', unused: 'own_skill', changed: 'words' }

const TOOLS = { see_footage: [3, 14, 0.01], look_closer: [6, 5, 0.04], listen: [2, 3, 0.02], write_film: [2, 45, 0.4], change_film: [9, 22, 0.16], hand_over: [2, 31, 0.1] }
const AIS = { claude: ['claude-opus-5-5', 'high'], codex: ['gpt-5.5', 'medium'], antigravity: ['gemini-3-pro', 'high'] }

export async function sample({ computers = 140, seed = 7 } = {}) {
  const chance = () => (seed = (seed * 48271) % 2147483647) / 2147483647
  const about = (middle, spread = 0.4) => Math.round(middle * (1 - spread + 2 * spread * chance()))
  let made = 0
  const hex = (length) => createHash('sha256').update(`sample ${made++}`).digest('hex').slice(0, length)
  const env = environment({ MOST_EACH: 5000, MOST_A_DAY: 100_000 })
  const known = { records: 0, given: 0, dropped: 0, begun: 0, open: 0, rounds: 0, computers, seconds: [] }
  for (let person = 0; person < computers; person++) {
    const ai = Object.keys(AIS)[person % 3], [model, effort] = AIS[ai], install = hex(32), records = [], slowly = person % 10 === 9
    let seq = 0
    const note = (kind, facts, before = about(12, 0.8) + 2) => {
      seq += 1
      const id = hex(32).replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
      records.push({ schema: 1, id, seq, kind, day: today(before), clipen: person % 4 ? '1.2.1' : '1.2.0', app: person % 5 ? 'app' : 'npm', system: person % 3 ? 'mac' : 'windows', system_version: 26, chip: 'Apple M4', memory_gb: 16, ...facts })
    }
    const ai_state = person % 11 === 3 ? 'login_required' : person % 29 === 5 ? 'missing' : 'ready'
    note('opened', { ai, ai_state })
    const mine = []
    for (let n = 0; ai_state === 'ready' && n < 1 + (person % 3); n++) {
      const film = hex(12), run = hex(12), took = slowly ? 4 : 1
      note('round_started', { film, run, round: 'new_film', nth: 1, ai, model, effort, clips: 12, footage_minutes: 5, footage_side: 1080, asked_seconds: 60 })
      known.begun++
      known.rounds++
      if (person % 25 === 7 && n === 0) {
        known.open++ // Its end never came.
        continue
      }
      const tools = {}, ended = person % 9 === 2 && n === 0 ? 'usage_limit' : person % 13 === 4 && n === 0 ? 'failed' : 'finished'
      for (const [name, [times, each, refused]] of Object.entries(TOOLS)) {
        const used = Math.max(1, about(times)), back = Array.from({ length: used }, chance).filter((one) => one < refused).length
        tools[name] = { times: used, seconds: about(used * each * took), refused: back, recovered: Math.max(0, back - 1), broke: name === 'change_film' && person % 17 === 0 ? 1 : 0 }
      }
      const seconds_tools = Object.values(tools).reduce((sum, one) => sum + one.seconds, 0), seconds_ai = about(900) * took, seconds_render = about(140) * took, seconds = seconds_ai + seconds_tools + seconds_render
      const tried = Object.values(tools).reduce((sum, one) => sum + one.times, 0), refused = Object.values(tools).reduce((sum, one) => sum + one.refused, 0)
      const wrong = tools.write_film.refused, change = tools.change_film.refused
      note('film_round', {
        film, run, ended, ...(ended === 'finished' ? {} : { stopped_at: chance() < 0.8 ? 'thinking' : 'writing', error_code: ended === 'failed' ? 'provider_failed' : 'provider_usage_limit' }), handed_over: ended === 'finished', measured: true, model, effort,
        longest_silence: about(70), seconds, seconds_measure: about(25), to_ai: about(6), to_rough_cut: about(260) * took, to_delivery: seconds_ai + seconds_tools, to_watchable: seconds_ai + seconds_tools + about(30), seconds_ai, seconds_tools, seconds_render, tools,
        ...(refused ? { refused_for: { not_known: refused } } : {}), ...(wrong || change ? { mistakes: [...(wrong ? [['write_film', 'layer', 'not_known', wrong]] : []), ...(change ? [['change_film', person % 2 ? 'join' : 'document', person % 2 ? 'wrong_kind' : 'not_there_once', change]] : [])] } : {}),
        film_seconds: about(58), shots: about(19), tokens_in: about(4_000_000), tokens_out: about(60_000), use: { tried, right: tried - refused, kinds: wrong || change ? 2 : 0, again: wrong > 1 ? 1 : 0, looked: person % 8 !== 0, ...(person % 6 ? {} : { warned: 4, left: 1 }) },
        changes: about(8), changed_again: about(3), thrown_away: person % 3, missing: person % 4 === 0 ? 1 : 0, kit: { layer: about(9), mark: about(3), join: about(6), over: about(2), camera: about(4), music: 1, captions: 1 }, joins: { fade: 2, ...(person % 2 ? { cut: 2, sweep: 1 } : {}) }, seconds_bare: about(20), longest_bare: about(8),
      })
      if (ended !== 'finished') continue
      mine.push(seconds)
      if ((person + n) % 3 === 0) note('hand_changes', { film, run, words: about(4), ...(person % 2 ? { place: about(3) } : {}) })
      if ((person + n) % 5 === 0) {
        const again = hex(12)
        note('round_started', { film, run: again, round: 'change', nth: 2, ai, model, effort })
        note('film_round', { film, run: again, ended: 'finished', handed_over: true, model, effort, seconds: about(300), seconds_ai: about(200), tools: { change_film: { times: 3, seconds: 40, refused: 0, recovered: 0, broke: 0 } }, use: { tried: 4, right: 4, kinds: 0, again: 0, looked: true } })
        known.begun++
        known.rounds++
      }
      if (chance() < 0.7) note('exported', person % 19 === 1 ? { film, ended: 'failed', error_code: 'disk_full', side: 1080, seconds: 9, film_seconds: 58 } : { film, ended: 'succeeded', side: person % 6 ? 1080 : 2160, seconds: about(45), film_seconds: 58 })
    }
    const feature = (seen, used) => ({ seen, used })
    note('feature_day', { note: feature(true, person % 2 === 0), edit_text: feature(true, person % 3 === 0), move_item: feature(true, person % 4 === 0), undo: feature(person % 3 === 0, person % 5 === 0), history: feature(true, person % 9 === 0), template: feature(true, person % 2 === 1), own_skill: feature(person % 7 === 0, false), style_export: feature(true, person % 12 === 0), find_music: feature(true, person % 6 === 0), own_music: feature(true, person % 5 === 0), export_4k: feature(true, person % 6 === 0), light_mode: feature(true, person % 8 === 0), clean_space: feature(person % 9 === 0, person % 18 === 0), report: feature(false, person % 40 === 0), resume: feature(person % 9 === 2, person % 9 === 2), auto_resume: feature(person % 9 === 2, person % 18 === 2) })
    if (person % 21 === 0) note('error', { error: 'FileNotFoundError', places: [['onefilm/footage.py', 88, 'look'], ['rendering/shots.py', 210, 'join']], stage: 'making', times: 2 })
    if (mine.length) known.seconds.push(mine)
    // Some never came: thrown away before they were sent, or lost.
    const gone = person % 20 === 6 ? 1 : 0
    known.given += seq
    known.dropped += gone
    const sent = records.filter((_, n) => !(gone && n === 0))
    known.records += sent.length
    for (let n = 0; n < sent.length; n += 50) {
      const answer = await relay.fetch(new Request('http://x.example/records', { method: 'POST', headers: { 'x-clipen-usage': DOOR }, body: JSON.stringify({ schema: 1, install, dropped: gone, records: sent.slice(n, n + 50) }) }), env)
      const said = await answer.json()
      if (answer.status !== 200 || said.refused.length) throw new Error(`not taken: ${answer.status} ${JSON.stringify(sent.find((one) => said.refused?.includes(one.id)))}`)
    }
  }
  return { env, known, sums: JSON.parse(env.DB.db.prepare(question(30)).all()[0].sums) }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const { sums } = await sample()
  writeFileSync(join(process.argv[2], '圖表的樣子-假資料.html'), page(sums, { days: 30, made: today(), note: '這是假資料，只給你看長相。' }))
}
