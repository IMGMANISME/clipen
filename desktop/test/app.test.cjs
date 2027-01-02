const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { Engine, READY, tidy } = require('../app/engine.cjs')
const { dataRoot, placeName } = require('../app/places.cjs')
const { findPrograms, joinPaths, readShell, MARK } = require('../app/environment.cjs')

test('a folder is named without the way there, and with the disk it is on', () => {
  assert.equal(placeName('/Users/someone/Movies/Clipen App', '/Users/someone'), 'Movies / Clipen App')
  assert.equal(placeName('/Users/someone', '/Users/someone'), '主資料夾')
  assert.equal(placeName('C:\\Users\\someone\\Videos\\Clipen App', 'C:\\Users\\someone'), 'Videos / Clipen App')
  assert.equal(placeName('/Volumes/SSD/2026/影片/Clipen App', '/Users/someone'), 'SSD / … / 影片 / Clipen App')
  assert.equal(placeName('/Volumes/SSD/Clipen App', '/Users/someone'), 'SSD / Clipen App')
  assert.equal(placeName('D:\\Clipen App', 'C:\\Users\\someone'), 'D: / Clipen App')
})

test('a terminal environment is read past whatever a shell prints, and only what Clipen passes on is taken', () => {
  const output = `welcome!\n${MARK}\nPATH=/opt/homebrew/bin:/usr/bin\nSECRET=1\nCODEX_HOME=/c=d\n${MARK}\nbye`
  assert.deepEqual(readShell(output), { PATH: '/opt/homebrew/bin:/usr/bin', CODEX_HOME: '/c=d' })
  assert.deepEqual(readShell('nothing useful'), {})
})

test('folders on PATH keep their order and appear once', () => {
  assert.equal(joinPaths(['/a', '/b'], ['/b', '', undefined], ['/c']), ['/a', '/b', '/c'].join(path.delimiter))
})

test('an AI program counts as installed only when it can run', { skip: process.platform === 'win32' }, () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  fs.writeFileSync(path.join(folder, 'claude'), '#!/bin/sh\n', { mode: 0o755 })
  fs.writeFileSync(path.join(folder, 'codex'), '', { mode: 0o644 })
  assert.deepEqual(findPrograms({ PATH: folder }), { claude: path.join(folder, 'claude'), codex: null, antigravity: null })
  fs.rmSync(folder, { recursive: true })
})

test('only Clipen on this computer is ever shown', () => {
  assert.equal(READY.exec('CLIPEN_READY url=http://localhost:4200 provider=claude state=ready')[1], 'http://localhost:4200')
  assert.equal(READY.exec('CLIPEN_READY url=http://example.com:80 provider=claude state=ready'), null)
  assert.equal(READY.exec('CLIPEN_READY url=http://localhost:80.evil.com provider=claude state=ready'), null)
})

test('installer lines lose their frame', () => {
  assert.equal(tidy('\u001b[90m│\u001b[0m  40%  下載語音模型'), '40%  下載語音模型')
  assert.equal(tidy('◇  安裝 Clipen ──────╮'), '安裝 Clipen')
})

/** An engine whose "Clipen" is a small Node script standing in for the server. */
function engineRunning(script) {
  const dataRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  const engine = new Engine({
    dataRoot, workspace: path.join(dataRoot, 'videos'), environment: process.env,
    payload: { root: dataRoot, id: 'x', python: { tag: 'x', executable: 'x' } },
  })
  const file = path.join(dataRoot, 'server.cjs')
  fs.writeFileSync(file, script)
  engine.spawn = (args, options) => {
    const child = spawn(process.execPath, [file, ...args], { stdio: 'pipe', detached: true, ...options })
    child.done = new Promise((resolve) => child.once('close', resolve))
    return child
  }
  return { engine, dataRoot }
}

test('Clipen is closed by the end of its input', { skip: process.platform === 'win32' }, async () => {
  const { engine, dataRoot } = engineRunning(
    "console.log('CLIPEN_READY url=http://localhost:4200 provider=claude state=ready'); process.stdin.resume().on('end', () => process.exit(0))")
  let ended = null
  assert.equal((await engine.start('claude', (code, expected) => { ended = { code, expected } })).state, 'ready')
  await engine.stop()
  assert.deepEqual(ended, { code: 0, expected: true })
  assert.equal(engine.child, null)
  fs.rmSync(dataRoot, { recursive: true })
})

test('an update is offered only from this app\'s own releases, for this system, and only when newer', () => {
  const { newest } = require('../app/update.cjs')
  const release = (tag, files, more = {}) => ({ tag_name: tag, draft: false, assets: files.map((name) => ({
    browser_download_url: `https://github.com/IMGMANISME/clipen/releases/download/${tag}/${name}` })), ...more })
  const both = ['Clipen-app-Mac.zip', 'Clipen-app-Windows.exe']
  const releases = [release('v1.1.12', both), release('app-v0.10.0', both), release('app-v0.9.0', both),
    release('app-v0.11.0', ['Clipen-app-Windows.exe']), release('app-v0.12.0', both, { draft: true }),
    { tag_name: 'app-v9.0.0', draft: false, assets: [{ browser_download_url: 'https://example.com/Clipen-app-Mac.zip' }] }]
  assert.deepEqual(newest(releases, '0.2.0', 'darwin'),
    { version: '0.10.0', url: 'https://github.com/IMGMANISME/clipen/releases/download/app-v0.10.0/Clipen-app-Mac.zip', size: null, sha256: null })
  assert.equal(newest(releases, '0.2.0', 'win32').version, '0.11.0')
  assert.equal(newest(releases, '0.10.0', 'darwin'), null)
  assert.equal(newest({ message: 'rate limited' }, '0.2.0', 'darwin'), null)
})

test('1.1.13 came after the trials that were called 1.1.90 to 1.1.115, and all of them before 1.2.0', () => {
  const { newest, later, told } = require('../app/update.cjs')
  const release = (version) => ({ tag_name: `app-v${version}`, draft: false, assets: [{ browser_download_url: `https://github.com/IMGMANISME/clipen/releases/download/app-v${version}/Clipen-app-Mac.zip` }] })
  const inOrder = ['0.6.2', '1.1.12', '1.1.90', '1.1.115', '1.1.13-rc.26', '1.1.13-rc.27', '1.1.13', '1.1.14', '1.2.0']
  inOrder.forEach((one, i) => inOrder.forEach((other, j) => assert.equal(later(one, other), i > j, `${one} after ${other}`)))
  for (const mine of ['1.1.13-rc.26', '1.1.13']) {
    assert.equal(newest([release('1.1.115'), release('1.1.12')], mine, 'darwin'), null)
    assert.equal(newest([release('1.1.115'), release('1.2.0')], mine, 'darwin').version, '1.2.0')
  }
  assert.deepEqual([told('1.1.13-rc.26'), told('1.2.0')], [{ number: '1.1.13', trial: 26 }, { number: '1.2.0', trial: null }])
})

test('a chosen folder on a disk that is not there is reported, never made anew', () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  const there = (workspace, chosen) => new Engine({ dataRoot: folder, payload: { id: 'x', python: { tag: 'y', executable: 'bin/python' } }, workspace, chosen, environment: {} })
  assert.equal(there(path.join(folder, 'gone'), true).missing, true)
  assert.equal(there(path.join(folder, 'gone'), false).missing, false)
  assert.equal(there(folder, true).missing, false)
  for (const name of [`prj_${'1'.repeat(32)}`, `prj_${'2'.repeat(32)}`, `._prj_${'1'.repeat(32)}`, '.move-1']) {
    fs.mkdirSync(path.join(folder, '.clipen', 'projects', name), { recursive: true })
    fs.writeFileSync(path.join(folder, '.clipen', 'projects', name, 'project.sqlite3'), '')
  }
  assert.equal(there(folder, true).projectCount(), 2)
  fs.rmSync(folder, { recursive: true })
})

test('installed to a place of the person\'s choice, the data goes beside the program', { skip: process.platform === 'darwin' }, () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen 安裝-'))
  const program = path.join(folder, 'Program')
  fs.mkdirSync(program)
  assert.equal(path.basename(dataRoot({}, folder, program)), 'ClipenApp')
  fs.writeFileSync(path.join(program, 'data-beside'), '')
  assert.equal(dataRoot({}, folder, program), path.join(folder, 'Data'))
  fs.rmSync(folder, { recursive: true })
})

test('what this Windows lacks is put beside the app\'s Python, also one unpacked before, and nothing there is replaced', async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  const root = path.join(folder, 'payload')
  fs.mkdirSync(path.join(root, 'libraries'), { recursive: true })
  for (const name of ['a.dll', 'b.dll']) fs.writeFileSync(path.join(root, 'libraries', name), 'new')
  const engine = new Engine({ dataRoot: folder, workspace: folder, environment: {}, payload: { root, id: 'x', python: { tag: 'y', executable: 'python.exe', libraries: ['a.dll', 'b.dll'] } } })
  const beside = path.join(folder, 'python', 'y')
  fs.mkdirSync(beside, { recursive: true })
  fs.writeFileSync(path.join(beside, 'a.dll'), 'own')
  await engine.addLibraries()
  assert.deepEqual(fs.readdirSync(beside).map((name) => fs.readFileSync(path.join(beside, name), 'utf8')), ['own', 'new'])
  fs.rmSync(folder, { recursive: true })
})

const programs = require('../app/programs.cjs')

test('each AI is installed by its maker\'s own installer, fetched whole over https', { skip: process.platform === 'win32' }, async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  // A stand-in for curl: writes an installer that says how it was run, or fails as a lost connection would.
  fs.writeFileSync(path.join(folder, 'curl'), '#!/bin/sh\n[ -n "$OFFLINE" ] && exit 6\nwhile [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\necho "echo from $1 $CODEX_NON_INTERACTIVE" > "$out"\n', { mode: 0o755 })
  const environment = { PATH: `${folder}:/usr/bin:/bin` }
  for (const [id, address] of [['claude', 'https://claude.ai/install.sh '], ['codex', 'https://chatgpt.com/codex/install.sh 1'], ['antigravity', 'https://antigravity.google/cli/install.sh ']]) {
    let said = ''
    assert.equal(await programs.install(id, environment, (text) => { said += text }).done, 0)
    assert.equal(said, `from ${address}\n`.replace(' \n', '\n'))
    assert.match(programs.installerOf(id, true).args.at(-1), /https:\/\/(claude\.ai|chatgpt\.com|antigravity\.google)\/[a-z/]*install\.ps1/)
  }
  assert.notEqual(await programs.install('codex', { ...environment, OFFLINE: '1' }).done, 0)
  fs.rmSync(folder, { recursive: true })
})

test('signing in is asked of the program itself, waited for, and ended when the person gives up', { skip: process.platform === 'win32' }, async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "clipen it's "))
  const file = path.join(folder, 'agy')
  fs.writeFileSync(file, `#!/bin/sh\ncase "$*" in --help) echo '  login   Sign in';; 'login --status') [ -f "$0.in" ];; login) sleep 0.2; touch "$0.in";; *) sleep 60;; esac\n`, { mode: 0o755 })
  const environment = { PATH: '/usr/bin:/bin' }
  assert.equal(await programs.canSignInHidden('antigravity', file, environment), true)
  assert.equal(await programs.signedIn('antigravity', file, environment), false)
  assert.equal(await programs.signIn('antigravity', file, environment).done, 0)
  assert.equal(await programs.signedIn('antigravity', file, environment), true)
  const waiting = programs.signIn('claude', file, environment)
  setTimeout(() => waiting.end(), 50)
  assert.equal(await waiting.done, -1)
  const words = fs.readFileSync(await programs.writeWindowFile('antigravity', file, environment, folder), 'utf8')
  assert.ok(words.includes(`'${folder.replaceAll("'", "'\\''")}/agy' login\n`))
  fs.rmSync(folder, { recursive: true })
})

test('what npm installs on Windows is started through cmd.exe', () => {
  assert.deepEqual(programs.startOf('C:\\Users\\王 小明\\npm\\claude.cmd', ['auth', 'login'], true).args.at(-1), '""C:\\Users\\王 小明\\npm\\claude.cmd" auth login"')
  assert.equal(programs.startOf('C:\\claude.exe', ['auth'], true).file, 'C:\\claude.exe')
  assert.match(programs.windowFile('C:\\100%\\agy.exe', ['login'], {}, true), /call "C:\\100%%\\agy\.exe" login\r\n/)
})

test('the app speaks Chinese to whoever uses their computer in Chinese, and English to everyone else', () => {
  const { t, setLanguage, languageOf, spoken } = require('../app/words.cjs')
  for (const [preferred, language] of [[['zh-Hant-TW', 'en-US'], 'zh-TW'], [['zh-CN'], 'zh-TW'], [['en-US', 'zh-TW'], 'en'], [['ja-JP'], 'en'], [[], 'en']]) assert.equal(languageOf(preferred), language, String(preferred))
  setLanguage('en')
  assert.deepEqual([spoken(), t('好', 'OK')], ['en', 'OK'])
  setLanguage('zh-TW')
  assert.equal(t('好', 'OK'), '好')
})

test('a report names nobody and no folder, and still says what went wrong where', async () => {
  const { mask, writeReport } = require('../app/report.cjs')
  const options = { home: '/Users/mei.lin', user: 'mei.lin', folders: ['/Volumes/Trip Disk/Clipen App'] }
  const masked = mask([
    "OSError: [Errno 28] No space left on device: '/Volumes/Trip Disk/Clipen App/.clipen/x.mp4'",
    '  File "/Users/mei.lin/Library/Application Support/ClipenApp/app/1/src/clipen/editing/film_export.py", line 7, in run',
    'cannot open /Volumes/Family/媽媽生日/IMG 001.MOV: not found',
    'C:\\Users\\mei.lin\\Videos\\婚禮.mp4', 'mail mei@example.com token=abcdefghijklmnop1234', 'GET /api/projects/x https://example.com/secret/page?code=1',
  ].join('\n'), options)
  for (const secret of ['mei', 'Trip', 'Family', '媽媽', 'IMG', '婚禮', 'abcdefghijkl', 'secret/page']) assert.ok(!masked.includes(secret), `${secret} in ${masked}`)
  for (const kept of ['No space left on device', 'src/clipen/editing/film_export.py', 'line 7', 'not found', '/api/projects/x']) assert.ok(masked.includes(kept), `${kept} not in ${masked}`)
  const downloads = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  fs.writeFileSync(path.join(downloads, 'app.log'), 'it stopped\n')
  const file = await writeReport({ downloads, title: 'Report', facts: [['Clipen', '1']], logs: [path.join(downloads, 'app.log'), '/gone.log'], folders: [], now: new Date(2026, 0, 2, 3, 4) })
  assert.equal(path.basename(file), 'Report 2026-01-02 0304.txt')
  assert.equal(fs.readFileSync(file, 'utf8'), 'Clipen: 1\n\n===== app.log =====\nit stopped\n\n')
  // The newest film stands at the top of its log, everything else at the end of theirs; both are in the report.
  fs.writeFileSync(path.join(downloads, 'app.log'), `the first line\n${'x'.repeat(99)}\n`.repeat(3000) + 'last of all\n')
  fs.writeFileSync(path.join(downloads, 'film-times.log'), 'film of today\n' + `${'y'.repeat(99)}\n`.repeat(6000) + 'film of October\n')
  const long = fs.readFileSync(await writeReport({ downloads, title: 'Long', facts: [], logs: [path.join(downloads, 'app.log'), path.join(downloads, 'film-times.log')], folders: [], now: new Date(2026, 0, 2) }), 'utf8')
  assert.ok(long.includes('last of all') && long.includes('===== film-times.log =====\nfilm of today') && !long.includes('film of October'))
  fs.rmSync(downloads, { recursive: true })
})

test('a report holds the last starts, every failure once and only the newest film whole', () => {
  const { eachOnce, lastStarts, newestFilm } = require('../app/report.cjs')
  const starts = [1, 2, 3, 4, 5].map((n) => `--- 2026-12-0${n}T08:00:00Z clipen start\nday ${n}\n`).join('')
  const kept = lastStarts(starts)
  assert.ok(kept.startsWith('(2 earlier starts are left out') && !kept.includes('day 2') && kept.includes('day 3') && kept.includes('day 5'))
  assert.equal(lastStarts('no start in here\n'), 'no start in here\n')
  const failed = (day, id) => `[2026-12-0${day}T08:00:00Z] export: no room for ${id}\n  line 7\n\n`
  const once = eachOnce(failed(1, 'prj_0123456789abcdef') + '[2026-12-02T08:00:00Z] another\n\n' + failed(3, 'prj_fedcba9876543210'))
  assert.equal(once.match(/no room/g).length, 1)
  assert.ok(once.startsWith('[2026-12-03T08:00:00Z] (2 times since 2026-12-01T08:00:00Z) ') && once.includes('another'))
  const film = (day) => `film 2026-12-0${day} 08:00\n  title ${day}\n    seconds: ${day}\n  every call of ${day}\n`
  const { all, brief } = newestFilm(film(3) + film(2) + film(1))
  assert.ok(all.includes('every call of 3') && !all.includes('every call of 2') && all.includes('seconds: 1'))
  assert.ok(brief.includes('title 3') && !brief.includes('every call'))
  const spoken = newestFilm('film 2026-12-04 08:00\n  title\n    講話字幕的語言：翻譯（zh）；翻好 11 句，沒翻 1 句\n    字幕：放上 12 句\n    left in it: a secret\n').brief
  assert.ok(spoken.includes('沒翻 1 句') && spoken.includes('放上 12 句') && !spoken.includes('a secret'))
})

test('an app that is out listens to nothing from outside, a test version to everything', () => {
  const { TRIAL, shutDoors } = require('../app/trial.cjs')
  const { version } = require('../package.json')
  assert.equal(TRIAL, version.includes('-rc.'))
  // Packed to be tried as everybody will get it: the number of a trial, and nothing else of one.
  const as = (said) => {
    const [file, own] = [require.resolve('../app/trial.cjs'), require.resolve('../package.json')], was = require.cache[own].exports
    delete require.cache[file]; require.cache[own].exports = said
    try { return require(file) } finally { delete require.cache[file]; require.cache[own].exports = was }
  }
  assert.deepEqual([{ clipen: '1.1.13-rc.30' }, { clipen: '1.1.13-rc.30', asRelease: true }, { clipen: '1.2.0' }].map((said) => [as(said).VERSION, as(said).TRIAL]), [['1.1.13-rc.30', true], ['1.1.13-rc.30', false], ['1.2.0', false]])
  const given = () => ({ CLIPEN_FFMPEG: '/x', CLIPEN_REPO_ROOT: '/x', Clipen_Painter: '/x', CLIPEN_LANG: 'en', PATH: '/bin' })
  const started = (trial) => { const environment = given(), gone = []; shutDoors(environment, { removeSwitch: (name) => gone.push(name) }, trial); return { environment, gone } }
  assert.deepEqual(started(true), { environment: given(), gone: [] })
  const { environment, gone } = started(false)
  assert.deepEqual(environment, { CLIPEN_LANG: 'en', PATH: '/bin' })
  assert.ok(gone.includes('remote-debugging-port') && gone.includes('remote-debugging-pipe'))
})

test('damage to the program is found by comparing it with what the app carries, and only that is put back', async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
  const root = path.join(folder, 'payload')
  for (const [name, text] of [['program/a.py', 'a'], ['program/b/c.py', 'c'], ['program/.clipen-desktop', 'one'], ['python/bin/python', 'p'], ['python/lib/x', 'x']]) {
    fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true })
    fs.writeFileSync(path.join(root, name), text)
  }
  require('node:child_process').execFileSync('tar', ['-czf', path.join(root, 'python.tar.gz'), '-C', root, 'python'])
  const sha256 = require('node:crypto').createHash('sha256').update(fs.readFileSync(path.join(root, 'python.tar.gz'))).digest('hex')
  const engine = new Engine({ dataRoot: path.join(folder, 'data'), workspace: folder, environment: process.env,
    payload: { root, id: 'one', python: { tag: 'two', executable: 'bin/python', archive: 'python.tar.gz', sha256 } } })
  const older = path.join(folder, 'data', 'app', 'older')
  const packages = path.join(folder, 'data', 'runtimes', '0123456789abcdef')
  for (const one of [older, packages]) fs.mkdirSync(one, { recursive: true })
  fs.writeFileSync(path.join(packages, 'clipen-runtime.json'), JSON.stringify({ repo_root: older }))
  await engine.unpack()
  // The program of the version before goes; what it installed stays, for setup to go on with.
  assert.deepEqual([fs.existsSync(older), fs.existsSync(packages)], [false, true])
  assert.deepEqual(await engine.checkCarried(), { files: 5, broken: 0 })
  fs.writeFileSync(path.join(engine.program, 'a.py'), 'changed')
  fs.rmSync(path.join(folder, 'data', 'python', 'two', 'lib', 'x'))
  assert.equal((await engine.checkCarried()).broken, 2)
  assert.equal((await engine.checkCarried({ repair: true })).broken, 2)
  assert.deepEqual(await engine.checkCarried(), { files: 5, broken: 0 })
  assert.equal(fs.readFileSync(path.join(engine.program, 'a.py'), 'utf8'), 'a')
  // A copy of the app that is damaged itself is not copied from: it says that a new one is needed.
  const of = (text) => require('node:crypto').createHash('sha256').update(text).digest('hex')
  engine.payload.files = { 'program/a.py': of('a'), 'program/b/c.py': of('c') }
  assert.equal((await engine.checkCarried()).broken, 0)
  fs.writeFileSync(path.join(root, 'program/a.py'), 'damaged')
  await assert.rejects(engine.checkCarried({ repair: true }))
  assert.equal(fs.readFileSync(path.join(engine.program, 'a.py'), 'utf8'), 'a')
  fs.rmSync(folder, { recursive: true })
})

test('the same Python signed anew takes the place of the one there, file by file, and what was set up on it stays', async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-')), dataRoot = path.join(folder, 'data')
  /** An app whose Python was signed as `signature`; `whole` is false for one that is damaged itself. */
  const app = (id, signature, whole = true) => {
    const root = path.join(folder, id)
    for (const [name, text] of [['program/.clipen-desktop', id], ['python/bin/python3', signature], ['python/lib/x.py', 'x']]) {
      fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true })
      fs.writeFileSync(path.join(root, name), text)
    }
    require('node:child_process').execFileSync('tar', ['-czf', path.join(root, 'python.tar.gz'), '-C', root, 'python'])
    const sha256 = require('node:crypto').createHash('sha256').update(fs.readFileSync(path.join(root, 'python.tar.gz'))).digest('hex')
    if (!whole) fs.appendFileSync(path.join(root, 'python.tar.gz'), 'x')
    return new Engine({ dataRoot, workspace: folder, environment: process.env, payload: { root, id, python: { tag: 'two', executable: 'bin/python3', archive: 'python.tar.gz', sha256 } } })
  }
  const python = path.join(dataRoot, 'python', 'two'), signature = () => fs.readFileSync(path.join(python, 'bin/python3'), 'utf8')
  await app('one', 'unsigned').unpack()
  fs.writeFileSync(path.join(python, 'made-here'), 'kept')
  // As one left it that wrote no note of where its Python came from.
  fs.rmSync(path.join(dataRoot, 'python', '.two.sha256'))
  const next = app('two', 'signed once')
  await next.unpack()
  assert.equal(signature(), 'signed once')
  assert.equal((await next.checkCarried()).broken, 0)
  const after = app('three', 'signed again')
  await after.unpack()
  assert.deepEqual([signature(), fs.readFileSync(path.join(python, 'made-here'), 'utf8'), (await after.checkCarried()).broken], ['signed again', 'kept', 0])
  // Once each, not every time the app opens.
  after.comparePython = () => assert.fail('compared again')
  await after.unpack()
  await app('four', 'damaged', false).unpack()
  assert.equal(signature(), 'signed again')
  fs.rmSync(folder, { recursive: true })
})
