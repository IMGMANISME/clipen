// The charts, for you alone: sh start.sh report [days]. It asks your own database for sums, with the sign-in that setup.mjs
// made, and writes them to a page on this computer. Nothing is put on the web.
import { spawnSync } from 'node:child_process'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { page } from './src/page.js'
import { question } from './src/sums.js'
import { command, env, first } from './tool.mjs'

const here = fileURLToPath(new URL('.', import.meta.url))
const days = Math.min(365, Math.max(1, Number.parseInt(process.argv[2] ?? '30', 10) || 30))
const { d1_databases: [{ database_name: name }] } = JSON.parse(readFileSync(process.env.CLIPEN_RELAY_CONFIG ?? join(here, 'wrangler.json'), 'utf8'))

console.log('正在整理，要一下子。')
const asked = spawnSync(command, [...first, 'd1', 'execute', name, '--remote', '--json', '--command', question(days)], {
  cwd: here, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['inherit', 'pipe', 'inherit'], env,
})
let sums
try {
  sums = JSON.parse(JSON.parse(asked.stdout.slice(asked.stdout.indexOf('[')))[0].results[0].sums)
} catch {
  console.error('沒有拿到資料。先執行 sh ~/clipen-usage/start.sh 重新登入，再試一次。')
  process.exit(1)
}
const folder = process.env.CLIPEN_REPORTS ?? join(homedir(), 'Documents', 'Clipen 使用資料')
const now = new Date()
const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
const file = join(folder, `${today}.html`)
mkdirSync(folder, { recursive: true })
writeFileSync(file, page(sums, { days, made: today }))
console.log(`做好了：${file}`)
if (!process.env.CLIPEN_REPORTS) spawnSync(process.platform === 'darwin' ? 'open' : 'explorer', [file])
