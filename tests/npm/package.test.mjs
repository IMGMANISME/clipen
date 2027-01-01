import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import test from 'node:test'

// Everything the package may hold. A new folder has to be let in here before it can go out.
const PROGRAM = /^(?:bin\/clipen\.js|clipen|package\.json|pyproject\.toml|LICENSE|README(?:\.[\w-]+)?\.md|desktop\/app\/report\.cjs|(?:src\/clipen|apps\/web\/dist|requirements)\/.+)$/
// What only we need, wherever it lies: tests, source maps, our own tools, build leftovers, fonts (downloaded when
// Clipen is set up), and notes: inside the program the only .md files are the Skills an AI reads.
const OURS = [/(?:^|\/)(?:tests?|__tests__|__pycache__|node_modules)\//, /(?:^|\/)test_[^/]*\.py$/, /\.(?:test|spec)\.[cm]?[jt]sx?$/,
  /\.(?:map|pyc|ttf|log)$/, /^requirements\/dev\.txt$/, /(?:^|\/)\.[^/]+$/, /^src\/clipen\/(?!skills\/).*\.md$/]
const strays = (files) => files.filter((file) => !PROGRAM.test(file) || OURS.some((kind) => kind.test(file)))

test('a file only we need is found among the packed ones', () => {
  const ours = ['requirements/dev.txt', 'apps/web/dist/assets/index-x1.js.map', 'apps/web/src/App.tsx', 'scripts/release.mjs', 'tests/npm/package.test.mjs',
    'src/clipen/tests/test_cli.py', 'src/clipen/test_cli.py', 'src/clipen/onefilm/NOTES.md', 'src/clipen/.env', 'CONTRIBUTING.md', 'desktop/app/window.cjs']
  assert.deepEqual(strays([...ours, 'clipen', 'README.zh-TW.md', 'src/clipen/cli.py', 'src/clipen/skills/builtin/SKILL.md', 'requirements/runtime.txt']), ours)
})

// What `npx @clipen/clipen-cli` unpacks: the program and its pinned font list, not the fonts themselves.
test('the npm package carries the program, not the fonts, build leftovers or anything only we need', () => {
  const packed = spawnSync('npm', ['pack', '--dry-run', '--json'], { encoding: 'utf8' })
  assert.equal(packed.status, 0, packed.stderr)
  const files = JSON.parse(packed.stdout)[0].files.map((file) => file.path)
  for (const needed of ['bin/clipen.js', 'clipen', 'pyproject.toml', 'requirements/runtime.txt', 'apps/web/dist/index.html',
    'src/clipen/bootstrap.py', 'src/clipen/rendering/fonts/manifest.json', 'src/clipen/rendering/fonts/yomogi-OFL.txt']) {
    assert.ok(files.includes(needed), needed)
  }
  assert.deepEqual(strays(files), [])
})

test('the package version follows the Python project', () => {
  const python = readFileSync('pyproject.toml', 'utf8').match(/^version = "([^"]+)"/m)[1]
  assert.equal(JSON.parse(readFileSync('package.json', 'utf8')).version, python)
})
