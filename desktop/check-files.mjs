// node desktop/check-files.mjs <Clipen.app/Contents/Resources of the package> [the same of an earlier version]
// The check of the files (app/engine.cjs) on a package as it is handed over: unpacked anew it is whole, unpacked over
// an earlier version as well; what is then damaged or taken away is found, and put right from the app; a package that is
// damaged itself says so. And one that has been in use is as whole as a new one: Python and Clipen write beside their own files.
// Works in a temporary folder with a project beside it, which has to stay as it is.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import os from 'node:os'
import path from 'node:path'

const require = createRequire(import.meta.url)
const { Engine } = require('./app/engine.cjs')
const { payload } = require('./app/places.cjs')

/** Every file under a folder with its SHA-256. */
const all = (folder) => Object.fromEntries(fs.readdirSync(folder, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile())
  .map((entry) => path.join(entry.parentPath, entry.name)).sort().map((file) => [path.relative(folder, file), crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')]))

/** The same program with the Python of this computer in place of its own, which may be for another system: packed the same way, and
 *  with a few of its compiled files made for sources of another date, as the published archives have them. */
function onThisComputer(from, folder) {
  const python = process.env.CLIPEN_PREFLIGHT_PYTHON ?? 'python3'
  const [real, library] = execFileSync(python, ['-I', '-c', 'import os,sys,sysconfig; print(os.path.realpath(sys.executable)); print(sysconfig.get_path("stdlib"))'], { encoding: 'utf8' }).trim().split('\n')
  const root = path.join(folder, 'payload'), tree = path.join(folder, 'packed', 'python')
  fs.cpSync(path.join(from.root, 'program'), path.join(root, 'program'), { recursive: true })
  fs.mkdirSync(path.join(tree, 'bin'), { recursive: true })
  fs.copyFileSync(real, path.join(tree, 'bin', 'python3'))
  fs.cpSync(library, path.join(tree, 'lib', path.basename(library)), { recursive: true, dereference: true, filter: (file) => !/__pycache__|[\\/](site|dist)-packages|[\\/](test|idlelib|config-[^\\/]*)([\\/]|$)|EXTERNALLY/.test(file) })
  const encodings = path.join(tree, 'lib', path.basename(library), 'encodings')
  execFileSync(python, ['-I', '-m', 'py_compile', ...['__init__', 'aliases', 'utf_8'].map((name) => path.join(encodings, `${name}.py`))])
  const archive = path.join(root, 'python.tar.gz')
  execFileSync('sh', ['-c', 'tar --mtime=@1704067200 -czf "$2" -C "$1" python', 'sh', path.dirname(tree), archive])
  return { ...from, root, python: { tag: 'here', archive: 'python.tar.gz', executable: 'bin/python3', sha256: crypto.createHash('sha256').update(fs.readFileSync(archive)).digest('hex') } }
}

/** Clipen is opened, asked what it has and closed, twice over; its files are then those that were put there. */
async function usedOnce(resources, folder) {
  const engine = new Engine({ dataRoot: path.join(folder, 'used'), workspace: folder, environment: process.env, payload: onThisComputer(payload(resources), folder) })
  await engine.unpack()
  const before = all(path.join(folder, 'used'))
  for (let n = 0; n < 2; n++) { await engine.status(); await engine.files('list') }
  const changed = Object.entries(all(path.join(folder, 'used'))).filter(([name, hash]) => before[name] !== hash).map(([name]) => name)
  assert.ok(changed.some((name) => name.includes('utf_8')), 'nothing was written while it ran: this shows nothing')
  assert.equal((await engine.checkCarried()).broken, 0, `a Clipen that was used is called damaged: ${changed.filter((name) => !name.includes('__pycache__'))}`)
  assert.equal((await engine.checkCarried({ repair: true })).broken, 0)
  await engine.status()
  assert.equal((await engine.checkCarried()).broken, 0, 'after a repair it is called damaged again')
  return changed.length
}

export async function checkFiles(resources, earlier) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-check-files-'))
  try {
    const footage = path.join(folder, 'footage'), workspace = path.join(folder, 'projects')
    for (const one of [footage, workspace]) { fs.mkdirSync(one); fs.writeFileSync(path.join(one, 'film.mp4'), one) }
    const theirs = JSON.stringify([all(footage), all(workspace)])
    const engine = (from) => new Engine({ dataRoot: path.join(folder, 'data'), workspace, environment: process.env, payload: payload(from) })
    if (earlier) {
      await engine(earlier).unpack()
      assert.equal((await engine(earlier).checkCarried()).broken, 0)
    }
    const now = engine(resources)
    await now.unpack()
    const whole = await now.checkCarried()
    assert.equal(whole.broken, 0, 'a file is called damaged that is as it was packed')
    assert.deepEqual(fs.readdirSync(path.join(folder, 'data', 'app')), [now.payload.id], 'the program of the version before is still there')
    const listed = Object.keys(now.payload.files ?? {}).length, there = Object.keys(all(path.join(now.payload.root, 'program'))).length
    assert.equal(listed, there, 'payload.json does not name every file of the program')
    const used = await usedOnce(resources, path.join(folder, 'here'))
    // Its own Python too, whose compiled files are written anew when it runs on the system it is for.
    const tree = path.join(folder, 'data', 'python', now.payload.python.tag)
    for (const name of Object.keys(all(tree)).filter((one) => one.endsWith('.pyc'))) fs.appendFileSync(path.join(tree, name), 'anew')
    assert.deepEqual(await now.checkCarried(), whole, 'what Python wrote by itself is called damaged')
    // One of each kind, damaged or taken away: the program, the page it shows, a typeface, its Python.
    const program = Object.keys(all(now.program)).map((name) => path.join(now.program, name)), some = (like) => program.find((file) => like.test(file))
    const python = path.join(folder, 'data', 'python', now.payload.python.tag), library = path.join(python, Object.keys(all(python)).find((name) => /json[\\/]__init__\.py$/.test(name)))
    const hurt = [some(/desktop_files\.py$/), some(/assets[\\/]index-[^\\/]+\.js$/), some(/\.(ttf|otf|woff2?)$/), library]
    hurt.forEach((file, n) => { if (n % 2) fs.rmSync(file); else fs.appendFileSync(file, 'x') })
    assert.equal((await now.checkCarried()).broken, hurt.length)
    assert.equal((await now.checkCarried({ repair: true })).broken, hurt.length)
    assert.deepEqual(await now.checkCarried(), whole)
    // A copy of the app that is damaged itself is never what a repair copies from.
    const name = Object.keys(now.payload.files).find((one) => one.endsWith('desktop_files.py'))
    now.payload.files[name] = '0'.repeat(64)
    await assert.rejects(now.checkCarried({ repair: true }))
    assert.equal(JSON.stringify([all(footage), all(workspace)]), theirs)
    return { files: whole.files, damaged: hurt.length, used, over: earlier ? payload(earlier).id : null }
  } finally { fs.rmSync(folder, { recursive: true, force: true }) }
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(import.meta.filename)) console.log(await checkFiles(process.argv[2], process.argv[3]))
