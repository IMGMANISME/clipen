const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')

const REPO = path.join(__dirname, '..', '..')

test("every file of Clipen's own goes into the app and is on the list its check goes by", { skip: !fs.existsSync(path.join(REPO, '.git')) }, async (t) => {
  const { listed, putProgram } = await import('../program.mjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-program-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  // The page is built when the app is packed, and may not be there now.
  const parts = ['src/clipen', 'requirements', 'pyproject.toml', 'clipen', 'README.md', 'PRIVACY.md', 'LICENSE']
  putProgram(REPO, path.join(root, 'program'), parts)
  const list = listed(root, path.join(root, 'program'))
  const own = execFileSync('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard', ...parts], { cwd: REPO, encoding: 'utf8' }).split('\0').filter((file) => file && fs.existsSync(path.join(REPO, file)))
  assert.ok(own.length > 200)
  assert.deepEqual(own.filter((file) => list[`program/${file}`] !== crypto.createHash('sha256').update(fs.readFileSync(path.join(REPO, file))).digest('hex')), [])
})
