// Replacing the app with a newer one by itself, only with a file that surely comes from who made the running one. Where
// that cannot be told, window.cjs sends the person to the download.
//
// On Windows Clipen's own key tells: the release has a note signed with it that names the version, the size and the SHA-256
// of the installer (update-note.cjs). A Windows certificate has no say in it, so an app without one updates itself, and one
// can be added or changed later without anybody noticing. Until the keys are filled in (update-keys.cjs) it is as before:
// both files have to carry the same certificate.
//
// On a Mac Apple's signature tells: both apps are signed with the same Developer ID. Squirrel (which Electron brings) compares
// the two once more itself before it swaps them, and takes no app that is not signed, whatever else vouches for it.
const { execFile, spawn } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { MAC, WINDOWS } = require('./places.cjs')
const KEYS = require('./update-keys.cjs')
const { Wrong, isKey, readNote } = require('./update-note.cjs')

const run = (file, args, options) => new Promise((resolve) => {
  execFile(file, args, { timeout: 120_000, maxBuffer: 4e6, windowsHide: true, ...options }, (error, stdout, stderr) => resolve({ ok: !error, stdout: String(stdout), stderr: String(stderr) }))
})

/** Asked of Windows itself: { signer, version } of a program, with no signer unless its signature is whole and trusted. */
async function askWindows(file, env = process.env) {
  const powershell = path.join(env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const environment = { ...env, CLIPEN_FILE: file }
  // Set by a newer PowerShell this was started from; the old one then finds none of its own commands.
  for (const name of Object.keys(environment)) if (name.toUpperCase() === 'PSMODULEPATH') delete environment[name]
  const { ok, stdout } = await run(powershell, ['-NoProfile', '-NonInteractive', '-Command', [
    "$ErrorActionPreference = 'Stop'", '[Console]::OutputEncoding = [Text.Encoding]::UTF8',
    '$s = Get-AuthenticodeSignature -LiteralPath $env:CLIPEN_FILE', '$v = (Get-Item -LiteralPath $env:CLIPEN_FILE).VersionInfo.ProductVersion',
    'ConvertTo-Json @{ status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject; version = [string]$v }'].join('; ')], { env: environment })
  return readWindows(ok ? stdout : '')
}

function readWindows(output) {
  try {
    const { status, subject, version } = JSON.parse(output)
    return { signer: status === 'Valid' && subject ? subject : null, version: String(version).trim() }
  } catch { return { signer: null, version: null } }
}

/** Asked of macOS itself: the developer's team, for an app whose signature is whole; null for one signed "ad hoc". */
async function askMac(bundle) {
  if (!(await run('/usr/bin/codesign', ['--verify', '--strict', bundle])).ok) return null
  return readMac((await run('/usr/bin/codesign', ['-dv', '--verbose=2', bundle])).stderr)
}

const readMac = (output) => {
  const team = /^TeamIdentifier=([A-Z0-9]{10})$/m.exec(output)?.[1]
  return team && /^Authority=Developer ID Application: /m.test(output) ? team : null
}

/** The running app's bundle on a Mac, or its program on Windows. */
const own = (program = process.execPath) => (MAC ? path.resolve(program, '..', '..', '..') : program)

/** Who signed the running app, or null when it may not replace itself: not signed, or somewhere it cannot be replaced. */
async function signerOf(program = process.execPath) {
  const file = own(program)
  try {
    if (MAC) {
      // Opened straight from the download, macOS runs it from a hidden read-only copy.
      if (!file.endsWith('.app') || file.includes('/AppTranslocation/')) return null
      fs.accessSync(path.dirname(file), fs.constants.W_OK)
      return await askMac(file)
    }
    return WINDOWS ? (await askWindows(file)).signer : null
  } catch { return null }
}

/** Whether the version found may be installed by itself, and what its file has to be then: {} for as GitHub says, with the
 *  signer compared later; { size, sha256, noted } as Clipen's own note says; { manual } where nothing vouches for it. Throws
 *  `Wrong` when the note and the file do not belong together: that file is to be handed to nobody. */
async function vouched(update, { signer = signerOf, keys = KEYS, platform = process.platform, ask = fetch } = {}) {
  if (platform !== 'win32' || !keys.some(isKey)) return (await signer()) ? {} : { manual: true }
  if (!update.note) return { manual: true }
  const response = await ask(update.note, { headers: { 'User-Agent': 'Clipen' }, signal: AbortSignal.timeout(10_000) })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const { size, sha256 } = readNote(await response.text(), { version: update.version, platform, keys })
  // Seen before anything is downloaded.
  if ((update.size ?? size) !== size || (update.sha256 ?? sha256) !== sha256) throw new Wrong('its note is about another file than the one there')
  return { size, sha256, noted: true }
}

const digest = (file) => new Promise((resolve, reject) => {
  const hash = crypto.createHash('sha256')
  fs.createReadStream(file).on('error', reject).on('data', (chunk) => hash.update(chunk)).on('end', () => resolve(hash.digest('hex')))
})

const nameOf = ({ version }) => `Clipen-${version}${MAC ? '.zip' : '.exe'}`

/** Fetch the new version into `folder`, carrying on from what an earlier try left. Returns the file, checked against
 *  the size and SHA-256 it has to have, or throws; `Wrong` when all of it came and it is another file. */
async function download(update, folder, { ask = fetch, signal } = {}) {
  const { url, size, sha256 } = update
  if (!size || !sha256) throw new Error('nothing says what the file of this version has to be')
  fs.mkdirSync(folder, { recursive: true, mode: 0o700 })
  const file = path.join(folder, nameOf(update))
  const partial = `${file}.part`
  for (const name of fs.readdirSync(folder)) { // Of versions that no longer matter.
    if (![path.basename(file), path.basename(partial)].includes(name)) fs.rmSync(path.join(folder, name), { recursive: true, force: true })
  }
  if (fs.existsSync(file)) {
    if (await digest(file) === sha256) return file
    fs.rmSync(file)
  }
  let have = fs.existsSync(partial) ? fs.statSync(partial).size : 0
  if (have > size) { fs.rmSync(partial); have = 0 }
  if (have < size) {
    const response = await ask(url, { headers: { 'User-Agent': 'Clipen', ...(have ? { Range: `bytes=${have}-` } : {}) }, signal })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    if (response.status !== 206) have = 0
    // Each piece is on the disk before the next is asked for: a full disk ends this with a reason, and nothing hangs or falls over.
    const out = await fs.promises.open(partial, have ? 'a' : 'w', 0o600)
    try {
      for await (const chunk of response.body) {
        have += chunk.length
        if (have > size) throw new Error('the file is longer than it has to be')
        await out.writeFile(chunk)
      }
    } finally { await out.close() }
    if (have < size) throw new Error('the download ended early')
  }
  if (await digest(partial) !== sha256) {
    fs.rmSync(partial, { force: true })
    throw new Wrong('the file is not the one it has to be')
  }
  fs.renameSync(partial, file)
  return file
}

/** Whether a downloaded file still is what vouches for it: the one Clipen's note names, or the version it should be and by
 *  the same signer as the running app. */
async function trusted(file, update, signer) {
  if (update.noted) return fs.statSync(file).size === update.size && await digest(file) === update.sha256
  if (!signer) return false
  if (WINDOWS) {
    const found = await askWindows(file)
    return found.signer === signer && found.version === update.version
  }
  const folder = `${file}.look`
  fs.rmSync(folder, { recursive: true, force: true })
  try {
    if (!(await run('/usr/bin/ditto', ['-x', '-k', file, folder])).ok) return false
    const bundle = path.join(folder, 'Clipen.app')
    const { stdout } = await run('/usr/bin/plutil', ['-extract', 'CFBundleShortVersionString', 'raw', '-o', '-', path.join(bundle, 'Contents', 'Info.plist')])
    return stdout.trim() === update.version && await askMac(bundle) === signer
  } finally { fs.rmSync(folder, { recursive: true, force: true }) }
}

/** Squirrel takes a new app only from an address, so it gets this computer's own, known to no one else. */
function serve(file, version) {
  const secret = crypto.randomBytes(24).toString('hex')
  const server = http.createServer((request, response) => {
    const { port } = server.address()
    if (request.url === `/${secret}`) {
      response.setHeader('content-type', 'application/json')
      response.end(JSON.stringify({ url: `http://127.0.0.1:${port}/${secret}.zip`, name: version }))
    } else if (request.url === `/${secret}.zip`) {
      response.writeHead(200, { 'content-type': 'application/zip', 'content-length': fs.statSync(file).size })
      fs.createReadStream(file).pipe(response)
    } else { response.writeHead(404); response.end() }
  })
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${server.address().port}/${secret}`, close: () => server.close() }))
  })
}

/** Have Squirrel take the new app in, which can fail without anything having changed. The swap comes with quitting. */
async function hand(file, version, autoUpdater) {
  const feed = await serve(file, version)
  try {
    await new Promise((resolve, reject) => {
      autoUpdater.once('update-downloaded', resolve)
      autoUpdater.once('error', reject)
      autoUpdater.once('update-not-available', () => reject(new Error('Squirrel found nothing to install')))
      autoUpdater.setFeedURL({ url: feed.url })
      autoUpdater.checkForUpdates()
    })
  } finally {
    for (const name of ['update-downloaded', 'error', 'update-not-available']) autoUpdater.removeAllListeners(name)
    autoUpdater.on('error', () => {}) // One without a listener would end the app.
    feed.close()
  }
}

/** Start the Windows installer on its own. It waits for this app to close, installs where Clipen is now, and opens it. */
const install = (file, start = spawn) => new Promise((resolve, reject) => {
  const child = start(file, ['/S', '/UPDATE'], { detached: true, stdio: 'ignore', windowsHide: true, cwd: path.dirname(file) })
  child.once('error', reject)
  child.once('spawn', () => { child.unref(); resolve() })
})

module.exports = { signerOf, vouched, Wrong, download, trusted, hand, install, readMac, readWindows, serve }
