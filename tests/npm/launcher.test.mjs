import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

const run = (...args) => runIn('zh-TW', ...args)
const runIn = (language, ...args) => spawnSync(process.execPath, ['bin/clipen.js', ...args], { encoding: 'utf8', env: { ...process.env, NO_COLOR: '1', CLIPEN_LANG: language } })
// The same launcher as another system runs it.
const as = (platform, arch) => ['--import', `data:text/javascript,for (const [k, v] of [['platform', '${platform}'], ['arch', '${arch}']]) Object.defineProperty(process, k, { value: v })`]

// Asking the launcher about itself never prepares or downloads anything.
test('the launcher describes its commands without preparing anything', () => {
  const help = run('--help')
  assert.equal(help.status, 0, help.stderr)
  for (const command of ['install', 'codex', 'claude', 'antigravity', 'uninstall']) assert.match(help.stdout, new RegExp(`^  ${command} `, 'm'))
  const version = run('--version')
  assert.equal(version.stdout.trim(), JSON.parse(readFileSync('package.json', 'utf8')).version)
})

test('a word the launcher does not know stops it before any setup', () => {
  for (const [args, reason] of [[['edit'], '沒有這個指令'], [['codex', 'now'], '多了不需要的參數'], [['--fast'], '沒有這個選項']]) {
    const result = run(...args)
    assert.equal(result.status, 1, args.join(' '))
    assert.match(result.stderr, new RegExp(`${reason}：${args.join(' ')}`))
    assert.equal(result.stdout, '')
  }
})

test('the launcher speaks English when asked', () => {
  const help = runIn('en', '--help')
  assert.match(help.stdout, /^Usage: clipen/m)
  assert.match(help.stdout, /^  language /m)
  const unknown = runIn('en', 'edit')
  assert.match(unknown.stderr, /No such command: edit/)
})

// Windows can choose its speech recognition: graphics card, processor or automatic. A Mac has nothing to choose.
test('the help offers speech on Windows only, and a Mac still answers it', () => {
  const env = { ...process.env, NO_COLOR: '1', CLIPEN_LANG: 'en' }
  const on = (platform, arch, ...args) => spawnSync(process.execPath, [...as(platform, arch), 'bin/clipen.js', ...args], { encoding: 'utf8', env })
  assert.match(on('win32', 'x64', '--help').stdout, /^  speech .*gpu, cpu or auto/m)
  const mac = on('darwin', 'arm64', '--help')
  assert.match(mac.stdout, /^  language /m)
  assert.doesNotMatch(mac.stdout, /speech/)
  const asked = on('darwin', 'arm64', 'speech')
  assert.equal(asked.status, 0, asked.stderr)
  assert.match(asked.stdout, /this setting is for Windows/)
})

/** The launcher as on a Mac that is set up, as version `version`; `python` stands in for Clipen's own Python. */
function onAMac(python, use) {
  const folder = mkdtempSync(path.join(os.tmpdir(), 'clipen-launcher-'))
  try {
    const tag = /tag: '([^']+)'/.exec(readFileSync('bin/clipen.js', 'utf8'))[1]
    const data = path.join(folder, 'home', 'Library', 'Application Support', 'Clipen')
    const own = path.join(data, 'python', tag, 'bin', 'python3')
    mkdirSync(path.dirname(own), { recursive: true })
    writeFileSync(own, python(folder), { mode: 0o755 })
    cpSync('bin', path.join(folder, 'bin'), { recursive: true })
    symlinkSync(path.resolve('node_modules'), path.join(folder, 'node_modules'))
    const outside = Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith('CLIPEN_') && name !== 'FORCE_COLOR'))
    return use((version, args, settings = {}) => {
      writeFileSync(path.join(folder, 'package.json'), JSON.stringify({ ...JSON.parse(readFileSync('package.json', 'utf8')), version }))
      const program = path.join(data, 'app', version)
      mkdirSync(program, { recursive: true })
      writeFileSync(path.join(program, '.clipen-npm'), version)
      return spawnSync(process.execPath, [...as('darwin', 'arm64'), path.join(folder, 'bin', 'clipen.js'), ...args], { encoding: 'utf8', input: '',
        env: { ...outside, NO_COLOR: '1', HOME: path.join(folder, 'home'), CLIPEN_LANG: 'en', ...settings } })
    })
  } finally {
    rmSync(folder, { recursive: true, force: true })
  }
}
const VERSIONS = ['1.2.0', '1.2.0-rc.1']

// CLIPEN_ settings swap Clipen's parts for trying things out.
test('a release leaves out CLIPEN_ settings from outside, and a test version takes them', { skip: process.platform === 'win32' }, () => {
  onAMac(() => '#!/bin/sh\nenv\n', (start) => {
    const settings = { CLIPEN_FFMPEG: '/theirs', CLIPEN_PAINTER: '/theirs', CLIPEN_ASSUME_YES: '1', CLIPEN_LANGUAGE: 'x' }
    const taken = (version, ...args) => start(version, args, settings).stdout.split('\n').filter((line) => line.startsWith('CLIPEN_')).sort()
    assert.deepEqual(taken('1.2.0', 'codex'), ['CLIPEN_LANG=en'])
    assert.deepEqual(taken('1.2.0', 'install', '--yes'), ['CLIPEN_LANG=en'])
    assert.deepEqual(taken('1.2.0-rc.1', 'codex'), ['CLIPEN_ASSUME_YES=1', 'CLIPEN_FFMPEG=/theirs', 'CLIPEN_LANG=en', 'CLIPEN_LANGUAGE=x', 'CLIPEN_PAINTER=/theirs'])
  })
})

test('the program is told after the command that all was agreed to and that the frame is open, and nothing else changes', { skip: process.platform === 'win32' }, () => {
  onAMac(() => '#!/bin/sh\nshift 4\necho "told: $*"\n', (start) => {
    for (const version of VERSIONS) {
      for (const [given, told] of [
        [[], 'install --frame-open'], [['install'], 'install --frame-open'],
        [['--yes'], 'install --agreed --frame-open'], [['install', '--yes'], 'install --agreed --frame-open'], [['-y', 'install'], 'install --agreed --frame-open'],
        [['codex'], 'codex'], [['claude', '--detach'], 'claude --detach'], [['claude', '--detach', '--yes'], 'claude --detach --agreed'],
        [['models'], 'models'], [['models', 'back', 'speech'], 'models back speech'], [['models', 'upgrade', '--yes'], 'models upgrade --agreed'],
        ...['update', 'stop', 'report', 'uninstall', 'antigravity'].map((command) => [[command], command]),
      ]) {
        const run = start(version, given)
        assert.equal(run.status, 0, run.stderr)
        assert.equal(/^told: (.*)$/m.exec(run.stdout)?.[1], told, `${version} ${given.join(' ')}`)
      }
    }
  })
})

// Both halves together: this launcher and the start of the real installer, up to its question. Nothing is installed.
const PYTHON = ['python3', 'python'].find((name) => spawnSync(name, ['-c', 'import sys; sys.exit(sys.version_info < (3, 10))']).status === 0)
test('--yes is asked nothing by the real installer, without it the question stays, and one frame is opened', { skip: process.platform === 'win32' || !PYTHON }, () => {
  const stand = (folder) => {
    writeFileSync(path.join(folder, 'installer.py'), `import sys, types
from pathlib import Path
target = Path(sys.argv[1]).parent
# The program of this checkout, under the version that was started.
clipen = sys.modules["clipen"] = types.ModuleType("clipen")
clipen.__path__, clipen.__version__ = [${JSON.stringify(path.resolve('src', 'clipen'))}], target.name
from clipen import bootstrap, trial
assert trial.TRIAL == ("-rc." in target.name)
trial.leave_out()
bootstrap._check_free_space = lambda *_: None
bootstrap.ensure_installation = lambda _: print("agreed:", bootstrap._confirm_setup(sys.stdin, sys.stdout))
sys.exit(bootstrap.main(target, sys.argv[2:]))
`)
    return `#!/bin/sh\nshift 3\nexec ${PYTHON} -I -B -X utf8 '${path.join(folder, 'installer.py')}' "$@"\n`
  }
  onAMac(stand, (start) => {
    for (const version of VERSIONS) {
      const frames = (run) => run.stdout.split('\n').filter((line) => line.includes(`Clipen ${version}`)).length
      const agreed = start(version, ['install', '--yes'])
      assert.equal(agreed.status, 0, agreed.stderr)
      assert.match(agreed.stdout, /Agreed to the install with --yes[^]*agreed: True/)
      assert.equal(frames(agreed), 1, agreed.stdout)
      // Nobody is there to answer, so the question ends the install.
      const asked = start(version, ['install'])
      assert.equal(asked.status, 1)
      assert.match(asked.stderr, /First-time setup needs confirming/)
      assert.doesNotMatch(asked.stdout, /agreed: True/)
      assert.equal(frames(asked), 1, asked.stdout)
    }
    // Saying yes from outside counts in a test version only.
    assert.equal(start('1.2.0', ['install'], { CLIPEN_ASSUME_YES: '1' }).status, 1)
    assert.equal(start('1.2.0-rc.1', ['install'], { CLIPEN_ASSUME_YES: '1' }).status, 0)
  })
})

// An AI setting Clipen up for a person: agree up front, run it in the background, close it later.
test('the launcher offers --yes, --detach and stop', () => {
  const help = run('--help')
  assert.equal(help.status, 0, help.stderr)
  assert.match(help.stdout, /^  -y, --yes /m)
  assert.match(help.stdout, /^  stop /m)
  assert.match(help.stdout, /clipen claude --detach/)
})

// The spinner's library leaves a Windows console in raw mode, where the installer's question never sees
// Enter; the launcher hands the terminal back in line mode before starting Clipen's own program.
test('the terminal is back in line mode before Clipen\'s program reads from it', () => {
  const source = readFileSync('bin/clipen.js', 'utf8')
  const release = source.indexOf('releaseInput()\n  const run = spawnSync(python')
  assert.ok(release > 0, 'releaseInput() runs right before the program starts')
  const body = source.slice(source.indexOf('function releaseInput()'), source.indexOf('function releaseInput()') + 300)
  assert.match(body, /setRawMode\(false\)/)
  assert.match(body, /stdin\.pause\(\)/)
})
