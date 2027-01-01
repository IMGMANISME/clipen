// Sets the relay up in your own Cloudflare account: sh start.sh, and again whenever something here has changed or it stopped.
// It has Cloudflare sign you in in the browser, makes the database in the European Union (which cannot be changed later) and
// looks that it is there, puts the program in place and tries it once. A second time makes no second database and no other
// way in, unless the one there is was made to be part of an address. Nothing in Clipen is changed: Clipen sends nothing until its own address is filled in.
//
//   sh start.sh login      signs in anew, for another account
//   sh start.sh new-door   makes another way in, when the file with the first is lost; the website then needs the new one
import { spawn, spawnSync } from 'node:child_process'
import { randomBytes, randomUUID } from 'node:crypto'
import { existsSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { createInterface } from 'node:readline/promises'
import { fileURLToPath } from 'node:url'
import { stripVTControlCharacters as bare } from 'node:util'
import { command, env, first } from './tool.mjs'

const here = fileURLToPath(new URL('.', import.meta.url))
const file = process.env.CLIPEN_RELAY_CONFIG ?? join(here, 'wrangler.json')
const own = join(dirname(file), 'PRIVATE-do-not-share.txt')
const config = JSON.parse(readFileSync(file, 'utf8'))
const [database] = config.d1_databases, name = database.database_name
const asked = process.argv[2]
const save = () => writeFileSync(file, `${JSON.stringify(config, null, 2)}\n`)
const AGAIN = '再貼一次同一行，做好的會留著，會接著做。'

// The way in that only the website knows (src/index.js). It is in one file on this computer and is never said here.
// One that stands behind an address is from before it went in a header, and may be in the website's logs: another is made.
const [, before, had] = (existsSync(own) ? readFileSync(own, 'utf8') : '').match(/^內容：(.*?)([0-9a-f]{32})\s*$/m) ?? []
let door = before ? undefined : had
const anew = asked === 'new-door' || Boolean(before)
const plain = (text) => [door, had].filter(Boolean).reduce((said, one) => said.replaceAll(one, '•••'), text)
function keep() {
  const next = `${own}.new`
  writeFileSync(next, `這個檔只給你自己。不要貼到對話，也不要傳給別人。\n下一步要放進官網 Vercel 的環境變數，到時照步驟做：\n\n名稱：CLIPEN_USAGE\n內容：${door}\n`, { mode: 0o600 })
  renameSync(next, own)
}

function stop(...lines) {
  console.error(`\n停住了。${plain(lines.join('\n'))}`)
  process.exit(1)
}

// What Cloudflare's tool says when it stops, and what to do about it.
const KNOWN = [
  [/email_verification_required|verify your account's email/i, `Cloudflare 還沒確認你的信箱。去信箱找 Cloudflare 的確認信，點裡面的按鈕。沒收到就登入 https://dash.cloudflare.com 請它重寄。好了以後${AGAIN}`],
  [/workers\.dev subdomain/i, `你的 Cloudflare 帳號還沒有自己的網址名稱。登入 https://dash.cloudflare.com ，點左邊的 Workers & Pages，它會請你取一個名稱，取好後${AGAIN}`],
  [/Timed out waiting for authorization/i, `登入頁兩分鐘內沒有按允許，它就關了。${AGAIN}`],
  [/Consent denied|access_denied/i, `登入頁按了不允許。要按允許（Allow 或 Authorize）才能放進你的帳號。${AGAIN}`],
  [/port is already in use|EADDRINUSE/i, `上一次的登入還開著。把其他終端機視窗關掉，${AGAIN}`],
  [/requires at least Node/i, 'Node 太舊，Cloudflare 的工具要 22.19 以上。請用步驟裡的那一行執行，它會自己處理。'],
  [/ENOSPC/i, `電腦的空間滿了。清出一些空間，${AGAIN}`],
  [/EACCES|EPERM/i, '電腦不讓它寫檔案。把下面幾行貼給我，我看是哪個資料夾。', true],
  [/ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENETUNREACH|EHOSTUNREACH|fetch failed|network (issue|error|connectivity)|connectivity issue/i, `連不上網路。看 Wi-Fi 有沒有通，有開 VPN 就先關掉，${AGAIN}`],
  [/maximum number of D1/i, '你的 Cloudflare 帳號裡的資料庫已經到上限。跟我說，先不要刪任何東西。'],
]
const SIGNED_OUT = /not logged in|not authenticated|did not login|in a non-interactive environment, it's necessary|authentication error|\[code: (10000|9109|9106)\]|failed to (fetch|refresh) auth token/i

const last = (text) => text.split('\n').map((line) => line.trimEnd()).filter((line) => line.trim()).slice(-15).join('\n')
function explain(doing, said) {
  const [, words, lines] = KNOWN.find(([sign]) => sign.test(said)) ?? [null, `「${doing}」沒做成，我認不出原因。過幾分鐘再試一次；還是一樣，就把下面幾行貼給我。`, true]
  if (lines) stop(words, '', last(said))
  stop(words)
}

/** Runs the tool without a word of its own on the screen; `heard` gets what it says as it comes. */
function run(args, heard) {
  return new Promise((done) => {
    const child = spawn(command, [...first, ...args, ...(process.env.CLIPEN_RELAY_CONFIG ? ['--config', file] : [])], { cwd: here, env, stdio: ['ignore', 'pipe', 'pipe'] })
    let out = '', said = ''
    child.stdout.on('data', (part) => { out += part; said += part; heard?.(bare(said)) })
    child.stderr.on('data', (part) => { said += part; heard?.(bare(said)) })
    child.on('error', (error) => done({ good: false, out, said: `${said}\n${error.message}` }))
    child.on('close', (status) => done({ good: status === 0, out: bare(out), said: bare(said) }))
  })
}

// Only what this needs, not all that the tool would ask for (which has billing and mail in it).
const NEEDS = ['account:read', 'user:read', 'workers:write', 'workers_scripts:write', 'd1:write']
let signedIn = false
async function login() {
  signedIn = true
  console.log('\n瀏覽器會打開 Cloudflare。登入後按允許（Allow 或 Authorize），兩分鐘內要按好。')
  let shown = false
  const { good, said } = await run(['login', '--scopes', ...NEEDS], (text) => {
    const link = text.match(/https:\/\/dash\.cloudflare\.com\/oauth2\/\S+(?=\s)/)?.[0]
    if (!link || shown) return
    shown = true
    console.log(`沒有自己打開的話，把這個網址貼到瀏覽器：\n${link}\n`)
  })
  if (!good) explain('登入 Cloudflare', said)
}

async function wrangler(doing, args, { may } = {}) {
  let done = await run(args)
  if (!done.good && SIGNED_OUT.test(done.said) && !signedIn) {
    await login()
    done = await run(args)
  }
  if (!done.good && !may?.test(done.said)) explain(doing, done.said)
  return done
}
const read = (doing, { out, said }, from) => {
  try {
    return JSON.parse(out.slice(out.search(from)))
  } catch {
    return explain(doing, said)
  }
}

const [major, minor] = process.versions.node.split('.').map(Number)
if (major < 22 || (major === 22 && minor < 19)) stop(`這裡的 Node 是 ${process.versions.node}，Cloudflare 的工具要 22.19 以上。請用步驟裡的那一行執行，它會自己處理，不用升級你的 Node。`)
if (asked && !['login', 'new-door'].includes(asked)) stop(`不認得「${asked}」。`)

console.log('1/5 準備 Cloudflare 的工具，第一次要一兩分鐘。')
await wrangler('準備 Cloudflare 的工具', ['--version'])

console.log('2/5 登入 Cloudflare。')
if (asked === 'login') {
  delete config.account_id
  await login()
}
const who = async () => {
  const done = await run(['whoami', '--json'])
  if (!done.good && !/"loggedIn":\s*false/.test(done.out) && !SIGNED_OUT.test(done.said)) explain('看登入的是誰', done.said)
  return done.good ? read('看登入的是誰', done, /^\{/m) : null
}
const enough = (me) => me && !(Array.isArray(me.tokenPermissions) && ['workers_scripts:write', 'd1:write'].some((one) => !me.tokenPermissions.includes(one)))
let me = await who()
if (!enough(me) && !signedIn) {
  await login()
  me = await who()
}
if (!enough(me)) stop(`登入了，但 Cloudflare 沒有給需要的權限。${AGAIN}`)
const accounts = me.accounts ?? []
if (!accounts.length) stop(`登入了，但看不到你的帳號。到 https://dash.cloudflare.com 登入一次，看信箱是不是確認過，${AGAIN}`)
let account = accounts.find((one) => one.id === config.account_id) ?? (accounts.length === 1 ? accounts[0] : undefined)
if (!account) {
  console.log(`\n這個登入有 ${accounts.length} 個帳號：\n${accounts.map((one, n) => `  ${n + 1}. ${one.name}`).join('\n')}`)
  if (!process.stdin.isTTY && !process.env.CLIPEN_ANSWERS) stop('要選一個帳號，請在終端機裡執行。')
  const ask = createInterface({ input: process.stdin, output: process.stdout })
  const answer = await ask.question('要放在哪一個？打數字，按 Enter：')
  ask.close()
  account = /^\s*\d+\s*$/.test(answer) ? accounts[Number(answer) - 1] : undefined
  if (!account) stop(`沒有這個數字。${AGAIN}`)
}
config.account_id = account.id
save()
console.log(`    用的帳號：${account.name}。不對的話，按 Control 和 C 停下來，改貼：sh ~/clipen-usage/start.sh login`)

console.log('3/5 在歐盟建資料庫。')
// Asked for by name first, so that a second time makes no second database.
const find = async () => read('找資料庫', await wrangler('找資料庫', ['d1', 'list', '--json']), /^\[/m).filter((one) => one.name === name)
let found = await find()
if (!found.length) {
  await wrangler('建資料庫', ['d1', 'create', name, '--jurisdiction', 'eu'])
  found = await find()
}
if (!found.length) stop(`資料庫沒有建成。過幾分鐘${AGAIN}`)
if (found.length > 1) stop('你的帳號裡有兩個同名的資料庫。跟我說，先不要刪任何東西。')
database.database_id = found[0].uuid
save()
// Where it is cannot be changed afterwards, so it is looked at and not taken for granted.
const where = found[0].jurisdiction ?? read('看資料庫在哪裡', await wrangler('看資料庫在哪裡', ['d1', 'info', name, '--json']), /^\{/m).jurisdiction
if (where !== 'eu') stop(where === undefined || where === null ? '資料庫在，但 Cloudflare 沒有說它只放在歐盟，所以先不往下做。跟我說，先不要刪任何東西。' : `帳號裡已經有一個叫 ${name} 的資料庫，但不在歐盟（${where}）。跟我說，先不要刪任何東西。`)
console.log('    查過了，在歐盟。')
await wrangler('在資料庫裡放好表格', ['d1', 'execute', name, '--remote', '--yes', '--file', 'schema.sql'])

console.log('4/5 把轉送程式放上去。')
if (!door && !anew) {
  const there = await wrangler('看以前有沒有放過', ['secret', 'list', '--name', config.name, '--format', 'json'], { may: /\[code: 10007\]|not found|does not exist/i })
  if (there.good && read('看以前有沒有放過', there, /^\[/m).some((one) => one.name === 'DOOR')) {
    stop(`以前放過了，但這台電腦上存通關字的檔不見了：\n${own}\n找得回來就放回去，${AGAIN}\n真的找不到，跟我說，要換一個新的，官網也要跟著改。`)
  }
}
if (!door || anew) {
  door = randomBytes(16).toString('hex')
  keep()
}
// Handed over in a file that is gone at once, as a secret: Cloudflare then shows it to nobody, and its tool does not print it.
const folder = mkdtempSync(join(dirname(file), '.handing-over-'))
process.on('exit', () => rmSync(folder, { recursive: true, force: true }))
for (const [signal, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]]) process.on(signal, () => process.exit(code))
writeFileSync(join(folder, 'secrets.json'), JSON.stringify({ DOOR: door }), { mode: 0o600 })
const { said } = await wrangler('把轉送程式放上去', ['deploy', '--secrets-file', join(folder, 'secrets.json')])
rmSync(folder, { recursive: true, force: true })
const address = said.match(/https:\/\/[\w.-]+\.workers\.dev/)?.[0]
if (!address) stop('程式放上去了，但沒看到它的網址。把下面幾行貼給我。', '', last(said))

console.log('5/5 試一次，新的網址要等一下，最多兩分鐘。')
// One record there and gone again, said to come from Clipen as Clipen's own are.
const install = randomBytes(16).toString('hex'), record = { schema: 1, id: randomUUID(), seq: 1, kind: 'opened', day: new Date().toISOString().slice(0, 10), clipen: '0.0.0' }
const post = (what, body) => fetch(`${address}/${what}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'User-Agent': 'Clipen', 'x-clipen-usage': door }, body: JSON.stringify({ install, ...body }), signal: AbortSignal.timeout(15_000) }).then((answer) => (answer.ok ? answer.json() : null)).catch(() => null)
let works = false
for (let n = 0; n < 12 && !works; n++) {
  if (n) await new Promise((next) => setTimeout(next, Number(process.env.CLIPEN_WAIT ?? 10_000)))
  works = (await post('records', { schema: 1, dropped: 0, records: [record] }))?.received?.[0] === record.id
}
if (!works) stop(`程式放上去了，但還連不到。過五分鐘${AGAIN}`)
if ((await post('forget', {})) === null) stop(`收得到，但試的那一筆還沒刪掉。過五分鐘${AGAIN}`)
// On the clipboard, so that nobody has to open the file.
const copy = process.env.CLIPEN_COPY ?? (process.platform === 'darwin' ? 'pbcopy' : '')
const copied = copy && spawnSync(copy, { input: door, stdio: ['pipe', 'ignore', 'ignore'] }).status === 0
console.log(`\n好了，收得到，也刪得掉。\n收件網址：${address}（不是秘密，可以貼給我）\n\n${copied ? '通關字已經複製好了，直接到 Vercel 貼上。不要貼到對話。\n它也存在這個檔：' : '下一步要用的通關字存在這個檔，不要貼到對話：'}\n${own}`)
