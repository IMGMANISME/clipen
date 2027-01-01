#!/usr/bin/env node
// Clipen 的更新鑰匙。只在發佈 Clipen 的人自己的 Mac 上用，只靠 Node 內建的東西，這一個檔就能跑。
//
//   node update-key.mjs new                做兩把：平常簽名用的，和備用的
//   node update-key.mjs sign <安裝檔> [SHA-256]   替一個 Windows 安裝檔簽名
//   node update-key.mjs restore            平常那把不見或外流：改用備用的，再做一把新的備用
//   node update-key.mjs backup             備用那把不見：另外做一把
//   node scripts/update-key.mjs check [安裝檔]   （發佈的人用）上傳前看簽名對不對；不給檔案就看 GitHub 上最新的那版
//
// 私鑰只會在這台 Mac 的「鑰匙圈」和使用者自己存的地方，不寫進檔案、不印在畫面上。
// The note this signs is read by desktop/app/update-note.cjs.
import { spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import readline from 'node:readline/promises'
import { fileURLToPath } from 'node:url'

const MARK = 'clipen-private-key-'
const PKCS8 = Buffer.from('302e020100300506032b657004220420', 'hex') // What goes before the 32 bytes of an Ed25519 key.
const NOTE = 'Clipen-app-Windows.json'

/** A key as one line of text: MARK and its 32 bytes. */
const make = () => MARK + crypto.generateKeyPairSync('ed25519').privateKey.export({ format: 'jwk' }).d
function read(line) {
  const text = String(line ?? '').trim()
  if (!text.startsWith(MARK) || !/^[A-Za-z0-9_-]{43}$/.test(text.slice(MARK.length))) return null
  return crypto.createPrivateKey({ key: Buffer.concat([PKCS8, Buffer.from(text.slice(MARK.length), 'base64url')]), format: 'der', type: 'pkcs8' })
}
export const publicOf = (line) => crypto.createPublicKey(read(line)).export({ format: 'jwk' }).x

/** The version an installer says it is, from the properties Windows shows of it. */
export function versionOf(file) {
  const handle = fs.openSync(file, 'r')
  const start = Buffer.alloc(Math.min(fs.fstatSync(handle).size, 16 * 1024 * 1024))
  try { fs.readSync(handle, start, 0, start.length, 0) } finally { fs.closeSync(handle) }
  if (start.toString('latin1', 0, 2) !== 'MZ') throw new Error('這不是 Windows 安裝檔。')
  const name = Buffer.from('ProductVersion\0', 'utf16le')
  const found = new Set()
  for (let at = start.indexOf(name); at >= 0; at = start.indexOf(name, at + 1)) {
    const text = start.toString('utf16le', at + name.length, at + name.length + 80).replace(/^\0+/, '')
    found.add(text.slice(0, text.indexOf('\0')).trim())
  }
  if (found.size !== 1) throw new Error('看不出這個安裝檔是哪一版。')
  return [...found][0]
}

const digest = (file) => new Promise((resolve, reject) => {
  const hash = crypto.createHash('sha256')
  fs.createReadStream(file).on('error', reject).on('data', (chunk) => hash.update(chunk)).on('end', () => resolve(hash.digest('hex')))
})

/** The note of an installer, signed: what goes into the release as Clipen-app-Windows.json. */
export function signed({ version, size, sha256 }, line) {
  const note = JSON.stringify({ for: 'Clipen app update', format: 1, system: 'win32-x64', version, size, sha256 })
  return `${JSON.stringify({ note, signature: crypto.sign(null, Buffer.from(note, 'utf8'), read(line)).toString('base64') }, null, 2)}\n`
}

/** The Mac's own keychain and clipboard. Nothing private is ever an argument, which other programs could see. */
const security = (...args) => spawnSync('/usr/bin/security', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] })
export const chain = {
  has: (slot) => security('find-generic-password', '-a', slot, '-s', 'Clipen-update-key').status === 0,
  // -T "": no program may read it without the Mac asking its person first.
  put: (slot, line) => spawnSync('/usr/bin/security', ['-i'], { input: `add-generic-password -a ${slot} -s Clipen-update-key -T "" -w ${line}\n`, stdio: ['pipe', 'ignore', 'ignore'] }),
  get: (slot) => security('find-generic-password', '-a', slot, '-s', 'Clipen-update-key', '-w').stdout?.trim() ?? '',
  drop: (slot) => security('delete-generic-password', '-a', slot, '-s', 'Clipen-update-key'),
}
/** What is copied is marked as secret, which clipboard managers leave alone, and stays on this Mac: Universal Clipboard would
 *  hand it to the person's iPhone. pbcopy does neither. The number is NSPasteboardContentsCurrentHostOnly. */
const COPY = `ObjC.import('AppKit')
const text = $.NSString.alloc.initWithDataEncoding($.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile, $.NSUTF8StringEncoding)
const board = $.NSPasteboard.generalPasteboard
board.prepareForNewContentsWithOptions(1)
board.setStringForType(text, 'public.utf8-plain-text')
board.setStringForType('', 'org.nspasteboard.ConcealedType')`
export const clipboard = {
  secret: (text) => { spawnSync('/usr/bin/osascript', ['-l', 'JavaScript', '-e', COPY], { input: text, stdio: ['pipe', 'ignore', 'ignore'] }) },
  copy: (text) => { spawnSync('/usr/bin/pbcopy', { input: text }) },
  paste: () => spawnSync('/usr/bin/pbpaste', { encoding: 'utf8' }).stdout ?? '',
}

const MAIN = 'clipen', COMING = 'clipen-coming'
/** Put a key where releases are signed from, and read it back. One that is there already goes only once the new one is safe
 *  beside it, so there is never a moment with neither. */
function keep(line, { on }) {
  const put = (slot) => {
    on.chain.put(slot, line)
    if (on.chain.get(slot) === line) return
    on.chain.drop(slot)
    throw new Error('鑰匙沒有存進「鑰匙圈」，或視窗按了「拒絕」。請從頭再跑一次同一行。')
  }
  if (on.chain.has(MAIN)) {
    on.chain.drop(COMING) // Of a try that was cut short.
    put(COMING)
    on.chain.drop(MAIN)
  }
  put(MAIN)
  on.chain.drop(COMING)
}
/** The key releases are signed with; where a change of keys was cut short, the one that was coming. */
const kept = ({ on }) => on.chain.get(on.chain.has(MAIN) ? MAIN : COMING)

/** Hand a new spare over, and see that it was really put away before anything counts on it. Nothing else changed until then. */
async function putAway(line, { on, say, wait }) {
  const name = `Clipen 備用鑰匙 ${new Date().toLocaleDateString('sv')}` // 2027-01-31
  try {
    on.clipboard.secret(line)
    if (on.clipboard.paste().trim() !== line) throw new Error('複製不了備用鑰匙。什麼都沒有改，請跟我說這一行。')
    await wait(`\n備用鑰匙已經複製好了。\n  打開 Mac 的「密碼」App，按「+」新增一筆，名稱寫「${name}」，\n  在密碼那格貼上，儲存。同名的已經有了，就把它的密碼換掉。\n好了按 Enter：`)
    on.clipboard.copy('')
    for (;;) {
      await wait('\n確認有存好：到「密碼」App 把剛剛那一筆的密碼複製一次。\n好了按 Enter：')
      if (on.clipboard.paste().trim() === line) break
      say('跟剛剛那把不一樣。請再複製一次。')
    }
  } finally { on.clipboard.copy('') }
  say('✓ 備用鑰匙存好了，剪貼簿也清掉了。')
}

const ASKING = '等一下 Mac 會跳出視窗，請輸入這台 Mac 的密碼，按「允許」（不要按「永遠允許」）。'

function tell(main, spare, { on, say }) {
  const lines = `主鑰匙（公開）：${publicOf(main)}\n備用鑰匙（公開）：${publicOf(spare)}`
  on.clipboard.copy(lines)
  say(`\n${lines}\n\n這兩行可以公開，已經幫你複製好，貼到聊天就完成了。`)
}

/** Whether Clipen on Windows will take this installer by itself, asked of the app's own code: before it is uploaded, or
 *  without a file of what is out now. It only tells; a release without a note goes out as well. */
async function check(file, ask) {
  const require = createRequire(import.meta.url)
  const { Wrong, isKey, readNote } = require('../desktop/app/update-note.cjs')
  const keys = require('../desktop/app/update-keys.cjs').filter(isKey)
  const manual = 'Windows 使用者不能在 App 裡更新，要自己下載安裝。'
  if (!keys.length) return `！App 裡還沒有公鑰（desktop/app/update-keys.cjs）。${manual}`
  if (!file) {
    const found = await require('../desktop/app/update.cjs').findUpdate('0.0.0', 'win32', ask)
    if (!found) return 'GitHub 上還沒有 App 的正式版。'
    try {
      const { manual: unsigned } = await require('../desktop/app/selfupdate.cjs').vouched(found, { platform: 'win32', keys, ask })
      return unsigned ? `！${found.version} 沒有簽名檔（${NOTE}）。${manual}` : `✓ ${found.version}：Windows 使用者可以在 App 裡更新。`
    } catch (error) {
      if (!(error instanceof Wrong)) throw error
      return `！${found.version} 的簽名不對：${error.message}。${manual}`
    }
  }
  const note = path.join(path.dirname(path.resolve(file)), NOTE)
  if (!fs.existsSync(note)) return `！還沒簽名，旁邊沒有 ${NOTE}。${manual}`
  const version = versionOf(file)
  try {
    const said = readNote(fs.readFileSync(note, 'utf8'), { version, platform: 'win32', keys })
    if (said.size !== fs.statSync(file).size || said.sha256 !== await digest(file)) throw new Wrong('it is about another file')
  } catch (error) {
    if (!(error instanceof Wrong)) throw error
    return `！簽名不對：${error.message}。${manual}`
  }
  return `✓ ${version}：簽名、版本、大小和 SHA-256 都對。`
}

export async function main(args, { on = { chain, clipboard }, say = console.log, wait, ask = fetch } = {}) {
  const [what, file, expected] = args
  const io = { on, say, wait }
  const there = () => on.chain.has(MAIN) || on.chain.has(COMING)
  // The spare is always put away first and the Mac's own key changed last: cut short anywhere, the same line starts over.
  if (what === 'new') {
    if (there()) throw new Error('這台 Mac 已經有鑰匙了，沒有動它。要重看公開的那兩行，請跑 backup，會換一把新的備用鑰匙。')
    const line = make(), spare = make()
    say('先存備用的那把。')
    await putAway(spare, io)
    say(`\n再存平常用的那把。${ASKING}`)
    keep(line, io)
    say('✓ 存進這台 Mac 的「鑰匙圈」了。')
    tell(line, spare, io)
  } else if (what === 'restore') {
    await wait('到「密碼」App 複製「Clipen 備用鑰匙」。有兩筆的話先停下來，把兩筆的名稱（不是密碼）貼到聊天問。\n好了按 Enter：')
    const line = on.clipboard.paste().trim()
    on.clipboard.copy('')
    if (!read(line)) throw new Error('複製到的不是 Clipen 的備用鑰匙。什麼都沒有改。')
    const spare = make()
    say('先存新的備用鑰匙。舊的那一筆先不要刪。')
    await putAway(spare, io)
    say(`\n再把舊的備用鑰匙換成平常用的那把。視窗會跳出兩次。${ASKING}`)
    keep(line, io)
    say('✓ 換好了。「密碼」App 裡日期比較早的那一筆可以刪掉。')
    tell(line, spare, io)
  } else if (what === 'backup') {
    say(ASKING)
    const line = kept(io)
    if (!read(line)) throw new Error('沒有拿到平常用的那把鑰匙。什麼都沒有改。')
    const spare = make()
    await putAway(spare, io)
    tell(line, spare, io)
  } else if (what === 'sign' && file) {
    const version = versionOf(file), { size } = fs.statSync(file), sha256 = await digest(file)
    if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`這是測試版 ${version}。只有正式版要簽，簽了會讓大家更新到測試版。`)
    if (expected && expected.toLowerCase() !== sha256) throw new Error('這個檔案跟發佈步驟寫的不是同一個，沒有簽。請重新下載再試。')
    say(`要簽的是 Clipen ${version} 的 Windows 版（${Math.round(size / 1e6)} MB）。\n${ASKING}`)
    const line = kept(io)
    if (!read(line)) throw new Error('沒有拿到鑰匙，沒有簽。')
    const note = path.join(path.dirname(path.resolve(file)), NOTE)
    fs.writeFileSync(note, signed({ version, size, sha256 }, line))
    say(`✓ 簽好了：${note}\n這個檔可以公開，把它傳到聊天。`)
  } else if (what === 'check') {
    say(await check(file, ask))
  } else throw new Error('用法：node update-key.mjs new｜sign <安裝檔>｜restore｜backup')
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2)
  const terminal = readline.createInterface({ input: process.stdin, output: process.stdout })
  try {
    if (process.platform !== 'darwin' && args[0] !== 'check') throw new Error('鑰匙放在 Mac 的「鑰匙圈」裡，請在你的 Mac 上跑。')
    await main(args, { wait: (text) => terminal.question(text) })
  } catch (error) { console.error(`✗ ${error.message}`); process.exitCode = 1 } finally { terminal.close() }
}
