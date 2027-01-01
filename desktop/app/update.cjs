// Whether a newer desktop app is out. It asks GitHub for Clipen's public releases and looks for the app's own among
// them (tag app-v1.2.3); nothing about the person or their projects is sent, and nothing is downloaded here.
const REPOSITORY = 'IMGMANISME/clipen'
const FEED = `https://api.github.com/repos/${REPOSITORY}/releases?per_page=50`
const FILES = { darwin: 'Clipen-app-Mac.zip', win32: 'Clipen-app-Windows.exe' }
const { NOTE } = require('./update-note.cjs')
const TAG = /^app-v(\d+)\.(\d+)\.(\d+)$/

/** 1.1.13-rc.26 is trial 26 of 1.1.13: { number: '1.1.13', trial: 26 }. A version that is out has no trial. */
function told(version) {
  const [number, trial] = version.split('-rc.')
  return { number, trial: trial === undefined ? null : Number(trial) }
}

/** A version in the order they came: a trial before the version it is of, and 1.1.90 to 1.1.115, which were only ever
 *  trials, before 1.1.13, which came after them. src/clipen/updates.py has the same. */
function order(version) {
  const { number, trial } = told(version), parts = number.split('.').map(Number)
  const [major, minor, patch] = parts
  if (major === 1 && minor === 1 && patch >= 90 && patch <= 115) return [1, 1, 13, patch - 1000]
  return [...parts, trial ?? Infinity]
}
function later(one, other) {
  const [a, b] = [order(one), order(other)]
  const at = a.findIndex((part, index) => part !== b[index])
  return at >= 0 && a[at] > b[at]
}

/** The newest app release for this system that is newer than `version`: { version, url, size, sha256, note }, or null.
 *  Size and SHA-256 are what GitHub measured itself when the file was put there; `note` is where Clipen's own signed word
 *  on it is (update-note.cjs), for a system that has one. What GitHub is told is a pre-release is for those who look for it. */
function newest(releases, version, platform) {
  let best = null
  for (const release of Array.isArray(releases) ? releases : []) {
    const tag = TAG.exec(release?.tag_name)
    if (!tag || release.draft !== false || release.prerelease === true) continue
    const found = tag.slice(1).join('.')
    const at = (name) => `https://github.com/${REPOSITORY}/releases/download/${tag[0]}/${name}`
    const url = at(FILES[platform])
    // The file must really be there, at the one address it can have.
    const file = release.assets?.find((asset) => asset?.browser_download_url === url)
    if (!file || !later(found, best?.version ?? version)) continue
    const note = NOTE[platform] && release.assets.find((asset) => asset?.browser_download_url === at(NOTE[platform]) && asset.size < 10_000)
    best = { version: found, url, size: Number.isInteger(file.size) ? file.size : null, sha256: /^sha256:([0-9a-f]{64})$/.exec(file.digest)?.[1] ?? null, ...(note ? { note: note.browser_download_url } : {}) }
  }
  return best
}

async function findUpdate(version, platform, ask = fetch) {
  const response = await ask(FEED, { headers: { Accept: 'application/vnd.github+json', 'User-Agent': 'Clipen' }, signal: AbortSignal.timeout(10_000) })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return newest(await response.json(), version, platform)
}

module.exports = { findUpdate, newest, later, told, FEED, FILES }
