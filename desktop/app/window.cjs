// The Clipen desktop app: one window around the workbench Clipen serves on this computer.
const { app, autoUpdater, BrowserWindow, Menu, dialog, ipcMain, nativeTheme, net, session, shell } = require('electron')
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const drawing = require('./drawing-room.cjs')
const { Engine, tidy } = require('./engine.cjs')
const { terminalEnvironment, findPrograms } = require('./environment.cjs')
const { MAC, WINDOWS, dataRoot, payload, placeName, workspaceFolder } = require('./places.cjs')
const programs = require('./programs.cjs')
const { PAGE: REPORT_PAGE, upToDate, writeReport } = require('./report.cjs')
const selfUpdate = require('./selfupdate.cjs')
const { TRIAL, VERSION } = require('./trial.cjs')
const { findUpdate, later } = require('./update.cjs')
const { t, setLanguage, languageOf, spoken } = require('./words.cjs')

const DATA = dataRoot()
const START_PAGE = path.join(__dirname, 'start.html')
const START_URL = pathToFileURL(START_PAGE).href
const NAMES = Object.fromEntries(Object.entries(programs.PROGRAMS).map(([id, { title }]) => [id, title]))

app.setName('Clipen')
if (WINDOWS) app.setAppUserModelId('app.clipen.desktop')
// Nothing secret is kept, so macOS never has to ask about a keychain entry each time an unsigned build changes.
if (MAC) app.commandLine.appendSwitch('use-mock-keychain')
fs.mkdirSync(path.join(DATA, 'window'), { recursive: true, mode: 0o700 })
app.setPath('userData', path.join(DATA, 'window'))

let window = null
let engine = null
let view = { name: 'opening' }
let running = null // the server the window shows
let closing = false
let place = '/' // where in the workbench the person was, to come back to after changing AI
let newer = null // a newer app, once one is found: { version, url, size, sha256, file: downloaded and checked, manual: the person gets it, wrong: nobody should }
let kept = null // what the page stored under the address the app used before it had a port of its own
let ready = false // whether everything Clipen needs was downloaded
let seen = null // the last check of the downloaded files: { part: { files, broken } }
let atStart = true // whether the window shows the app's own screens rather than the workbench

const LOG = path.join(DATA, 'logs', 'app.log')
fs.mkdirSync(path.dirname(LOG), { recursive: true, mode: 0o700 })
try { if (fs.statSync(LOG).size > 2e6) fs.renameSync(LOG, `${LOG}.old`) } catch { /* No log yet. */ }
const logStream = fs.createWriteStream(LOG, { flags: 'a', mode: 0o600 })
logStream.on('error', () => {})
const log = (text) => logStream.write(text)
// What goes wrong in the app itself is in its log as well; what happens then stays as it is.
process.on('uncaughtExceptionMonitor', (error) => log(`the app: ${error?.stack ?? error}\n`))
process.on('unhandledRejection', (error) => log(`the app: ${error?.stack ?? error}\n`))

// { provider, port, workspace: where the projects are when the person chose it, removed: they took out something Clipen needs, leaving: a folder just moved from }
const CHOICE = path.join(DATA, 'window', 'choice.json')
function choices() {
  try {
    const value = JSON.parse(fs.readFileSync(CHOICE, 'utf8'))
    return value && typeof value === 'object' ? value : {}
  } catch { return {} }
}
const remember = (changes) => {
  const staging = `${CHOICE}.new`
  fs.writeFileSync(staging, JSON.stringify({ ...choices(), ...changes }))
  fs.renameSync(staging, CHOICE)
}
const rememberedProvider = () => { const { provider } = choices(); return Object.hasOwn(NAMES, provider) ? provider : null }
/** A folder in words, without the way there. */
const named = (folder) => placeName(folder, undefined, t)
const workspaceNow = () => {
  const { workspace } = choices()
  return workspace ? { workspace, chosen: true } : { workspace: workspaceFolder(app.getPath('videos')), chosen: false }
}
/** Picked once and kept: well clear of 4200 and of the ports systems lend out for a moment. */
const portNow = () => choices().port ?? 20000 + Math.floor(Math.random() * 12000)

/** Before it kept a port, the app's page was at localhost:4200, and what it stored belongs to that address. A blank
 *  page answered from here, not from whatever may be running there, reads it back. */
async function takeKept() {
  const { protocol } = session.defaultSession
  let blank = null
  try {
    protocol.handle('http', () => new Response('<!doctype html>', { headers: { 'content-type': 'text/html' } }))
    blank = new BrowserWindow({ show: false, webPreferences: { sandbox: true, contextIsolation: true } })
    await blank.loadURL('http://localhost:4200/')
    kept = JSON.parse(await blank.webContents.executeJavaScript('JSON.stringify({ ...localStorage })'))
  } catch (error) { log(`kept state: ${error.message}\n`) } finally {
    protocol.unhandle('http')
    blank?.destroy()
  }
}

/** Show one of the app's own screens (start.html); the workbench replaces it once Clipen serves. */
async function show(next) {
  view = next
  watchAI()
  if (!window || window.isDestroyed()) return
  if (!atStart) {
    atStart = true
    running = null
    await window.loadURL(START_URL).catch(() => {})
  }
  if (window && !window.isDestroyed()) tell()
}
/** The screens speak the app's language of the moment. */
const tell = () => { if (window && !window.isDestroyed()) window.webContents.send('view', { ...view, language: spoken() }) }

const failed = (error, retry) => {
  log(`${error?.stack ?? error}\n`)
  const kind = error?.kind === 'offline' || error?.kind === 'disk' ? error.kind : null
  if (kind === 'offline') awaitInternet(retry)
  return show({ name: 'failed', message: String(error?.message ?? error), kind, retry })
}

/** Once the internet is back, go on by itself where it stopped, as long as that screen is still up. */
let awaiting = null
function awaitInternet(retry) {
  clearInterval(awaiting)
  const began = Date.now()
  awaiting = setInterval(() => {
    if (view.name !== 'failed' || view.kind !== 'offline' || closing) { clearInterval(awaiting); return }
    // Setup itself waited for minutes before giving up, so a connection seen at once is not the one it needs.
    if (!net.isOnline() || Date.now() - began < 30_000) return
    clearInterval(awaiting)
    actions[retry]?.()
  }, 10_000)
}

/** From nothing to ready: unpack, then set up if anything is missing, then the AI. */
async function begin() {
  try {
    await show({ name: 'opening' })
    if (!engine) {
      engine = new Engine({
        dataRoot: DATA,
        payload: payload(process.resourcesPath),
        ...workspaceNow(),
        environment: await terminalEnvironment(),
        log,
        // A Mac shows every further run of the app in the Dock (drawing-room.cjs); elsewhere nothing would be gained.
        drawingRoom: MAC || process.env.CLIPEN_DRAW_HERE ? await drawing.openRoom() : null,
        pickFolder,
        ask: (url, options) => session.defaultSession.fetch(url, { credentials: 'include', ...options }),
      })
    }
    if (choices().port === undefined && kept === null) await takeKept()
    await engine.unpack()
    const status = await engine.status()
    if (!status.supported) {
      await show({ name: 'unsupported' })
      return
    }
    ready = status.ready
    if (ready) await chooseAI({ straight: true })
    // An updated app renews its own small part without asking again; the models it already has stay.
    else if (status.speech_ready && rememberedProvider() && !choices().removed) await setUp({ updated: true })
    // An AI account is needed too, and is the one thing Clipen cannot bring: that comes before a long download.
    else if (rememberedProvider()) await showSetup(status)
    else await chooseAI()
  } catch (error) { await failed(error, 'begin') }
}

/** What will be downloaded, and with which AI it goes on from there. */
async function showSetup(status = null) {
  const provider = rememberedProvider()
  await show({ name: 'setup', ...(status ?? await engine.status()), id: provider, title: provider && NAMES[provider] })
}

async function setUp({ updated = false } = {}) {
  try {
    remember({ removed: undefined })
    await show({ name: 'setting-up', updated, step: null, percent: null })
    await engine.setup(({ step, percent }) => {
      if (closing) return
      view = { name: 'setting-up', updated, step, percent }
      tell()
    })
    ready = true
    if (!closing) await chooseAI({ straight: true })
  } catch (error) { if (!closing) await failed(error, 'setup') }
}

/** Ask which AI edits; straight on with last time's when it is still installed. */
async function chooseAI({ straight = false } = {}) {
  endHelper()
  // Looked up again each time, so an AI installed a moment ago is found without reopening the app.
  engine.environment = await terminalEnvironment()
  const found = findPrograms(engine.environment)
  const last = rememberedProvider()
  if (engine.missing) return show({ name: 'no-folder', folder: named(engine.workspace) })
  if (straight && last && found[last]) return open(last)
  return show({
    name: 'choose',
    last,
    first: !ready,
    // Clipen keeps running until another AI is picked, so going back changes nothing.
    current: engine.server?.provider ?? null,
    programs: Object.keys(NAMES).map((id) => ({ id, title: NAMES[id], maker: programs.PROGRAMS[id].maker, found: Boolean(found[id]) })),
  })
}

/** Whether this AI is signed in, only where its program can be asked without opening anything: true, false or null. */
async function quietlySignedIn(id) {
  const file = findPrograms(engine.environment)[id]
  if (!file || !(await programs.canSignInHidden(id, file, engine.environment))) return null
  return programs.signedIn(id, file, engine.environment)
}

/** Someone may install an AI or sign in to one in a terminal while a screen here waits for just that: it then goes on
 *  by itself. Nothing is asked while another screen shows. */
let watching = null
function watchAI() {
  clearTimeout(watching)
  const seen = view
  const waits = { choose: true, 'sign-in': true, 'ai-not-ready': ['login_required', 'unavailable'].includes(view.state) }[view.name]
  if (!waits || !engine || closing) return
  if (view.name === 'choose' && !view.asked) {
    view.asked = true
    for (const program of view.programs.filter(({ found }) => found)) {
      quietlySignedIn(program.id).then((signedIn) => { if (view === seen && signedIn !== null) { program.signedIn = signedIn; tell() } }, () => {})
    }
  }
  watching = setTimeout(async () => {
    try {
      const found = findPrograms(engine.environment)
      if (seen.name === 'choose') {
        if (view === seen && seen.programs.some((program) => program.found !== Boolean(found[program.id]))) return await chooseAI()
      } else if (seen.state === 'unavailable' ? found[seen.id] : await quietlySignedIn(seen.id)) {
        if (view === seen) return await checkSignIn(seen.id)
      }
    } catch (error) { log(`${error.message}\n`) }
    if (view === seen) watchAI()
  }, 4000)
}

async function open(provider, { anyway = false, model } = {}) {
  if (!ready) { // Before the download: the AI is settled first, then the rest is fetched.
    if (!anyway && findPrograms(engine.environment)[provider] && !(await programs.signedIn(provider, findPrograms(engine.environment)[provider], engine.environment))) {
      return show({ name: 'sign-in', id: provider, title: NAMES[provider] })
    }
    remember({ provider })
    return showSetup()
  }
  if (engine.server && (!(await mayStop('switch')) || !(await mayLeavePage('switch')))) return false
  if (engine.missing) return show({ name: 'no-folder', folder: named(engine.workspace) })
  try {
    await cleanMoved()
    await show({ name: 'starting', id: provider, title: NAMES[provider] })
    await engine.stop()
    const port = portNow()
    const server = await engine.start(provider, (code, expected) => {
      if (closing || expected) return
      failed(new Error(t(`Clipen 停住了（代碼 ${code}）。作品還在，可以重新開啟。`, `Clipen stopped (code ${code}). Your projects are still there; open it again.`)), 'restart')
    }, { model, port })
    if (closing) return
    remember({ provider })
    // Another program on that port sends Clipen to a free one for this time only.
    if (server.url.endsWith(`:${port}`)) remember({ port })
    running = server
    if (server.state === 'ready' || anyway) await openWorkbench()
    else await show({ name: 'ai-not-ready', id: provider, title: NAMES[provider], state: server.state })
  } catch (error) { if (!closing) await failed(error, 'restart') }
}

/** The one installer or sign-in under way. Another, or going elsewhere, ends it. */
let helper = null
function endHelper() {
  const child = helper
  helper = null
  child?.end()
}
/** Let one run to its end: its exit code, or null once it was ended or replaced. */
async function follow(child) {
  endHelper()
  helper = child
  const code = await child.done
  if (helper !== child) return null
  helper = null
  return closing ? null : code
}
const notDone = (id, step, message) => show({ name: 'ai-failed', id, title: NAMES[id], step, message })

/** Install an AI with its maker's own installer, or have an old one update itself; then sign in. */
async function getAI(id, { updating = false } = {}) {
  if (!engine || (updating && !findPrograms(engine.environment)[id])) return
  endHelper()
  await show({ name: 'getting-ai', id, title: NAMES[id], maker: programs.PROGRAMS[id].maker, updating })
  log(`\n--- ${new Date().toISOString()} ${updating ? 'update' : 'install'} ${id}\n`)
  let said = ''
  const hear = (text) => { log(text); said = (said + text).slice(-4000) }
  const step = updating ? 'update' : 'install'
  const code = await follow(updating ? programs.update(id, findPrograms(engine.environment)[id], engine.environment, hear)
    : programs.install(id, engine.environment, hear))
  if (code === null) return
  engine.environment = await terminalEnvironment()
  // An installer may end with a complaint about something small although the program is there.
  const there = Boolean(findPrograms(engine.environment)[id])
  if (code !== 0 && (updating || !there)) return notDone(id, step, said.split(/\r?\n/).map(tidy).filter(Boolean).slice(-4).join('\n'))
  if (!there) return notDone(id, step, t(`安裝程式跑完了，但還是找不到 ${NAMES[id]}。`, `The installer finished, but ${NAMES[id]} still was not found.`))
  return checkSignIn(id, { fresh: !updating })
}

/** On to the workbench when this AI is signed in, otherwise to its sign-in. */
async function checkSignIn(id, { fresh = false } = {}) {
  const file = findPrograms(engine.environment)[id]
  if (!file) return chooseAI()
  if (!(await programs.signedIn(id, file, engine.environment))) return show({ name: 'sign-in', id, title: NAMES[id], fresh })
  // The Clipen that is open has only to look again, as its page does when it comes back.
  if (engine.server?.provider === id && engine.reaches(file)) return openWorkbench()
  // Another AI is open: whether to change to this one is still the person's to pick.
  return engine.server && engine.server.provider !== id ? chooseAI() : open(id)
}

/** The program opens the browser and waits there for the person; this app only waits for the program. */
async function signIn(id) {
  if (!engine) return
  engine.environment = await terminalEnvironment()
  const file = findPrograms(engine.environment)[id]
  if (!file) return chooseAI()
  endHelper()
  if (!(await programs.canSignInHidden(id, file, engine.environment))) return signInWindow(id)
  await show({ name: 'signing-in', id, title: NAMES[id] })
  const code = await follow(programs.signIn(id, file, engine.environment))
  if (code === null) return
  log(`sign-in ${id}: ${code}\n`)
  if (window && !window.isDestroyed()) { window.show(); window.focus() }
  if (code !== 0) return notDone(id, 'sign-in', '')
  return checkSignIn(id)
}

/** The other way to sign in: the program in a window of the system's own, with nothing to type but what it asks. */
async function signInWindow(id) {
  const file = engine && findPrograms(engine.environment)[id]
  if (!file) return
  endHelper()
  await show({ name: 'signing-in', id, title: NAMES[id], apart: true })
  const problem = await shell.openPath(await programs.writeWindowFile(id, file, engine.environment, path.join(DATA, 'window')))
  if (problem) { log(`${problem}\n`); await notDone(id, 'sign-in', problem) }
}

/** Asked for from the workbench's list of AIs: its page makes way, and 返回 comes back to it. */
async function aiFromWorkbench(step, id) {
  if (!Object.hasOwn(NAMES, id) || !engine?.server || view.name !== 'workbench' || !(await mayLeavePage(step === 'sign-in' ? 'sign-in' : 'install'))) return
  leaveWorkbench()
  if (step === 'sign-in') await signIn(id)
  else await getAI(id, { updating: step === 'update' })
}

async function openWorkbench() {
  endHelper()
  const server = engine.server
  if (!server) return
  running = server
  atStart = false
  view = { name: 'workbench' }
  await window.loadURL(server.url + place)
}

/** Note where in the workbench the person is before the app's own screens take its place. */
function leaveWorkbench() {
  if (atStart || !running || !window) return
  try {
    const { origin, pathname, search } = new URL(window.webContents.getURL())
    if (origin === running.url) place = pathname + search
  } catch { /* Home, then. */ }
}

/** The menu's reload: the page starts over from what is saved. */
async function reload() {
  if (window && await mayLeavePage('reload')) window.webContents.reload()
}

/** The home page with its import dialog open: the menu's way to what the page's own button does. */
async function importProjects() {
  if (!engine?.server || atStart || !(await mayLeavePage('leave'))) return
  await window.loadURL(`${running.url}/?import=1`)
}

/** A folder for the page: its footage, where films go, a template. The person's pick, or null. */
async function pickFolder(title) {
  if (!window || window.isDestroyed()) return null
  if (window.isMinimized()) window.restore()
  window.focus()
  const { canceled, filePaths } = await dialog.showOpenDialog(window, { title, message: title, properties: ['openDirectory', 'createDirectory'] })
  return canceled ? null : filePaths[0] ?? null
}

/** Keep the projects in another folder, such as one on an external disk, and take the ones there are along. */
async function changeFolder(then) {
  if (!engine || !['workbench', 'ai-not-ready', 'no-folder'].includes(view.name)) return
  if (engine.server && !(await mayStop('move'))) return
  const { canceled, filePaths } = await dialog.showOpenDialog(window, {
    title: t('選擇放作品的地方', 'Choose where projects are kept'),
    message: t('Clipen 會在你選的資料夾裡放一個「Clipen App」資料夾。', 'Clipen puts a folder named “Clipen App” in the one you choose.'),
    buttonLabel: t('放在這裡', 'Keep them here'),
    properties: ['openDirectory', 'createDirectory'],
  })
  if (canceled || !filePaths[0]) return
  // Always a folder of its own: one a terminal's Clipen was started in stays that Clipen's.
  const folder = path.basename(filePaths[0]) === 'Clipen App' ? filePaths[0] : path.join(filePaths[0], 'Clipen App')
  // Those folders are replaced by an update and deleted when Clipen is removed.
  const inside = (parent) => { const way = path.relative(parent, folder); return !way.startsWith('..') && !path.isAbsolute(way) }
  if (inside(DATA) || inside(path.dirname(process.execPath))) {
    await dialog.showMessageBox(window, { type: 'warning', message: t('這裡不能放作品', 'Projects cannot be kept here'), detail: t('這是 Clipen 自己用的資料夾，更新或移除時會清掉。請選別的資料夾。', 'This folder is Clipen’s own and is cleared when it is updated or removed. Choose another one.'), buttons: [t('好', 'OK')] })
    return
  }
  const from = engine.workspace
  if (path.resolve(folder) === path.resolve(from)) return
  const count = engine.projectCount()
  let along = false
  if (count > 0) {
    const { response } = await dialog.showMessageBox(window, {
      type: 'question',
      message: t(`把現在的 ${count} 個作品一起搬過去？`, `Move your ${count === 1 ? 'project' : `${count} projects`} there too?`),
      detail: t(
        `搬到 ${named(folder)}。\n\n每個作品都複製好、確認內容一樣之後，才會刪掉原來的那份。AI 看過就不再用的截圖和舊版預覽不會搬，會跟著刪掉。\n\n選「留在原處」的話，要把位置換回來才看得到它們。`,
        `To ${named(folder)}.\n\nEach project is copied and compared before the original is deleted. Stills and old previews the AI no longer uses are not moved, and go with the originals.\n\nIf you leave them, you will see them again only after changing back to this place.`),
      buttons: [t('一起搬', 'Move them'), t('留在原處', 'Leave them'), t('取消', 'Cancel')],
      defaultId: 0,
      cancelId: 2,
    })
    if (response === 2) return
    along = response === 0
  }
  if (!(await mayLeavePage('move'))) return
  leaveWorkbench()
  place = then === 'import' ? '/?import=1' : '/'
  try {
    await show({ name: 'moving', folder: named(folder), percent: null })
    await engine.stop()
    if (along) {
      await engine.move('desktop-move', from, folder, (percent) => {
        if (closing) return
        view = { name: 'moving', folder: named(folder), percent }
        tell()
      })
    } else await fs.promises.mkdir(folder, { recursive: true })
    if (closing) return
    remember({ workspace: folder, leaving: along ? from : undefined })
    Object.assign(engine, { workspace: folder, chosen: true })
  } catch (error) {
    if (!closing) await failed(error, 'restart')
    return
  }
  await chooseAI({ straight: true })
}

/** After a move, and again next time if it was cut short: remove what the new folder holds from the old one. */
async function cleanMoved() {
  const { leaving, workspace } = choices()
  if (!leaving || !workspace) return
  await show({ name: 'moving', folder: named(workspace), percent: null, cleaning: true })
  try { await engine.move('desktop-forget', leaving, workspace) } catch (error) { log(`${error.message}\n`); return }
  remember({ leaving: undefined })
}

/** The disk with the projects was unplugged: say so instead of leaving a page where nothing works. */
async function checkFolder() {
  if (closing || view.name !== 'workbench' || !engine?.missing) return
  leaveWorkbench()
  await show({ name: 'no-folder', folder: named(engine.workspace) })
  await engine.stop()
}

async function restart() {
  if (!engine || !(await mayStop('restart')) || !(await mayLeavePage('restart'))) return
  leaveWorkbench()
  await show({ name: 'opening' })
  await engine.stop()
  await chooseAI({ straight: true })
}

/** What the list beside the AI's name in the workbench picks: an AI, and a model of it (null: its own setting). */
let switching = false
async function switchTo(provider, model) {
  if (switching || !engine?.server || view.name !== 'workbench') return false
  switching = true
  try {
    leaveWorkbench()
    // One installed or signed in to since Clipen opened is found too.
    engine.environment = await terminalEnvironment()
    return (await open(provider, { model })) !== false
  } finally { switching = false }
}

/** The running Clipen changed to another AI by itself, with its page as it was: next time opens with that one too. */
function tookAI(provider) {
  if (!Object.hasOwn(NAMES, provider) || !engine?.server) return
  engine.server.provider = provider
  remember({ provider })
}

async function changeAI() {
  if (!engine || !['workbench', 'ai-not-ready'].includes(view.name) || !(await mayLeavePage('switch'))) return
  leaveWorkbench()
  await chooseAI()
}

/** Look for a newer app: quietly as Clipen runs, or with an answer when the person asked. */
async function checkUpdate(asked = false) {
  let found = null
  let reached = true
  try {
    found = await findUpdate(VERSION, process.platform)
    // The same version is looked at again as long as nothing vouched for it: its release may have been put right.
    if (found && (newer?.version !== found.version || newer.unsettled)) {
      await vouch(found)
      newer = found
    }
  } catch (error) { found = null; reached = false; log(`update check: ${error.message}\n`) }
  if (found) {
    const fetching = fetchUpdate(newer)
    if (asked && newer.fetching && !newer.file) {
      await dialog.showMessageBox(window, { type: 'info', message: t(`正在下載 ${found.version}`, `Downloading ${found.version}`), detail: t('你可以繼續用，下載好會在作品列表上面告訴你。', 'Keep working. You are told above your projects when it is ready.'), buttons: [t('好', 'OK')] })
      return
    }
    await fetching
    if (window && !atStart && (newer.file || newer.manual)) window.webContents.send('update', updateNow())
  }
  if (!asked || !window) return
  if (found) return getUpdate()
  await dialog.showMessageBox(window, reached
    ? { type: 'info', message: t('已經是最新版', 'You have the newest version'), detail: t(`你用的是 ${VERSION}。`, `This is ${VERSION}.`), buttons: [t('好', 'OK')] }
    : { type: 'warning', message: t('現在查不到有沒有新版', 'Could not check for a new version'), detail: t('請確認網路，晚一點再試。', 'Check your connection and try again later.'), buttons: [t('好', 'OK')] })
}

/** Whether a version found is installed by itself, left to the person, or `wrong`: not the file its own note is about. */
async function vouch(update) {
  try { Object.assign(update, await selfUpdate.vouched(update, { signer: () => (signer ??= selfUpdate.signerOf()) })) } catch (error) {
    if (!(error instanceof selfUpdate.Wrong)) throw error
    log(`update ${update.version}: ${error.message}\n`)
    update.wrong = true
  }
  update.unsettled = Boolean(update.wrong || update.manual)
  // A version tried before, with the old one opening again after, is not tried over and over.
  if (!update.wrong && choices().update_failed === update.version) update.manual = true
}

/** What the page says about a newer app: nothing until it is either ready or the person's to fetch. */
const updateNow = () => (newer && (newer.file || newer.manual) ? { version: newer.version, ready: Boolean(newer.file) } : null)

const UPDATES = path.join(DATA, 'updates')
let signer // a promise: who signed this app, or null; asked only where that decides

/** Download a newer app in the background; only one that may be installed by itself, see `vouch`. */
async function fetchUpdate(update) {
  if (update.file || update.manual || update.wrong || update.fetching) return
  update.fetching = true
  try {
    const file = await selfUpdate.download(update, UPDATES)
    if (await selfUpdate.trusted(file, update, await signer)) update.file = file
    else {
      update.manual = true
      log(`update ${update.version}: nothing vouches for the file, so it is not installed by itself\n`)
      fs.rmSync(file, { force: true })
    }
  } catch (error) {
    log(`update ${update.version}: ${error.message}\n`)
    // Once may be a download carried on from another file. Twice is what is there, and is not fetched over and over.
    if (error instanceof selfUpdate.Wrong && update.missed) { update.wrong = true; return }
    update.missed = error instanceof selfUpdate.Wrong
    setTimeout(() => { if (!closing) checkUpdate() }, 10 * 60 * 1000) // It carries on from what is there.
  } finally { update.fetching = false }
}

/** Put the downloaded app in place of this one and open it. Whatever goes wrong before that leaves this one running. */
async function installUpdate() {
  const { version, file } = newer
  const { response } = await dialog.showMessageBox(window, {
    type: 'info',
    message: t(`更新到 ${version}`, `Update to ${version}`),
    detail: t('Clipen 會關閉，換成新版，再自己打開。作品和下載的東西都會留著。', 'Clipen closes, is replaced by the new version and opens again. Your projects and what it downloaded stay.'),
    buttons: [t('更新', 'Update'), t('稍後', 'Later')],
    defaultId: 0,
    cancelId: 1,
  })
  if (response !== 0 || !(await mayStop('update')) || !(await mayLeavePage('update'))) return
  try {
    // Checked again: it may have been lying there for days.
    if (!(await selfUpdate.trusted(file, newer, await signer))) throw new Error('the file is not the one that was checked')
    if (MAC) await selfUpdate.hand(file, version, autoUpdater)
    remember({ updating: version })
    if (WINDOWS) await selfUpdate.install(file)
  } catch (error) {
    log(`update ${version}: ${error.message}\n`)
    remember({ updating: undefined })
    newer = { ...newer, file: undefined, manual: true }
    return getUpdate()
  }
  await leave(MAC ? () => autoUpdater.quitAndInstall() : undefined)
}

/** After an update, or one that did not work: what it left is cleared, and a version that failed is left to the person. */
function settleUpdate() {
  const { updating } = choices()
  if (updating) remember({ updating: undefined, update_failed: later(updating, VERSION) ? updating : undefined })
  if (updating) fs.rmSync(UPDATES, { recursive: true, force: true })
}

/** For an app that is not signed, the browser downloads the new one and the person puts it in place, so the system
 *  checks it as it did the first one. */
async function getUpdate() {
  if (!newer || !window) return
  if (newer.file) return installUpdate()
  const { version, url } = newer
  if (newer.wrong) {
    await dialog.showMessageBox(window, { type: 'warning', message: t(`先不要裝 ${version}`, `Do not install ${version} yet`), detail: t('放在網路上的檔案跟 Clipen 簽名的不一樣。你現在的 Clipen 可以照常用，晚一點再檢查一次。', 'The file on the internet is not the one Clipen signed. The Clipen you have works as before; check again later.'), buttons: [t('好', 'OK')] })
    return
  }
  const { response } = await dialog.showMessageBox(window, {
    type: 'info',
    message: t(`更新到 ${version}`, `Update to ${version}`),
    detail: `${MAC
      ? t('1. 按「下載」，瀏覽器會開始下載，Clipen 會關閉。\n2. 解開下載的檔案，把 Clipen 拖到「應用程式」，選「取代」。\n3. 第一次打開如果被擋下來，到「系統設定」的「隱私權與安全性」按「強制打開」。',
        '1. Press Download. Your browser starts the download and Clipen closes.\n2. Unzip the file, drag Clipen to Applications and choose Replace.\n3. If the first opening is stopped, go to System Settings, Privacy & Security, and press Open Anyway.')
      : t('1. 按「下載」，瀏覽器會開始下載，Clipen 會關閉。\n2. 打開下載的檔案。出現藍色警告時，按「其他資訊」，再按「仍要執行」。\n3. 裝好後打開 Clipen。',
        '1. Press Download. Your browser starts the download and Clipen closes.\n2. Open the file. If a blue warning appears, press More info, then Run anyway.\n3. Open Clipen once it is installed.')}\n\n${t('作品和語音模型都會留著。', 'Your projects and speech models stay.')}`,
    buttons: [t('下載', 'Download'), t('稍後', 'Later')],
    defaultId: 0,
    cancelId: 1,
  })
  if (response !== 0) return
  await shell.openExternal(url)
  await quit()
}

/** What the person is about to do, as the questions before it name it. */
const doing = (action) => ({
  close: t('關閉', 'close'), restart: t('重新啟動', 'restart'), update: t('更新', 'update'), switch: t('切換 AI', 'switch AI'), move: t('換位置', 'move'), reload: t('重新載入', 'reload'),
  leave: t('離開這個作品', 'leave this project'), 'sign-in': t('登入', 'sign in'), install: t('安裝', 'install'), files: t('離開這個作品', 'leave this project'), repair: t('修好檔案', 'put the files right'), remove: t('移除', 'remove it'), model: t('換模型', 'change the model'),
}[action])

/** Closing or restarting while something is under way would stop it; ask first. */
async function mayStop(action) {
  if (!window) return true
  let question = {
    'setting-up': [t('Clipen 還在準備', 'Clipen is still being set up'), t('現在關閉，下次打開會從停下來的地方接著下載。', 'If you close it now, the download carries on from here next time.')],
    moving: [t('作品還在搬', 'Your projects are still being moved'), t('現在關閉，還沒搬完的作品會留在原來的位置，下次再搬一次就好。', 'If you close now, what is not moved yet stays where it was. Move it again next time.')],
    'getting-ai': [view.updating ? t(`${view.title} 還沒更新好`, `${view.title} is still being updated`) : t(`${view.title} 還沒安裝好`, `${view.title} is still being installed`), t('現在關閉，下次打開再按一次就好。', 'If you close now, just press the button again next time.')],
    'repairing-files': [t('檔案還沒修好', 'The files are still being put right'), t('現在關閉，下次打開會接著補。', 'If you close now, the rest is fetched next time.')],
    'changing-model': [t('模型還在換', 'The model is still being changed'), t('現在關閉，會繼續用現在的模型，下次再換一次就好。', 'If you close now, the model in use stays. Change it again next time.')],
  }[view.name]
  if (!question) {
    const busy = await engine?.busy()
    if (busy && !busy.editing && !busy.exporting) return true
    if (busy === undefined) return true
    question = busy === null
      // It runs but gives no answer: better to say so than to stop something unseen.
      ? [t('不確定 Clipen 是不是還在忙', 'Clipen may still be working'), t(`它現在沒有回應。如果 AI 正在剪片，或影片正在匯出，現在${doing(action)}會中斷。`, `It is not answering right now. If the AI is editing or a film is being exported, it stops when you ${doing(action)}.`)]
      : busy.editing && busy.exporting
        ? [t('AI 還在剪片，影片也還在匯出', 'The AI is still editing, and a film is being exported'), t(`現在${doing(action)}，這兩件事都會中斷。作品和之前的版本都還在，影片要重新匯出。`, `Both stop when you ${doing(action)}. Your project and its earlier versions stay; the film has to be exported again.`)]
        : busy.exporting
          ? [t('影片還在匯出', 'A film is still being exported'), t(`現在${doing(action)}，這支影片不會存好，要重新匯出。`, `If you ${doing(action)} now, the film is not saved and has to be exported again.`)]
          : [t('AI 還在剪片', 'The AI is still editing'), t(`現在${doing(action)}，正在剪的這一輪會中斷。作品和之前的版本都還在。`, `If you ${doing(action)} now, this round of editing stops. Your project and its earlier versions stay.`)]
  }
  const { response } = await dialog.showMessageBox(window, {
    type: 'warning',
    message: question[0],
    detail: question[1],
    buttons: [t(`還是${doing(action)}`, `${doing(action)[0].toUpperCase()}${doing(action).slice(1)} anyway`), t('取消', 'Cancel')],
    defaultId: 1,
    cancelId: 1,
  })
  return response === 0
}

/** Ask the workbench's page, which is Clipen's own; null when it does not answer in time. */
function askPage(code, wait) {
  return Promise.race([
    window.webContents.executeJavaScript(code).catch((error) => { log(`page: ${error.message}\n`); return null }),
    new Promise((resolve) => setTimeout(resolve, wait, null)),
  ])
}

/** A change made by hand and not saved is only on the page (apps/web/src/unsaved.ts), so before the page goes the
 *  person is asked to save it. False when they stay, or when it could not be saved. */
async function mayLeavePage(action) {
  if (!window || atStart || !running) return true
  const unsaved = await askPage('window.clipenUnsaved?.list() ?? []', 12_000)
  if (!Array.isArray(unsaved) || unsaved.length === 0 || !window) return true
  const { response } = await dialog.showMessageBox(window, {
    type: 'warning',
    message: t('還有修改沒儲存', 'Some changes are not saved'),
    detail: `${unsaved.map((name) => `• ${name}`).join('\n')}\n\n${t(`不儲存就${doing(action)}，這些修改會不見。`, `They are lost if you ${doing(action)} without saving.`)}`,
    buttons: [t(`儲存並${doing(action)}`, `Save and ${doing(action)}`), t('不儲存', 'Do not save'), t('取消', 'Cancel')],
    defaultId: 0,
    cancelId: 2,
  })
  if (response === 1) await askPage('window.clipenUnsaved?.drop?.()', 2_000)
  if (response !== 0) return response === 1
  if (await askPage('window.clipenUnsaved.save()', 60_000) === true) return true
  if (window) {
    await dialog.showMessageBox(window, {
      type: 'warning', message: t('沒有儲存成功', 'It could not be saved'), detail: t(`修改還在畫面上，所以先不${doing(action)}。請看畫面上的說明，再試一次。`, 'Your changes are still on the page, so nothing was done. See what the page says, then try again.'), buttons: [t('好', 'OK')],
    })
  }
  return false
}

/** Remove what the app downloaded, on a Mac, where dragging an app to the Trash leaves it behind. */
async function removeData() {
  const { response } = await dialog.showMessageBox(window, {
    type: 'warning',
    message: t('移除 Clipen app 下載的東西？', 'Remove everything the Clipen app downloaded?'),
    detail: t(
      `會刪掉這個 app 的語音模型和執行程式，然後關閉。之後把 Clipen 從「應用程式」丟到垃圾桶就移除完成。\n\n作品會留在 ${engine ? named(engine.workspace) : '影片資料夾'}，用終端機安裝的 Clipen 也不受影響。`,
      `This deletes the app's speech models and programs, then closes it. Drag Clipen from Applications to the Trash to finish removing it.\n\nYour projects stay in ${engine ? named(engine.workspace) : 'your Movies folder'}, and a Clipen installed from the terminal is not affected.`),
    buttons: [t('移除並關閉', 'Remove and close'), t('取消', 'Cancel')],
    defaultId: 1,
    cancelId: 1,
  })
  if (response !== 0) return
  closing = true
  endHelper()
  await show({ name: 'removing' })
  await engine?.stop()
  logStream.end()
  for (const name of await fs.promises.readdir(DATA)) {
    await fs.promises.rm(path.join(DATA, name), { recursive: true, force: true }).catch(() => {})
  }
  app.exit(0)
}

/** The folder projects are kept in. What is in it is Clipen's own and hidden, so a note there says what it is and
 *  where the finished films are. */
async function openWorkspace() {
  const { workspace: folder, chosen } = workspaceNow()
  try {
    if (!chosen) fs.mkdirSync(folder, { recursive: true })
    const note = path.join(folder, t('這裡放的是什麼.txt', 'What is in this folder.txt'))
    await fs.promises.writeFile(note, t(
      '這裡放 Clipen 的作品：剪輯紀錄、每個版本和預覽。它們在一個隱藏的資料夾（.clipen）裡，平常看不到。\r\n\r\n請不要自己搬動或刪掉裡面的東西。要換位置，用 Clipen 選單的「作品放在哪裡」。\r\n\r\n匯出好的影片不在這裡，在放毛片的資料夾裡的「Clipen 匯出」，或你匯出時選的位置。Clipen 選單的「打開匯出的影片」可以直接帶你過去。\r\n',
      'Clipen keeps your projects here: the edits, every version and the previews. They are in a hidden folder (.clipen), so the folder looks empty.\r\n\r\nPlease do not move or delete anything in it yourself. To keep projects elsewhere, use “Where projects are kept” in the Clipen menu.\r\n\r\nExported films are not here. They are in “Clipen 匯出” inside your footage folder, or where you chose when exporting. “Open exported films” in the Clipen menu takes you there.\r\n'))
    shell.showItemInFolder(note)
  } catch { shell.openPath(folder) } // A full or read-only disk: the folder itself, then.
}

/** The newest film that was exported, shown in its folder. */
async function openFilms() {
  const last = await engine?.get('/api/system/last-export')
  if (last?.path) shell.showItemInFolder(last.path)
  else if (last?.folder) shell.openPath(last.folder)
  else if (window) {
    await dialog.showMessageBox(window, {
      type: 'info',
      message: engine?.server ? t('還沒有匯出過影片', 'No film has been exported yet') : t('先打開工作台', 'Open the workbench first'),
      detail: t('匯出後會存在放毛片的資料夾裡的「Clipen 匯出」，匯出時也可以換位置。', 'Films are saved in “Clipen 匯出” inside your footage folder, or where you choose when exporting.'),
      buttons: [t('好', 'OK')],
    })
  }
}

// --- What was downloaded (engine.files, src/clipen/desktop_files.py) -------------------------------------------

/** From the menu, a failed setup, or the list after something was done with it. */
async function showFiles() {
  if (!engine || ['setting-up', 'moving', 'getting-ai', 'closing', 'removing', 'checking-files', 'repairing-files', 'changing-model'].includes(view.name)) return
  if (view.name === 'workbench') {
    if (!(await mayLeavePage('files'))) return
    leaveWorkbench()
  }
  await show({ name: 'opening' })
  try {
    const { parts, folder } = await engine.files('list')
    // Without them the list still works: Clipen may not be set up yet.
    const { models = [] } = await engine.models('list').catch(() => null) ?? {}
    await show({ name: 'files', parts, folder: TRIAL ? folder : null, seen, models, windows: WINDOWS, device: (await engine.status()).speech_device })
  } catch (error) {
    // The list is made by Clipen's own Python: when that is what is broken, the app can still tell and put it right.
    const carried = await engine.checkCarried().catch(() => null)
    if (!carried?.broken) { await failed(error, 'begin'); return }
    seen = { app: carried }
    await show({ name: 'files', parts: [{ id: 'app', bytes: 0, needed: true, removable: false, download_bytes: 0 }], folder: TRIAL ? DATA : null, seen })
  }
}

/** Read every file and compare it with what was downloaded, like a game launcher's file check. Changes nothing. */
async function checkFiles() {
  if (view.name !== 'files') return
  const step = (part, percent) => { view = { name: 'checking-files', part, percent }; tell() }
  await show({ name: 'checking-files', part: 'app', percent: 0 })
  try {
    // The program and its Python came with the app itself, and are compared with it; that also makes sure that the
    // Python the rest is checked with is whole.
    const carried = await engine.checkCarried()
    if (view.name !== 'checking-files') return
    const found = carried.broken ? {} : (await engine.files('check', null, ({ part, percent }) => step(part, percent)))?.result
    if (view.name !== 'checking-files' || !found) return
    seen = { app: carried, ...found }
  } catch (error) { if (view.name === 'checking-files') await failed(error, 'files'); return }
  view = { name: 'files' }
  await showFiles()
}

/** Put right what the check found: the app's own part from the app, the rest by downloading only what is broken. */
async function repairFiles() {
  if (view.name !== 'files' || !seen || !(await closeFor('repair'))) return
  try {
    await show({ name: 'repairing-files', part: 'app' })
    const { broken } = await engine.checkCarried({ repair: true })
    // With Clipen's own Python broken the rest could not be looked at before.
    if (broken || seen.app.broken) await engine.files('check', null, ({ part }) => { view = { name: 'repairing-files', part }; tell() })
    await engine.files('repair', null, ({ part, waiting }) => { view = { name: 'repairing-files', part, waiting }; tell() })
    if (closing) return
    seen = null
    // What was damaged and is downloaded by setup is fetched now, without asking again: that is what was asked for.
    ready = (await engine.status()).ready
    await (ready ? begin() : setUp({ updated: true }))
  } catch (error) { if (!closing) await failed(error, 'files') }
}

/** Remove one part. What Clipen cannot work without is downloaded again before the next edit, and that is said. */
async function removePart(part) {
  if (view.name !== 'files') return
  const { bytes, needed, download_bytes: download } = view.parts.find((one) => one.id === part) ?? {}
  if (!bytes) return
  const size = (count) => (count >= 1e9 ? `${(count / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(count / 1e6))} MB`)
  const name = partNames()[part]
  const { response } = await dialog.showMessageBox(window, {
    type: 'warning',
    message: t(`移除${name}？`, `Remove ${name}?`),
    detail: `${t(`會空出 ${size(bytes)}。`, `This frees ${size(bytes)}.`)}${needed
      ? t(`沒有它就不能剪片，下次要剪之前得重新下載大約 ${size(download)}。`, ` Clipen cannot edit without it: about ${size(download)} has to be downloaded again before the next edit.`)
      : part === 'older' ? t('這一版用不到它們。', ' This version does not use them.')
        : part === 'unfinished' ? t('下次會從頭下載，不能接著下載。', ' The download then starts over instead of carrying on.')
        : t('下次用到時會再下載。', ' It is downloaded again the next time it is needed.')}\n\n${t('作品和毛片不會動到。', 'Your projects and footage are not touched.')}`,
    buttons: [t('移除', 'Remove'), t('取消', 'Cancel')],
    defaultId: 1,
    cancelId: 1,
  })
  if (response !== 0 || !(await closeFor('remove'))) return
  try {
    await show({ name: 'repairing-files', part, removing: true })
    await engine.files('remove', part)
    if (needed) remember({ removed: true }) // Made room on purpose: not downloaded again until they say so.
    seen = null
    ready = (await engine.status()).ready
    view = { name: 'opening' }
    await showFiles()
  } catch (error) { await failed(error, 'files') }
}

/** Change a local model over to a newer one, or back to the one before. The one in use stays until the other is
 *  fetched, checked and tried, so this can stop at any point. */
async function changeModel(step, job) {
  if (view.name !== 'files' || !['upgrade', 'back'].includes(step)) return
  const model = view.models?.find((one) => one.job === job)
  const other = step === 'upgrade' ? model?.newer : model?.before
  if (!other) return
  const size = (count) => (count >= 1e9 ? `${(count / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(count / 1e6))} MB`)
  const { response } = await dialog.showMessageBox(window, {
    type: 'question',
    message: step === 'upgrade' ? t(`換成 ${other.name}？`, `Change to ${other.name}?`) : t(`換回 ${other.name}？`, `Go back to ${other.name}?`),
    detail: step === 'upgrade'
      ? t(`會下載大約 ${size(other.download_bytes)}，用一小段樣本跟現在的 ${model.name} 比過，沒問題才換。舊的會留 14 天，期間會多佔大約 ${size(other.extra_bytes)}，之後自動清掉。做過的作品不會重算。`,
        `About ${size(other.download_bytes)} is downloaded and tried on short samples beside ${model.name}; Clipen changes over only if it does as well. The old one is kept for 14 days, about ${size(other.extra_bytes)} more on the disk, then cleared away. Finished projects are not worked out again.`)
      : other.download_bytes ? t(`它已經清掉了，要重新下載大約 ${size(other.download_bytes)}。`, `It was cleared away, so about ${size(other.download_bytes)} is downloaded again.`)
        : t('它還在這台電腦上，不用下載。', 'It is still on this computer, so nothing is downloaded.'),
    buttons: [step === 'upgrade' ? t('換新', 'Change') : t('換回', 'Go back'), t('取消', 'Cancel')],
    defaultId: 1,
    cancelId: 1,
  })
  if (response !== 0 || !(await closeFor('model'))) return
  try {
    await show({ name: 'changing-model', part: job, percent: 0 })
    const done = await engine.models(step, job, (told) => { view = { ...told, name: 'changing-model' }; tell() })
    if (closing) return
    if (done?.kept) await dialog.showMessageBox(window, { type: 'info', message: t('沒有換', 'Nothing was changed'), detail: done.kept.message, buttons: [t('好', 'OK')] })
    seen = null
    view = { name: 'opening' }
    await showFiles()
  } catch (error) { if (!closing) await failed(error, 'files') }
}

/** Which part of a Windows computer recognises speech; the other kind is downloaded in its place. */
async function speechDevice(device) {
  if (view.name !== 'files' || !['gpu', 'cpu'].includes(device)) return
  const { response } = await dialog.showMessageBox(window, {
    type: 'question',
    message: device === 'gpu' ? t('改用顯示卡辨識語音？', 'Recognise speech on the graphics card?') : t('改用處理器辨識語音？', 'Recognise speech on the processor?'),
    detail: device === 'gpu' ? t('會快很多，需要 6 GB 以上記憶體的 NVIDIA 顯示卡。要重新下載語音辨識，大約 8 GB。如果顯示卡跑不動，會自動改回處理器。', 'Much faster. It needs an NVIDIA card with at least 6 GB of memory, and speech recognition is downloaded again, about 8 GB. If the card cannot run it, Clipen goes back to the processor by itself.')
      : t('會慢一點，但任何電腦都能用。要重新下載語音辨識。', 'Slower, but it works on any computer. Speech recognition is downloaded again.'),
    buttons: [t('改用', 'Switch'), t('取消', 'Cancel')],
    defaultId: 1,
    cancelId: 1,
  })
  if (response !== 0 || !(await closeFor('repair'))) return
  try {
    await engine.speech(device)
    seen = null
    await begin()
  } catch (error) { await failed(error, 'begin') }
}

/** Files are replaced or removed only while Clipen itself is not running. */
async function closeFor(action) {
  if (!(await mayStop(action))) return false
  await engine.stop()
  return true
}

const partNames = () => ({
  app: t('Clipen 的程式', 'Clipen itself'), runtime: t('Clipen 用到的套件', 'Clipen’s packages'), speech: t('語音辨識', 'speech recognition'), browser: t('畫圖文用的瀏覽器', 'the browser that draws graphics'),
  ffmpeg: t('影片處理工具', 'the video tools'), cutout: t('去背', 'cutout'), fonts: t('AI 用過的字型', 'fonts the AI used'),
  alignment: t('字幕對時', 'caption timing'), older: t('舊版留下的檔案', 'what an earlier version left'), unfinished: t('沒下載完的檔案', 'unfinished downloads'),
})

async function leaveFiles() {
  await engine?.stopHelper()
  if (engine?.server) await openWorkbench()
  else await begin()
}

/** Put what the logs say into one file the person can read first, and open the page to tell what happened. */
async function reportProblem() {
  if (!window) return
  const { response } = await dialog.showMessageBox(window, {
    type: 'info',
    message: t('回報問題', 'Report a problem'),
    detail: t(
      `1. 按「整理紀錄」，「下載項目」裡會多一個文字檔。裡面的帳號名稱、資料夾和檔名都先遮掉了；${TRIAL ? '最近幾支片的剪輯計畫、片上的字和審片說的話會留著，才查得出問題' : '有版本、哪一步失敗、錯誤訊息和花多久，沒有片子的內容'}。\n2. 瀏覽器會打開回報的頁面（GitHub，要先登入）。那一頁是公開的，寫下你做了什麼、看到什麼。\n3. 想附上紀錄，就先打開文字檔看過，再拖進那一頁。\n\nClipen 不會自己把任何東西送出去。`,
      `1. Press Prepare. A text file appears in Downloads, with your account name, folders and files taken out. ${TRIAL ? 'The plan of your newest films, the words on them and what the reviewing AI said stay in, so that the trouble can be found' : 'It holds the version, what failed, the error messages and how long things took, and nothing of what is in your films'}.\n2. Your browser opens the page for reports (GitHub, which asks you to sign in). That page is public: write what you did and what you saw.\n3. To add the log, read through the text file first, then drag it onto that page.\n\nClipen sends nothing by itself.`),
    buttons: [t('整理紀錄', 'Prepare'), t('取消', 'Cancel')],
    defaultId: 0,
    cancelId: 1,
  })
  if (response !== 0) return
  try {
    if (engine?.server) await upToDate(path.join(DATA, 'logs', 'film-times.log'))
    const file = await writeReport({
      downloads: app.getPath('downloads'),
      title: t('Clipen 問題回報', 'Clipen problem report'),
      facts: [['Clipen app', VERSION], ['System', `${process.platform} ${process.getSystemVersion()} ${process.arch}`],
        ['AI', rememberedProvider() ?? '-'], ['Screen', view.name], ['Message', view.name === 'failed' ? view.message : '-']],
      logs: [LOG, path.join(DATA, 'logs', 'server-errors.log'), path.join(DATA, 'logs', 'film-times.log'), path.join(DATA, 'logs', 'beside-films.log')],
      folders: [DATA, workspaceNow().workspace],
      brief: !TRIAL,
    })
    shell.showItemInFolder(file)
    await shell.openExternal(REPORT_PAGE)
  } catch (error) {
    log(`report: ${error.message}\n`)
    await dialog.showMessageBox(window, { type: 'warning', message: t('沒有整理好', 'The file could not be made'), detail: error.message, buttons: [t('好', 'OK')] })
  }
}

function menu() {
  const clipen = [
    { label: t('切換 AI…', 'Switch AI…'), click: changeAI },
    { label: t('匯入舊作品…', 'Import Projects…'), click: importProjects },
    { label: t('作品放在哪裡…', 'Where Projects Are Kept…'), click: () => changeFolder() },
    { label: t('下載的檔案…', 'Downloaded Files…'), click: () => showFiles() },
    { label: t('重新啟動 Clipen', 'Restart Clipen'), click: restart },
    { type: 'separator' },
    { label: t('打開匯出的影片', 'Open Exported Films'), click: openFilms },
    { label: t('打開作品資料夾', 'Open the Projects Folder'), click: openWorkspace },
    { type: 'separator' },
    { label: t('檢查新版…', 'Check for Updates…'), click: () => checkUpdate(true) },
    { label: t('回報問題…', 'Report a Problem…'), click: reportProblem },
    ...(TRIAL ? [{ label: t('打開紀錄檔', 'Show the Log'), click: () => shell.showItemInFolder(LOG) }] : []),
  ]
  return Menu.buildFromTemplate([
    ...(MAC
      ? [{
          label: 'Clipen',
          submenu: [{ role: 'about', label: t('關於 Clipen', 'About Clipen') }, { type: 'separator' }, ...clipen, { type: 'separator' },
            { label: t('移除下載的東西…', 'Remove Everything Downloaded…'), click: removeData }, { type: 'separator' },
            { role: 'hide', label: t('隱藏 Clipen', 'Hide Clipen') }, { role: 'hideOthers', label: t('隱藏其他', 'Hide Others') }, { type: 'separator' },
            { role: 'quit', label: t('結束 Clipen', 'Quit Clipen') }],
        }]
      : [{ label: 'Clipen', submenu: [...clipen, { type: 'separator' }, { role: 'quit', label: t('結束', 'Exit') }] }]),
    { label: t('編輯', 'Edit'), submenu: [{ role: 'undo', label: t('還原', 'Undo') }, { role: 'redo', label: t('重做', 'Redo') }, { type: 'separator' },
      { role: 'cut', label: t('剪下', 'Cut') }, { role: 'copy', label: t('拷貝', 'Copy') }, { role: 'paste', label: t('貼上', 'Paste') }, { role: 'selectAll', label: t('全選', 'Select All') }] },
    { label: t('顯示方式', 'View'), submenu: [{ label: t('重新載入', 'Reload'), accelerator: 'CmdOrCtrl+R', click: reload }, { type: 'separator' },
      { role: 'resetZoom', label: t('實際大小', 'Actual Size') }, { role: 'zoomIn', label: t('放大', 'Zoom In') }, { role: 'zoomOut', label: t('縮小', 'Zoom Out') }, { type: 'separator' },
      { role: 'togglefullscreen', label: t('全螢幕', 'Full Screen') }, ...(TRIAL ? [{ role: 'toggleDevTools', label: t('開發者工具', 'Developer Tools') }] : [])] },
    { label: t('視窗', 'Window'), submenu: [{ role: 'minimize', label: t('縮到最小', 'Minimize') }, { role: 'close', label: t('關閉', 'Close') }] },
    { role: 'help', label: t('說明', 'Help'), submenu: [{ label: t('快捷鍵', 'Shortcuts'), click: () => { if (window && !atStart) void askPage("window.dispatchEvent(new Event('clipen:shortcuts'))", 1000) } },
      { label: t('回報問題…', 'Report a Problem…'), click: reportProblem }] },
  ])
}

/** The workbench's language was changed there; the app's own words follow it. */
function speak(language) {
  if (!['zh-TW', 'en'].includes(language) || language === spoken()) return
  setLanguage(language)
  remember({ language })
  Menu.setApplicationMenu(menu())
}

const ours = (url) => {
  if (url === START_URL) return true
  try { return running !== null && new URL(url).origin === running.url } catch { return false }
}
// A page, or a letter to one address with nothing else filled in.
const openOutside = (url) => { if (/^(?:https:\/\/|mailto:[\w.+-]+@[\w.-]+$)/.test(url)) shell.openExternal(url) }

/** The window's own colour, seen for the moment before its page is there. */
const ground = () => (nativeTheme.shouldUseDarkColors ? '#11100F' : '#D9D6CF')

/** Light, dark, or as the computer is: picked in the workbench. The title bar, the menus and this app's own screens follow. */
function wear(look) {
  if (!['system', 'light', 'dark'].includes(look)) return
  if (look !== nativeTheme.themeSource) nativeTheme.themeSource = look
  if (look !== (choices().look ?? 'system')) remember({ look })
}

function createWindow() {
  window = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 960,
    minHeight: 640,
    title: 'Clipen',
    backgroundColor: ground(),
    ...(process.platform === 'linux' ? { icon: path.join(__dirname, 'icon.png') } : {}),
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false, devTools: TRIAL },
  })
  window.on('focus', checkFolder)
  window.on('page-title-updated', (event) => event.preventDefault())
  window.on('close', (event) => {
    if (closing) return
    event.preventDefault()
    quit()
  })
  window.on('closed', () => {
    window = null
    if (!closing) leave() // Gone without asking, so there is no one left to ask.
  })
  const { webContents } = window
  // Links lead out to the person's browser; the window only ever shows this app and its own Clipen.
  webContents.setWindowOpenHandler(({ url }) => { openOutside(url); return { action: 'deny' } })
  webContents.on('will-navigate', (event, url) => { if (!ours(url)) { event.preventDefault(); openOutside(url) } })
  webContents.on('render-process-gone', () => { if (!closing) window?.reload() })
  window.loadURL(START_URL).catch(() => {})
}

/** Quit once Clipen has put its work away, so nothing keeps running without a window. */
let asking = false
async function quit() {
  if (closing || asking) return
  asking = true
  const agreed = await mayStop('close') && await mayLeavePage('close')
  asking = false
  if (agreed) await leave()
}

async function leave(last = () => app.exit(0)) {
  closing = true
  endHelper()
  await show({ name: 'closing' })
  await engine?.stopHelper()
  session.defaultSession.flushStorageData() // Text being typed is kept there; written out before the process ends.
  await engine?.stop()
  last()
}

const fromStartPage = (event) => event.senderFrame?.url === START_URL
// The workbench may ask these few things of the window, and only while it is what the window shows.
const fromWorkbench = (event) => { try { return running !== null && new URL(event.senderFrame.url).origin === running.url } catch { return false } }
const actions = {
  begin, folder: () => changeFolder(), setup: () => setUp(), restart, choose: () => chooseAI(), back: () => openWorkbench(),
  open: (id) => (id in NAMES ? open(id) : undefined),
  'open-anyway': (id) => (engine?.server ? openWorkbench() : id in NAMES ? open(id, { anyway: true }) : undefined),
  install: (id) => (Object.hasOwn(NAMES, id) ? getAI(id) : undefined),
  'update-ai': (id) => (Object.hasOwn(NAMES, id) ? getAI(id, { updating: true }) : undefined),
  'sign-in': (id) => (Object.hasOwn(NAMES, id) ? signIn(id) : undefined),
  'sign-in-window': (id) => (Object.hasOwn(NAMES, id) ? signInWindow(id) : undefined),
  'signed-in': (id) => (Object.hasOwn(NAMES, id) && engine ? checkSignIn(id) : undefined),
  guide: (id) => (Object.hasOwn(NAMES, id) ? shell.openExternal(programs.PROGRAMS[id].guide) : undefined),
  report: () => reportProblem(),
  files: () => { if (view.name === 'failed') view = { name: 'opening' }; return showFiles() },
  'check-files': () => checkFiles(),
  'cancel-check': async () => { view = { name: 'opening' }; await engine?.stopHelper(); await showFiles() },
  'repair-files': () => repairFiles(),
  'remove-part': (part) => removePart(part),
  'upgrade-model': (job) => changeModel('upgrade', job),
  'model-back': (job) => changeModel('back', job),
  'speech-device': (device) => speechDevice(device),
  'leave-files': () => leaveFiles(),
  // Clipen's own program and models: somebody who tidies up in there may have a Clipen that no longer opens.
  ...(TRIAL ? { 'open-data': () => shell.openPath(DATA) } : {}),
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  drawing.register()
  app.on('second-instance', () => {
    if (!window) return
    if (window.isMinimized()) window.restore()
    window.show()
    window.focus()
  })
  app.on('before-quit', (event) => { if (!closing) { event.preventDefault(); quit() } })
  app.on('window-all-closed', () => {})
  ipcMain.handle('view', (event) => (fromStartPage(event) ? { ...view, language: spoken() } : null))
  ipcMain.on('do', (event, action, id) => {
    if (fromStartPage(event) && Object.hasOwn(actions, action)) actions[action](id)
  })
  ipcMain.on('workbench', (event, action, id) => {
    if (!fromWorkbench(event)) return
    if (action === 'get-update') getUpdate()
    else if (['install', 'update', 'sign-in'].includes(action)) aiFromWorkbench(action, id)
    else if (action === 'change-folder') changeFolder(id)
    else if (action === 'took-ai') tookAI(id)
    else if (action === 'language') speak(id)
    else if (action === 'look') wear(id)
    else if (action === 'report') reportProblem()
    else if (action === 'files') showFiles()
  })
  ipcMain.handle('change-ai', (event, provider, model) => {
    if (!fromWorkbench(event) || !Object.hasOwn(NAMES, provider) || !(model === null || typeof model === 'string')) return false
    return switchTo(provider, model)
  })
  ipcMain.on('kept', (event) => {
    event.returnValue = fromWorkbench(event) ? kept : null
    if (event.returnValue) kept = {}
  })
  ipcMain.handle('update', (event) => (fromWorkbench(event) ? updateNow() : null))
  app.whenReady().then(() => {
    const allowed = new Set(['notifications', 'clipboard-sanitized-write', 'fullscreen'])
    session.defaultSession.setPermissionRequestHandler((contents, permission, answer) => answer(allowed.has(permission) && ours(contents.getURL())))
    setLanguage(choices().language ?? languageOf(app.getPreferredSystemLanguages()))
    nativeTheme.themeSource = ['light', 'dark'].includes(choices().look) ? choices().look : 'system'
    nativeTheme.on('updated', () => { if (window && !window.isDestroyed()) window.setBackgroundColor(ground()) })
    app.setAboutPanelOptions({ applicationName: 'Clipen', applicationVersion: VERSION, version: '', copyright: 'MIT License' })
    Menu.setApplicationMenu(menu())
    createWindow()
    settleUpdate()
    begin()
    checkUpdate()
    setInterval(() => checkUpdate(), 6 * 60 * 60 * 1000)
  })
}
