// The keys updates are signed with (scripts/update-key.mjs), as the person who releases Clipen uses them. Every key here is
// made for the test and gone with it; the keychain and the clipboard are stand-ins.
const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { NOTE, readNote } = require('../app/update-note.cjs')

const temporary = () => fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-key-'))
/** As much of a Windows installer as is looked at. */
function installer(version, folder = temporary()) {
  const file = path.join(folder, 'Clipen-app-Windows.exe')
  const says = Buffer.from(`ProductName\0\0Clipen\0\0ProductVersion\0\0${version}\0\0`, 'utf16le')
  fs.writeFileSync(file, Buffer.concat([Buffer.from('MZ'), crypto.randomBytes(500), says, says, crypto.randomBytes(5000)]))
  return file
}

/** A Mac and somebody at it who does what they are told; `slip` is what they copy the first time instead. `kept.manager` is
 *  their password app, by name, and `power` counts down to the moment everything stops. */
function atTheMac({ slip } = {}) {
  const said = [], mac = { said, power: Infinity, kept: { chain: {}, manager: {}, clipboard: '', open: [] } }, { kept } = mac
  const step = () => { if (mac.power-- <= 0) throw new Error('the power went out') }
  mac.on = {
    chain: {
      has: (slot) => Boolean(kept.chain[slot]), get: (slot) => { step(); return kept.chain[slot] ?? '' },
      put: (slot, line) => { step(); assert.ok(!kept.chain[slot]); if (!mac.refuses) kept.chain[slot] = line }, drop: (slot) => { step(); delete kept.chain[slot] },
    },
    clipboard: { secret: (text) => { kept.clipboard = text }, copy: (text) => { kept.open.push(text); kept.clipboard = text }, paste: () => kept.clipboard },
  }
  mac.wait = async (text) => {
    said.push(text)
    step()
    const name = /名稱寫「(.+?)」/.exec(text)?.[1]
    if (name) { mac.last = name; kept.manager[name] = kept.clipboard; return }
    const from = text.includes('剛剛那一筆') ? mac.last : mac.picks ?? Object.keys(kept.manager)[0]
    kept.clipboard = slip ?? `${kept.manager[from]}\n`
    slip = undefined
  }
  mac.say = (text) => said.push(text)
  mac.main = () => kept.chain.clipen
  mac.spare = () => Object.values(kept.manager).at(-1)
  return mac
}
const publics = (mac) => [...mac.kept.clipboard.matchAll(/：(.+)$/gm)].map((match) => match[1])

test('two keys are made and put away, and nothing private is shown, left on the clipboard or written down', async () => {
  const { main, publicOf } = await import('../../scripts/update-key.mjs')
  const mac = atTheMac({ slip: 'something else' })
  await main(['new'], mac)
  assert.notEqual(mac.main(), mac.spare())
  assert.deepEqual(publics(mac), [mac.main(), mac.spare()].map(publicOf))
  assert.ok(mac.said.some((text) => text.includes('不一樣')))
  for (const secret of [mac.main(), mac.spare()]) {
    assert.match(secret, /^clipen-private-key-/)
    // Copied in the open is what other devices and clipboard managers get.
    assert.ok(![...mac.said, ...mac.kept.open].join('\n').includes(secret.slice(-43)))
  }
  const before = structuredClone(mac.kept)
  await assert.rejects(main(['new'], mac), /已經有鑰匙/)
  assert.deepEqual(mac.kept, before)
})

test('an installer is signed as what it is; a test version, another file than was meant and something else are not', async () => {
  const { main, publicOf, versionOf } = await import('../../scripts/update-key.mjs')
  const mac = atTheMac()
  await main(['new'], mac)
  const file = installer('1.2.0'), folder = path.dirname(file), sha256 = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')
  assert.equal(versionOf(file), '1.2.0')
  await main(['sign', file, sha256.toUpperCase()], mac)
  const text = fs.readFileSync(path.join(folder, NOTE.win32), 'utf8')
  assert.deepEqual(readNote(text, { version: '1.2.0', platform: 'win32', keys: [publicOf(mac.main())] }), { version: '1.2.0', size: fs.statSync(file).size, sha256 })
  for (const [bad, args, why] of [[installer('1.2.0-rc.3'), [], /測試版/], [installer('1.2.0'), [sha256], /不是同一個/]]) {
    await assert.rejects(main(['sign', bad, ...args], mac), why)
    assert.deepEqual(fs.readdirSync(path.dirname(bad)), [path.basename(bad)])
  }
  fs.writeFileSync(file, 'PK a zip')
  await assert.rejects(main(['sign', file], mac), /不是 Windows 安裝檔/)
  mac.kept.chain = {}
  await assert.rejects(main(['sign', installer('1.2.0')], mac), /沒有拿到鑰匙/)
})

test('with the first key lost or leaked the spare goes on, and an app that knew both takes what it signs', async () => {
  const { main, publicOf } = await import('../../scripts/update-key.mjs')
  const mac = atTheMac()
  await main(['new'], mac)
  mac.kept.manager = { 'Clipen 備用鑰匙 2020-01-01': mac.spare() }
  const known = publics(mac), [lost, spare] = [mac.main(), mac.spare()]
  await main(['restore'], mac)
  assert.deepEqual(mac.kept.chain, { clipen: spare })
  const then = publics(mac)
  assert.equal(then[0], known[1])
  assert.ok(!then.includes(publicOf(lost)))
  const file = installer('1.2.1')
  await main(['sign', file], mac)
  const text = fs.readFileSync(path.join(path.dirname(file), NOTE.win32), 'utf8')
  for (const keys of [known, then]) assert.equal(readNote(text, { version: '1.2.1', platform: 'win32', keys }).version, '1.2.1')
  // Only the spare lost: the first stays, and another spare is made.
  await main(['backup'], mac)
  assert.deepEqual(mac.kept.chain, { clipen: spare })
  assert.notEqual(publics(mac)[1], then[1])
  // Something else on the clipboard changes nothing.
  await assert.rejects(main(['restore'], { ...mac, wait: async () => { mac.kept.clipboard = 'hello' } }), /什麼都沒有改/)
  assert.deepEqual(mac.kept.chain, { clipen: spare })
})

test('cut short at any moment, a key that signs is still there and the same command starts over', async () => {
  const { main } = await import('../../scripts/update-key.mjs')
  const OLD = 'Clipen 備用鑰匙 2020-01-01'
  for (const what of ['new', 'restore']) {
    const start = atTheMac()
    if (what === 'restore') { await main(['new'], start); start.kept.manager = { [OLD]: start.spare() } }
    let ended = false, moments = 0
    for (let power = 0; !ended; power += 1) {
      const mac = atTheMac()
      Object.assign(mac.kept, structuredClone(start.kept))
      mac.picks = OLD
      mac.power = power
      ended = await main([what], mac).then(() => true, (error) => { assert.match(error.message, /power/); return false })
      mac.power = Infinity
      if (!ended) {
        moments += 1
        const chain = Object.values(mac.kept.chain)
        if (what === 'restore') {
          assert.equal(mac.kept.manager[OLD], start.spare()) // Still there to start over with.
          assert.ok(chain.some((line) => [start.main(), start.spare()].includes(line)), `after ${power}`)
          await main([what], mac)
        } else if (chain.length) await main(['backup'], mac)
        else await main([what], mac)
      }
      assert.equal(publics(mac).length, 2)
      assert.equal(Object.keys(mac.kept.chain).join(), 'clipen')
      if (what === 'restore') assert.equal(mac.main(), start.spare())
    }
    assert.ok(moments > 3)
  }
  // The Mac's question answered with no: what was there is there, and nothing half made.
  const mac = atTheMac()
  await main(['new'], mac)
  const before = mac.main()
  mac.refuses = true
  await assert.rejects(main(['restore'], mac), /拒絕/)
  assert.deepEqual(mac.kept.chain, { clipen: before })
})

test('before and after a version goes out, whoever publishes it is told whether people get it by themselves', async () => {
  const { main, publicOf } = await import('../../scripts/update-key.mjs')
  const where = require.resolve('../app/update-keys.cjs'), before = [...require(where)]
  const mac = atTheMac(), keys = require(where), check = async (...args) => { const said = []; await main(['check', ...args.slice(0, 1)], { say: (text) => said.push(text), ask: args[1] }); return said.join() }
  const file = installer('1.2.0'), folder = path.dirname(file)
  try {
    keys.length = 0
    assert.match(await check(file), /還沒有公鑰/)
    await main(['new'], mac)
    keys.push(publicOf(mac.main()), publicOf(mac.spare()))
    assert.match(await check(file), /還沒簽名/)
    await main(['sign', file], mac)
    assert.match(await check(file), /^✓ 1\.2\.0/)
    // As GitHub gives it.
    const at = 'https://github.com/IMGMANISME/clipen/releases/download/app-v1.2.0/', names = (...all) => all.map((name) => ({ browser_download_url: at + name, size: 500 }))
    const github = (assets) => async (url) => new Response(url.endsWith('.json') ? fs.readFileSync(path.join(folder, NOTE.win32)) : JSON.stringify([{ tag_name: 'app-v1.2.0', draft: false, assets }]))
    assert.match(await check(undefined, github([])), /還沒有 App 的正式版/)
    assert.match(await check(undefined, github(names('Clipen-app-Windows.exe').map((one) => ({ ...one, size: null })))), /沒有簽名檔/)
    assert.match(await check(undefined, github([{ ...names('Clipen-app-Windows.exe')[0], size: fs.statSync(file).size }, ...names(NOTE.win32)])), /可以在 App 裡更新/)
    assert.match(await check(undefined, github(names('Clipen-app-Windows.exe', NOTE.win32))), /簽名不對/)
    fs.appendFileSync(file, 'x')
    assert.match(await check(file), /簽名不對/)
  } finally { keys.splice(0, keys.length, ...before) }
})
