// Draws an AI's painting on this computer's graphics card, in a window nobody sees. Clipen's Python side starts the app
// once more with `--clipen-paint <job folder>`; that run opens no other window, reads only the files its job names and
// leaves drawn frames in the job's own folder.
//
// What the AI wrote (shaders and one small script) runs in a sealed page: no network, no files, no Node. The page is
// served from a scheme of its own that answers with the job's files and nothing else.
const { app, BrowserWindow, ipcMain, powerSaveBlocker, protocol, session } = require('electron')
const fs = require('node:fs')
const path = require('node:path')

const at = process.argv.indexOf('--clipen-paint')
const folder = path.resolve(process.argv[at + 1])
const job = JSON.parse(fs.readFileSync(path.join(folder, 'job.json'), 'utf8'))
const ORIGIN = 'clipen-paint://paint/'
const KINDS = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.json': 'application/json', '.jpg': 'image/jpeg', '.png': 'image/png', '.ttf': 'font/ttf', '.otf': 'font/ttf' }
const POLICY = "default-src 'none'; script-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self' blob:; style-src 'unsafe-inline'"

// Nothing it does shows: no icon in the Dock, no window, a profile of its own that goes with the job.
app.setPath('userData', path.join(folder, 'profile'))
if (process.platform === 'darwin') { app.commandLine.appendSwitch('use-mock-keychain'); app.setActivationPolicy('prohibited'); app.dock?.hide() }
for (const [name, value] of [['ignore-gpu-blocklist'], ['disable-component-update'], ['disable-background-timer-throttling'], ['disable-renderer-backgrounding'],
  // Even if the page got past its own rules, no name resolves and every connection goes to a closed door.
  ['host-resolver-rules', 'MAP * ~NOTFOUND'], ['proxy-server', 'http://127.0.0.1:9'], ...(job.software ? [['use-gl', 'angle'], ['use-angle', 'swiftshader'], ['enable-unsafe-swiftshader']] : [])]) app.commandLine.appendSwitch(name, value)

const finish = (answer, code) => {
  try { fs.writeFileSync(path.join(folder, 'result.part'), JSON.stringify(answer)); fs.renameSync(path.join(folder, 'result.part'), path.join(folder, 'result.json')) } catch { /* The job was called off. */ }
  app.exit(code)
}
process.on('uncaughtException', (error) => finish({ error: String(error?.message ?? error), broke: true }, 1))

/** The one file an address stands for, or null. */
function fileFor(address) {
  if (!address.startsWith(ORIGIN)) return null
  const name = decodeURIComponent(address.slice(ORIGIN.length).split(/[?#]/)[0])
  if (Object.hasOwn(job.files, name)) return job.files[name]
  const cut = name.lastIndexOf('/')
  const [place, last] = [name.slice(0, cut + 1), name.slice(cut + 1)]
  return Object.hasOwn(job.folders, place) && /^[\w-]+\.[a-z0-9]+$/i.test(last) ? path.join(job.folders[place], last) : null
}

protocol.registerSchemesAsPrivileged([{ scheme: 'clipen-paint', privileges: { standard: true, secure: true, supportFetchAPI: true } }])
app.whenReady().then(async () => {
  // macOS puts a program without a window to sleep, unless it says it is at work.
  powerSaveBlocker.start('prevent-app-suspension')
  const sealed = session.fromPartition('paint')
  sealed.protocol.handle('clipen-paint', async (request) => {
    const file = fileFor(request.url)
    try {
      if (request.method === 'HEAD') { await fs.promises.access(file); return new Response(null, { status: 200 }) }
      return new Response(await fs.promises.readFile(file), { headers: { 'content-type': KINDS[path.extname(file).toLowerCase()] ?? 'application/octet-stream', 'content-security-policy': POLICY, 'cache-control': 'no-store' } })
    } catch { return new Response('', { status: 404 }) }
  })
  sealed.webRequest.onBeforeRequest((details, answer) => answer({ cancel: !details.url.startsWith(ORIGIN) && !details.url.startsWith(`blob:${ORIGIN.slice(0, -1)}`) }))
  sealed.setPermissionRequestHandler((_contents, _permission, answer) => answer(false))
  sealed.setPermissionCheckHandler(() => false)
  sealed.on('will-download', (event) => event.preventDefault())
  const window = new BrowserWindow({ show: false, width: 640, height: 360, webPreferences: { session: sealed, preload: path.join(__dirname, 'paint-preload.cjs'), sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false, webgl: true } })
  const page = window.webContents
  page.setWebRTCIPHandlingPolicy('disable_non_proxied_udp')
  page.setWindowOpenHandler(() => ({ action: 'deny' }))
  page.on('will-navigate', (event) => event.preventDefault())
  page.on('render-process-gone', (_event, details) => finish({ error: `the drawing process stopped: ${details.reason}`, broke: true }, 1))
  ipcMain.handle('save', async (event, index, name, bytes) => {
    if (event.sender !== page || !Number.isInteger(index) || !/^[0-9a-f]{40}$/.test(name) || bytes.byteLength > 64e6) throw new Error('refused')
    const target = path.join(job.kept, `${name}.${job.layer ? 'png' : 'jpg'}`)
    // An empty one says a frame kept from before stands here.
    if (bytes.byteLength) {
      await fs.promises.writeFile(`${target}.${process.pid}.part`, Buffer.from(bytes))
      await fs.promises.rename(`${target}.${process.pid}.part`, target)
    }
    await fs.promises.appendFile(path.join(folder, 'frames.txt'), `${index}\t${name}\n`)
  })
  // Clipen takes the footage frames out of the film's footage; the page only names them.
  ipcMain.handle('need', async (event, wanted) => {
    if (event.sender !== page) throw new Error('refused')
    fs.writeFileSync(path.join(folder, 'need.part'), String(wanted)); fs.renameSync(path.join(folder, 'need.part'), path.join(folder, 'need.json'))
    const ready = path.join(folder, 'ready.json')
    while (!fs.existsSync(ready)) await new Promise((done) => setTimeout(done, 15))
    const answer = JSON.parse(fs.readFileSync(ready, 'utf8')); fs.unlinkSync(ready)
    return answer
  })
  ipcMain.on('told', (event, text) => { if (event.sender === page) fs.appendFileSync(path.join(folder, 'said.txt'), `${String(text).slice(0, 500)}\n`) })
  ipcMain.on('done', (event, answer) => { if (event.sender === page) finish(answer, answer.error ? 1 : 0) })
  await window.loadURL(`${ORIGIN}index.html`)
}).catch((error) => finish({ error: String(error?.message ?? error), broke: true }, 1))
