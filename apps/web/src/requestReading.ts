import type { AspectRatio } from './api'

/**
 * The settings a person wrote into their request: the film's length, its shape, and whether it has captions
 * and music. Read here in the page, word by word, without asking the AI.
 *
 * Missing one costs little: the AI still reads the request. Taking "the first 3 seconds" for the film's length
 * costs a film. So words count only where they plainly speak of the whole film, and a request that says two
 * different things, or something vague ("not too long"), says nothing here.
 */
export type LengthReading = {
  /** The person's own words, "10 分鐘". */
  words: string
  /** The seconds to put in the setting; null when the words only give a limit ("under a minute"). */
  fill: number | null
  /** A length chosen in the setting agrees with the words from here to there. */
  low: number
  high: number
  /** They asked for longer than a film can be, and fill is the longest there is. */
  capped?: boolean
}
export type ShapeReading = { words: string; fill: AspectRatio; fits: AspectRatio[] }
export type SwitchReading = { words: string; wanted: boolean }
export type RequestReading = { length?: LengthReading; shape?: ShapeReading; captions?: SwitchReading; music?: SwitchReading }

export const SHORTEST = 10
export const LONGEST = 1200

// ---- The text, one character for one character, so a place in it is a place in what the person typed.

const SIMPLIFIED: Record<string, string> = {}
;[...'钟鐘时時长長横橫竖豎视視频頻头頭开開结結个個镜鏡声聲乐樂无無带帶标標题題画畫转轉场場两兩约約过過间間总總后後动動这這说說话話对對访訪谈談当當么麼东東为為会會传傳发發书書剧劇录錄机機档檔']
  .forEach((c, n, all) => { if (n % 2 === 0) SIMPLIFIED[c] = all[n + 1] })

function plain(text: string): string {
  let out = ''
  for (const c of text) {
    const same = c.normalize('NFKC').toLowerCase()
    out += same.length === c.length ? SIMPLIFIED[same] ?? same : c
  }
  return out.replace(/[’‘]/g, "'")
}

const THINGS = '(?:字幕|字卡|標題|文字|字|背景音樂|背景樂|配樂|音樂|歌曲|歌|bgm|音效|旁白|特效|轉場|貼圖|圖案|動畫|後製)'

type Clause = { text: string; at: number; before: string; after: string }

/** The request in clauses, each with the ones beside it in the same sentence. */
function clauses(text: string): Clause[] {
  const found: Clause[] = []
  // "不要字幕不要配樂直式" is three, said without a breath.
  text = text.replace(new RegExp(`(?<=${REFUSES})\\s(?=\\S)`, 'g'), ',')
  // "不要字幕、配樂" is one thing said, not two; "2、3 分鐘" is one length.
  const joined = text.replace(new RegExp(`(${THINGS})、(?=${THINGS})`, 'g'), '$1和').replace(/([\d一二兩三四五六七八九])、(?=[\d一二兩三四五六七八九])/g, '$1-')
  const apart = new RegExp(`(?<=${REFUSES})(?=不要|不用|不需要|無|沒有|要|加|直式|橫式|\\d)`)
  for (const sentence of joined.matchAll(/(?:[^。!?;\n.]|\.(?=\S))+/g)) {
    const parts = [...sentence[0].matchAll(/(?:(?!但是|但|而且|並且|然後|可是|不過|\bbut\b|\bthen\b)[^,、()[\]「」『』"“”+|])+/g)]
    const cut = parts.flatMap((part) => {
      let at = part.index
      return part[0].split(apart).map((piece) => { const here = { 0: piece, index: at }; at += piece.length; return here })
    }).map((part) => {
      const lead = part[0].match(/^(?:\s|[-*•·]|\d+\.\s|是|\bbut\b|\bthen\b|\band\b)*/)![0].length
      return { text: part[0].slice(lead).trimEnd(), at: sentence.index + part.index + lead }
    }).filter((part) => part.text)
    // "不要片頭，不要字幕": the clause before turns a part down, it is not about that part.
    cut.forEach((part, n) => found.push({ ...part, before: (cut[n - 1]?.text ?? '').replace(/^(?:不要|不用|無|沒有)(?:片頭|片尾|轉場|開場)$/, ''), after: cut[n + 1]?.text ?? '' }))
  }
  return found
}

// ---- What both a length and a shape are told by.

const FILM = '(?:影片|視頻|短片|片子|成片|成品|長片|微電影|紀錄片|形象片|旅遊片|廣告|預告片?|精華|回顧|集錦|混剪|作品|版本|vlogs?|videos?|films?|movies?|reels?|shorts?|trailers?|teasers?|recaps?|documentary|promos?|mv|tiktoks?)'
/** Words that make the clause about one part of the film, or about another film. */
const PART = /每|各(?!種|地)|第|開頭|片頭|片尾|結尾|開場|前奏|副歌|轉場|中段|中間|前面|後面|最後(?!剪|做|輸出|出|成)|這段|那段|上次|上一版|原本|原來|之前|這些|那些|\b(?:each|every|per|first|last|opening|intro|outro|ending|beginning|start|middle|transitions?|scenes?|previous|original|earlier|these|those)\b/
/** "音樂剪成 30 秒": one thing in the film is cut, not the film. */
const INGREDIENT = /(?:音樂|配樂|歌曲?|訪談|對話|旁白|字幕|標題|空鏡|慢動作|\b(?:music|song|titles?|montage)\b)\s*(?:可以|要|請)?\s*(?:剪|縮|做|改|控制|\b(?:down|cut|trim)\b)[^,]{0,6}$/
/** What the film is made of or has in it: never the film itself, unless it is being cut into one. */
const MATERIAL = /鏡頭|畫面|空鏡|字幕|字卡|標題|片名|配樂|音樂|歌|旁白|對話|訪談|慢動作|停格|定格|素材|毛片|原片|原檔|檔案|片段|照片|\b(?:shots?|clips?|footage|rushes|songs?|music|titles?|captions?|subtitles?|interviews?|slow motion|photos?|raw)\b/
const FILLER = '(?:大約|大概|差不多|約莫|約|抓|就|只|要|是|為|在|到|共|總共|剛好|:|=|\\s|\\b(?:about|around|roughly|approximately|approx\\.?|just|exactly|only|ideally|a|an|one|the|that\'s|it\'s|total(?: of)?|be|is|should|must|to|of|at)\\b)'
const ABOUT = `${FILLER}*`
const LIMIT_UNDER = '(?:不要超過|不要長於|不要超出|別超過|不超過|不能超過|最多|最長|不到|少於|低於|\\b(?:under|within|below|less than|at most|no (?:longer|more) than|not (?:longer|more) than|up to|max(?:imum)?(?: of)?|shorter than)\\b)'
const LIMIT_OVER = '(?:至少|最少|超過|不要少於|不少於|不要短於|\\b(?:at least|more than|over|longer than|no (?:less|shorter) than|min(?:imum)?(?: of)?)\\b)'
const LEAD = `(?:${LIMIT_UNDER}|${LIMIT_OVER}|${FILLER})*`

/** "剪成", "cut it down to": what stands before them is the footage, what follows is the film. */
const INTO = new RegExp(`(?:(?:剪|做|縮|濃縮|縮短|精簡|壓縮|整理|輸出|變|改|轉|製作|剪輯|收|切|弄)(?:成|到|出|作|為|至)|\\b(?:cut|trim|edit|shorten|condense|turn|boil|bring|get|keep|make)\\b.*?\\b(?:down to|into|to|as))\\s*(?:一?[支部個條則段]|一份|一)?\\s*${LEAD}$`)
const MAKE = new RegExp(`(?:(?:剪|製作)\\s*(?:一?[支部個條則段]|一)?|(?:做|來|要|想要|出|拍|生成|產出|給我)\\s*一?[支部個條則段]|\\b(?:make|create|cut|edit|produce|build|want|need|give me|looking for)\\b(?: me| us| it| this| that)?)\\s*${LEAD}$`)
const WHOLE = new RegExp(`(?:${FILM}|全片|整片|整支片?|整部片?|整個片子|\\b(?:it|final cut|whole thing|the edit|final edit)\\b)\\s*(?:控制|壓|維持|保持|剪|做|\\b(?:runs?|lasts?|keep)\\b)?\\s*${LEAD}$`)
const KEEP = new RegExp(`(?:控制在|壓在|壓到|維持在|保持在|限制在|落在|\\bkeep (?:it|this|the \\w+)\\b)\\s*${LEAD}$`)

// ---- Length.

const DIGITS: Record<string, number> = { 零: 0, 一: 1, 二: 2, 兩: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 }
const ENGLISH: Record<string, number> = { a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, twelve: 12, fifteen: 15, twenty: 20, thirty: 30, forty: 40, 'forty-five': 45, sixty: 60, ninety: 90 }
const N_ZH = '(?:\\d+(?:\\.\\d+)?|[零一二兩三四五六七八九十百]+)'
const N_EN = `(?:\\d+(?:\\.\\d+)?|\\b(?:${Object.keys(ENGLISH).sort((a, b) => b.length - a.length).join('|')})\\b)`

function number(text: string): number {
  if (/^\d/.test(text)) return Number(text)
  if (text in ENGLISH) return ENGLISH[text]
  const whole = text.match(/^(?:([一二兩三四五六七八九])百)?零?(?:([一二兩三四五六七八九])?(十))?([一二兩三四五六七八九])?$/)
  if (!whole || !text) return Number.NaN
  return (whole[1] ? DIGITS[whole[1]] * 100 : 0) + (whole[3] ? (whole[2] ? DIGITS[whole[2]] : 1) * 10 : 0) + (whole[4] ? DIGITS[whole[4]] : 0)
}

/** The ways to write a length, the longest first; each gives its seconds, or two for "兩三分鐘". */
const LENGTHS: Array<[string, (m: RegExpExecArray) => number | [number, number]]> = [
  [`(${N_ZH})\\s*分鐘?\\s*(${N_ZH})\\s*秒鐘?`, (m) => number(m[1]) * 60 + number(m[2])],
  [`(${N_ZH})\\s*分鐘?半鐘?`, (m) => (number(m[1]) + .5) * 60],
  ['([一二兩三四五六七八九])([一二兩三四五六七八九])\\s*(分鐘|秒鐘?)', (m) => { const unit = m[3] === '分鐘' ? 60 : 1; return [DIGITS[m[1]] * unit, DIGITS[m[2]] * unit] }],
  [`(${N_ZH})\\s*分鐘`, (m) => number(m[1]) * 60],
  ['半\\s*分鐘', () => 30],
  [`(${N_ZH})\\s*秒鐘?`, (m) => number(m[1])],
  ['半\\s*個?小時', () => 1800],
  [`(${N_ZH})\\s*個?(半)?小時`, (m) => (number(m[1]) + (m[2] ? .5 : 0)) * 3600],
  ['\\b(?:a|one) minute and a half\\b', () => 90],
  [`(${N_EN}) and a half[\\s-]minutes?\\b`, (m) => (number(m[1]) + .5) * 60],
  ['\\bhalf (?:a |an )?minute\\b|\\bhalf-minute\\b', () => 30],
  [`(${N_EN})[\\s-]*(?:minutes?|mins?)\\b\\.?\\s*(?:and\\s+)?(${N_EN})[\\s-]*(?:seconds?|secs?|s)\\b`, (m) => number(m[1]) * 60 + number(m[2])],
  ['(\\d+)m\\s*(\\d+)s\\b', (m) => number(m[1]) * 60 + number(m[2])],
  [`(${N_EN})[\\s-]*(?:minutes?|mins?)\\b`, (m) => number(m[1]) * 60],
  [`(${N_EN})[\\s-]*(?:seconds?|secs?)\\b`, (m) => number(m[1])],
  [`(${N_EN})[\\s-]*(?:hours?|hrs?)\\b`, (m) => number(m[1]) * 3600],
]
/** "90s" is also a decade and "1:30" also a time of day: a length only where the clause says length. */
const LOOSE: typeof LENGTHS = [
  ['(\\d{1,2}):([0-5]\\d)(?![\\d:])', (m) => number(m[1]) * 60 + number(m[2])],
  ['(\\d+)s\\b', (m) => number(m[1])],
]
const SAYS_LENGTH = new RegExp(`(?:片長|總長度?|全長|總?時長|長度|秒數|^時間|\\b(?:length|duration|run ?time|running time)\\b)\\s*(?:控制|設定?|不要|\\b(?:set|keep)\\b)?\\s*${LEAD}$`)

type Mention = { at: number; end: number; low: number; high: number; loose: boolean }

function lengthsIn(text: string): Mention[] {
  const found: Mention[] = []
  for (const [list, loose] of [[LENGTHS, false], [LOOSE, true]] as const) for (const [pattern, seconds] of list) {
    for (const m of text.matchAll(new RegExp(pattern, 'g'))) {
      const at = m.index, end = at + m[0].length
      if (found.some((f) => at < f.end && end > f.at) || /(?:\d[.:]?|\.)$/.test(text.slice(0, at)) || /^(?:\d|\.\d)/.test(text.slice(end))) continue
      const value = seconds(m as RegExpExecArray)
      const [low, high] = Array.isArray(value) ? value : [value, value]
      if (!(low > 0 && high >= low)) { found.push({ at, end, low: Number.NaN, high: Number.NaN, loose }); continue }
      found.push({ at, end, low, high, loose })
    }
  }
  found.sort((a, b) => a.at - b.at)
  // "2-3 分鐘" and "30 秒到 1 分鐘" are one length with two ends.
  const joined: Mention[] = []
  for (const m of found) {
    const last = joined.at(-1)
    if (last && /^\s*(?:-|~|–|—|〜|到|至|或|to|or)\s*$/.test(text.slice(last.end, m.at)) && last.low <= m.high) {
      joined[joined.length - 1] = { ...last, end: m.end, high: m.high }
      continue
    }
    const from = text.slice(last?.end ?? 0, m.at).match(new RegExp(`(${N_ZH}|${N_EN})\\s*(?:-|~|–|—|〜|到|至|或|to|or)\\s*$`))
    const unit = /秒|sec|\ds$/.test(text.slice(m.at, m.end)) && !/分|min/.test(text.slice(m.at, m.end)) ? 1 : 60
    const low = from ? number(from[1]) * unit : Number.NaN
    joined.push(from && low > 0 && low < m.high ? { ...m, at: m.at - from[0].length, low } : m)
  }
  return joined.filter((m) => m.low === m.low)
}

/** The clause with everything taken out that only says settings: nothing left means it stands on its own. */
function rest(text: string): string {
  let left = text
  for (const m of lengthsIn(text).reverse()) left = `${left.slice(0, m.at)} ${left.slice(m.end)}`
  return left
    .replace(new RegExp(`${LIMIT_UNDER}|${LIMIT_OVER}`, 'g'), ' ')
    .replace(new RegExp(FILM, 'g'), ' ')
    .replace(/\d+\s*[:比×]\s*\d+/g, ' ')
    .replace(/不要字幕|無字幕|不要配樂|無配樂|有字幕|直式|直版|直向|豎屏|豎版|橫式|橫版|橫屏|橫向|正方形|方形/g, ' ')
    .replace(/左右|上下|以內|之內|以下|以上|就好|就行|就可以|即可|大約|大概|差不多|總共|請|麻煩|幫我|我想要|我要|想要|剪輯|剪|做|一?[支部個條則]|要|約|長|的|內|版|共|了/g, ' ')
    .replace(/\b(?:please|make|it|a|an|the|in|for|vertical|portrait|landscape|horizontal|square|format|version|long|about|around|roughly|or so|max|with|cut|edit|i want|i'd like|that's|ig|instagram|youtube|yt)\b/g, ' ')
    .replace(/[\s\-~:=/.]/g, '')
}

/** Right after a length that is a moment, a wait, or the length of something else. */
const MOMENT = /^\s*(?:長|左右|上下)?\s*(?:後|之後|以後|前|之前|時|的時候|處|的地方|那裡|那邊|開始|起|才|太|不夠|一次|一個|換|切|就(?!好|可|行|夠)|內(?!\s*$|的|完)|\b(?:in|into|later|before|after|ago|mark|each|per|at the (?:start|beginning|end|top)|from|out of|off|apart|too long|is too|was too)\b)/
/** "這支 10 分鐘的影片", "把 10 分鐘的影片…", "the 10-minute video": a film there already is. */
const GIVEN = /(?:把|將|這一?[支部個]|那一?[支部個]|有|看了?|上傳了?|拍了|錄了|從|跟|像|參考|\b(?:the|this|that|my|our|from|of an?|like an?|have an?|watched an?|recorded)\b)\s*$/

function oneLength(clause: Clause, m: Mention, original: string): LengthReading | null {
  const left = clause.text.slice(0, m.at), right = clause.text.slice(m.end)
  if (PART.test(left) || MOMENT.test(right)) return null
  if (new RegExp(`(?:不要|別|不是|不想|\\b(?:not|don't|do not|never)\\b)\\s*(?:剪|做|\\b(?:make|cut)\\b)?(?:成|到|\\s|it|this|a|to|is)*$`).test(left) && !new RegExp(`${LIMIT_UNDER}\\s*$`).test(left)) return null
  const into = INTO.test(left), alone = rest(clause.text) === ''
  // What the words after it are about: "10 分鐘的旅遊精華" is a film, "10 分鐘的訪談素材" is not.
  const phrase = right.match(/^[\s-]*(?:長|左右|long)?\s*(?:的|\bof\b)?\s*(.{0,28})/)![1]
  const film = phrase.search(new RegExp(FILM)), material = phrase.search(MATERIAL), part = phrase.search(PART)
  const reach = /^[\x20-\x7e]*$/.test(phrase) ? 28 : 14
  const names = film >= 0 && film <= reach && !GIVEN.test(left)
    && !/^.*?(?:剪成|剪到|縮|變成|裡|之中|\b(?:down|into|to)\b)/.test(phrase.slice(film))
    && (material < 0 || material < film) && (part < 0 || part > film) && !/[要會有]/.test(phrase.slice(0, film))
  if (!names && !into && !alone && ((material >= 0 && material < 8) || (part >= 0 && part < 8))) return null
  if (into && /^[\s-]*的?\s*(?:開頭|片頭|片尾|結尾|開場|素材|毛片|片段|鏡頭|\b(?:intro|outro|opening|clips?|shots?)\b)/.test(right)) return null
  const says = SAYS_LENGTH.test(left)
  const decade = /^[5-9]0s$/.test(clause.text.slice(m.at, m.end))
  if (m.loose && !says && !(names && !decade) && !(KEEP.test(left) || (into && /\bto\s*$/.test(left)))) return null
  const whole = WHOLE.test(left)
  if (!names && (into ? INGREDIENT.test(left) : MATERIAL.test(left))) return null
  if (!(names || into || says || alone || whole || MAKE.test(left) || KEEP.test(left))) return null
  // "開頭先放精華，控制在 15 秒": still about the opening.
  if (!names && !says && !whole && (PART.test(clause.before) || (!into && /鏡頭|畫面|\bshots?\b|\bclips?\b/.test(clause.before)))) return null
  if (says && /素材|毛片|原片|\bfootage\b/.test(left)) return null

  const under = left.match(new RegExp(`${LIMIT_UNDER}(?:${ABOUT})$`)), over = under ? null : left.match(new RegExp(`${LIMIT_OVER}(?:${ABOUT})$`))
  const tail = right.match(/^\s*(以內|之內|內|以下|以上|左右|上下|or less|or under|max\b|tops\b|or more|or so)/)
  const upper = Boolean(under) || /^(?:以內|之內|內|以下|or less|or under|max|tops)$/.test(tail?.[1] ?? '')
  const lower = Boolean(over) || /^(?:以上|or more)$/.test(tail?.[1] ?? '')
  const about = /(?:約|大概|差不多|\b(?:about|around|roughly|approximately)\b)\s*(?:\ba\b|\ban\b)?\s*$/.test(left) || /^(?:左右|上下|or so)$/.test(tail?.[1] ?? '')
  const from = clause.at + m.at - (under ?? over ? (under ?? over)![0].length : 0)
  const words = original.slice(from, clause.at + m.end + (tail && !about ? tail[0].length : 0)).trim()
  if (m.high < SHORTEST) return null
  if (upper) return { words, fill: null, low: SHORTEST, high: m.high }
  if (lower) return { words, fill: null, low: m.low, high: Math.max(LONGEST, m.low) }
  if (m.low > LONGEST) return { words, fill: LONGEST, low: LONGEST, high: LONGEST, capped: true }
  const middle = m.low === m.high ? m.low : (m.low + m.high) / 2 >= 60 ? Math.round((m.low + m.high) / 60) * 30 : Math.round((m.low + m.high) / 10) * 5
  const fill = Math.min(LONGEST, Math.max(SHORTEST, Math.round(middle)))
  return about ? { words, fill, low: Math.round(m.low * .9), high: Math.round(m.high * 1.1) } : { words, fill, low: Math.max(SHORTEST, m.low), high: m.high }
}

function readLength(found: Clause[], original: string): LengthReading | undefined {
  const all = found.flatMap((clause) => lengthsIn(clause.text).map((m) => oneLength(clause, m, original))).filter((r) => r !== null)
  const exact = all.filter((r) => r.fill !== null)
  const first = exact[0] ?? all[0]
  if (!first) return undefined
  // Two films, or two minds: not for Clipen to pick between.
  if (exact.some((r) => r.fill !== first.fill)) return undefined
  if (all.some((r) => r.fill === null && first.fill !== null && (first.fill < r.low || first.fill > r.high))) return undefined
  if (first.fill === null) {
    const low = Math.max(...all.map((r) => r.low)), high = Math.min(...all.map((r) => r.high))
    return low <= high ? { ...first, words: all.map((r) => r.words).join(original.match(/[㐀-鿿]/) ? '、' : ', '), low, high } : undefined
  }
  return first
}

// ---- Shape.

const RATIO: Record<string, AspectRatio> = { '9:16': '9:16', '16:9': '16:9', '1:1': '1:1', '4:5': '4:5' }
const FITS: Record<AspectRatio, AspectRatio[]> = { '9:16': ['9:16', '4:5'], '16:9': ['16:9'], '1:1': ['1:1'], '4:5': ['4:5'] }
const SHAPE_WORDS: Array<[RegExp, AspectRatio]> = [
  [/直式|直版|直向|豎屏|豎版|豎式|直的|\b(?:vertical(?:ly)?|portrait)\b/g, '9:16'],
  [/橫式|橫版|橫屏|橫向|橫的|\b(?:landscape|horizontal(?:ly)?)\b/g, '16:9'],
  [/正方形|方形|\bsquare\b/g, '1:1'],
]
/** "直式照片", "vertical shots", "橫向移動": a word for a shape that is not the film's. */
const OTHER_SHAPED = /^\s*(?:的)?\s*(?:素材|毛片|原片|照片|相片|圖|鏡頭|片段|字|標題|排|移動|運鏡|滑|平移|推|拍|錄|分割|黑邊|招牌|轉場|線|條|\b(?:shots?|clips?|footage|photos?|pictures?|pans?|text|titles?|lines?|wipes?|movement|moves?|slides?|bars?|split|scenery|views?)\b)/
const USE = /(?:用|要|想要|採用|選|改|換|出|發|比例|畫面|構圖|格式|版面|尺寸|\b(?:in|as|be|is|go|keep it|make it|format|orientation|ratio|aspect ratio)\b)\s*(?:成|用|要|是|為|:|=|\s|\b(?:a|the|of|should|be|is|in)\b)*$/
const NOT = /(?:不要|不是|不用|不想|別|不|\b(?:not|no|don't|isn't|never|instead of|rather than)\b)\s*(?:用|要|做|剪|剪成|做成|a|in|use|make it)?\s*$/

function shapesOf(clause: Clause, original: string): Array<ShapeReading & { rank: number }> {
  const found: Array<ShapeReading & { rank: number }> = []
  const alone = rest(clause.text) === ''
  const add = (at: number, end: number, shape: AspectRatio, rank: number, fits = FITS[shape]) => found.push({ words: original.slice(clause.at + at, clause.at + end).trim(), fill: shape, fits, rank })
  const speaksOfFilm = (at: number, end: number) => {
    const left = clause.text.slice(0, at), right = clause.text.slice(end)
    if (NOT.test(left) || OTHER_SHAPED.test(right)) return false
    const into = INTO.test(left)
    if (!into && (PART.test(left) || MATERIAL.test(left.replace(/畫面(?=\s*(?:比例|用|要|是|為|:|\s*$))/g, '')) || /有些|部分|有的|\bsome\b/.test(left))) return false
    if (PART.test(clause.before) && !into && !alone && !WHOLE.test(left)) return false
    const named = right.match(new RegExp(`^[\\s-]*(?:的)?\\s*(.{0,24}?)(?:${FILM}|版|格式|比例|\\b(?:format|version|cut|edit|orientation|mode|aspect ratio|frame)\\b)`))
    if (named && !MATERIAL.test(named[1]) && !GIVEN.test(left)) return true
    const ends = /^\s*(?:的)?\s*(?:畫面|構圖|呈現|就好|即可|\bfor\b.*|\bplease\b)?\s*$/.test(right) || rest(right) === ''
    return ends && (alone || into || USE.test(left) || MAKE.test(left) || WHOLE.test(left))
  }
  for (const m of clause.text.matchAll(/(?<![\d:.])(\d{1,2})\s*(:|比|×|x)\s*(\d{1,2})(?![\d:])/g)) {
    const shape = RATIO[`${Number(m[1])}:${Number(m[3])}`]
    if (!shape || (m[2] === ':' && /^0/.test(m[3]))) continue
    const left = clause.text.slice(0, m.index), right = clause.text.slice(m.index + m[0].length)
    if (NOT.test(left) || OTHER_SHAPED.test(right)) continue
    if (/(?:早上|上午|下午|晚上|中午|凌晨|清晨|\b(?:at|from|until|since)\b)\s*$/.test(left) || /^\s*(?:am|pm|a\.m|p\.m|出發|抵達|到達|集合|的(?:火車|飛機|高鐵|班))/.test(right)) continue
    const told = /比例|畫面|直式|橫式|方形|尺寸|格式|貼文|\b(?:ratio|format|aspect|vertical|portrait|landscape|square|ig|instagram)\b/.test(clause.text)
    // 9:16 and 16:9 mean little else; a score or a map scale can be 1:1.
    const sure = shape === '9:16' || shape === '16:9'
    if ((!INTO.test(left) && (PART.test(left) || /素材|毛片|原片|\bfootage\b/.test(left))) || !(sure || told || speaksOfFilm(m.index, m.index + m[0].length))) continue
    add(m.index, m.index + m[0].length, shape, 3, [shape])
  }
  for (const [pattern, shape] of SHAPE_WORDS) for (const m of clause.text.matchAll(pattern)) {
    if (speaksOfFilm(m.index, m.index + m[0].length)) add(m.index, m.index + m[0].length, shape, 2)
  }
  // Where it is posted says the shape too: Reels, Shorts and TikTok are vertical.
  for (const m of clause.text.matchAll(/(?:\b(?:ig|instagram|youtube|yt|fb)\b\s*(?:的)?\s*)?(?:\breels?\b|\bshorts\b|\btiktoks?\b|抖音|限時動態|限動)/g)) {
    const left = clause.text.slice(0, m.index), right = clause.text.slice(m.index + m[0].length)
    if (NOT.test(left) || /像|參考|類似|風|\b(?:like|style)\b/.test(clause.text) || PART.test(left) || /^\s*(?:感|那種|上|裡|的?(?:素材|畫面|剪法|節奏)|\b(?:pace|energy|vibe)\b)/.test(right)) continue
    const lengths = lengthsIn(left)
    const afterLength = lengths.length > 0 && /^[\s-]*(?:的|直式|vertical)?\s*$/.test(left.slice(lengths.at(-1)!.end))
    if (alone || afterLength || INTO.test(left) || MAKE.test(left) || /(?:發|放|上傳|貼|給|用在|適合|\b(?:for|on|to|post(?:ed)?)\b)\s*(?:到|在|布到|佈到|上|去|\bmy\b|\s)*$/.test(left)) add(m.index, m.index + m[0].length, '9:16', 1)
  }
  return found
}

function readShape(found: Clause[], text: string, original: string): ShapeReading | undefined {
  let all = found.flatMap((clause) => shapesOf(clause, original))
  // Posted on YouTube as well as in Reels: two shapes.
  if (/(?:youtube|\byt\b)(?!\s*(?:的)?\s*shorts)/.test(text)) all = all.filter((r) => r.rank > 1)
  const said = all.some((r) => r.rank > 1) ? all.filter((r) => r.rank > 1) : all
  const best = said.reduce<(typeof said)[number] | undefined>((a, b) => !a || b.rank > a.rank ? b : a, undefined)
  if (!best) return undefined
  // "直式 4:5" is one shape said twice; "直式和橫式" is two.
  if (said.some((r) => r.rank === best.rank ? r.fill !== best.fill : !r.fits.includes(best.fill))) return undefined
  return { words: best.words, fill: best.fill, fits: best.fits }
}

// ---- Captions and music: wanted, not wanted, or not said.

const CAPTION = /字幕|字卡|文字|(?<!數|文)字(?!幕|卡|體)|\b(?:captions?|subtitles?|subs|on-screen text|text)\b/
const MUSIC = /背景音樂|背景樂|配樂|音樂|歌曲|歌|bgm|\b(?:background music|music|soundtrack|songs?)\b/
const LIST = `${THINGS}(?:(?:和|跟|與|及|或|/|以及|還有)(?:任何)?${THINGS})*`
const THING_EN = "(?:captions?|subtitles?|subs|on-screen text|text|titles?|background music|music|soundtrack|songs?|voice-?over|narration|sound effects|effects|transitions?|graphics|stickers?|animations?)"
const LIST_EN = `(?:any |the |some )?${THING_EN}(?:\\s*(?:/|,|\\band\\b|\\bor\\b|\\bnor\\b)\\s*(?:no |any |the )?${THING_EN})*`
const POLITE = '(?:請|麻煩|也|都|另外|還有|整支片?|全片|影片|成片|我|想|幫我|記得|最好|直接|就|全程|畫面[上裡]?|裡面?|完全)*'
const REFUSES = `(?:不要|不用|不需要|無|沒有)(?:加|放|上|有|任何)*${THINGS}`
const DONE = '(?:了|喔|哦|啦|唷|就好|即可|就可以|謝謝|的)?'
const LANGUAGE = '(?:清楚|大一點|小小|簡單|繁體中文|繁中|繁體|簡體|中英文?|中日|中文|英文|日文|韓文|雙語|對照|的)*'
const NO = [
  new RegExp(`^${POLITE}(?:不要|不用|不需要|不想要|不必|不加|不放|不上|不配|別|無|沒有|免|拿掉|去掉|關掉|不)(?:再)?(?:加上|加入|加|放上|放|上|有|出現|使用|用|配)?(?:任何|什麼)?(?:的)?(${LIST})${DONE}$`),
  new RegExp(`^${POLITE}(${LIST})(?:都|全部|通通)?(?:不要|不用|不需要|免了?|拿掉|關掉|去掉|省略)(?:加|放|上|有)?${DONE}$`),
  new RegExp(`(?:沒有|無|不帶|不含|不要有?)(${LIST})(?:的.{0,14})?(?:${FILM}|版)`),
  new RegExp(`(?:^|\\b(?:with|has|have|and|,)\\s+|\\s)(?:no|without|don't (?:add|use|include|want|put)|do not (?:add|use|include|want|put)|skip|remove|leave out|turn off|no need for)\\s+(${LIST_EN})(?:\\s+(?:please|at all|anywhere|in it|on it|on (?:the )?screen|overlays?))*$`),
  new RegExp(`^(${LIST_EN})(?::| is|)\\s*(?:off|none|not needed)$`),
]
const YES = [
  new RegExp(`^${POLITE}(?:要有|要加上?|要放|要上|要|加上|加入|加|放上|放|上|配上|配|附上|附|需要|有|搭配)(?:${LANGUAGE})(${LIST})${DONE}$`),
  new RegExp(`^${POLITE}(${LIST})(?:都)?(?:要有?|要加|要上)${LANGUAGE}${DONE}$`),
  new RegExp(`(?:^|\\s)(?:add|with|include|put|use|needs?|i want|must have)\\s+(?:(?:some|the|clear|big|small|simple|burned-in|bilingual|english|chinese|traditional|japanese)\\s+)*(${LIST_EN})(?:\\s+(?:please|too|as well))*$`),
]
const WANTS_MUSIC = [new RegExp(`^${POLITE}(?:要有|要|加上|加|放|配上|配|需要|有|搭配?)[^不別沒無]{0,8}(背景音樂|配樂|音樂|bgm)${DONE}$`), /(?:^|\s)(?:add|with|include|use|put)\s+(?:[a-z-]+\s+){0,3}(music|soundtrack)$/]
const ONLY_NATURAL = [/^(?:請|麻煩|我|想|就)*(?:只|純|單純)(?:要|留|保留|用|有|放|需要)*(?:現場|環境|原始|真實|原)(?:的)?(?:聲音|收音|音|聲)(?:就好|即可)?$/, /^(?:keep )?(?:only|just)(?: use| keep)? (?:the )?(?:natural|original|ambient|camera|live) (?:sound|audio)(?: only)?$/]
/** The clause beside it says when or where, so it is not about the whole film. */
const SOMETIMES = /時候|時$|的時$|如果|的話|部分|有人|除了|除非|只有|直到|\b(?:when|while|during|if|unless|except|until|where|only)\b/

function readSwitch(found: Clause[], original: string, what: RegExp, more: RegExp[]): SwitchReading | undefined {
  const said: SwitchReading[] = []
  for (const clause of found) {
    if (PART.test(clause.text) || PART.test(clause.before) || SOMETIMES.test(clause.before) || SOMETIMES.test(clause.text.replace(/\bonly\b/, '')) || /除了|除非|只有|\b(?:except|unless|only (?:for|in|at|when))\b/.test(clause.after)) continue
    if (/素材|毛片|原片|\bfootage\b/.test(clause.text)) continue
    // With spaces for commas ("直式 不要字幕 10 分鐘") each piece speaks for itself.
    const chinese = /[㐀-鿿]/.test(clause.text)
    const pieces: Array<[string, number]> = chinese
      ? [[clause.text.replace(/\s/g, ''), -1], ...[...clause.text.matchAll(/\S+/g)].map((m): [string, number] => [m[0], m.index])]
      : [[clause.text, 0]]
    for (const [piece, at] of pieces) {
      const words = at < 0 ? original.slice(clause.at, clause.at + clause.text.length) : original.slice(clause.at + at, clause.at + at + piece.length)
      const lone = piece.replace(/^(?:直式|橫式|直版|橫版|方形)/, '')
      const no = NO.map((p) => lone.match(p)).find(Boolean)
      const yes = no ? undefined : [...YES, ...more].map((p) => lone.match(p)).find(Boolean)
      const natural = what === MUSIC && ONLY_NATURAL.some((p) => p.test(piece))
      const hit = no ?? yes
      if (natural || (hit && what.test(hit[1]))) { said.push({ words: tidy(words, hit?.[0]), wanted: !natural && !no }); break }
    }
  }
  return said.length && said.every((s) => s.wanted === said[0].wanted) ? said[0] : undefined
}

/** The clause itself when it is short, else the part of it that says so. */
function tidy(words: string, part?: string): string {
  const whole = words.trim()
  if (whole.length <= 24 || !part) return whole.slice(0, 80)
  const at = plain(whole).indexOf(part.trim())
  return (at < 0 ? whole : whole.slice(at, at + part.trim().length)).slice(0, 80)
}

/**
 * What a request says of the settings. `given` are words Clipen put in the field itself (a template's own
 * request); what they say is not something the person asked for.
 */
export function readRequest(request: string, given: string[] = []): RequestReading {
  let original = request
  for (const text of given) if (text.trim()) original = original.split(text.trim()).join('。')
  const text = plain(original)
  // A character that grew or shrank would move every place after it; then nothing is read.
  if (text.length !== original.length || !text.trim()) return {}
  const found = clauses(text)
  const length = readLength(found, original), shape = readShape(found, text, original)
  const captions = readSwitch(found, original, CAPTION, []), music = readSwitch(found, original, MUSIC, WANTS_MUSIC)
  return { ...(length && { length }), ...(shape && { shape }), ...(captions && { captions }), ...(music && { music }) }
}
