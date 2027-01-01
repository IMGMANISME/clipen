// Runs the app's own window.cjs as if on Windows, with stand-ins for Electron, GitHub, Windows' own programs and the installer:
// `node on-windows.cjs '<what there is>'` checks for updates from the menu, presses the first button of whatever is asked, and
// prints what the person was told and what was started. Used by updating.test.cjs. It is not Windows: nothing is installed.
const child = require('node:child_process')
const fs = require('node:fs')
const Module = require('node:module')
const path = require('node:path')

const { data, version, keys = [], releases, files = {}, drops = 0, certificates = {}, blocked = false, spoil } = JSON.parse(process.argv[2])
Object.defineProperty(process, 'platform', { value: 'win32' })
Object.assign(process.env, { LOCALAPPDATA: data })
const app = path.join(__dirname, '..', 'app')
const told = [], asked = [], started = [], windows = []
const finish = (how) => { console.log(`\nRESULT ${JSON.stringify({ how, told, asked, started, windows: windows.length })}`); fs.writeSync(1, ''); process.kill(process.pid, 'SIGKILL') }

const given = (file, exports) => { require.cache[file] = Object.assign(new Module(file), { filename: file, loaded: true, exports }) }
given(path.join(app, '..', 'package.json'), { version: version.split('-')[0], clipen: version })
given(path.join(app, 'update-keys.cjs'), keys)

// Windows' own word on a file's certificate; the installer that is started.
child.execFile = (file, args, options, done) => {
  if (/powershell\.exe$/i.test(file) && options.env?.CLIPEN_FILE) {
    windows.push(options.env.CLIPEN_FILE)
    const subject = options.env.CLIPEN_FILE === process.execPath ? certificates.running : certificates.offered
    setImmediate(done, null, JSON.stringify({ status: subject ? 'Valid' : 'NotSigned', subject: subject ?? '', version: Object.keys(files).length ? releases[0].tag_name.slice(5) : '' }), '')
  } else setImmediate(done, new Error('not here'), '', '')
  return { stdin: { end() {} }, kill() {}, on() {} }
}
child.spawn = (file, args) => {
  const one = new (require('node:events').EventEmitter)()
  one.unref = () => {}
  if (args?.includes('/UPDATE')) {
    if (!blocked) started.push({ file: path.basename(file), args, sha256: require('node:crypto').createHash('sha256').update(fs.readFileSync(file)).digest('hex') })
    setImmediate(() => (blocked ? one.emit('error', new Error('blocked by Windows')) : one.emit('spawn')))
  } else setImmediate(() => one.emit('error', new Error('not here')))
  return one
}

// GitHub. The line drops `drops` times in the middle of a file.
let left = drops
globalThis.fetch = async (url, { headers = {} } = {}) => {
  const name = String(url).includes('api.github.com') ? 'releases' : decodeURIComponent(String(url).split('/download/')[1])
  const from = Number(/^bytes=(\d+)-$/.exec(headers.Range)?.[1] ?? 0)
  asked.push(from ? `${name} from ${from}` : name)
  if (name === 'releases') return new Response(JSON.stringify(releases))
  if (!files[name]) return new Response('', { status: 404 })
  const whole = fs.readFileSync(files[name]), rest = whole.subarray(from)
  if (left <= 0 || name.endsWith('.json')) return new Response(rest, { status: from ? 206 : 200 })
  left -= 1
  return new Response(new ReadableStream({ start(to) { to.enqueue(rest.subarray(0, rest.length >> 1)); setTimeout(() => to.error(new Error('the line dropped')), 20) } }), { status: from ? 206 : 200 })
}
// Ten minutes and six hours go by in a moment.
const { setTimeout: later } = globalThis
globalThis.setTimeout = (what, wait, ...rest) => later(what, wait >= 600_000 ? 5 : wait, ...rest)
globalThis.setInterval = () => 0

let menu = null
const anything = () => new Proxy(function () {}, { get: (_, key) => (key === 'then' ? undefined : key === Symbol.toPrimitive ? () => '' : anything()), apply: () => anything(), construct: () => anything() })
class BrowserWindow {
  webContents = { send() {}, on() {}, setWindowOpenHandler() {}, executeJavaScript: async () => null, getURL: () => '', reload() {} }
  on() {} isDestroyed() { return false } async loadURL() {} setBackgroundColor() {} show() {} focus() {} destroy() {} reload() {}
}
const electron = {
  app: Object.assign(new Proxy({}, { get: (own, key) => own[key] ?? (() => undefined), set: (own, key, value) => { own[key] = value; return true } }), {
    commandLine: { appendSwitch() {}, removeSwitch() {} }, requestSingleInstanceLock: () => true, whenReady: async () => {}, getPath: () => path.join(data, 'Videos'),
    getPreferredSystemLanguages: () => ['zh-TW'], exit: () => finish('closed'),
  }),
  autoUpdater: anything(), BrowserWindow, Menu: { buildFromTemplate: (template) => { menu = template; return template }, setApplicationMenu() {} },
  dialog: { showMessageBox: async (_, { message, detail, buttons }) => {
    told.push(message)
    if (spoil && message.startsWith('更新到')) for (const name of fs.readdirSync(path.join(data, 'ClipenApp', 'updates'))) fs.appendFileSync(path.join(data, 'ClipenApp', 'updates', name), 'x')
    void detail; void buttons
    return { response: 0 }
  } },
  ipcMain: { handle() {}, on() {} }, nativeTheme: { on() {} }, net: { isOnline: () => true }, powerSaveBlocker: anything(), session: { defaultSession: anything() },
  shell: { openExternal: async (url) => { started.push({ browser: decodeURIComponent(url.split('/download/')[1] ?? url) }) } }, protocol: anything(),
}
const load = Module._load
Module._load = (name, ...rest) => (name === 'electron' ? electron : load(name, ...rest))
process.on('unhandledRejection', (error) => { console.log(error); finish('failed') })
require(path.join(app, 'window.cjs'))

const press = () => menu[0].submenu.find(({ label }) => label === '檢查新版…').click()
;(async () => {
  for (let tries = 0; tries < 12; tries += 1) { // Whoever is told that it is downloading asks again a little later.
    await new Promise((resolve) => later(resolve, 60))
    await press()
    if (!told.at(-1)?.startsWith('正在下載')) break
  }
  finish('open')
})()
