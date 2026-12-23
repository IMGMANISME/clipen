#!/usr/bin/env node
// Runs before every `npm publish` (prepublishOnly). A test version must go out under `next`, so `latest`, which
// people install and `clipen update` follows, stays on the last release; npm 10 would otherwise tag it latest.
// A release must not go out under `next`. npm passes the --tag it was given as npm_config_tag.
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { publishTag } from './release.mjs'

export function tagProblem(version, given) {
  const wanted = publishTag(version)
  const tag = given || 'latest'
  if (tag === wanted) return null
  return wanted === 'next'
    ? `${version} 是測試版，要用 npm publish --tag next 發布，latest 才不會變。`
    : `${version} 是正式版，要用 npm publish 發布，不要加 --tag ${tag}。`
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const { version } = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8'))
  const problem = tagProblem(version, process.env.npm_config_tag)
  if (problem) {
    console.error(`✗ ${problem}`)
    process.exit(1)
  }
}
