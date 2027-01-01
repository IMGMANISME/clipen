#!/usr/bin/env node
// 用自己的 Apple 憑證替包好的 Mac 版簽名、送 Apple 檢查，做出可以公開的 zip。只在有憑證的那台 Mac 上跑，只靠 Node 和 macOS 自己的東西，
// 這一個檔就能跑。
//
//   node sign-mac.mjs <Clipen-1.2.0-mac.zip>
//
// 憑證和 Apple 的密碼都留在這台 Mac 的「鑰匙圈」，這裡不讀、不問、不存。包好的那份不會動，簽好的放在旁邊，叫 Clipen-app-Mac.zip。
// desktop/build.mjs can sign as well, where the certificate is a file (CLIPEN_MAC_P12); this is for one that never leaves its Mac.
import { spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const PROFILE = 'clipen' // What `notarytool store-credentials` was given as a name.

/** What each program may do under Apple's hardened runtime, which a checked app has to have. The same as desktop/signing/*.plist. */
const may = (...what) => `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>${what.map((one) => `<key>com.apple.security.cs.${one}</key><true/>`).join('')}</dict></plist>
`
export const MAY = {
  app: may('allow-jit', 'allow-unsigned-executable-memory'),
  python: may('allow-jit', 'allow-unsigned-executable-memory', 'disable-library-validation'),
}

let system = '' // Where macOS' own programs are looked for; a test has others.
function run(file, args, { quiet = false } = {}) {
  const done = spawnSync(system + file, args, { encoding: 'utf8', maxBuffer: 1e8, env: { ...process.env, COPYFILE_DISABLE: '1' } })
  if (done.error || done.status !== 0) {
    if (quiet) return null
    throw new Error(`${path.basename(file)} ${args[0]} 沒有成功：\n${done.error?.message ?? (done.stderr || done.stdout).trim().slice(-2000)}`)
  }
  return done.stdout + done.stderr
}

/** Whether a file is a program or library of macOS: a Mach-O for one kind of processor, or for several. */
function isProgram(file) {
  if (!fs.lstatSync(file).isFile()) return false
  const handle = fs.openSync(file, 'r'), magic = Buffer.alloc(4)
  try { fs.readSync(handle, magic, 0, 4, 0) } finally { fs.closeSync(handle) }
  return ['cffaedfe', 'cafebabe', 'cafebabf'].includes(magic.toString('hex'))
}
const inside = (folder) => fs.readdirSync(folder, { recursive: true }).map((name) => path.join(folder, name))
const deepestFirst = (files) => files.sort((one, other) => other.split(path.sep).length - one.split(path.sep).length || (one < other ? -1 : 1))

/** All that is signed in the app, each before what holds it: [what, which of MAY]. */
export function toSign(app) {
  // Frameworks lead to their own insides by several links; each thing is signed once, where it really is.
  const folder = fs.realpathSync(path.join(app, 'Contents', 'Frameworks'))
  const found = inside(folder).filter((one) => fs.realpathSync(one) === one)
  const bundles = found.filter((one) => /\.app$|\.framework$/.test(one))
  // A bundle's own program is signed with the bundle.
  const own = new Set(bundles.map((one) => {
    const name = path.basename(one).replace(/\.\w+$/, '')
    return one.endsWith('.app') ? path.join(one, 'Contents', 'MacOS', name) : path.join(one, 'Versions', 'A', name)
  }))
  const loose = found.filter((one) => isProgram(one) && !own.has(one))
  return [...deepestFirst(loose).map((one) => [one, null]), ...deepestFirst(bundles).map((one) => [one, one.endsWith('.app') ? 'app' : null]), [app, 'app']]
}

/** Apple looks inside Python's archive too: what is in it is signed one by one, and it is packed anew. */
function signPython(payload, work, sign) {
  const folder = path.join(work, 'unpacked'), listed = path.join(payload, 'payload.json')
  const said = JSON.parse(fs.readFileSync(listed, 'utf8')), archive = path.join(payload, said.python.archive)
  fs.mkdirSync(folder)
  run('/usr/bin/tar', ['-xzf', archive, '-C', folder])
  const programs = deepestFirst(inside(folder).filter(isProgram))
  if (!programs.some((one) => path.basename(path.dirname(one)) === 'bin')) throw new Error('在 Python 裡找不到要簽的程式。')
  for (const one of programs) sign(one, path.basename(path.dirname(one)) === 'bin' ? 'python' : null)
  run('/usr/bin/tar', ['-czf', archive, '-C', folder, 'python'])
  said.python.sha256 = crypto.createHash('sha256').update(fs.readFileSync(archive)).digest('hex')
  fs.writeFileSync(listed, JSON.stringify(said, null, 2))
  return programs.length
}

export function signApp(zip, { say = console.log, on = process.platform, programs = '' } = {}) {
  system = programs
  if (on !== 'darwin') throw new Error('請在放憑證的那台 Mac 上跑。')
  if (!zip || !fs.existsSync(zip)) throw new Error('用法：node sign-mac.mjs <包好的 Clipen-…-mac.zip>')
  const names = [...new Set([...run('/usr/bin/security', ['find-identity', '-v', '-p', 'codesigning']).matchAll(/"(Developer ID Application: [^"]+)"/g)].map((match) => match[1]))]
  if (names.length !== 1) throw new Error(names.length ? `有 ${names.length} 張 Developer ID 憑證，不知道要用哪一張：\n${names.join('\n')}` : '這台 Mac 的「鑰匙圈」裡沒有 Developer ID Application 憑證。')
  if (run('/usr/bin/xcrun', ['--find', 'notarytool'], { quiet: true }) === null) throw new Error('少了 Apple 的工具。請先跑 xcode-select --install，裝好再試。')
  // Asked before the work, not after it.
  if (run('/usr/bin/xcrun', ['notarytool', 'history', '--keychain-profile', PROFILE], { quiet: true }) === null) throw new Error('Apple 不認得存好的登入。請重做「憑證下來後」的第 4 步，或看網路有沒有通。')

  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-sign-'))
  try {
    run('/usr/bin/ditto', ['-x', '-k', zip, work])
    const app = path.join(work, 'Clipen.app')
    if (!fs.existsSync(app)) throw new Error('這個 zip 裡沒有 Clipen。')
    for (const [name, text] of Object.entries(MAY)) fs.writeFileSync(path.join(work, `${name}.plist`), text)
    const sign = (what, which) => run('/usr/bin/codesign', ['--force', '--timestamp', '--options', 'runtime', '--sign', names[0], ...(which ? ['--entitlements', path.join(work, `${which}.plist`)] : []), what])
    say(`用「${names[0]}」簽名。Mac 問要不要用這把鑰匙時，按「永遠允許」，不然會問幾十次。`)
    const count = signPython(path.join(app, 'Contents', 'Resources', 'payload'), work, sign)
    const all = toSign(app)
    for (const [what, which] of all) sign(what, which)
    run('/usr/bin/codesign', ['--verify', '--deep', '--strict', app])
    say(`✓ 簽好 ${count + all.length} 個程式。現在送 Apple 檢查，通常幾分鐘，請不要關掉。`)
    const sent = path.join(work, 'sent.zip')
    run('/usr/bin/ditto', ['-c', '-k', '--keepParent', app, sent])
    const told = JSON.parse(/\{[\s\S]*\}/.exec(run('/usr/bin/xcrun', ['notarytool', 'submit', sent, '--keychain-profile', PROFILE, '--wait', '--output-format', 'json']))?.[0] ?? '{}')
    if (told.status !== 'Accepted') {
      const why = told.id ? run('/usr/bin/xcrun', ['notarytool', 'log', told.id, '--keychain-profile', PROFILE], { quiet: true }) : ''
      throw new Error(`Apple 沒有通過（${told.status ?? '沒有回答'}）。把下面整段貼到聊天：\n${why ?? ''}`)
    }
    run('/usr/bin/xcrun', ['stapler', 'staple', app])
    run('/usr/sbin/spctl', ['--assess', '--type', 'execute', app])
    const out = path.join(path.dirname(path.resolve(zip)), 'Clipen-app-Mac.zip')
    fs.rmSync(out, { force: true })
    run('/usr/bin/ditto', ['-c', '-k', '--keepParent', app, out])
    say(`✓ Apple 通過了：${out}\n先解開它，把 Clipen 拖進「應用程式」打開試一次，再公開。`)
    return out
  } finally { fs.rmSync(work, { recursive: true, force: true }) }
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { signApp(process.argv[2]) } catch (error) { console.error(`✗ ${error.message}`); process.exitCode = 1 }
}
