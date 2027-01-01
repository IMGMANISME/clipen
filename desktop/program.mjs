// What of Clipen goes into the app, and the list the app's check of its files goes by: both from the folders themselves, so that
// a file that is new is in them without anybody having to think of it.
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

export const PARTS = ['src/clipen', 'apps/web/dist', 'requirements', 'pyproject.toml', 'clipen', 'README.md', 'PRIVACY.md', 'LICENSE']

/** The program as npm packs it, put into a folder. */
export function putProgram(repo, program, parts = PARTS) {
  for (const entry of parts) fs.cpSync(path.join(repo, entry), path.join(program, entry), { recursive: true, filter: (file) => !/__pycache__|\.egg-info|\.DS_Store/.test(file) })
}

/** Every file below program with its SHA-256, by its name from root. */
export function listed(root, program) {
  return Object.fromEntries(fs.readdirSync(program, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile()).map((entry) => path.join(entry.parentPath, entry.name)).sort()
    .map((file) => [path.relative(root, file).split(path.sep).join('/'), crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')]))
}
