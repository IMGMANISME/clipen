// A run of the app that only draws the layers of a film: Clipen's Python side starts the app once more with
// `--clipen-film <job folder>`; that run opens no other window (film-draw.cjs).
const { app, powerSaveBlocker } = require('electron')
const path = require('node:path')
const { register, draw, answered } = require('./film-draw.cjs')

const folder = path.resolve(process.argv[process.argv.indexOf('--clipen-film') + 1])
app.setPath('userData', path.join(folder, 'profile'))
if (process.platform === 'darwin') { app.commandLine.appendSwitch('use-mock-keychain'); app.setActivationPolicy('prohibited'); app.dock?.hide() }
for (const [name, value] of [['ignore-gpu-blocklist'], ['disable-component-update'], ['disable-background-timer-throttling'], ['disable-renderer-backgrounding'], ['force-color-profile', 'srgb'],
  ['host-resolver-rules', 'MAP * ~NOTFOUND'], ['proxy-server', 'http://127.0.0.1:9']]) app.commandLine.appendSwitch(name, value)

const finish = (answer, code) => { answered(folder, answer); app.exit(code) }
const failed = (error) => finish({ error: String(error?.stack ?? error) }, 1)
process.on('uncaughtException', failed)
app.on('window-all-closed', () => {})
register()
app.whenReady().then(async () => {
  powerSaveBlocker.start('prevent-app-suspension')
  finish(await draw(folder, 'film'), 0)
}).catch(failed)
