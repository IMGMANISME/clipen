// Signing with a certificate that never leaves its Mac (scripts/sign-mac.mjs), with stand-ins for macOS' own programs. It shows what is
// signed, in which order and as what, and that the app is whole after it; that Apple passes it, only Apple can show.
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { Engine } = require('../app/engine.cjs')
const { payload } = require('../app/places.cjs')

const temporary = () => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-sign-test-')))
const PROGRAM = Buffer.concat([Buffer.from('cffaedfe', 'hex'), Buffer.from(' unsigned')])
const write = (file, body = PROGRAM) => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, body) }

/** A Clipen.app in the shape of the real one, zipped. */
function packed() {
  const folder = temporary(), app = path.join(folder, 'Clipen.app'), frameworks = path.join(app, 'Contents', 'Frameworks'), root = path.join(app, 'Contents', 'Resources', 'payload')
  write(path.join(app, 'Contents', 'MacOS', 'Clipen'))
  for (const name of ['Clipen Helper', 'Clipen Helper (GPU)']) write(path.join(frameworks, `${name}.app`, 'Contents', 'MacOS', name))
  const electron = path.join(frameworks, 'Electron Framework.framework')
  for (const name of ['Electron Framework', 'Libraries/libffmpeg.dylib', 'Helpers/chrome_crashpad_handler']) write(path.join(electron, 'Versions', 'A', name))
  write(path.join(electron, 'Versions', 'A', 'Resources', 'icudtl.dat'), 'data')
  fs.symlinkSync('A', path.join(electron, 'Versions', 'Current'))
  for (const name of ['Libraries', 'Helpers', 'Electron Framework']) fs.symlinkSync(`Versions/Current/${name}`, path.join(electron, name))
  for (const name of ['bin/python3.12', 'lib/libpython3.12.dylib', 'lib/python3.12/lib-dynload/_ssl.so']) write(path.join(folder, 'python', name))
  write(path.join(folder, 'python', 'lib', 'x.py'), 'x')
  write(path.join(root, 'program', '.clipen-desktop'), 'one')
  execFileSync('tar', ['-czf', path.join(root, 'python.tar.gz'), '-C', folder, 'python'])
  const sha256 = crypto.createHash('sha256').update(fs.readFileSync(path.join(root, 'python.tar.gz'))).digest('hex')
  write(path.join(root, 'payload.json'), JSON.stringify({ id: 'one', python: { tag: 'two', sha256, archive: 'python.tar.gz', executable: 'bin/python3.12' }, files: {} }))
  const zip = path.join(folder, 'Clipen-1.2.0-mac.zip')
  execFileSync('zip', ['-qry', zip, 'Clipen.app'], { cwd: folder })
  return zip
}

/** macOS' programs, writing down what they are asked. codesign leaves a mark at the end of what it signs. */
function programs({ identities = ['Developer ID Application: G (ABCDE12345)'], apple = 'Accepted', login = true, tools = true } = {}) {
  const root = temporary(), log = path.join(root, 'log')
  const put = (file, text) => { write(path.join(root, file), `#!/bin/sh\nprintf '%s|' "$(basename "$0")" "$@" >> '${log}'; echo >> '${log}'\n${text}\n`); fs.chmodSync(path.join(root, file), 0o755) }
  put('usr/bin/security', identities.map((one, n) => `echo '  ${n + 1}) ABC "${one}"'`).join('\n') || 'echo "0 valid identities found"')
  put('usr/bin/codesign', 'for last; do :; done; case "$1" in --force) [ -f "$last" ] && printf signed >> "$last";; esac; exit 0')
  put('usr/bin/ditto', 'if [ "$1" = -x ]; then unzip -q "$3" -d "$4"; else cd "$(dirname "$4")" && zip -qry "$5" "$(basename "$4")"; fi')
  put('usr/bin/tar', 'exec tar "$@"')
  put('usr/sbin/spctl', 'exit 0')
  put('usr/bin/xcrun', `case "$1 $2" in
  "--find notarytool") ${tools ? 'exit 0' : 'exit 1'};;
  "notarytool history") ${login ? 'exit 0' : 'exit 1'};;
  "notarytool submit") echo 'Processing'; echo '{"id":"7","status":"${apple}"}';;
  "notarytool log") echo 'The signature does not include a secure timestamp';;
esac`)
  return { root, asked: () => fs.readFileSync(log, 'utf8').trim().split('\n').map((line) => line.split('|').slice(0, -1)) }
}

test('everything in the app is signed from the inside out, each program with what it needs, and the app is whole after it', async () => {
  const { signApp } = await import('../../scripts/sign-mac.mjs')
  const zip = packed(), before = fs.readFileSync(zip), mac = programs()
  const out = signApp(zip, { say() {}, on: 'darwin', programs: mac.root })
  assert.ok(fs.readFileSync(zip).equals(before))
  const signed = mac.asked().filter(([name, what]) => name === 'codesign' && what === '--force')
  for (const one of signed) assert.deepEqual(one.slice(2, 7), ['--timestamp', '--options', 'runtime', '--sign', 'Developer ID Application: G (ABCDE12345)'])
  const which = signed.map((one) => [one.at(-1).replace(/^.*?(?=(python\/|Clipen\.app))/, '').replace(/^.*Frameworks\//, ''), one.includes('--entitlements') ? path.basename(one.at(-2), '.plist') : null])
  assert.deepEqual(which, [
    ['python/lib/python3.12/lib-dynload/_ssl.so', null], ['python/bin/python3.12', 'python'], ['python/lib/libpython3.12.dylib', null],
    ['Electron Framework.framework/Versions/A/Helpers/chrome_crashpad_handler', null], ['Electron Framework.framework/Versions/A/Libraries/libffmpeg.dylib', null],
    ['Clipen Helper (GPU).app', 'app'], ['Clipen Helper.app', 'app'], ['Electron Framework.framework', null], ['Clipen.app', 'app']])
  const done = mac.asked().map(([name, what, more]) => (name === 'xcrun' ? `${what} ${more}` : name))
  assert.ok(done.indexOf('stapler staple') > done.indexOf('notarytool submit'))
  // As Clipen itself sees it: the Python it carries is the signed one, and is what payload.json says.
  const folder = temporary()
  execFileSync('unzip', ['-q', out, '-d', folder])
  assert.equal(path.basename(out), 'Clipen-app-Mac.zip')
  const engine = new Engine({ dataRoot: path.join(folder, 'data'), workspace: folder, environment: process.env, payload: payload(path.join(folder, 'Clipen.app', 'Contents', 'Resources')) })
  await engine.unpack()
  assert.equal((await engine.checkCarried()).broken, 0)
  assert.ok(fs.readFileSync(engine.python, 'latin1').endsWith('signed'))
})

test('what is missing is said before anything is signed, and what Apple turns down is not handed over', async () => {
  const { signApp } = await import('../../scripts/sign-mac.mjs')
  const zip = packed(), out = path.join(path.dirname(zip), 'Clipen-app-Mac.zip')
  for (const [what, why] of [[{ identities: [] }, /沒有 Developer ID/], [{ identities: ['Developer ID Application: A (A)', 'Developer ID Application: B (B)'] }, /有 2 張/], [{ tools: false }, /xcode-select/], [{ login: false }, /第 4 步/]]) {
    const mac = programs(what)
    assert.throws(() => signApp(zip, { say() {}, on: 'darwin', programs: mac.root }), why)
    assert.ok(!mac.asked().some(([name]) => name === 'codesign'))
  }
  assert.throws(() => signApp(zip, { say() {}, on: 'darwin', programs: programs({ apple: 'Invalid' }).root }), /沒有通過（Invalid）[\s\S]*timestamp/)
  assert.throws(() => signApp(zip, { on: 'linux' }), /那台 Mac/)
  assert.ok(!fs.existsSync(out))
})

test('a program may do the same whichever way the app is signed', async () => {
  const { MAY } = await import('../../scripts/sign-mac.mjs')
  const keys = (text) => [...text.matchAll(/<key>([^<]+)<\/key>\s*<true\/>/g)].map((match) => match[1])
  for (const name of ['app', 'python']) assert.deepEqual(keys(MAY[name]), keys(fs.readFileSync(path.join(__dirname, '..', 'signing', `${name}.plist`), 'utf8')))
})
