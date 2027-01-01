const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const fs = require('node:fs')
const http = require('node:http')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { newest } = require('../app/update.cjs')
const { download, hand, readMac, readWindows, serve, signerOf, trusted } = require('../app/selfupdate.cjs')

const film = crypto.randomBytes(300_000)
const sha256 = crypto.createHash('sha256').update(film).digest('hex')
const temporary = () => fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-update-'))

/** GitHub, whose line drops once in the middle. */
async function github() {
  const asked = []
  const server = http.createServer((request, response) => {
    const from = Number(/^bytes=(\d+)-$/.exec(request.headers.range)?.[1] ?? 0)
    asked.push(from)
    response.writeHead(from ? 206 : 200, { 'content-length': film.length - from })
    if (asked.length === 1) { response.write(film.subarray(0, 100_000)); setTimeout(() => response.destroy(), 100) } else response.end(film.subarray(from))
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  return { url: `http://127.0.0.1:${server.address().port}/file`, asked, close: () => server.close() }
}

test('a release carries what GitHub measured, and one without it is never downloaded', async () => {
  const url = 'https://github.com/IMGMANISME/clipen/releases/download/app-v1.0.0/Clipen-app-Mac.zip'
  const release = (asset) => [{ tag_name: 'app-v1.0.0', draft: false, assets: [{ browser_download_url: url, ...asset }] }]
  assert.deepEqual(newest(release({ size: 5, digest: `sha256:${sha256}` }), '0.1.0', 'darwin'), { version: '1.0.0', url, size: 5, sha256 })
  for (const asset of [{}, { size: 5 }, { size: 5, digest: 'md5:abc' }]) {
    const update = newest(release(asset), '0.1.0', 'darwin')
    assert.equal(update.sha256, null)
    await assert.rejects(download(update, temporary(), { ask: () => assert.fail('nothing is asked for') }))
  }
})

test('a download carries on where it stopped, and only the very file GitHub shows is kept', async () => {
  const folder = temporary()
  const from = await github()
  const update = { version: '1.0.0', url: from.url, size: film.length, sha256 }
  fs.writeFileSync(path.join(folder, 'Clipen-0.9.0.exe'), 'of before')
  await assert.rejects(download(update, folder))
  const file = await download(update, folder)
  assert.ok(from.asked[1] > 0)
  assert.deepEqual(fs.readdirSync(folder), [path.basename(file)])
  assert.ok(fs.readFileSync(file).equals(film))
  await download(update, folder)
  assert.equal(from.asked.length, 2) // It was there already.
  fs.appendFileSync(file, 'changed')
  assert.ok(fs.readFileSync(await download(update, folder)).equals(film))
  await assert.rejects(download({ ...update, version: '1.0.1', sha256: '0'.repeat(64) }, folder), /not the one/)
  assert.deepEqual(fs.readdirSync(folder), [])
  await assert.rejects(download({ ...update, size: 1000 }, folder), /longer/)
  from.close()
})

test('a disk that fills up ends the download with the reason, and it goes on once there is room', async (t) => {
  const folder = temporary(), from = await github()
  const update = { version: '1.0.0', url: from.url, size: film.length, sha256 }
  const { open } = fs.promises
  t.after(() => { fs.promises.open = open; from.close() })
  fs.promises.open = async (...one) => {
    const file = await open(...one), write = file.writeFile.bind(file)
    let room = 50_000
    file.writeFile = async (chunk) => { if ((room -= chunk.length) < 0) throw Object.assign(new Error('ENOSPC: no space left on device, write'), { code: 'ENOSPC' }); return write(chunk) }
    return file
  }
  await assert.rejects(download(update, folder), { code: 'ENOSPC' })
  fs.promises.open = open
  assert.ok(fs.readFileSync(await download(update, folder)).equals(film))
})

test('only a whole signature from a known developer counts as signed', async () => {
  const team = 'Executable=/x\nAuthority=Developer ID Application: Someone (ABCDE12345)\nAuthority=Apple Root CA\nTeamIdentifier=ABCDE12345\n'
  assert.equal(readMac(team), 'ABCDE12345')
  assert.equal(readMac('Signature=adhoc\nTeamIdentifier=not set\n'), null)
  assert.equal(readMac(team.replace('Developer ID Application', 'Apple Development')), null)
  const windows = (status, subject = 'CN=Someone') => readWindows(JSON.stringify({ status, subject, version: '1.0.0 ' }))
  assert.deepEqual(windows('Valid'), { signer: 'CN=Someone', version: '1.0.0' })
  for (const status of ['NotSigned', 'HashMismatch', 'NotTrusted', 'UnknownError']) assert.equal(windows(status).signer, null)
  assert.equal(windows('Valid', '').signer, null)
  assert.equal(readWindows('').signer, null)
  assert.equal(await trusted('/nothing', { version: '1.0.0' }, null), false)
  assert.equal(await signerOf(process.execPath), null) // This one is nobody's app.
})

test('Squirrel is given the file from this computer alone, and a refusal is an answer', async () => {
  const file = path.join(temporary(), 'Clipen-1.0.0.zip')
  fs.writeFileSync(file, film)
  const feed = await serve(file, '1.0.0')
  const { url } = await (await fetch(feed.url)).json()
  assert.ok(Buffer.from(await (await fetch(url)).arrayBuffer()).equals(film))
  assert.equal((await fetch(new URL('/', feed.url))).status, 404)
  feed.close()
  const { EventEmitter } = require('node:events')
  const updater = (event) => Object.assign(new EventEmitter(), { setFeedURL() {}, checkForUpdates() { setImmediate(() => this.emit(event, new Error('not signed by the same'))) } })
  await hand(file, '1.0.0', updater('update-downloaded'))
  await assert.rejects(hand(file, '1.0.0', updater('error')), /same/)
})
