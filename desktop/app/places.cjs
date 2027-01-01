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

module.exports = { WINDOWS, MAC, dataRoot, payload, workspaceFolder }
