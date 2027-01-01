// The layers of a film, drawn by the app that is open, in windows nobody sees. On a Mac every further run of the app is an
// app to the system and its icon jumps in the Dock; a window more is not. Clipen's Python side asks through a socket in a
// folder only this person can read: the folder of a job in, its pictures and its answer left there as by a run of its own.
const { app, powerSaveBlocker } = require('electron')
const fs = require('node:fs')
const net = require('node:net')
const os = require('node:os')
const path = require('node:path')
const { register, draw, answered } = require('./film-draw.cjs')

// The Python side asks for no more pages at once than the computer has room for; this is only the end of it.
const MOST = 8
const working = new Set()
let folder = null, server = null, awake = null

const stay = () => {
  if (working.size && awake === null) awake = powerSaveBlocker.start('prevent-app-suspension')
  else if (!working.size && awake !== null) { powerSaveBlocker.stop(awake); awake = null }
}

function taken(connection) {
  let asked = '', begun = false, window = null, off = false
  connection.setEncoding('utf8')
  connection.on('error', () => {})
  // Whoever asked has gone or called it off: nobody waits for the pictures any more.
  connection.on('close', () => { off = true; if (window && !window.isDestroyed()) window.destroy() })
  connection.on('data', async (text) => {
    asked += text
    if (begun || !asked.includes('\n')) return
    begun = true
    const place = Array.from({ length: MOST }, (_, n) => n).find((n) => !working.has(n))
    try {
      const job = JSON.parse(asked.split('\n')[0])
      if (job.hello) return void connection.end('{"here":true}\n')
      if (place === undefined) return void connection.end('{"full":true}\n')
      working.add(place)
      stay()
      const answer = await draw(path.resolve(job.folder), `film-${place}`, (one) => {
        window = one
        if (off) return void one.destroy()
        if (job.beside) try { os.setPriority(one.webContents.getOSProcessId(), 10) } catch { /* It is drawn all the same. */ }
      }).catch((error) => ({ error: String(error?.stack ?? error) }))
      if (!off) answered(path.resolve(job.folder), answer)
      connection.end('{"over":true}\n')
    } catch (error) {
      connection.end(`${JSON.stringify({ error: String(error?.message ?? error) })}\n`)
    } finally {
      if (place !== undefined) working.delete(place)
      stay()
    }
  })
}

/** Opens it; the path of its socket, or null where it cannot be had. */
async function openRoom() {
  if (server) return server.address()
  try {
    // A socket's path may be no longer than about a hundred letters.
    folder = fs.mkdtempSync(path.join(os.tmpdir().length < 70 ? os.tmpdir() : '/tmp', 'clipen-'))
    fs.chmodSync(folder, 0o700)
    server = net.createServer(taken)
    await new Promise((resolve, reject) => { server.once('error', reject); server.listen(path.join(folder, 'draw'), resolve) })
    app.on('will-quit', closeRoom)
    return server.address()
  } catch { closeRoom(); return null }
}

function closeRoom() {
  server?.close()
  server = null
  if (folder) fs.rmSync(folder, { recursive: true, force: true })
  folder = null
}

module.exports = { register, openRoom, closeRoom }
