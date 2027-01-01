#!/usr/bin/env node
// `npm run release -- <patch|minor|major|x.y.z|x.y.z-rc.N>`: gets a new version ready to publish.
// A test version (x.y.z-rc.N) goes out under npm's `next` tag, so `latest`, which people install and
// `clipen update` follows, stays on the last release.
// It writes the version everywhere Clipen states it, rebuilds the web app the package ships,
// runs the tests and a dry-run publish. Publishing itself stays a separate `npm publish`,
// which npm asks you to approve in the browser.
import { spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const PACKAGE = '@clipen/clipen-cli'

// Every place the version is written, and how to find it there.
export const PLACES = [
  ['package.json', /^(\s*"version": ")([^"]+)(")/m],
  ['apps/web/package.json', /^(\s*"version": ")([^"]+)(")/m],
  ['pyproject.toml', /^(version = ")([^"]+)(")/m],
  ['src/clipen/__init__.py', /^(__version__ = ")([^"]+)(")/m],
  // A lockfile states it twice: at the top and for the package itself.
  ['desktop/package.json', /^(\s*"version": ")([^"]+)(")/m],
  ['package-lock.json', /^(  "version": ")([^"]+)(")/m],
  ['package-lock.json', /("": \{\n\s*"name": "[^"]+",\n\s*"version": ")([^"]+)(")/],
  ['apps/web/package-lock.json', /^(  "version": ")([^"]+)(")/m],
  ['apps/web/package-lock.json', /("": \{\n\s*"name": "[^"]+",\n\s*"version": ")([^"]+)(")/],
  ['desktop/package-lock.json', /^(  "version": ")([^"]+)(")/m],
  ['desktop/package-lock.json', /("": \{\n\s*"name": "[^"]+",\n\s*"version": ")([^"]+)(")/],
]

const VERSION = /^(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$/

/** A version as numbers that sort in release order: a test version x.y.z-rc.N comes before x.y.z. */
function order(version) {
  const match = VERSION.exec(version ?? '')
  if (!match) return null
  const [, major, minor, patch, rc] = match
  return [Number(major), Number(minor), Number(patch), rc === undefined ? Infinity : Number(rc)]
}

/** The tag a version is published under: `next` for a test version, `latest` for a release. */
export function publishTag(version) {
  return version.includes('-') ? 'next' : 'latest'
}

/** The version after `bump` (patch, minor, major, an explicit x.y.z or a test version x.y.z-rc.N) is applied
 *  to `current`. From a test version, patch gives the release it was testing. */
export function next(current, bump) {
  const parts = order(current)
  if (!parts) throw new Error(`目前的版本號看不懂：${current}`)
  const [major, minor, patch, rc] = parts
  if (bump === 'patch') return rc === Infinity ? `${major}.${minor}.${patch + 1}` : `${major}.${minor}.${patch}`
  if (bump === 'minor') return `${major}.${minor + 1}.0`
  if (bump === 'major') return `${major + 1}.0.0`
  const wanted = order(bump)
  if (wanted) {
    const first = wanted.findIndex((n, i) => n !== parts[i])
    if (first < 0 || wanted[first] < parts[first]) throw new Error(`新版本 ${bump} 要比目前的 ${current} 新。`)
    return bump
  }
  throw new Error('用法：npm run release -- patch｜minor｜major｜x.y.z｜x.y.z-rc.N')
}

/** Where the version is written under `root`, and the one version they all say; an error where they disagree. */
function places(root) {
  const found = PLACES.map(([file, pattern]) => {
    const text = readFileSync(path.join(root, file), 'utf8')
    const match = text.match(pattern)
    if (!match) throw new Error(`在 ${file} 找不到版本號。`)
    return { file, text, pattern, current: match[2] }
  })
  const versions = [...new Set(found.map((place) => place.current))]
  if (versions.length !== 1) throw new Error(`版本號不一致：${found.map((p) => `${p.file}=${p.current}`).join('、')}`)
  return { found, version: versions[0] }
}

/** The one version of the npm package, the desktop app and the program both carry. Neither is packed where they differ. */
export function theVersion(root = ROOT) {
  return places(root).version
}

/** Writes `version` into every place; refuses if any place disagrees with the others first. */
export function write(root, version) {
  const { found, version: before } = places(root)
  const texts = new Map()
  for (const place of found) texts.set(place.file, (texts.get(place.file) ?? place.text).replace(place.pattern, `$1${version}$3`))
  for (const [file, text] of texts) writeFileSync(path.join(root, file), text)
  return before
}

function run(label, command, args, cwd = ROOT) {
  console.log(`\n▶ ${label}`)
  const result = spawnSync(command, args, { cwd, stdio: 'inherit', env: { ...process.env, PYTHONPATH: 'src:tests/python' } })
  if (result.status !== 0) throw new Error(`${label}沒有通過。版本號已經改了，修好後再跑一次 npm run release，或用 git checkout . 還原。`)
}

function main() {
  const bump = process.argv[2]
  const dirty = spawnSync('git', ['status', '--porcelain'], { cwd: ROOT, encoding: 'utf8' }).stdout.trim()
  if (dirty) throw new Error('還有沒提交的修改，先提交或還原再發布。')
  const current = JSON.parse(readFileSync(path.join(ROOT, 'package.json'), 'utf8')).version
  const version = next(current, bump)
  const published = spawnSync('npm', ['view', `${PACKAGE}@${version}`, 'version'], { cwd: ROOT, encoding: 'utf8' }).stdout.trim()
  if (published) throw new Error(`${PACKAGE}@${version} 已經發布過，同一個版本號不能再用。`)
  write(ROOT, version)
  console.log(`版本號：${current} → ${version}（${[...new Set(PLACES.map(([file]) => file))].join('、')}）`)
  run('重建前端', 'npm', ['run', 'build'], path.join(ROOT, 'apps/web'))
  run('前端測試', 'npm', ['test'], path.join(ROOT, 'apps/web'))
  run('套件測試', 'npm', ['test'])
  run('Python 測試', '.venv/bin/python', ['-m', 'unittest', 'discover', '-s', 'tests/python', '-q'])
  const tag = publishTag(version)
  run('發布試跑', 'npm', ['publish', '--dry-run', '--tag', tag])
  if (tag === 'next') {
    console.log(`\n✓ 測試版 ${version} 準備好了。接下來：
  1. 提交版本號：git commit -am "chore: test version ${version}"，不要合併進 main
  2. 發布：npm publish --tag next（在瀏覽器批准；latest 不會變）
  3. 測試安裝：npx ${PACKAGE}@next`)
    return
  }
  console.log(`\n✓ ${version} 準備好了。接下來：
  1. 提交版本號：git commit -am "chore: release ${version}"，合併進 main
  2. 發布：npm publish（在瀏覽器批准；若進入待審核，到 npmjs.com 的 Staged Packages 按 Approve）
  3. 使用者更新：npx ${PACKAGE}@latest`)
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  // --check: before anything is packed; --write x.y.z: only the number, for a trial build of the app and the package.
  const [what, version] = process.argv.slice(2)
  try {
    if (what === '--check') {
      console.error(`版本 ${theVersion()}，每一處都一樣`)
      const words = spawnSync(process.execPath, [path.join(ROOT, 'scripts/words.mjs')], { stdio: 'inherit' })
      if (words.status !== 0) process.exit(1)
    }
    else if (what === '--write') {
      if (!order(version)) throw new Error('版本號要像 1.1.13 或 1.1.13-rc.26。')
      console.log(`${write(ROOT, version)} → ${version}`)
    }
    else main()
  } catch (error) { console.error(`✗ ${error.message}`); process.exit(1) }
}
