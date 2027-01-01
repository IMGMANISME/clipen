import assert from 'node:assert/strict'
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { PLACES, next, publishTag, theVersion, write } from '../../scripts/release.mjs'
import { tagProblem } from '../../scripts/check-publish-tag.mjs'

test('a release moves the version forward only', () => {
  assert.equal(next('1.2.3', 'patch'), '1.2.4')
  assert.equal(next('1.2.3', 'minor'), '1.3.0')
  assert.equal(next('1.2.3', 'major'), '2.0.0')
  assert.equal(next('1.2.3', '1.10.0'), '1.10.0')
  for (const stale of ['1.2.3', '1.2.2', '0.9.9']) assert.throws(() => next('1.2.3', stale))
  assert.throws(() => next('1.2.3', undefined))
})

test('a test version comes before its release and after the one before', () => {
  assert.equal(next('1.1.11', '1.1.12-rc.1'), '1.1.12-rc.1')
  assert.equal(next('1.1.12-rc.1', '1.1.12-rc.2'), '1.1.12-rc.2')
  assert.equal(next('1.1.12-rc.2', '1.1.12'), '1.1.12')
  assert.equal(next('1.1.12-rc.2', 'patch'), '1.1.12')
  assert.equal(next('1.1.12', 'patch'), '1.1.13')
  for (const stale of ['1.1.12-rc.1', '1.1.11', '1.1.12-rc.0']) assert.throws(() => next('1.1.12-rc.1', stale))
  assert.throws(() => next('1.1.12', '1.1.12-rc.3'))
  for (const odd of ['1.1.12-beta.1', '1.1.12-rc', 'v1.1.12']) assert.throws(() => next('1.1.11', odd))
})

test('a test version goes out under next and never under latest', () => {
  assert.equal(publishTag('1.1.12-rc.1'), 'next')
  assert.equal(publishTag('1.1.12'), 'latest')
  assert.match(tagProblem('1.1.12-rc.1', undefined), /--tag next/)
  assert.match(tagProblem('1.1.12-rc.1', 'latest'), /--tag next/)
  assert.equal(tagProblem('1.1.12-rc.1', 'next'), null)
  assert.equal(tagProblem('1.1.12', undefined), null)
  assert.equal(tagProblem('1.1.12', 'latest'), null)
  assert.match(tagProblem('1.1.12', 'next'), /正式版/)
})

test('the version is written everywhere Clipen states it, and only when they agree', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'clipen-release-'))
  for (const [file] of PLACES) cpSync(file, path.join(root, file), { recursive: true })
  const current = JSON.parse(readFileSync('package.json', 'utf8')).version
  assert.equal(write(root, '9.9.9'), current)
  for (const [file, pattern] of PLACES) assert.equal(readFileSync(path.join(root, file), 'utf8').match(pattern)[2], '9.9.9', file)
  // A place left behind on another version stops the release before anything is written.
  cpSync('pyproject.toml', path.join(root, 'pyproject.toml'))
  assert.throws(() => write(root, '10.0.0'), /版本號不一致/)
  assert.match(readFileSync(path.join(root, 'package.json'), 'utf8'), /"version": "9\.9\.9"/)
})

test('the npm package and the desktop app are one version, and neither is packed where they differ', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'clipen-release-'))
  for (const [file] of PLACES) cpSync(file, path.join(root, file), { recursive: true })
  assert.equal(theVersion(root), JSON.parse(readFileSync('package.json', 'utf8')).version)
  assert.ok(PLACES.some(([file]) => file === 'desktop/package.json'))
  writeFileSync(path.join(root, 'desktop/package.json'), readFileSync('desktop/package.json', 'utf8').replace(/"version": "[^"]+"/, '"version": "0.0.1"'))
  assert.throws(() => theVersion(root), /desktop\/package\.json=0\.0\.1/)
  assert.match(JSON.parse(readFileSync('package.json', 'utf8')).scripts.prepack, /^node scripts\/release\.mjs --check && /)
  assert.match(readFileSync('desktop/build.mjs', 'utf8'), /const version = theVersion\(REPO\)/)
})
