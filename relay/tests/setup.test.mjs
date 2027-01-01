// The setting up, with a wrangler that is not real: no account is touched.
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { createServer } from 'node:http'
import { copyFileSync, cpSync, existsSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { question } from '../src/sums.js'
import { environment } from './env.mjs'

const relay = fileURLToPath(new URL('..', import.meta.url))

// Remembers what it was asked and what it was handed, and answers as Cloudflare's own tool does. `state` is what is in the account.
function wrangler(folder) {
  writeFileSync(join(folder, 'wrangler.mjs'), `
    import { appendFileSync, existsSync, readFileSync, writeFileSync } from 'node:fs'
    const args = process.argv.slice(2), asked = args.join(' '), at = ${JSON.stringify(join(folder, 'state.json'))}
    const state = { signedIn: false, accounts: [{ id: 'a1', name: 'One' }], dbs: [], secrets: null, fail: {}, ...(existsSync(at) ? JSON.parse(readFileSync(at, 'utf8')) : {}) }
    const save = () => writeFileSync(at, JSON.stringify(state)), out = (what) => console.log(typeof what === 'string' ? what : JSON.stringify(what, null, 2))
    appendFileSync(${JSON.stringify(join(folder, 'asked'))}, asked + '\\n')
    const wrong = Object.entries(state.fail).find(([start]) => asked.startsWith(start))
    if (wrong) { console.error(wrong[1]); process.exit(1) }
    if (asked === '--version') out('4.177.0')
    else if (args[0] === 'login') { out('Opening a link in your default browser: https://dash.cloudflare.com/oauth2/auth?x=1\\n'); state.signedIn = true; save() }
    else if (args[0] === 'whoami') { out({ loggedIn: state.signedIn, accounts: state.accounts, tokenPermissions: state.permissions ?? ['workers_scripts:write', 'd1:write'] }); if (!state.signedIn) process.exit(1) }
    else if (!state.signedIn) { console.error('Not logged in.'); process.exit(1) }
    else if (asked.startsWith('d1 list')) out('a banner\\n' + JSON.stringify(state.dbs.map(({ name, uuid }) => ({ name, uuid }))))
    else if (asked.startsWith('d1 create')) { state.dbs.push({ name: args[2], uuid: 'the-id', jurisdiction: args[4] }); save() }
    else if (asked.startsWith('d1 info')) out(state.dbs.find((one) => one.name === args[2]))
    else if (asked.startsWith('secret list')) { if (!state.secrets) { console.error('This Worker does not exist on your account. [code: 10007]'); process.exit(1) } out(Object.keys(state.secrets).map((name) => ({ name, type: 'secret_text' }))) }
    else if (args[0] === 'deploy') {
      state.secrets = JSON.parse(readFileSync(args[args.indexOf('--secrets-file') + 1], 'utf8')); save()
      out('env.DOOR ("' + (state.tells ? state.secrets.DOOR : '(hidden)') + '")\\nDeployed\\n  https://clipen-usage.someone.workers.dev')
      if (state.tells) { console.error('Something new went wrong with ' + state.secrets.DOOR); process.exit(1) }
    }`)
  return `${process.execPath} ${join(folder, 'wrangler.mjs')}`
}

const OWN = 'PRIVATE-do-not-share.txt'
const doorIn = (folder) => readFileSync(join(folder, OWN), 'utf8').match(/^內容：([0-9a-f]{32})\n/m)?.[1]
const stateOf = (folder) => JSON.parse(readFileSync(join(folder, 'state.json'), 'utf8'))
const given = (folder, state) => writeFileSync(join(folder, 'state.json'), JSON.stringify({ ...(existsSync(join(folder, 'state.json')) ? stateOf(folder) : {}), ...state }))

const copier = (folder) => { const at = join(folder, 'copy'); writeFileSync(at, `#!/bin/sh\ncat > '${join(folder, 'copied')}'\n`, { mode: 0o755 }); return at }

async function setUp(folder, { args = [], answers, silent = false } = {}) {
  // The address it tries is workers.dev: sent to this computer instead, by a line loaded before it.
  const got = []
  rmSync(join(folder, 'asked'), { force: true })
  const server = createServer((asked, answer) => { got.push([asked.url, asked.headers['user-agent'], asked.headers['x-clipen-usage']])
    let body = ''
    asked.on('data', (part) => { body += part }).on('end', () => { answer.statusCode = silent ? 404 : 200; answer.end(JSON.stringify({ received: JSON.parse(body).records?.map((one) => one.id) })) })
  })
  await new Promise((ready) => server.listen(0, '127.0.0.1', ready))
  const here = join(folder, 'here.mjs')
  writeFileSync(here, `const real = fetch; globalThis.fetch = (url, how) => real(url.replace('https://clipen-usage.someone.workers.dev', 'http://127.0.0.1:${server.address().port}'), how)`)
  const child = spawn(process.execPath, ['--import', here, join(relay, 'setup.mjs'), ...args], {
    env: { ...process.env, CLOUDFLARE_API_TOKEN: 'somebody-elses', CLIPEN_WRANGLER: wrangler(folder), CLIPEN_RELAY_CONFIG: join(folder, 'wrangler.json'), CLIPEN_WAIT: '1', CLIPEN_COPY: copier(folder), ...(answers ? { CLIPEN_ANSWERS: '1' } : {}) }, stdio: ['pipe', 'pipe', 'pipe'],
  })
  child.stdin.end(answers ?? '')
  let said = ''
  for (const part of [child.stdout, child.stderr]) part.on('data', (text) => { said += text })
  const status = await new Promise((done) => child.on('close', done))
  server.close()
  // Whatever happened: the way in is never on the screen, and is left nowhere but in its own file.
  const doors = [stateOf(folder).secrets?.DOOR, existsSync(join(folder, OWN)) ? readFileSync(join(folder, OWN), 'utf8').match(/[0-9a-f]{32}/)?.[0] : undefined].filter(Boolean)
  for (const door of doors) assert.ok(!said.includes(door), said)
  assert.ok(!/undefined|\[object|    at /.test(said), said)
  assert.deepEqual(readdirSync(folder).filter((one) => one.startsWith('.handing-over') || one.endsWith('.new')), [])
  return { status, said, got, config: JSON.parse(readFileSync(join(folder, 'wrangler.json'), 'utf8')), asked: existsSync(join(folder, 'asked')) ? readFileSync(join(folder, 'asked'), 'utf8').trim().split('\n').map((one) => one.replace(/ --config .*/, '')) : [] }
}

const folder = (state = {}) => { const made = mkdtempSync(join(tmpdir(), 'relay-')); copyFileSync(join(relay, 'wrangler.json'), join(made, 'wrangler.json')); given(made, state); return made }
const count = ({ asked }, start) => asked.filter((one) => one.startsWith(start)).length

test('it makes the database in the EU once, tries it, and a second time changes nothing', async () => {
  const at = folder()
  const one = await setUp(at)
  assert.equal(one.status, 0, one.said)
  assert.ok(one.asked.includes('d1 create clipen-usage --jurisdiction eu'))
  assert.equal(one.config.d1_databases[0].database_id, 'the-id')
  const door = doorIn(at)
  assert.match(door, /^[0-9a-f]{32}$/)
  assert.equal(stateOf(at).secrets.DOOR, door)
  assert.ok(!readFileSync(join(at, 'wrangler.json'), 'utf8').includes(door))
  assert.equal(statSync(join(at, OWN)).mode & 0o777, 0o600)
  assert.deepEqual(one.got, [['/records', 'Clipen', door], ['/forget', 'Clipen', door]])
  assert.equal(readFileSync(join(at, 'copied'), 'utf8'), door)
  assert.ok(one.said.includes('好了，收得到，也刪得掉。') && one.said.includes(OWN))
  const again = await setUp(at)
  assert.equal(again.status, 0, again.said)
  assert.equal(doorIn(at), door)
  assert.equal(stateOf(at).secrets.DOOR, door)
  assert.deepEqual([count(again, 'login'), count(again, 'd1 create'), stateOf(at).dbs.length], [0, 0, 1])
})

test('it says in plain words why it stopped, and goes on from there the next time', async () => {
  const E = (text) => `\n✘ [ERROR] ${text}\n`
  for (const [step, text, words] of [
    ['--version', 'npm error code ENOTFOUND\nnpm error network request to https://registry.npmjs.org/wrangler failed', '連不上網路'],
    ['login', E('Timed out waiting for authorization code, please try again.'), '兩分鐘內沒有按允許'],
    ['login', E('Error: Consent denied. You must grant consent to Wrangler in order to login.'), '按了不允許'],
    ['login', E('The OAuth callback server could not bind to localhost:8976 because the port is already in use.'), '其他終端機視窗關掉'],
    ['d1 create', E("Please verify your account's email address and try again."), '確認信'],
    ['deploy', E('You can either deploy your worker to one or more routes by specifying them in your wrangler.json file, or register a workers.dev subdomain here:\nhttps://dash.cloudflare.com/a1/workers/onboarding'), 'Workers & Pages'],
    ['d1 execute', E('A request to the Cloudflare API failed. fetch failed'), '連不上網路'],
    ['deploy', E('Some error nobody has seen'), 'Some error nobody has seen'],
  ]) {
    const at = folder({ fail: { [step]: text } })
    const stopped = await setUp(at)
    assert.equal(stopped.status, 1)
    assert.ok(stopped.said.includes('停住了') && stopped.said.includes(words), `${step}: ${stopped.said}`)
    const door = existsSync(join(at, OWN)) ? readFileSync(join(at, OWN), 'utf8').match(/[0-9a-f]{32}/)[0] : undefined
    given(at, { fail: {} })
    const then = await setUp(at)
    assert.equal(then.status, 0, then.said)
    assert.equal(stateOf(at).dbs.length, 1)
    if (door) assert.equal(doorIn(at), door)
  }
})

test('a sign-in that ran out is made anew once', async () => {
  const at = folder({ signedIn: true, permissions: ['account:read'] })
  const missing = await setUp(at)
  assert.deepEqual([missing.status, count(missing, 'login')], [1, 1])
  assert.ok(missing.asked.includes('login --scopes account:read user:read workers:write workers_scripts:write d1:write'))
  const always = await setUp(folder({ fail: { 'd1 list': 'Authentication error [code: 10000]' } }))
  assert.deepEqual([always.status, count(always, 'login')], [1, 1])
})

test('of several accounts one is chosen, and remembered', async () => {
  const accounts = [{ id: 'a1', name: 'One' }, { id: 'a2', name: 'Two' }]
  const at = folder({ accounts })
  assert.ok((await setUp(at)).said.includes('請在終端機裡執行'))
  assert.ok((await setUp(at, { answers: '7\n' })).said.includes('沒有這個數字'))
  const chosen = await setUp(at, { answers: '2\n' })
  assert.deepEqual([chosen.status, chosen.config.account_id], [0, 'a2'], chosen.said)
  assert.equal((await setUp(at)).status, 0)
  assert.ok((await setUp(folder({ accounts: [] }))).said.includes('看不到你的帳號'))
})

test('a database that is not in the EU, or not known to be, is not used', async () => {
  for (const [more, words] of [[{ jurisdiction: 'us' }, '不在歐盟'], [{}, '沒有說它只放在歐盟']]) {
    const at = await setUp(folder({ dbs: [{ name: 'clipen-usage', uuid: 'old', ...more }] }))
    assert.equal(at.status, 1)
    assert.ok(at.said.includes(words), at.said)
    assert.equal(count(at, 'deploy') + count(at, 'd1 create') + count(at, 'd1 execute'), 0)
  }
})

test('without its file the way in is not changed behind anyone\'s back', async () => {
  const at = folder()
  await setUp(at)
  const door = doorIn(at)
  rmSync(join(at, OWN))
  const lost = await setUp(at)
  assert.equal(lost.status, 1)
  assert.ok(lost.said.includes('不見了'))
  assert.equal(stateOf(at).secrets.DOOR, door)
  assert.equal((await setUp(at, { args: ['new-door'] })).status, 0)
  assert.notEqual(doorIn(at), door)
  assert.equal(stateOf(at).secrets.DOOR, doorIn(at))
})

test('a way in that was part of an address is taken for spent: another is made, once', async () => {
  const old = 'c'.repeat(32), at = folder({ signedIn: true, secrets: { DOOR: old } })
  writeFileSync(join(at, OWN), `這個檔只給你自己。\n\n名稱：CLIPEN_USAGE\n內容：https://clipen-usage.someone.workers.dev/${old}\n`)
  given(at, { fail: { deploy: 'fetch failed' } })
  const cut = await setUp(at), door = doorIn(at)
  assert.deepEqual([cut.status, cut.said.includes(old)], [1, false])
  given(at, { fail: {} })
  const then = await setUp(at)
  assert.equal(then.status, 0, then.said)
  assert.notEqual(door, old)
  assert.deepEqual([doorIn(at), stateOf(at).secrets.DOOR], [door, door])
  assert.ok(then.said.includes('收件網址：https://clipen-usage.someone.workers.dev（') && then.said.includes('通關字已經複製好了') && !then.said.includes(old))
})

test('the way in is not said even where the tool says it, nor where the address does not answer', async () => {
  const told = await setUp(folder({ tells: true }))
  assert.equal(told.status, 1)
  assert.ok(told.said.includes('Something new went wrong with •••'), told.said)
  const silent = await setUp(folder(), { silent: true })
  assert.equal(silent.status, 1)
  assert.ok(silent.said.includes('還連不到') && silent.got.length === 12)
})

test('the line to paste works from the folder, moves to the home folder and keeps what is there', () => {
  const home = mkdtempSync(join(tmpdir(), 'home of-')), bin = mkdtempSync(join(tmpdir(), 'bin-')), from = join(home, 'Downloads', 'clipen-usage-2')
  cpSync(relay, from, { recursive: true, filter: (one) => !/tests|\.wrangler/.test(one) })
  const run = (version, ...args) => {
    writeFileSync(join(bin, 'node'), `#!/bin/sh\nif [ "$1" = -v ]; then echo v${version}; exit; fi\nif [ "$1" = -e ]; then exec ${process.execPath} -e "Object.defineProperty(process.versions, 'node', { value: '${version}' }); $2"; fi\necho "node $*" "$PWD"\n`, { mode: 0o755 })
    writeFileSync(join(bin, 'npx'), '#!/bin/sh\necho "npx $*" "$PWD"\n', { mode: 0o755 })
    return spawnSync('/bin/sh', [join(from, 'start.sh'), ...args], { encoding: 'utf8', env: { HOME: home, PATH: `${bin}:/usr/bin:/bin` } })
  }
  const to = realpathSync(home) + '/clipen-usage'
  assert.equal(run('22.19.0').stdout, `node setup.mjs ${to}\n`)
  writeFileSync(join(to, OWN), 'mine')
  for (const old of ['20.19.1', '22.18.0', '18.0.0']) assert.match(run(old, 'report', '7').stdout, /不用升級[^]*npx --yes node@22\.24\.0 -e 0 [^]*npx --yes node@22\.24\.0 report\.mjs 7 .*clipen-usage\n$/)
  assert.equal(run('24.1.0', 'login').stdout, `node setup.mjs login ${to}\n`)
  assert.equal(readFileSync(join(to, OWN), 'utf8'), 'mine')
})

test('the page in Clipen and the relay say the same of where it is kept, and no way in is written down', () => {
  const said = JSON.parse(readFileSync(join(relay, '../src/clipen/usage_destination.json'), 'utf8'))
  const { PLACE, KEEP_DAYS, ...rest } = JSON.parse(readFileSync(join(relay, 'wrangler.json'), 'utf8')).vars
  const { url, ...place } = said
  assert.equal(typeof url, 'string')
  assert.deepEqual(place, PLACE)
  assert.equal(KEEP_DAYS, 330)
  assert.ok(!('DOOR' in rest))
})

test('the charts are written to this computer, and it says so where nothing came', () => {
  const at = folder(), tool = join(at, 'answer.mjs')
  const report = (said) => {
    writeFileSync(tool, `console.log(${JSON.stringify(said)})`)
    return spawnSync(process.execPath, [join(relay, 'report.mjs'), '30'], { encoding: 'utf8', env: { ...process.env, CLIPEN_WRANGLER: `${process.execPath} ${tool}`, CLIPEN_REPORTS: join(at, 'reports') } })
  }
  const sums = environment().DB.db.prepare(question(30)).all()[0].sums
  const good = report(`a banner\n${JSON.stringify([{ results: [{ sums }] }])}`)
  assert.equal(good.status, 0, good.stderr)
  assert.match(readFileSync(good.stdout.match(/做好了：(.+)/)[1], 'utf8'), /Clipen 使用資料/)
  assert.equal(report('nothing').status, 1)
})
