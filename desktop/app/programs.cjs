// Getting an AI program and signing in to it, without a terminal. Each is installed by its maker's own installer,
// from its maker's own address, only when the person asks. Signing in is between that program and the browser:
// nothing it prints is shown, kept or logged here, since it may hold a sign-in link.
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { WINDOWS } = require('./places.cjs')
const { t } = require('./words.cjs')

// `signedIn` ends with 0 only when signed in. Sources: code.claude.com/docs/en/setup, github.com/openai/codex,
// antigravity.google/docs/cli/install.
const PROGRAMS = {
  claude: {
    title: 'Claude Code', maker: 'Anthropic', guide: 'https://claude.com/claude-code',
    script: 'https://claude.ai/install.sh', shell: 'bash', powershell: 'https://claude.ai/install.ps1',
    signIn: ['auth', 'login'], signedIn: ['auth', 'status'], update: ['update'],
  },
  codex: {
    title: 'Codex', maker: 'OpenAI', guide: 'https://github.com/openai/codex',
    script: 'https://chatgpt.com/codex/install.sh', shell: 'sh', powershell: 'https://chatgpt.com/codex/install.ps1',
    environment: { CODEX_NON_INTERACTIVE: '1' },
    signIn: ['login'], signedIn: ['login', 'status'], update: ['update'],
  },
  antigravity: {
    title: 'Antigravity', maker: 'Google', guide: 'https://antigravity.google',
    script: 'https://antigravity.google/cli/install.sh', shell: 'bash', powershell: 'https://antigravity.google/cli/install.ps1',
    signIn: ['login'], signedIn: ['login', '--status'], update: ['update'],
    // Older ones have no such command; there the program itself asks when it is opened in a window.
    signInSince: /^\s*login\b/m,
  },
}

/** How to start a file of a program. What npm installs on Windows is a .cmd, which only cmd.exe runs. */
function startOf(file, args, windows = WINDOWS) {
  if (!windows || !/\.(cmd|bat)$/i.test(file)) return { file, args, options: {} }
  return { file: process.env.ComSpec || 'cmd.exe', args: ['/d', '/s', '/c', `""${file}" ${args.join(' ')}"`], options: { windowsVerbatimArguments: true } }
}

/** The maker's installer, fetched whole before any of it runs. */
function installerOf(id, windows = WINDOWS) {
  const { script, shell, powershell } = PROGRAMS[id]
  if (windows) {
    return {
      file: path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe'),
      args: ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', [
        "$ErrorActionPreference = 'Stop'", "$ProgressPreference = 'SilentlyContinue'", '[Console]::OutputEncoding = [Text.Encoding]::UTF8',
        '[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12',
        `$script = Invoke-RestMethod -UseBasicParsing '${powershell}'`, "$ErrorActionPreference = 'Continue'", 'Invoke-Expression $script',
      ].join('; ')],
    }
  }
  return {
    file: '/bin/sh',
    args: ['-c', `f=$(mktemp) && trap 'rm -f "$f"' EXIT && curl -fsSL --proto '=https' --retry 2 -o "$f" '${script}' && ${shell} "$f"`],
  }
}

/** Start one of them hidden. `child.done` gives its exit code; `end()` stops it and all it started. */
function start({ file, args, options = {} }, environment, each = () => {}) {
  const child = spawn(file, args, { cwd: os.homedir(), env: environment, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true, detached: !WINDOWS, ...options })
  // Left open: a program waiting for its browser may take the end of its input for a no.
  child.stdin.on('error', () => {})
  for (const stream of [child.stdout, child.stderr]) stream.setEncoding('utf8').on('data', each)
  child.done = new Promise((resolve) => {
    child.once('error', () => resolve(-1))
    child.once('exit', (code) => resolve(code ?? -1))
  })
  child.end = () => {
    if (!WINDOWS) { try { process.kill(-child.pid, 'SIGKILL') } catch { /* Already gone. */ } return }
    spawn(path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'taskkill.exe'), ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }).on('error', () => {})
  }
  return child
}

const install = (id, environment, each) => start(installerOf(id), { ...environment, ...PROGRAMS[id].environment }, each)
const update = (id, file, environment, each) => start(startOf(file, PROGRAMS[id].update), environment, each)
const signIn = (id, file, environment) => start(startOf(file, PROGRAMS[id].signIn), environment)

/** Run one of a program's own questions: { code, output }, code null when it did not answer in time. */
async function ask(file, args, environment, wait = 20_000) {
  let output = ''
  const child = start(startOf(file, args), environment, (text) => { output += text })
  child.stdin.end()
  const code = await Promise.race([child.done, new Promise((resolve) => setTimeout(resolve, wait, null))])
  if (code === null) child.end()
  return { code, output }
}
const signedIn = async (id, file, environment) => (await ask(file, PROGRAMS[id].signedIn, environment)).code === 0
async function canSignInHidden(id, file, environment) {
  const since = PROGRAMS[id].signInSince
  return !since || since.test((await ask(file, ['--help'], environment)).output)
}

/** The words of a small file that signs in inside a window of the system's own, for when the browser way does not
 *  work: some browsers show a code that has to be pasted back, and that belongs in the program, not in this app. */
function windowFile(file, args, environment, windows = WINDOWS) {
  const words = t('登入好了就可以關掉這個視窗，回到 Clipen。', 'Once you are signed in, close this window and go back to Clipen.')
  if (windows) {
    const safe = (text) => text.replaceAll('%', '%%')
    return ['@echo off', 'chcp 65001 >nul', 'title Clipen', `call "${safe(file)}" ${args.join(' ')}`, 'echo.', `echo ${words}`, 'pause >nul', ''].join('\r\n')
  }
  const quote = (text) => `'${text.replaceAll("'", "'\\''")}'`
  const kept = ['PATH', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR'].filter((name) => environment[name]).map((name) => `export ${name}=${quote(environment[name])}`)
  return ['#!/bin/bash', 'clear', ...kept, [quote(file), ...args].join(' '), 'echo', `echo ${quote(words)}`, ''].join('\n')
}
async function writeWindowFile(id, file, environment, folder) {
  const args = await canSignInHidden(id, file, environment) ? PROGRAMS[id].signIn : []
  const target = path.join(folder, WINDOWS ? 'sign-in.cmd' : 'sign-in.command')
  await fs.promises.writeFile(target, windowFile(file, args, environment), { mode: 0o700 })
  return target
}

module.exports = { PROGRAMS, install, update, signIn, signedIn, canSignInHidden, writeWindowFile, startOf, installerOf, windowFile }
