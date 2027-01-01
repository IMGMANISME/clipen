// Clipen itself: unpacking the program and Python the app carries, setting Clipen up the first time, and
// starting and stopping its local server. The server ends when this app does, however this app ends.
const { spawn, execFile } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const { promisify } = require('node:util')
const { WINDOWS } = require('./places.cjs')
const { t, spoken } = require('./words.cjs')

const PROGRAM_MARK = '.clipen-desktop'
const FILES = 'CLIPEN_FILES '
const PROBLEM = 'CLIPEN_PROBLEM '
const ASK = 'CLIPEN_ASK '
const READY = /^CLIPEN_READY url=(http:\/\/localhost:\d{1,5}) provider=(\S+) state=(\S+)/
// Closing Clipen waits this long for its work to be put away (the server itself gives open pages 5 seconds).
const STOP_WAIT_MS = 25_000

const digest = async (file) => {
  const hash = crypto.createHash('sha256')
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk)
  return hash.digest('hex')
}

/** Build a folder beside its final place and move it in whole, so a half-made one is never used. */
async function inPlace(target, make) {
  if (fs.existsSync(target)) return
  await fs.promises.mkdir(path.dirname(target), { recursive: true, mode: 0o700 })
  const staging = `${target}.staging-${process.pid}`
  await fs.promises.rm(staging, { recursive: true, force: true })
  try {
    await make(staging)
    await fs.promises.rename(staging, target)
  } catch (error) {
    await fs.promises.rm(staging, { recursive: true, force: true })
    throw error
  }
}

function endTree(pid) {
  if (WINDOWS) {
    return promisify(execFile)(path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'taskkill.exe'),
      ['/PID', String(pid), '/T', '/F'], { windowsHide: true, timeout: 10_000 }).catch(() => {})
  }
  // Started as the leader of its own group, so this reaches everything it started in it.
  try { process.kill(-pid, 'SIGKILL') } catch { /* Already gone. */ }
  return Promise.resolve()
}

class Engine {
  /** `chosen`: the person picked this workspace, perhaps on a disk that is not always there, so it is never made
   *  again by itself where that disk would be. */
  constructor({ dataRoot, payload, workspace, chosen = false, environment, log = () => {}, ask = fetch, drawingRoom = null, pickFolder = null }) {
    // `ask` fetches as the window does, with its session: Clipen tells nobody else what it is doing.
    Object.assign(this, { dataRoot, payload, workspace, chosen, environment, log, ask, drawingRoom, pickFolder })
    this.program = path.join(dataRoot, 'app', payload.id)
    this.python = path.join(dataRoot, 'python', payload.python.tag, ...payload.python.executable.split('/'))
    // Which archive the Python there came from, beside it.
    this.pythonNote = path.join(dataRoot, 'python', `.${payload.python.tag}.sha256`)
    this.child = null
    this.helper = null
    this.server = null
  }

  /** Copy out what the app carries. The program must not run from inside the app: macOS may move an app it does
   *  not trust yet to a random place each time it opens, and Clipen's setup is tied to where its program is. */
  async unpack() {
    const { root, python } = this.payload
    await inPlace(path.join(this.dataRoot, 'python', python.tag), async (staging) => {
      const archive = path.join(root, python.archive)
      if (await digest(archive) !== python.sha256) throw incomplete()
      await this.unpackPython(staging)
      await fs.promises.writeFile(this.pythonNote, python.sha256)
    })
    await this.renewPython()
    await this.addLibraries()
    await inPlace(this.program, (staging) => fs.promises.cp(path.join(root, 'program'), staging, { recursive: true }))
    if (!fs.existsSync(path.join(this.program, PROGRAM_MARK))) throw incomplete()
    await this.dropOlder()
  }

  async unpackPython(folder) {
    const archive = path.join(this.payload.root, this.payload.python.archive)
    await fs.promises.mkdir(folder, { recursive: true })
    // Windows' own tar: another tar on the PATH (Git's) reads C:\ as a remote host.
    const tar = WINDOWS ? path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe') : '/usr/bin/tar'
    const unpacking = promisify(execFile)(tar, ['-xzf', WINDOWS ? archive : '-', '-C', folder, '--strip-components', '1'], { windowsHide: true })
    // Handed over as a stream: macOS' tar may pass the "downloaded" mark of an archive on to what it unpacks,
    // and would then stop this Python, although the person has just allowed the app it came in.
    if (!WINDOWS) fs.createReadStream(archive).pipe(unpacking.child.stdin).on('error', () => {})
    await unpacking
  }

  /** Each signed app for the Mac brings the same Python signed anew, with other bytes in its programs. It is put in the place of the one
   *  there, file by file: what was set up on it goes on, and the check of the files finds what this app brought. */
  async renewPython() {
    const { tag, sha256, archive } = this.payload.python
    if (await fs.promises.readFile(this.pythonNote, 'utf8').catch(() => '') === sha256) return
    try {
      if (await digest(path.join(this.payload.root, archive)) !== sha256) throw incomplete()
      const { broken } = await this.comparePython({ files: 0, broken: [], repair: true })
      this.log(`python ${tag}: ${broken.length} files of this app's own put in place\n`)
      await fs.promises.writeFile(this.pythonNote, sha256)
    } catch (error) { this.log(`python ${tag} stays as it was: ${error.message}\n`) }
  }

  /** Compare what is under `from` with the same under `to`, added to `found`: { files, broken, repair }. */
  async compare(from, to, found) {
    for (const entry of await fs.promises.readdir(from, { recursive: true, withFileTypes: true })) {
      if (!entry.isFile()) continue
      const file = path.join(entry.parentPath, entry.name)
      const name = path.relative(from, file)
      // What Python keeps of a file it has read: it writes that anew by itself, and its archive carries some that it always does.
      if (name.split(path.sep).includes('__pycache__')) continue
      const copy = path.join(to, name)
      found.files += 1
      const same = await Promise.all([digest(file), digest(copy)]).then(([one, other]) => one === other, () => false)
      if (same) continue
      found.broken.push(copy)
      if (!found.repair) { this.log(`not whole: ${copy}\n`); continue }
      await fs.promises.mkdir(path.dirname(copy), { recursive: true })
      await fs.promises.copyFile(file, `${copy}.new`)
      await fs.promises.rename(`${copy}.new`, copy)
    }
    if (found.repair) {
      for (const entry of await fs.promises.readdir(to, { recursive: true, withFileTypes: true })) {
        if (entry.isDirectory() && entry.name === '__pycache__') await fs.promises.rm(path.join(entry.parentPath, entry.name), { recursive: true, force: true })
      }
    }
    return found
  }

  async comparePython(found) {
    const fresh = path.join(this.dataRoot, 'python', `.check-${process.pid}`)
    try {
      await fs.promises.rm(fresh, { recursive: true, force: true })
      await this.unpackPython(fresh)
      return await this.compare(fresh, path.join(this.dataRoot, 'python', this.payload.python.tag), found)
    } finally { await fs.promises.rm(fresh, { recursive: true, force: true }) }
  }

  /** Compare the program and Python that were copied out with what the app carries, and with `repair` put right the
   *  files that differ: { files, broken }. Clipen must be closed for that. */
  async checkCarried({ repair = false } = {}) {
    const { root, python } = this.payload
    if (await digest(path.join(root, python.archive)) !== python.sha256) throw incomplete()
    // What is put back comes from the app: when that is damaged itself, only a new copy of the app helps.
    for (const [name, sha256] of Object.entries(this.payload.files ?? {})) {
      if (await digest(path.join(root, ...name.split('/'))).catch(() => null) !== sha256) { this.log(`the app's own copy is not whole: ${name}\n`); throw incomplete() }
    }
    const found = await this.comparePython({ files: 0, broken: [], repair })
    await this.compare(path.join(root, 'program'), this.program, found)
    if (python.libraries?.length) {
      for (const name of python.libraries) {
        const [from, to] = [path.join(root, 'libraries', name), path.join(path.dirname(this.python), name)]
        found.files += 1
        if (await Promise.all([digest(from), digest(to)]).then(([one, other]) => one === other, () => false)) continue
        found.broken.push(to)
        if (repair) await fs.promises.copyFile(from, to)
      }
    }
    return { files: found.files, broken: found.broken.length }
  }

  /** `clipen desktop-files` (src/clipen/desktop_files.py): what was downloaded, whether it is whole, putting it right
   *  and removing a part. `progress` hears { part, percent } or { part, waiting }. */
  async files(step, id, progress = () => {}) {
    const child = this.spawn(['desktop-files', step, ...(id ? [id] : [])], { env: this.speaking() })
    this.helper = child
    let answer = null
    let problem = null
    const seen = []
    this.lines(child, (line) => {
      if (!line.startsWith(FILES)) { seen.push(line); return }
      const told = JSON.parse(line.slice(FILES.length))
      if (told.part !== undefined) progress(told)
      else if (told.problem) problem = told.problem
      else answer = told
    })
    child.stdin.end()
    const code = await child.done
    if (this.helper === child) this.helper = null
    if (child.stopping) return null
    if (code !== 0) throw Object.assign(new Error(plain(seen).filter((line, at, all) => !/^Clipen \d[\d.]*$/.test(line) && line !== all[at - 1]).slice(-4).join('\n') || t('沒有做完。', 'It did not finish.')), { kind: problem })
    return answer ?? {}
  }

  /** `clipen models` (src/clipen/local_models/upgrade.py): the models in use, changing over to a newer one or back.
   *  Answers { models }, { changed } or, when the one in use stays, { kept }. `progress` hears { part, percent }. */
  async models(step, job, progress = () => {}) {
    const child = this.spawn(['models', step, ...(job ? [job] : [])], { env: this.speaking() })
    this.helper = child
    let answer = {}
    const seen = []
    this.lines(child, (line) => {
      if (!line.startsWith(FILES)) { seen.push(line); return }
      const told = JSON.parse(line.slice(FILES.length))
      if (told.part !== undefined) progress(told)
      else answer = told
    })
    child.stdin.end()
    const code = await child.done
    if (this.helper === child) this.helper = null
    if (child.stopping) return null
    if (code !== 0) throw new Error(plain(seen).slice(-4).join('\n') || t('沒有做完。', 'It did not finish.'))
    return answer
  }

  /** Which part of a Windows computer recognises speech from now on: gpu or cpu. Setup then fetches that kind. */
  async speech(device) {
    const child = this.spawn(['speech', device], { env: this.speaking() })
    this.lines(child, () => {})
    child.stdin.end()
    if (await child.done !== 0) throw new Error(t('沒有換成。', 'It was not changed.'))
  }

  /** End a check of the files; nothing is changed by one, so it may stop anywhere. */
  async stopHelper() {
    const child = this.helper
    if (!child) return
    child.stopping = true
    await endTree(child.pid)
    await child.done
  }

  /** Microsoft's C++ runtime, which speech recognition and cutting out need and a new Windows lacks. Beside this
   *  Python, which Windows looks in first, so nothing is installed for the whole computer. Also for a Python that an
   *  earlier version of the app unpacked without it. */
  async addLibraries() {
    for (const name of this.payload.python.libraries ?? []) {
      const target = path.join(path.dirname(this.python), name)
      if (fs.existsSync(target)) continue
      const staging = `${target}.staging-${process.pid}`
      await fs.promises.copyFile(path.join(this.payload.root, 'libraries', name), staging)
      await fs.promises.rename(staging, target)
    }
  }

  /** The program an earlier version of the app left. The runtime it installed stays: setup takes it over for this
   *  version (src/clipen/runtime_renewal.py) and clears away what is left. */
  async dropOlder() {
    const folder = path.join(this.dataRoot, 'app')
    for (const name of await fs.promises.readdir(folder).catch(() => [])) {
      if (name !== this.payload.id) await fs.promises.rm(path.join(folder, name), { recursive: true, force: true }).catch(() => {})
    }
  }

  /** Whether the Clipen that is open would find this program: it keeps the PATH it was started with. */
  reaches(file) { return (this.served?.PATH ?? '').split(path.delimiter).includes(path.dirname(file)) }

  spawn(args, options = {}) {
    this.log(`\n--- ${new Date().toISOString()} clipen ${args.join(' ')}\n`)
    const child = spawn(this.python, ['-I', '-X', 'utf8', path.join(this.program, 'clipen'), ...args], {
      cwd: this.dataRoot,
      env: this.environment,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
      detached: !WINDOWS,
      ...options,
    })
    child.stdin.on('error', () => {}) // It may end first; there is nothing left to tell it.
    child.done = new Promise((resolve) => {
      child.once('error', (error) => { this.log(`${error.message}\n`); resolve(-1) })
      child.once('close', (code, signal) => resolve(code ?? signal ?? -1))
    })
    return child
  }

  /** What Clipen prints is shown on this app's own screens, so it speaks their language. */
  speaking() { return { ...this.environment, CLIPEN_LANG: spoken() } }

  /** Every line the child prints, as it comes; also into the log. */
  lines(child, each) {
    for (const stream of [child.stdout, child.stderr]) {
      let rest = ''
      stream.setEncoding('utf8')
      stream.on('data', (text) => {
        this.log(text)
        const parts = (rest + text).split(/\r?\n/)
        rest = parts.pop()
        parts.forEach(each)
      })
      stream.on('end', () => { if (rest) each(rest) })
    }
  }

  async status() {
    const child = this.spawn(['desktop-status'], { env: this.speaking() })
    const seen = []
    this.lines(child, (line) => seen.push(line))
    child.stdin.end()
    await child.done
    const answer = seen.find((line) => line.startsWith('{'))
    if (!answer) throw new Error(plain(seen).slice(-4).join('\n') || t('Clipen 的程式沒有回應。', 'Clipen did not answer.'))
    return JSON.parse(answer)
  }

  /** Download and set up what Clipen needs. `progress({ step, percent })` follows the installer's own lines. */
  async setup(progress) {
    const child = this.spawn(['install', '--yes'], { env: this.speaking() })
    this.child = child
    const seen = []
    let begun = false
    let kind = null
    this.lines(child, (line) => {
      if (line.startsWith(PROBLEM)) { kind = line.slice(PROBLEM.length).trim(); return }
      const text = tidy(line)
      if (!text) return
      seen.push(text)
      // Until the install is agreed to, the installer prints its terminal notes; the steps come after.
      if (text.includes('--yes')) { begun = true; return }
      if (/^(安裝完成|Installed\.)/.test(text)) begun = false
      if (!begun) return
      const measured = /(\d{1,3})%\s*(.*)/.exec(text)
      progress({ step: (measured ? measured[2] : text) || null, percent: measured ? Math.min(100, Number(measured[1])) : null })
    })
    child.stdin.end()
    const code = await child.done
    this.child = null
    // Whether it was the internet or the disk is known; the words are then the screen's own.
    if (code !== 0) throw Object.assign(new Error(plain(seen).slice(-4).join('\n') || t('準備時停住了。', 'Setup stopped.')), { kind })
  }

  /** Start Clipen with this AI; resolves once it serves: { url, provider, state }. */
  async start(provider, onEnd = () => {}, { model, port } = {}) {
    if (!this.chosen) await fs.promises.mkdir(this.workspace, { recursive: true })
    for (let attempt = 0; ; attempt++) {
      const child = this.spawn([provider], {
        cwd: this.workspace,
        env: {
          ...this.environment,
          // Clipen has the app draw what the AI paints: it can use the graphics card (paint.cjs).
          CLIPEN_PAINTER: process.execPath,
          // Picking a folder happens in this app's own window, which is there at once (src/clipen/app_window.py).
          ...(this.pickFolder ? { CLIPEN_APP_ASKS: '1' } : {}),
          ...(this.drawingRoom ? { CLIPEN_DRAWING_ROOM: this.drawingRoom } : {}),
          ...(port ? { CLIPEN_APP_PORT: String(port) } : {}),
          // Picked together with this AI: a name, or null for the AI's own setting.
          ...(model === undefined ? {} : { CLIPEN_APP_MODEL: model ?? '' }),
        },
      })
      this.child = child
      const seen = []
      const ready = new Promise((resolve) => this.lines(child, (line) => {
        if (line.startsWith(ASK)) { void this.answer(child, line); return }
        seen.push(line)
        const match = READY.exec(line)
        if (match) resolve({ url: match[1], provider: match[2], state: match[3] })
      }))
      const server = await Promise.race([ready, child.done.then(() => null)])
      // One from before that is still closing answers for itself and this one ends at once: let it finish first.
      const ended = server && await Promise.race([child.done.then(() => true), new Promise((r) => setTimeout(r, 400, false))])
      if (server && !ended) {
        this.server = server
        this.served = this.environment
        child.done.then((code) => {
          if (this.child === child) { this.child = null; this.server = null }
          onEnd(code, child.stopping === true)
        })
        return server
      }
      this.child = null
      if (!server || attempt >= 2) throw new Error(plain(seen).slice(-4).join('\n') || t('Clipen 沒有啟動。', 'Clipen did not start.'))
      const stop = this.spawn(['stop'])
      this.lines(stop, () => {})
      stop.stdin.end()
      await stop.done
    }
  }

  /** What Clipen has the person asked in this app's window goes back to it as one line. */
  async answer(child, line) {
    let asked = null, picked = null
    try {
      asked = JSON.parse(line.slice(ASK.length))
      picked = await this.pickFolder(String(asked.folder))
    } catch (error) { this.log(`asking: ${error.message}\n`) }
    if (asked?.id && child.stdin.writable) child.stdin.write(`${JSON.stringify({ id: asked.id, path: picked ?? '' })}\n`)
  }

  /** The chosen workspace is on a disk that is not connected, or was moved away. */
  get missing() { return this.chosen && !fs.existsSync(this.workspace) }

  projectCount() {
    try {
      return fs.readdirSync(path.join(this.workspace, '.clipen', 'projects')).filter((name) => /^prj_[0-9a-f]{32}$/.test(name)).length
    } catch { return 0 }
  }

  /** 'desktop-move' copies every project to another folder and checks the copies; 'desktop-forget' then removes the
   *  old ones (projects/moving.py). Clipen must not be running. */
  async move(step, from, to, progress = () => {}) {
    const child = this.spawn([step, from, to], { env: this.speaking() })
    this.child = child
    let last = {}
    this.lines(child, (line) => {
      if (!line.startsWith('CLIPEN_MOVE ')) return
      last = JSON.parse(line.slice('CLIPEN_MOVE '.length))
      if (last.percent !== undefined) progress(last.percent)
    })
    child.stdin.end()
    const code = await child.done
    this.child = null
    if (code !== 0) throw new Error(last.error ?? t('沒有搬完，作品都還在原來的位置。', 'The move did not finish. Your projects are all still where they were.'))
  }

  /** What closing would cut short: { editing, exporting }. Null when Clipen gave no answer. */
  async busy() {
    if (!this.server) return { editing: false, exporting: false }
    return this.get('/api/system/work')
  }

  /** One of the running Clipen's own answers, or null. */
  async get(address) {
    try {
      const response = await this.ask(this.server.url + address, { signal: AbortSignal.timeout(3000) })
      return response.ok ? await response.json() : null
    } catch { return null }
  }

  /** Close what is running: the server puts its work away when its input ends; setup is simply ended. */
  async stop() {
    const child = this.child
    if (!child) return
    child.stopping = true
    child.stdin.end()
    if (this.server) {
      const closed = await Promise.race([child.done.then(() => true), new Promise((r) => setTimeout(r, STOP_WAIT_MS, false))])
      if (closed) return
    }
    await endTree(child.pid)
    await Promise.race([child.done, new Promise((r) => setTimeout(r, 5000))])
  }
}

const incomplete = () => new Error(t('這份 app 不完整，請重新下載再安裝一次。', 'This copy of the app is incomplete. Download it and install it again.'))

/** A line of Clipen's terminal output without colours, frames and symbols. */
function tidy(line) {
  // eslint-disable-next-line no-control-regex
  return line.replace(/\u001b\[[0-9;?]*[A-Za-z]|\u001b\]8;;.*?\u001b\\/g, '').replace(/^[\s│┌└├◇◆◒◐◓◑■▲●✗✓─╮╯╭╰]+/u, '').replace(/[\s│╮╯─]+$/u, '')
}
const plain = (lines) => lines.map(tidy).filter((line) => line && !line.startsWith('CLIPEN_'))

module.exports = { Engine, tidy, READY }
