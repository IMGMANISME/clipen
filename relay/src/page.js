// The page of charts, from the sums. Nothing in it comes from anywhere else, and everything from the database is written as
// text: anyone can send a record.
import { AIS, scored } from './score.js'
import { FULL, LOW } from './store.js'

// Fewer computers than this say more of who they are than of Clipen: the chart is there, and said to be a first hint.
export const FEW = 100
// More than this missing, and the charts are not to be believed yet.
export const TOO_MUCH = 0.1

const TOOLS = { see_footage: '看毛片', look_closer: '看近一點', listen: '聽聲音', write_film: '寫整支片', change_film: '改片', hand_over: '交片' }
const TIMES = {
  seconds_ai: 'AI 自己', seconds_tools: 'AI 等工具', seconds_render: '算圖', seconds_measure: '量毛片',
  to_ai: '到 AI 動手', to_rough_cut: '到看得到粗剪', to_delivery: '到 AI 交片', to_watchable: '到可以看', seconds: '到全部算好',
}
const ENDS = { finished: '剪完', stopped: '自己按停止', closed: '自己關掉 Clipen', usage_limit: '額度用完', login_lost: '登入斷了', ai_disconnected: 'AI 斷線', failed: '出錯', lost: 'Clipen 當掉', other: '其他' }
const STAGES = { queued: '排隊、開毛片', opening: '準備清單和歌', ai_starting: '叫 AI 起來', looking: 'AI 在看毛片', writing: 'AI 在寫片', thinking: 'AI 在兩次工具之間', handing_over: '交片前檢查', making: '算整支片', saving: '存新版本', idle: '沒在剪', other: '其他' }
const FEATURES = {
  note: '注記', edit_text: '改字', move_item: '移元件', undo: '復原', history: '看舊版本', template: '樣板', own_skill: '自己的 Skill', style_export: '匯出風格', find_music: '找歌', own_music: '自己放歌',
  resume: '接著做', auto_resume: '自動繼續', export_4k: '匯出 4K', light_mode: '淺色', clean_space: '清出空間', report: '回報問題',
}
const CHANGES = { ask_ai: '請 AI 再改', place: '位置', words: '字', type: '字的樣子', sound: '聲音', caption: '字幕', caption_language: '字幕的語言', shots_again: '重做鏡頭', restore: '退回舊版本' }
const STATES = { ready: '可以用', login_required: '還沒登入', missing: '沒裝 AI 程式', unsupported: '版本不合', confinement_failed: '安全設定沒成功', other: '檢查沒做完' }
const EXPORTS = { succeeded: '成功', failed: '失敗', cancelled: '自己取消' }
const TAGS = { film: '整支片', shot: '鏡頭', camera: '運鏡', look: '光和質感', layer: '圖層', over: '蓋在上面的圖', join: '接法', mark: '標記', music: '配樂', sound: '音效', captions: '字幕', say: '講話', style: '樣式', script: '程式', document: '文件寫法', request: '要的東西', speed: '變速' }
const WHY = {
  broke: '工具自己壞掉', left_broken: '有做不出來的', lines_to_say: '有字幕要補', no_film_yet: '還沒有片就改', no_such_clip: '沒有這段毛片', no_such_mark: '沒有這個標記', no_such_shot: '沒有這顆鏡頭',
  no_such_song: '沒有這首歌', no_such_sound: '沒有這個聲音', not_a_number: '要數字', not_closed: '標籤沒收尾', not_drawn: '畫不出來', not_followed: '東西跟丟了', not_given: '少給東西', not_known: '沒有這種寫法',
  not_ours: '不是 Clipen 的寫法', not_read: '讀不懂', not_there_once: '要改的字找不到或不只一處', not_together: '不能放在一起', nothing_to_see: '看不到東西', other: '其他', outside_the_scope: '超出這次要改的',
  past_the_end: '超過長度', same_name: '名字重複', songs_came: '歌剛好到了', too_close: '太近', too_much: '太多', too_slow: '太慢', wrong_kind: '種類不對', wrong_place: '放錯地方', wrong_size: '大小不對',
}
const EFFORTS = { none: '不思考', minimal: '最低', low: '低', medium: '中', high: '高', xhigh: 'X High', max: '最高', default: '沒選強度' }

const safe = (value) => String(value ?? '').replace(/[&<>"']/g, (one) => `&#${one.charCodeAt(0)};`)
const count = (n) => Math.round(n ?? 0).toLocaleString('en-US')
const percent = (share) => `${Math.round(100 * (share ?? 0))}%`
const span = (seconds) => (seconds < 1 ? `${Number(seconds.toFixed(1))} 秒` : seconds < 60 ? `${Math.round(seconds)} 秒` : `${(seconds / 60).toFixed(seconds < 600 ? 1 : 0).replace(/\.0$/, '')} 分`)
const named = (names, one) => (Object.hasOwn(names, one) ? names[one] : String(one ?? '沒說'))
const small = (n) => (n < 9.5 ? Number(n.toFixed(1)) : Math.round(n))

const table = ([head, ...rows]) =>
  `<details><summary>看數字</summary><div class="wide"><table><tr>${head.map((one) => `<th>${safe(one)}</th>`).join('')}</tr>${rows.map((row) => `<tr>${row.map((one) => `<td>${safe(one)}</td>`).join('')}</tr>`).join('')}</table></div></details>`

/** Rows of {name, value, slow?, said}. `slow` is a line further on: where the slowest tenth starts. Shares are drawn against the whole (1). */
function bars(rows, most = Math.max(...rows.map((row) => Math.max(row.value, row.slow ?? 0)), 1e-9)) {
  const at = (value) => `${((100 * value) / most).toFixed(2)}%`
  return `<div class="bars">${rows
    .map(({ name, value, slow, said }) => `<div title="${safe(`${name}：${said}`)}"><span>${safe(name)}</span><span class="track">${value ? `<i style="width:${at(value)}"></i>` : ''}${slow === undefined ? '' : `<b style="left:${at(slow)}"></b>`}</span><span>${safe(said)}</span></div>`)
    .join('')}</div>`
}

export function page(sums, { days, made, note = '' }) {
  const { computers, rounds, times, slow, ends, stops, stopcodes, tools, mistakes, features, firsts, changes, exports, exportcodes, ai, errors } = sums
  const of = (all, name) => all.find((one) => one.name === name)
  const known = (all, names) => all.filter((one) => Object.hasOwn(names, one.name))
  const few = (n) => (n < FEW ? '<em>先參考</em>' : '')
  let out = ''
  const section = (title, answer, about, ...body) => {
    out += `<section><h2>${safe(title)}</h2><p class="answer">${safe(answer)}</p>${about ? `<p class="about">${safe(about[0])}${few(about[1])}</p>` : ''}${body.join('')}</section>`
  }
  const over = (n, m, what = '輪') => [`${count(n)} 台，${count(m)} ${what}`, n]

  const missing = sums.given ? Math.max(0, 1 - sums.came / sums.given) : 0, [begun, open] = sums.open, unended = begun ? open / begun : 0
  const lost = sums.dropped / Math.max(1, sums.dropped + sums.came), doubt = [missing, unended, lost].some((one) => one > TOO_MUCH)
  const tiles = [['電腦', count(computers)], ['剪片', `${count(rounds)} 輪`], ['流水號缺了', percent(missing)], ['開始了沒結束', percent(unended)], ['沒送就丟掉', `${count(sums.dropped)} 筆`]]
  out += `<div class="tiles">${tiles.map(([name, value]) => `<div><span>${name}</span><strong>${value}</strong></div>`).join('')}</div>`
  if (computers) out += `<p class="${doubt ? 'warning' : 'about'}">${doubt ? '⚠ 右邊三個數字太高，下面的圖先不要信。' : '右邊三個數字不高，下面的圖可以看。'}</p>`

  const parts = ['seconds_ai', 'seconds_tools', 'seconds_render', 'seconds_measure'].map((name) => of(times, name)).filter(Boolean).sort((a, b) => b.middle - a.middle)
  const whole = of(times, 'seconds')
  const lines = (all, names) => all.map((one) => ({ name: named(names, one.name), value: one.middle, slow: one.slow, said: `${span(one.middle)}，最慢一成 ${span(one.slow)}` }))
  const numbers = (all, names) => all.map((one) => [named(names, one.name), span(one.middle), span(one.slow), count(one.computers), count(one.times)])
  if (whole && parts.length) {
    const steps = ['to_ai', 'to_rough_cut', 'to_delivery', 'to_watchable', 'seconds'].map((name) => of(times, name)).filter(Boolean)
    const each = known(slow, TOOLS).sort((a, b) => b.middle - a.middle)
    section(
      '哪裡最慢', `最久的是「${named(TIMES, parts[0].name)}」，一支新片中間值 ${span(parts[0].middle)}。`, over(whole.computers, whole.times, '支新片'),
      bars(lines(parts, TIMES)), '<p class="about">直線是最慢的那一成從哪裡開始。有些事同時做，不能加起來當總數。</p>',
      '<h3>按下開始以後</h3>', bars(lines(steps, TIMES)),
      each.length ? `<h3>一支片裡，每個工具</h3>${bars(lines(each, TOOLS))}` : '',
      table([['', '中間值', '最慢一成', '電腦', '支數'], ...numbers([...parts, ...steps, ...each], { ...TIMES, ...TOOLS })]),
    )
  } else section('哪裡最慢', '還沒有剪完的新片。')

  const all = ends.reduce((sum, one) => sum + one.times, 0), cut = known(ends, ENDS).filter((one) => one.name !== 'finished').sort((a, b) => b.computers - a.computers || b.times - a.times)
  if (cut.length) {
    const share = (one) => ({ name: named(ENDS, one.name), value: one.computers, said: `${count(one.computers)} 台` })
    section(
      '停在哪裡', stops.length ? `沒剪完的，最多停在「${named(STAGES, stops[0].name)}」。` : '有沒剪完的，但沒說停在哪。', over(computers, all),
      '<h3>怎麼停的</h3>', bars(cut.map(share)),
      stops.length ? `<h3>停在哪一段</h3>${bars(stops.map((one) => ({ ...share(one), name: named(STAGES, one.name) })))}` : '',
      table([['', '電腦', '輪'], ...cut.map((one) => [named(ENDS, one.name), count(one.computers), count(one.times)]), ...stops.map((one) => [named(STAGES, one.name), count(one.computers), count(one.times)]), ...stopcodes.map((one) => [one.name, count(one.computers), count(one.times)])]),
    )
  } else section('停在哪裡', all ? '每一輪都剪完了。' : '還沒有人剪過。', all ? over(computers, all) : null)

  const sent = known(tools, TOOLS).filter((one) => one.times >= 20)
  if (sent.some((one) => one.refused > 0)) {
    section(
      '哪個工具常被退回', `「${named(TOOLS, sent[0].name)}」平均每用 100 次，被退回 ${Math.round(100 * sent[0].refused)} 次。`, over(Math.max(...sent.map((one) => one.computers)), sent.reduce((sum, one) => sum + one.times, 0), '次'),
      bars(sent.map((one) => ({ name: named(TOOLS, one.name), value: one.refused, said: percent(one.refused) })), 1),
      mistakes.length ? `<h3>最多台電腦遇到的</h3><ol>${mistakes.slice(0, 6).map((one) => `<li>${safe(`${named(TOOLS, one.tool)}，${named(TAGS, one.tag)}：${named(WHY, one.why)}`)}<span>${safe(`${count(one.computers)} 台${one.ais > 1 ? `，${count(one.ais)} 家 AI 都有` : ''}`)}</span></li>`).join('')}</ol>` : '',
      table([['工具', '被退回', '後來做成', '壞掉', '用了', '電腦'], ...sent.map((one) => [named(TOOLS, one.name), percent(one.refused), one.recovered === null ? '' : percent(one.recovered), count(one.broke), count(one.times), count(one.computers)])]),
    )
  } else section('哪個工具常被退回', '沒有常被退回的，或用的次數還太少。')

  if (sums.days) {
    const found = Object.entries(FEATURES).map(([name, said]) => ({ said, ...(of(features, name) ?? { computers: 0, seen: 0, used: 0 }) })).sort((a, b) => a.used - b.used || b.seen - a.seen)
    const unused = found.filter((one) => one.used === 0)
    section(
      '哪些功能沒人用', unused.length ? `${unused.length} 個功能還沒有人用過：${unused.slice(0, 4).map((one) => one.said).join('、')}${unused.length > 4 ? '…' : ''}。` : `最少人用的是「${found[0].said}」。`, [`${count(sums.days)} 台`, sums.days],
      bars(found.map((one) => ({ name: one.said, value: one.used / sums.days, said: `${percent(one.used / sums.days)}${one.seen ? `，看到的有 ${percent(one.seen / sums.days)}` : ''}` })), 1),
      table([['功能', '用過', '看到過'], ...found.map((one) => [one.said, `${count(one.used)} 台`, `${count(one.seen)} 台`])]),
    )
  } else section('哪些功能沒人用', '還沒有紀錄。')

  if (firsts.films) {
    const kinds = known(changes, CHANGES)
    section(
      '第一版合不合意', `平均每台有 ${percent(firsts.kept)} 的第一版沒再改。`, over(firsts.computers, firsts.films, '支新片'),
      kinds.length ? bars(kinds.map((one) => ({ name: named(CHANGES, one.name), value: one.computers, said: `${count(one.computers)} 台` }))) : '',
      kinds.length ? table([['改了什麼', '電腦', '支數'], ...kinds.map((one) => [named(CHANGES, one.name), count(one.computers), count(one.times)])]) : '',
    )
  } else section('第一版合不合意', '還沒有剪完的新片。')

  if (exports.length) {
    const good = of(exports, 'succeeded')?.times ?? 0, bad = of(exports, 'failed')?.times ?? 0
    section(
      '匯出', good + bad ? `${count(good + bad)} 次裡成功 ${percent(good / (good + bad))}。${exportcodes.length ? `失敗最多的代號是 ${exportcodes[0].name}。` : ''}` : '都在完成前取消了。', over(Math.max(...exports.map((one) => one.computers)), exports.reduce((sum, one) => sum + one.times, 0), '次'),
      bars(['succeeded', 'failed', 'cancelled'].map((name) => of(exports, name)).filter(Boolean).map((one) => ({ name: named(EXPORTS, one.name), value: one.computers, said: `${count(one.computers)} 台，${count(one.times)} 次` }))),
    )
  } else section('匯出', '還沒有人匯出。')

  if (ai.length) {
    const seen = ai.reduce((sum, one) => sum + one.computers, 0), ready = of(ai, 'ready')?.computers ?? 0
    section(
      '卡在 AI 的電腦', ready === seen ? '每一台的 AI 都可以用。' : `${percent(1 - ready / seen)} 的電腦，最後一次打開時 AI 還不能用。`, [`${count(seen)} 台`, seen],
      bars(ai.map((one) => ({ name: named(STATES, one.name), value: one.computers, said: `${count(one.computers)} 台` }))),
    )
  } else section('卡在 AI 的電腦', '還沒有人打開過。')

  if (errors.length)
    section(
      '程式出錯', `最多台遇到的是 ${errors[0].error}${errors[0].at ? `，在 ${errors[0].at} 第 ${errors[0].line} 行` : ''}。`, null,
      `<div class="wide"><table><tr><th>哪一種</th><th>在哪一行</th><th>當時</th><th>版本</th><th>電腦</th><th>次數</th></tr>${errors.map((one) => `<tr>${[`${one.error}${one.code ? ` ${one.code}` : ''}`, one.at ? `${one.at}:${one.line}` : '', named(STAGES, one.stage), one.clipen, count(one.computers), count(one.times)].map((each) => `<td>${safe(each)}</td>`).join('')}</tr>`).join('')}</table></div>`,
    )
  else section('程式出錯', '沒有收到。')

  const scores = scored(sums), modelOf = (one) => `${one.model ?? 'model 不知道'}，${named(EFFORTS, one.effort)}`
  const card = (one) => {
    if (!one.lines) return `<div class="card"><h3>${safe(one.name)}</h3><p class="about">還沒有紀錄</p></div>`
    const { facts, kit } = one, [worst] = [...one.lines].sort((a, b) => b.lost - a.lost)
    const beside = facts && [
      facts.seconds_bare !== null && ['只有毛片', `${span(facts.seconds_bare)}，最長一段 ${span(facts.longest_bare)}`],
      ['元件', known(kit, TAGS).filter((each) => each.name !== 'captions').map((each) => `${TAGS[each.name]} ${small(each.each)}`).join('、') || '沒有'],
      ['接法', `${small(facts.joins ?? 0)} 種`],
      facts.missing !== null && ['自己說沒做到', `${small(facts.missing)} 件`],
      facts.seconds !== null && ['花多久', `${span(facts.seconds)}${facts.seconds_ai === null ? '' : `，AI 自己 ${span(facts.seconds_ai)}`}`],
      facts.tokens && ['token', facts.tokens >= 1e4 ? `${count(facts.tokens / 1e4)} 萬` : count(facts.tokens)],
    ].filter(Boolean)
    return `<div class="card"><h3>${safe(one.name)}</h3><p class="points">${one.points === null ? '沒有分數' : `<strong>${one.points}</strong> 分`}</p><p class="about">${safe(`${count(one.computers)} 台，${count(one.films)} 支片`)}${few(one.computers)}<br>${safe(modelOf(one))}<br>${safe(`Clipen ${one.clipen}`)}</p>
      <dl>${one.lines.map((line) => `<div${line === worst && line.lost >= 0.5 ? ' class="worst"' : ''}><dt>${safe(line.name)}</dt><dd>${line.share === null ? '沒遇到' : percent(line.share)}</dd></div>`).join('')}</dl>
      ${beside ? `<h4>一支新片平均</h4><dl class="facts">${beside.map(([name, said]) => `<div><dt>${safe(name)}</dt><dd>${safe(said)}</dd></div>`).join('')}</dl>` : ''}</div>`
  }
  section(
    'AI 用工具的分數', '只算「用得對」，滿分 100，不代表片子好不好看。', null,
    `<div class="cards">${AIS.map(([id, name]) => card(scores.find((one) => one.ai === id) ?? { name })).join('')}</div>`,
    '<p class="about">「有發揮」還沒有算法，先看卡片下半的事實。強度和 model 一樣才好比。</p>',
    scores.length > 1 ? table([['版本', 'AI', 'model 和強度', '分數', '電腦', '支數'], ...scores.slice(0, 40).map((one) => [one.clipen, one.name, modelOf(one), one.points ?? '沒有', count(one.computers), count(one.films)])]) : '',
  )

  const mb = sums.bytes / 1024 / 1024
  section(
    '存放空間', `用了 ${percent(sums.bytes / FULL)}（${mb < 1 ? '不到 1' : count(mb)} MB），${sums.bytes >= FULL ? '已經開始刪最舊的。' : sums.bytes >= LOW ? '快滿了，滿了會自動刪最舊的。' : '還很夠。'}`,
    [`${sums.oldest ? `最舊的是 ${sums.oldest}，滿 330 天就刪。` : '還沒有紀錄。'}${sums.refused ? `格式不對、沒收的有 ${count(sums.refused)} 筆。` : ''}`, FEW],
  )

  return `<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><meta name="viewport" content="width=device-width"><title>Clipen 使用資料</title>
<style>
:root{color-scheme:light dark;--paper:#fff;--ink:#191919;--soft:#666;--line:#e4e4e4;--card:#f6f6f6;--bar:#257de0;--track:#eef1f5;--warn:#9a5b00;--warn-back:#fdf1dc}
@media (prefers-color-scheme:dark){:root{--paper:#191919;--ink:#efefef;--soft:#a3a3a3;--line:#333;--card:#242424;--bar:#338ced;--track:#2a2d31;--warn:#f0b75a;--warn-back:#3a2c12}}
*{box-sizing:border-box}body{margin:0 auto;max-width:924px;padding:40px 32px 64px;background:var(--paper);color:var(--ink);font:15px/1.6 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif}
h1{margin:0;font-size:26px}h2{margin:0;font-size:19px}h3{margin:20px 0 8px;font-size:15px}h4{margin:16px 0 4px;font-size:13px;color:var(--soft);font-weight:600}p{margin:4px 0}
section{margin-top:36px;padding-top:28px;border-top:1px solid var(--line)}.answer{font-size:16px}.about{color:var(--soft);font-size:13px}em{margin-left:8px;padding:1px 8px;border:1px solid var(--line);border-radius:10px;font-style:normal;font-size:12px}
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:24px 0 8px}.tiles div{padding:12px 16px;border-radius:10px;background:var(--card)}.tiles span{display:block;color:var(--soft);font-size:13px}.tiles strong{font-size:22px;white-space:nowrap}
.warning{padding:8px 16px;border-radius:10px;background:var(--warn-back);color:var(--warn);font-weight:600}
.bars{display:grid;gap:10px;margin:14px 0}.bars>div{display:grid;grid-template-columns:132px 1fr 208px;gap:12px;align-items:center}.bars>div>span:first-child{text-align:right}.bars>div>span:last-child{color:var(--soft);font-size:13px}
.track{position:relative;height:16px;border-radius:0 4px 4px 0;background:var(--track)}.track i{display:block;height:100%;min-width:2px;border-radius:0 4px 4px 0;background:var(--bar)}.track b{position:absolute;top:-3px;width:2px;height:22px;margin-left:-2px;background:var(--ink)}
ol{margin:0;padding-left:22px}li span{margin-left:8px;color:var(--soft);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:16px 0 8px}.card{padding:16px;border-radius:10px;background:var(--card);min-width:0}.card h3{margin:0}.points strong{font-size:34px}dl{margin:12px 0 0}dl div{display:flex;justify-content:space-between;gap:12px;padding:3px 6px;margin:0 -6px;border-radius:4px;font-size:13px}dt{flex:none}dd{margin:0;text-align:right;overflow-wrap:anywhere}.worst{background:var(--warn-back)}.facts{margin-top:0}.facts dt{color:var(--soft)}
details{margin-top:12px;font-size:13px}summary{color:var(--soft);cursor:pointer}.wide{overflow-x:auto}table{margin-top:8px;border-collapse:collapse;font-size:13px}td,th{padding:4px 24px 4px 0;border-bottom:1px solid var(--line);text-align:left;font-variant-numeric:tabular-nums}
@media (max-width:760px){.tiles{grid-template-columns:repeat(2,1fr)}.cards{grid-template-columns:1fr}.bars>div{grid-template-columns:96px 1fr;row-gap:0}.bars>div>span:last-child{grid-column:2}}
</style><h1>Clipen 使用資料</h1><p class="about">${safe(`最近 ${days} 天，${made} 整理。${note}`)}</p>${out}</html>
`
}
