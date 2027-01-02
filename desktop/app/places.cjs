// Where the desktop app keeps things. It has its own data folder, so a Clipen installed from npm, its
// projects and its `clipen` command are never touched, and removing one leaves the other as it was.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const WINDOWS = process.platform === 'win32'
const MAC = process.platform === 'darwin'

/** On Windows the person may install to a folder of their choice. The installer then puts the program in its
 *  Program folder and this mark beside it, and the data goes next to it, in Data. */
const DATA_BESIDE = 'data-beside'

function dataRoot(env = process.env, home = os.homedir(), program = path.dirname(process.execPath)) {
  if (!MAC && fs.existsSync(path.join(program, DATA_BESIDE))) return path.join(program, '..', 'Data')
  // Short on purpose: some model files sit deep enough to meet Windows' 260-character limit.
  if (WINDOWS) return path.join(env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'ClipenApp')
  if (MAC) return path.join(home, 'Library', 'Application Support', 'ClipenApp')
  return path.join(env.XDG_DATA_HOME || path.join(home, '.local', 'share'), 'ClipenApp')
}

/** What was packed into the app: the program, its Python, and which they are. */
function payload(resources) {
  const root = path.join(resources, 'payload')
  return { root, ...JSON.parse(fs.readFileSync(path.join(root, 'payload.json'), 'utf8')) }
}

/** The folder the app's projects live in, away from every folder an npm Clipen was started in. */
function workspaceFolder(videos) {
  return path.join(videos, 'Clipen App')
}

/** A folder as the app's windows name it: the last two names, with the disk it is on where that is another one, never the way there,
 *  which holds the name of the person's account. The page says it the same way (apps/web/src/places.ts). */
function placeName(folder, home = os.homedir(), t = (zh) => zh) {
  const inside = folder === home || folder.startsWith(home + (home.includes('\\') ? '\\' : '/'))
  const own = inside ? folder.slice(home.length) : folder, parts = own.split(/[\\/]/).filter(Boolean)
  const on = own.startsWith('/Volumes/') ? parts.splice(0, 1) && parts[0] : /^[A-Za-z]:/.test(own) ? parts[0] : ''
  if (!parts.length) return inside ? t('主資料夾', 'Home folder') : folder
  const last = parts.slice(-2).join(' / '), between = parts.length - 2
  return on && between > 0 ? [on, ...(between > 1 ? ['…'] : []), last].join(' / ') : last
}

module.exports = { WINDOWS, MAC, dataRoot, payload, placeName, workspaceFolder }
