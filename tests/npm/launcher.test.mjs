import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const run = (...args) => runIn('zh-TW', ...args)
const runIn = (language, ...args) => spawnSync(process.execPath, ['bin/clipen.js', ...args], { encoding: 'utf8', env: { ...process.env, NO_COLOR: '1', CLIPEN_LANG: language } })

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
  // Windows can choose its speech recognition: graphics card, processor or automatic.
  assert.match(help.stdout, /^  speech .*gpu, cpu or auto/m)
  const unknown = runIn('en', 'edit')
  assert.match(unknown.stderr, /No such command: edit/)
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
