// What goes along with a problem report: this app's version and the newest part of its logs, in one file the person can read
// before giving it to anyone. Names of people, folders and files are taken out first; nothing is sent from here.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const PAGE = 'https://github.com/IMGMANISME/clipen/issues/new?template=bug_report.yml'
const TAIL = 200_000
/** Of the one that says what was done to a film: enough for all of the newest. */
const FILMS = 500_000
/** How many of the last times Clipen was started. */
const STARTS = 3
/** Clipen writes the newest film at the top of this one. */
const NEWEST_FIRST = new Set(['film-times.log'])
/** How the log of films begins that has nothing of what is in them (src/clipen/film_times.py). */
const WITHOUT_FILMS = '(what failed and how long it took; nothing of what is in the films)'
/** Clipen quotes the words of a film, or a name somebody gave, in these. Code and its errors use other ones. */
const QUOTED = /「[^」\n]*(?:」|$)|『[^』\n]*(?:』|$)|“[^”\n]*(?:”|$)/gm

/** Clipen's own code says where something went wrong and names nobody: that end of a path is kept. */
const OWN = /(?:app\.asar|src[\\/]clipen|site-packages|lib[\\/]python[\d.]+|Lib)[\\/][^"'<>|\r\n]*$/

/** A path as far as the text shows it: up to a quote, a line's end, or what usually follows a path in a message.
 *  Folders may have spaces in their names, so rather too much is taken out than too little. */
const PATHS = /(?:(?<![\w.:/])\/(?=[^\s/])|file:\/\/\/?(?=[^\s/])|(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\(?=[^\s\\]))[^\r\n"'“”「」<>|]*?(?=["'“”「」<>|]|: |, |; |\)|$)/gm

function mask(text, { home = os.homedir(), user = os.userInfo().username, folders = [] } = {}) {
  let masked = text
  const put = (value, name) => { if (value && value.length > 2) masked = masked.replaceAll(value, name) }
  // Longest first, or a folder inside another would leave its end behind. JSON writes each \ twice.
  for (const folder of [...folders].filter(Boolean).sort((a, b) => b.length - a.length)) {
    put(folder.replaceAll('\\', '\\\\'), '<folder>')
    put(folder, '<folder>')
  }
  put(home?.replaceAll('\\', '\\\\'), '<home>')
  put(home, '<home>')
  masked = masked.replace(PATHS, (found) => {
    if (/^\/(?:api|assets|component-fonts)\//.test(found)) return found // An address of Clipen's own server.
    const own = OWN.exec(found)
    if (own) return `<app>/${own[0].replaceAll('\\', '/')}`
    const ending = /(\.[A-Za-z0-9]{1,8})$/.exec(found)
    return `<path>${ending ? ending[1] : ''}`
  })
  masked = masked
    .replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, '<email>')
    .replace(/\b(?:sk|sess|key|ghp|gho|xox[a-z])-?[\w-]{16,}/g, '<key>')
    .replace(/(?<=(?:token|secret|password|authorization|code|state)["'\s:=]{1,4})[\w./+=-]{12,}/gi, '<secret>')
    .replace(/https?:\/\/(?!localhost|127\.0\.0\.1)[^\s"'<>]+/g, (url) => { try { return `https://${new URL(url).host}/…` } catch { return '<link>' } })
  if (user && user.length > 2) masked = masked.replaceAll(user, '<user>')
  return masked
}

/** The newest part of a log: its end, or its beginning for one that has the newest at the top. Whole lines only. */
function newest(file, first = false) {
  try {
    const { size } = fs.statSync(file), most = first ? FILMS : TAIL
    const handle = fs.openSync(file, 'r')
    try {
      const kept = Buffer.alloc(Math.min(size, most))
      fs.readSync(handle, kept, 0, kept.length, first ? 0 : size - kept.length)
      const text = kept.toString('utf8')
      if (size <= most) return text
      const line = first ? text.lastIndexOf('\n') : text.indexOf('\n')
      if (line < 0) return text
      return first ? text.slice(0, line) : text.slice(line + 1)
    } finally { fs.closeSync(handle) }
  } catch { return '' }
}

/** The last few times Clipen was started; what came before is only counted. */
function lastStarts(text, most = STARTS) {
  const parts = text.split(/^(?=--- \d{4}-\d\d-\d\dT\S+ clipen (?!desktop-status|install))/m)
  const begins = parts.filter((one) => one.startsWith('--- '))
  if (begins.length <= most) return text
  return `(${begins.length - most} earlier starts are left out; they are still in the log on this computer)\n${begins.slice(-most).join('')}`
}

/** Every kind of failure once, with how often it came and when last; the newest kind first. */
function eachOnce(text) {
  const kinds = new Map()
  for (const one of text.split(/^(?=\[\d{4}-\d\d-\d\dT[^\]]+\] )/m)) {
    const said = /^\[([^\]]+)\] ([^]*)$/.exec(one)
    if (!said) continue
    // The same failure in another project, or at another moment, is the same failure.
    const what = said[2].trim(), key = what.replace(/[0-9a-f]{8,}/gi, '#').replace(/\d+(?:\.\d+)?/g, '#')
    const before = kinds.get(key)
    kinds.delete(key)
    kinds.set(key, { what, last: said[1], first: before?.first ?? said[1], times: (before?.times ?? 0) + 1 })
  }
  return [...kinds.values()].reverse().map(({ what, first, last, times }) =>
    `[${last}] ${times > 1 ? `(${times} times since ${first}) ` : ''}${what}`).join('\n\n')
}

/** The newest film whole; of the ones before it only what they took. */
function newestFilm(text) {
  const [first = '', ...others] = text.split(/^(?=film \d{4}-)/m).filter((one) => one.startsWith('film '))
  const short = (one) => one.split('\n').filter((line, n) => n < 2 || /^ {2}(從按開始算|交片時算好|模型：|額度用掉|接著算完|made in one|post-production|songs looked|shown to)|^ {4}(seconds|calls|tokens|language of the captions|captions):|^ {4}(講話字幕|字幕)|in all: tools/.test(line)).map((line) => line.slice(0, 400)).join('\n')
  return { all: [first.trimEnd(), ...others.map(short)].filter(Boolean).join('\n\n'), brief: first ? short(first) : '' }
}

/** What of a log goes into the report. The logs themselves stay as they are. */
const OF = { 'app.log': lastStarts, 'server-errors.log': eachOnce, 'film-times.log': (text) => newestFilm(text).all }

/** Write the file into `downloads` and give its path. `facts`: [name, value] lines for its top. `brief`: for a Clipen that is
 *  out, whose reports end up on a public page; nothing of what is in a film goes in. */
async function writeReport({ downloads, title, facts, logs, folders, brief: outside = false, now = new Date() }) {
  const two = (value) => String(value).padStart(2, '0')
  const stamp = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())} ${two(now.getHours())}${two(now.getMinutes())}`
  const parts = logs.map((file) => {
    const name = path.basename(file), whole = newest(file, NEWEST_FIRST.has(name))
    // One that a test version wrote tells all of its films.
    const text = outside && name === 'film-times.log' && !whole.startsWith(WITHOUT_FILMS) ? '' : whole
    return { name, text: text && (OF[name]?.(text) ?? text), brief: name === 'film-times.log' ? newestFilm(text).brief : '' }
  })
  const brief = parts.map((one) => one.brief).filter(Boolean)
  // What was done to the film is what a report is mostly about: it comes before what the program printed.
  parts.sort((a, b) => Number(NEWEST_FIRST.has(b.name)) - Number(NEWEST_FIRST.has(a.name)))
  const text = [
    ...facts.map(([name, value]) => `${name}: ${value}`), '',
    ...(brief.length ? ['===== the newest film, in short =====', ...brief, ''] : []),
    ...parts.flatMap(({ name, text }) => text ? [`===== ${name} =====`, text, ''] : []),
  ].join('\n')
  const target = path.join(downloads, `${title} ${stamp}.txt`)
  await fs.promises.writeFile(target, mask(outside ? text.replace(QUOTED, (found) => `${found[0]}…${{ '「': '」', '『': '』', '“': '”' }[found[0]]}`) : text, { folders }))
  return target
}

/** Has Clipen write down what its newest film took up to this moment; a film still being made is told as far as it is. */
async function upToDate(log, longest = 6000) {
  const asked = `${log}.now`, began = Date.now()
  try {
    await fs.promises.mkdir(path.dirname(log), { recursive: true })
    await fs.promises.writeFile(asked, '')
    while (fs.existsSync(asked) && Date.now() - began < longest) await new Promise((done) => setTimeout(done, 150))
    await fs.promises.rm(asked, { force: true })
  } catch { /* The report then says what was known before. */ }
}

// `clipen report` of an npm install (src/clipen/problem_report.py): what to write comes in, where it went goes out.
if (require.main === module) {
  let given = ''
  process.stdin.setEncoding('utf8').on('data', (text) => { given += text }).on('end', async () => {
    try {
      const { now, ...asked } = JSON.parse(given)
      if (now) await upToDate(now)
      process.stdout.write(JSON.stringify({ file: await writeReport(asked) }))
    } catch (error) {
      console.error(error.message)
      process.exitCode = 1
    }
  })
}

module.exports = { eachOnce, lastStarts, mask, newestFilm, upToDate, writeReport, PAGE, WITHOUT_FILMS }
