// An app opened by its icon does not get the PATH a terminal has, so the AI programs a person installed there
// would look missing. This finds them the way a terminal would.
const { execFile } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { WINDOWS } = require('./places.cjs')

// Besides PATH, only what Clipen itself passes on to the AI programs (providers/codex.py, claude.py, antigravity.py).
const TAKEN = ['PATH', 'LANG', 'LC_ALL', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY',
  'GOOGLE_API_KEY', 'ALL_PROXY', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'SSL_CERT_DIR', 'SSL_CERT_FILE']
const MARK = '__CLIPEN_ENVIRONMENT__'
const PROGRAMS = { claude: 'claude', codex: 'codex', antigravity: 'agy' }

const run = (file, args, options) => new Promise((resolve) => {
  const child = execFile(file, args, { timeout: 10_000, maxBuffer: 4e6, windowsHide: true, killSignal: 'SIGKILL', ...options },
    (error, stdout) => resolve(error && !stdout ? '' : String(stdout)))
  child.stdin?.end()
})

function readShell(output) {
  const [, block] = output.split(MARK)
  const found = {}
  for (const line of (block ?? '').split('\n')) {
    const at = line.indexOf('=')
    if (at > 0 && TAKEN.includes(line.slice(0, at))) found[line.slice(0, at)] = line.slice(at + 1)
  }
  return found
}

async function fromShell(env) {
  let shell = env.SHELL
  try { shell = os.userInfo().shell || shell } catch { /* The environment's own answer is kept. */ }
  if (!shell || !fs.existsSync(shell)) shell = '/bin/zsh'
  // Interactive and login, so both .zprofile and .zshrc are read; `env` prints alike from every shell.
  return readShell(await run(shell, ['-ilc', `echo ${MARK}; /usr/bin/env; echo ${MARK}`],
    { env: { ...env, DISABLE_AUTO_UPDATE: 'true', TERM: 'dumb' } }))
}

/** Windows gives an app the PATH of when the person signed in; what was installed since is in the registry. */
async function fromRegistry(env) {
  const powershell = path.join(env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const output = await run(powershell, ['-NoProfile', '-NonInteractive', '-Command',
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; [Environment]::GetEnvironmentVariable('Path','User'); [Environment]::GetEnvironmentVariable('Path','Machine')"], { env })
  return { PATH: output.split(/\r?\n/).filter(Boolean).join(';') }
}

/** Where the AI programs are usually installed, for a shell that could not be asked. */
function usual(env, home) {
  if (WINDOWS) {
    const local = env.LOCALAPPDATA || path.join(home, 'AppData', 'Local')
    // Where each AI's own installer puts it, then npm's and WinGet's.
    return [path.join(home, '.local', 'bin'), path.join(local, 'Programs', 'OpenAI', 'Codex', 'bin'), path.join(local, 'agy', 'bin'),
      path.join(env.APPDATA || path.join(home, 'AppData', 'Roaming'), 'npm'), path.join(local, 'Microsoft', 'WinGet', 'Links')]
  }
  return ['/opt/homebrew/bin', '/usr/local/bin', path.join(home, '.local', 'bin'), path.join(home, '.claude', 'local'),
    path.join(home, '.npm-global', 'bin'), path.join(home, '.volta', 'bin'), path.join(home, '.bun', 'bin')]
}

function joinPaths(...lists) {
  const seen = new Set()
  return lists.flat().filter((entry) => {
    const key = WINDOWS ? entry?.toLowerCase().replace(/\\+$/, '') : entry
    if (!entry || seen.has(key)) return false
    seen.add(key)
    return true
  }).join(path.delimiter)
}

/** The environment Clipen runs in: this app's own, with PATH and the AI programs' settings as a terminal has them. */
async function terminalEnvironment(env = process.env, home = os.homedir()) {
  const found = WINDOWS ? await fromRegistry(env) : await fromShell(env)
  const merged = { ...env }
  // Windows calls it Path; two spellings in one environment would leave it to chance which one counts.
  const own = Object.keys(env).filter((name) => name.toUpperCase() === 'PATH')
  for (const name of own) delete merged[name]
  for (const name of ['ELECTRON_RUN_AS_NODE', 'NODE_OPTIONS', 'NODE_ENV']) delete merged[name]
  const split = (value) => (value ?? '').split(path.delimiter)
  return { ...merged, ...found, PATH: joinPaths(split(found.PATH), split(env[own[0]]), usual(env, home)) }
}

/** Which of the AI programs are installed: { claude: '/path' | null, … }. */
function findPrograms(environment) {
  const endings = WINDOWS ? (environment.PATHEXT || '.COM;.EXE;.BAT;.CMD').split(';') : ['']
  const find = (name) => {
    for (const folder of environment.PATH.split(path.delimiter)) {
      for (const ending of endings) {
        const file = path.join(folder, name + ending.toLowerCase())
        try {
          fs.accessSync(file, fs.constants.X_OK)
          if (fs.statSync(file).isFile()) return file
        } catch { /* Not here. */ }
      }
    }
    return null
  }
  return Object.fromEntries(Object.entries(PROGRAMS).map(([id, name]) => [id, find(name)]))
}

module.exports = { terminalEnvironment, findPrograms, readShell, joinPaths, MARK }
