// A newer version from being out to being installed, with the app's own window.cjs in on-windows.cjs. The keys are made here
// and gone afterwards. Nobody's Windows was asked: what the installer does there is not seen here.
const assert = require('node:assert/strict')
const { execFile } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { NOTE, Wrong, readNote } = require('../app/update-note.cjs')
const { FILES, newest } = require('../app/update.cjs')

const temporary = () => fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-updating-'))
const hash = (body) => crypto.createHash('sha256').update(body).digest('hex')
/** Clipen's keys as scripts/update-key.mjs makes them: { line: the private one, open: the public one }. */
async function key() {
  const { publicOf } = await import('../../scripts/update-key.mjs')
  const line = `clipen-private-key-${crypto.generateKeyPairSync('ed25519').privateKey.export({ format: 'jwk' }).d}`
  return { line, open: publicOf(line) }
}

/** A release on GitHub. `note` is what lies beside the installer: made with `by`, or given. */
async function release(version, { by, note, body = crypto.randomBytes(200_000), said = {}, github = {}, ...more } = {}) {
  const { signed } = await import('../../scripts/update-key.mjs')
  const folder = temporary(), tag = `app-v${version}`, at = (name) => `https://github.com/IMGMANISME/clipen/releases/download/${tag}/${name}`
  const texts = { [FILES.win32]: body }
  if (by) note = signed({ version, size: body.length, sha256: hash(body), ...said }, by.line)
  if (note) texts[NOTE.win32] = note
  const files = Object.fromEntries(Object.entries(texts).map(([name, text]) => { fs.writeFileSync(path.join(folder, name), text); return [`${tag}/${name}`, path.join(folder, name)] }))
  return { body, note, files, listed: { tag_name: tag, draft: false, prerelease: false, ...more, assets: Object.entries(texts).map(([name, text]) => (
    { browser_download_url: at(name), size: Buffer.byteLength(text), digest: `sha256:${hash(text)}`, ...(name === FILES.win32 ? github : {}) })) } }
}

/** Ask the app on this "Windows" to look for a newer version, and press the first button each time. */
async function look(version, out, more = {}) {
  const data = more.data ?? temporary()
  const { stdout } = await new Promise((resolve) => execFile(process.execPath, [path.join(__dirname, 'on-windows.cjs'),
    JSON.stringify({ data, version, releases: [out.listed], files: out.files, ...more })], { timeout: 30_000, maxBuffer: 1e7 }, (error, stdout, stderr) => resolve({ stdout, stderr })))
  const line = /^RESULT (.*)$/m.exec(stdout)
  assert.ok(line, stdout)
  return { data, log: fs.readFileSync(path.join(data, 'ClipenApp', 'logs', 'app.log'), 'utf8'), ...JSON.parse(line[1]) }
}
const INSTALLED = (body) => [{ file: 'Clipen-1.2.1.exe', args: ['/S', '/UPDATE'], sha256: hash(body) }]
const BY_HAND = [{ browser: 'app-v1.2.1/Clipen-app-Windows.exe' }]

test('with the keys not filled in yet all is as before: no certificate leads to the download, the same one installs', { concurrency: true }, async (t) => {
  const out = await release('1.2.1')
  await Promise.all([
    t.test('no certificate', async () => { const seen = await look('1.2.0', out); assert.deepEqual([seen.how, seen.started], ['closed', BY_HAND]) }),
    t.test('the same', async () => { const seen = await look('1.2.0', out, { certificates: { running: 'CN=A', offered: 'CN=A' } }); assert.deepEqual(seen.started, INSTALLED(out.body)) }),
    t.test('another', async () => { const seen = await look('1.2.0', out, { certificates: { running: 'CN=A', offered: 'CN=B' } }); assert.deepEqual(seen.started, BY_HAND) }),
  ])
})

test('with Clipen\'s key a new version is installed whatever certificates there are or are not', { concurrency: true }, async (t) => {
  const [first, spare] = [await key(), await key()], keys = [first.open, spare.open]
  const out = await release('1.2.1', { by: first })
  await Promise.all(Object.entries({
    'neither has one': {}, 'only the new one has': { offered: 'CN=A' }, 'another than before': { running: 'CN=A', offered: 'CN=B' }, 'only the old one had': { running: 'CN=A' },
  }).map(([name, certificates]) => t.test(name, async () => {
    const seen = await look('1.2.0', out, { keys, certificates })
    assert.deepEqual([seen.how, seen.started, seen.windows], ['closed', INSTALLED(out.body), 0])
    assert.deepEqual(seen.told.at(-1), '更新到 1.2.1')
  })))
})

test('a dropped line is taken up where it was, and a release whose size and SHA-256 GitHub does not show installs too', async () => {
  const by = await key(), out = await release('1.2.1', { by, github: { size: null, digest: null } })
  const seen = await look('1.2.0', out, { keys: [by.open], drops: 2 })
  assert.deepEqual(seen.started, INSTALLED(out.body))
  assert.deepEqual(seen.asked.filter((one) => one.includes('.exe')), ['app-v1.2.1/Clipen-app-Windows.exe', 'app-v1.2.1/Clipen-app-Windows.exe from 100000', 'app-v1.2.1/Clipen-app-Windows.exe from 150000'])
})

test('without a note the person fetches it as before; with one that does not fit, nobody is handed the file', { concurrency: true }, async (t) => {
  const by = await key(), stranger = await key(), keys = [by.open]
  const good = await release('1.2.1', { by })
  const changed = (change) => { const one = JSON.parse(good.note); change(one); return JSON.stringify(one) }
  const wrong = {
    'signed by somebody else': { by: stranger },
    'the text changed after it was signed': { body: good.body, note: changed((one) => { one.note = one.note.replace('1.2.1', '9.9.9') }) },
    'the signature changed': { body: good.body, note: changed((one) => { one.signature = `A${one.signature.slice(1)}` === one.signature ? `B${one.signature.slice(1)}` : `A${one.signature.slice(1)}` }) },
    'another file than was signed': { note: good.note },
    'an older version under a new number': { by, said: { version: '1.1.0' } },
    'not a note at all': { note: '<html>' },
    'a list': { note: '[]' },
    'nothing': { note: 'null' },
  }
  await Promise.all([
    t.test('no note', async () => { const seen = await look('1.2.0', await release('1.2.1'), { keys }); assert.deepEqual([seen.how, seen.started, seen.windows], ['closed', BY_HAND, 0]) }),
    ...Object.entries(wrong).map(([name, what]) => t.test(name, async () => {
      const seen = await look('1.2.0', await release('1.2.1', what), { keys })
      assert.deepEqual([seen.how, seen.started, seen.told], ['open', [], ['先不要裝 1.2.1']])
      assert.ok(!seen.asked.some((one) => one.endsWith('.exe')), 'nothing is fetched')
    })),
    // GitHub says nothing of the file, or says what the note says and gives another: only the download shows it.
    t.test('only the download shows it', async () => {
      const seen = await look('1.2.0', { ...good, files: { ...good.files, 'app-v1.2.1/Clipen-app-Windows.exe': (await release('1.2.1')).files['app-v1.2.1/Clipen-app-Windows.exe'] } }, { keys })
      assert.deepEqual([seen.how, seen.started, seen.told.at(-1)], ['open', [], '先不要裝 1.2.1'])
      assert.ok(seen.asked.filter((one) => one.endsWith('.exe')).length <= 4)
    }),
    t.test('changed on this computer after it was checked', async () => {
      const seen = await look('1.2.0', good, { keys, spoil: true })
      assert.deepEqual(seen.started, BY_HAND)
    }),
    t.test('Windows does not let it start', async () => {
      const seen = await look('1.2.0', good, { keys, blocked: true })
      assert.deepEqual(seen.started, BY_HAND)
    }),
  ])
})

test('nobody is taken back to an older version, or to a test version', { concurrency: true }, async (t) => {
  const by = await key(), keys = [by.open]
  const none = async (mine, out) => { const seen = await look(mine, out, { keys }); assert.deepEqual([seen.how, seen.started, seen.told], ['open', [], ['已經是最新版']]) }
  await Promise.all([
    t.test('an old release put up again', async () => none('1.2.1', await release('1.2.0', { by }))),
    t.test('the same version', async () => none('1.2.1', await release('1.2.1', { by }))),
    t.test('a test version', async () => none('1.2.0', await release('1.2.1-rc.1', { by }))),
    t.test('one GitHub is told is a pre-release', async () => none('1.2.0', await release('1.2.1', { by, prerelease: true }))),
    t.test('a test version goes on to the one that is out', async () => {
      const out = await release('1.2.1', { by })
      assert.deepEqual((await look('1.2.1-rc.3', out, { keys })).started, INSTALLED(out.body))
    }),
  ])
})

test('keys are changed over one version at a time, and one that is no longer known counts for nothing', { concurrency: true }, async (t) => {
  const [first, spare, third] = [await key(), await key(), await key()]
  const before = [first.open, spare.open], after = [spare.open, third.open]
  const bySpare = await release('1.2.1', { by: spare }), byFirst = await release('1.2.1', { by: first })
  await Promise.all([
    t.test('the version before the change', async () => assert.deepEqual((await look('1.2.0', bySpare, { keys: before })).started, INSTALLED(bySpare.body))),
    t.test('the version after it', async () => assert.deepEqual((await look('1.2.0', bySpare, { keys: after })).started, INSTALLED(bySpare.body))),
    t.test('the key that got out', async () => assert.deepEqual((await look('1.2.0', byFirst, { keys: after })).started, [])),
  ])
})

test('after an update what it left is cleared and everything of the person\'s is as it was; one that did not take is theirs to fetch', async () => {
  const by = await key(), keys = [by.open], out = await release('1.2.1', { by }), data = temporary()
  const theirs = { 'Videos/Clipen App/.clipen/projects/prj_1/project.sqlite3': 'film', 'ClipenApp/window/choice.json': JSON.stringify({ provider: 'claude', port: 23456, language: 'zh-TW' }), 'ClipenApp/speech/model/weights.bin': 'weights' }
  for (const [name, text] of Object.entries(theirs)) { fs.mkdirSync(path.dirname(path.join(data, name)), { recursive: true }); fs.writeFileSync(path.join(data, name), text) }
  const choice = () => JSON.parse(fs.readFileSync(path.join(data, 'ClipenApp/window/choice.json'), 'utf8'))
  await look('1.2.0', out, { keys, data })
  assert.equal(choice().updating, '1.2.1')
  const copy = temporary()
  fs.cpSync(data, copy, { recursive: true })
  // The new one opens.
  assert.deepEqual((await look('1.2.1', out, { keys, data })).told, ['已經是最新版'])
  assert.deepEqual(choice(), JSON.parse(theirs['ClipenApp/window/choice.json']))
  for (const name of Object.keys(theirs).filter((one) => !one.endsWith('choice.json'))) assert.equal(fs.readFileSync(path.join(data, name), 'utf8'), theirs[name])
  assert.ok(!fs.existsSync(path.join(data, 'ClipenApp', 'updates')))
  // The old one opens again.
  assert.deepEqual((await look('1.2.0', out, { keys, data: copy })).started, BY_HAND)
})

test('a note is only for the system it names', async () => {
  const by = await key()
  const { signed } = await import('../../scripts/update-key.mjs')
  const text = signed({ version: '1.2.1', size: 5, sha256: 'a'.repeat(64) }, by.line), ask = { version: '1.2.1', platform: 'win32', keys: [by.open] }
  assert.equal(readNote(text, ask).size, 5)
  for (const other of [{ platform: 'darwin' }, { version: '1.2.0' }, { keys: [] }, { keys: ['not a key'] }]) assert.throws(() => readNote(text, { ...ask, ...other }), Wrong)
  for (const said of [{ size: '5' }, { size: 0 }, { sha256: 'abc' }]) assert.throws(() => readNote(signed({ version: '1.2.1', size: 5, sha256: 'a'.repeat(64), ...said }, by.line), ask), Wrong)
  // The Mac app has Apple's signature for this and looks for no note.
  const { listed } = await release('1.2.1', { by }), url = listed.assets[0].browser_download_url.replace(FILES.win32, FILES.darwin)
  listed.assets.push({ browser_download_url: url })
  assert.equal(newest([listed], '1.2.0', 'darwin').note, undefined)
  assert.ok(newest([listed], '1.2.0', 'win32').note)
})

test('the keys in the app are none or two, each one that can be used', () => {
  const keys = require('../app/update-keys.cjs')
  assert.ok([0, 2].includes(keys.length))
  assert.ok(keys.every((one) => /^[A-Za-z0-9_-]{43}$/.test(one)))
  assert.equal(new Set(keys).size, keys.length)
})

// A version with a Windows certificate must land on one without, and the other way round, as if nothing had changed. What Windows and
// Clipen know an installed Clipen by is written down here; changing any of it leaves people with two Clipens, or without their data.
test('with a certificate or without, Clipen is installed in the same place under the same name', () => {
  const read = (name) => fs.readFileSync(path.join(__dirname, '..', name), 'utf8')
  const nsis = read('installer.nsi'), build = read('build.mjs')
  for (const line of ['!define APPKEY "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ClipenApp"', '!define EXE "ClipenApp.exe"', '!define MARK "Clipen app.txt"',
    'InstallDir "$LOCALAPPDATA\\Programs\\ClipenApp"', 'StrCpy $Usual "$LOCALAPPDATA\\Programs\\ClipenApp"', 'StrCpy $Data "$LOCALAPPDATA\\ClipenApp"',
    'RequestExecutionLevel user', 'CreateShortCut "$SMPROGRAMS\\Clipen.lnk"', 'WriteRegStr HKCU "${APPKEY}" "Publisher" "Clipen"', 'WriteRegStr HKCU "${APPKEY}" "DisplayName" "Clipen"']) assert.ok(nsis.includes(line), line)
  // All a certificate changes in the installer is that its uninstaller is signed.
  const only = [...nsis.matchAll(/!ifdef SIGN\n([\s\S]*?)!endif/g)].map((match) => match[1].split('\n').map((line) => line.trim()).filter((line) => line && !line.startsWith(';')))
  assert.deepEqual(only, [["!uninstfinalize '${SIGN} \"%1\"' = 0"]])
  assert.equal(nsis.replace(/!ifdef SIGN\n[\s\S]*?!endif/, '').includes('SIGN'), false)
  assert.ok(build.includes("executableName: 'ClipenApp'"))
  assert.ok(read('app/window.cjs').includes("app.setAppUserModelId('app.clipen.desktop')"))
})
