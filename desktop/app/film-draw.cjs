// Takes the pictures of a film's layers, in a window nobody sees. What the AI wrote runs in a sealed page: no network, no
// files but the job's, no Node. Used by a run of the app of its own (film-page.cjs) and by the app that is open (drawing-room.cjs).
const { BrowserWindow, protocol, session } = require('electron')
const fs = require('node:fs')
const path = require('node:path')

const ORIGIN = 'clipen-film://film/'
const KINDS = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json', '.jpg': 'image/jpeg', '.png': 'image/png', '.svg': 'image/svg+xml', '.ttf': 'font/ttf', '.otf': 'font/otf', '.woff2': 'font/woff2' }
const POLICY = "default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self'; font-src 'self'; img-src 'self' blob: data:; style-src 'unsafe-inline'"

/** Before the app is ready. */
const register = () => protocol.registerSchemesAsPrivileged([{ scheme: 'clipen-film', privileges: { standard: true, secure: true, supportFetchAPI: true } }])

const places = new Map() // partition -> { sealed, job }: a session cannot be taken away again, so each place keeps its own
function sealedPlace(partition) {
  const known = places.get(partition)
  if (known) return known
  const place = { sealed: session.fromPartition(partition), job: null }
  const fileFor = (address) => {
    const job = place.job
    if (!job || !address.startsWith(ORIGIN)) return null
    const name = decodeURIComponent(address.slice(ORIGIN.length).split(/[?#]/)[0])
    if (Object.hasOwn(job.files, name)) return job.files[name]
    const cut = name.lastIndexOf('/'), last = name.slice(cut + 1)
    return Object.hasOwn(job.folders, name.slice(0, cut + 1)) && /^[\w-]+\.[a-z0-9]+$/i.test(last) ? path.join(job.folders[name.slice(0, cut + 1)], last) : null
  }
  const { sealed } = place
  sealed.protocol.handle('clipen-film', async (request) => {
    const file = fileFor(request.url)
    try { return new Response(await fs.promises.readFile(file), { headers: { 'content-type': KINDS[path.extname(file).toLowerCase()] ?? 'application/octet-stream', 'content-security-policy': POLICY, 'cache-control': 'no-store' } }) } catch { return new Response('', { status: 404 }) }
  })
  sealed.webRequest.onBeforeRequest((details, answer) => answer({ cancel: !/^(clipen-film:\/\/film\/|blob:clipen-film:|data:|devtools:)/.test(details.url) }))
  sealed.setPermissionRequestHandler((_contents, _permission, answer) => answer(false))
  sealed.setPermissionCheckHandler(() => false)
  sealed.on('will-download', (event) => event.preventDefault())
  // Even if the page got past its own rules, every connection goes to a closed door.
  place.closed = sealed.setProxy({ proxyRules: 'http://127.0.0.1:9', proxyBypassRules: '<-loopback>' })
  places.set(partition, place)
  return place
}

/** Draws the job in a folder; { said, trouble } once all of its pictures are there. opened: told the window, which whoever calls the job off destroys. */
async function draw(folder, partition, opened = () => {}) {
  const job = JSON.parse(await fs.promises.readFile(path.join(folder, 'job.json'), 'utf8'))
  const place = sealedPlace(partition)
  await place.closed
  place.job = job
  const window = new BrowserWindow({ show: false, width: 1280, height: 720, transparent: true, frame: false, paintWhenInitiallyHidden: true, webPreferences: { session: place.sealed, sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false, offscreen: true } })
  const page = window.webContents
  try {
    opened(window)
    page.setWebRTCIPHandlingPolicy('disable_non_proxied_udp')
    page.setWindowOpenHandler(() => ({ action: 'deny' }))
    page.on('will-navigate', (event) => event.preventDefault())
    const gone = new Promise((_resolve, reject) => {
      page.on('render-process-gone', (_event, details) => reject(new Error(`the drawing process stopped: ${details.reason}`)))
      window.on('closed', () => reject(new Error('called off')))
    })
    gone.catch(() => {})
    return await Promise.race([gone, pictures(job, folder, page, window)])
  } finally {
    place.job = null
    if (!window.isDestroyed()) window.destroy()
  }
}

async function pictures(job, folder, page, window) {
  await window.loadURL(`${ORIGIN}index.html`)
  page.debugger.attach('1.3')
  const ask = (method, params) => page.debugger.sendCommand(method, params)
  await ask('Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } })
  // A film looks the same whichever look the app or the computer has.
  await ask('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] })
  const run = async (text) => { const r = await ask('Runtime.evaluate', { expression: text, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text); return r.result.value }
  await run('clipenBegin()')
  const said = {}
  let size = ''
  const last = {}
  for (const { layer, second, file } of job.wanted) {
    const one = job.layers[layer], want = `${one.width}x${one.height}`
    if (want !== size) { await ask('Emulation.setDeviceMetricsOverride', { width: one.width, height: one.height, deviceScaleFactor: job.scale, mobile: false }); size = want; await run('clipenSettled()') }
    said[file] = await run(`clipenShow(${layer}, ${second})`)
    // What stands still looks as it did a moment ago.
    if (last[layer] && await run('clipenStill()')) await fs.promises.link(last[layer], `${file}.part`).catch(() => fs.promises.copyFile(last[layer], `${file}.part`))
    else {
      const { data } = await ask('Page.captureScreenshot', { format: 'png', optimizeForSpeed: true, clip: { x: 0, y: 0, width: one.width, height: one.height, scale: 1 } })
      await fs.promises.writeFile(`${file}.part`, Buffer.from(data, 'base64'))
    }
    await fs.promises.rename(`${file}.part`, file)
    last[layer] = file
    await fs.promises.appendFile(path.join(folder, 'done.txt'), '.')
  }
  return { said, trouble: await run('clipenTrouble()') }
}

/** The answer lies there whole or not at all. */
function answered(folder, answer) {
  try { fs.writeFileSync(path.join(folder, 'result.part'), JSON.stringify(answer)); fs.renameSync(path.join(folder, 'result.part'), path.join(folder, 'result.json')) } catch { /* The job was called off. */ }
}

module.exports = { register, draw, answered }
