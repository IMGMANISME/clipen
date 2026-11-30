import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const run = (...args) => spawnSync(process.execPath, ['bin/clipen.js', ...args], { encoding: 'utf8', env: { ...process.env, NO_COLOR: '1' } })

// Asking the launcher about itself never prepares or downloads anything.
test('the launcher describes its commands without preparing anything', () => {
  const help = run('--help')
  assert.equal(help.status, 0, help.stderr)
  for (const command of ['install', 'codex', 'claude', 'uninstall']) assert.match(help.stdout, new RegExp(`^  ${command} `, 'm'))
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
