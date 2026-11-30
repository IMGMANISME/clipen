#!/usr/bin/env node
// `npx @clipen/clipen-cli`: sets Clipen up on an Apple-silicon Mac with nothing installed beforehand.
//
// npx unpacks this package into a cache that may be cleared at any time, so the program is
// copied into Clipen's own folder first; the `clipen` command then runs from there. Clipen runs on
// its own fixed standalone Python, downloaded and checked into its folder: a Python the person
// installed (system, Homebrew, pyenv) is never used, so changing or removing it cannot break Clipen. Fonts are not in the package; they are downloaded from the sources pinned in
// fonts/manifest.json and checked against their SHA-256. Then the Python installer takes over.
import * as p from '@clack/prompts'
import chalk from 'chalk'
import { Command, CommanderError } from 'commander'
import { execFile, spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import { once } from 'node:events'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const PACKAGE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const { version: VERSION, description: DESCRIPTION } = JSON.parse(fs.readFileSync(path.join(PACKAGE, 'package.json'), 'utf8'))
const PYTHON = {
  tag: '3.12.16+20261026',
  url: 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.12.16%2B20261026-aarch64-apple-darwin-install_only_stripped.tar.gz',
  sha256: '353d5f1b4fd2715e7053f12f068435d5bbad16b91e057006b5d01e0925709a7e',
  bytes: 25035343,
}
// What the program needs at run time; the rest of the package (this launcher) stays in npx's cache.
const PROGRAM = ['src', 'apps/web/dist', 'requirements', 'pyproject.toml', 'clipen', 'README.md', 'LICENSE']
const FONTS = 'src/clipen/rendering/fonts'
const COMMANDS = [
  ['install', '安裝或更新 Clipen（預設）'],
  ['codex', '在目前目錄用 Codex 開啟 Clipen'],
  ['claude', '在目前目錄用 Claude Code 開啟 Clipen'],
  ['uninstall', '移除 Clipen 程式與執行環境（作品資料保留）'],
]
const brand = chalk.hex('#e9b44c')
// The same wordmark the Python side draws (src/clipen/terminal.py), gold warming to amber.
const LOGO = [
  ' ██████╗██╗     ██╗██████╗ ███████╗███╗   ██╗',
  '██╔════╝██║     ██║██╔══██╗██╔════╝████╗  ██║',
  '██║     ██║     ██║██████╔╝█████╗  ██╔██╗ ██║',
  '██║     ██║     ██║██╔═══╝ ██╔══╝  ██║╚██╗██║',
  '╚██████╗███████╗██║██║     ███████╗██║ ╚████║',
  ' ╚═════╝╚══════╝╚═╝╚═╝     ╚══════╝╚═╝  ╚═══╝',
]
const LOGO_COLOURS = [[246, 211, 122], [240, 198, 100], [233, 180, 76], [226, 160, 62], [218, 140, 52], [208, 120, 44]]
const megabytes = (bytes) => Math.round(bytes / 1e6)

class SetupError extends Error {}

// The spinner or progress bar on screen, so a failure can close it before the message is shown.
let active = null

function begin(indicator, message) {
  indicator.start(message)
  active = indicator
  return indicator
}

function finish(message) {
  active.stop(message)
  active = null
}

/** The wordmark, where colour and width allow. */
function logo() {
  if (!chalk.level || (process.stdout.columns ?? 80) < 50) return
  console.log()
  LOGO.forEach((line, index) => console.log(`  ${chalk.rgb(...LOGO_COLOURS[index])(line)}`))
  console.log(`  ${chalk.dim(`v${VERSION} · AI 剪輯工作台`)}\n`)
}

function dataRoot() {
  return path.join(os.homedir(), 'Library', 'Application Support', 'Clipen')
}

/** Download to a file and check it; nothing unchecked is ever kept. */
async function download(url, target, expected, onProgress = () => {}) {
  const response = await fetch(url, { redirect: 'follow' })
  if (!response.ok) throw new SetupError(`無法下載 ${url}（HTTP ${response.status}）`)
  const total = Number(response.headers.get('content-length')) || 0
  const partial = `${target}.part`
  const hash = crypto.createHash('sha256')
  const file = fs.createWriteStream(partial)
  let received = 0
  try {
    for await (const chunk of response.body) {
      hash.update(chunk)
      if (!file.write(chunk)) await once(file, 'drain')
      received += chunk.length
      onProgress(received, total)
    }
  } finally {
    await new Promise((resolve) => file.end(resolve))
  }
  if (hash.digest('hex') !== expected) {
    fs.rmSync(partial, { force: true })
    throw new SetupError(`${path.basename(target)} 的檢查碼不符，已刪除下載的檔案；請稍後再試或回報問題。`)
  }
  fs.renameSync(partial, target)
}

/** Clipen's own Python, if it was fetched before. */
function findPython() {
  const managed = path.join(dataRoot(), 'python', PYTHON.tag, 'bin', 'python3')
  return fs.existsSync(managed) ? managed : null
}

async function standalonePython() {
  const root = path.join(dataRoot(), 'python')
  const target = path.join(root, PYTHON.tag)
  fs.mkdirSync(root, { recursive: true, mode: 0o700 })
  const archive = path.join(root, `cpython-${PYTHON.tag}.tar.gz`)
  const label = '正在下載 Clipen 安裝程式'
  const bar = begin(p.progress({ max: 100, style: 'heavy' }), label)
  let shown = 0
  await download(PYTHON.url, archive, PYTHON.sha256, (received, total) => {
    const percent = Math.floor((received * 100) / (total || PYTHON.bytes))
    if (percent > shown && percent <= 100) {
      bar.advance(percent - shown, `${label}  ${chalk.dim(`${megabytes(received)} / ${megabytes(total || PYTHON.bytes)} MB`)}`)
      shown = percent
    }
  })
  bar.message('正在解壓縮')
  const staging = `${target}.staging-${process.pid}`
  fs.rmSync(staging, { recursive: true, force: true })
  fs.mkdirSync(staging)
  try {
    await promisify(execFile)('tar', ['-xzf', archive, '-C', staging, '--strip-components', '1'])
  } catch (error) {
    throw new SetupError(`Python 解壓縮失敗。${error.stderr ? `\n${error.stderr.trim()}` : ''}`)
  } finally {
    fs.rmSync(archive, { force: true })
  }
  fs.renameSync(staging, target)
  finish('安裝程式下載完成')
  return path.join(target, 'bin', 'python3')
}

/** This version of the program, copied where it stays; fonts downloaded and checked into it. */
async function program() {
  const root = path.join(dataRoot(), 'app')
  const target = path.join(root, VERSION)
  if (fs.existsSync(path.join(target, '.clipen-npm'))) return target
  fs.mkdirSync(root, { recursive: true, mode: 0o700 })
  const staging = `${target}.staging-${process.pid}`
  fs.rmSync(staging, { recursive: true, force: true })
  const spin = begin(p.spinner(), `正在準備 Clipen ${VERSION}`)
  for (const entry of PROGRAM) {
    const from = path.join(PACKAGE, entry)
    if (!fs.existsSync(from)) throw new SetupError(`套件缺少 ${entry}。`)
    await fs.promises.cp(from, path.join(staging, entry), { recursive: true, filter: (file) => !file.includes('__pycache__') })
  }
  const fonts = path.join(staging, FONTS)
  const manifest = JSON.parse(fs.readFileSync(path.join(fonts, 'manifest.json'), 'utf8'))
  const missing = Object.values(manifest).filter((font) => !fs.existsSync(path.join(fonts, font.file)))
  for (const [index, font] of missing.entries()) {
    spin.message(`正在下載字型 ${chalk.dim(`${index + 1} / ${missing.length}`)}`)
    await download(font.download_url, path.join(fonts, font.file), font.sha256)
  }
  fs.writeFileSync(path.join(staging, '.clipen-npm'), `${VERSION}\n`)
  fs.renameSync(staging, target)
  finish(`Clipen ${VERSION} 準備完成`)
  return target
}

function tools() {
  const has = (name) => spawnSync('/bin/sh', ['-c', `command -v ${name}`], { env: { ...process.env, PATH: `${process.env.PATH}:/opt/homebrew/bin:/usr/local/bin` } }).status === 0
  const missing = ['ffmpeg', 'ffprobe'].filter((name) => !has(name))
  if (!missing.length) return
  p.log.warn([
    '還缺 ffmpeg（輸出影片需要它）',
    has('brew') ? `請另外執行：${brand('brew install ffmpeg')}` : `請先安裝 Homebrew（https://brew.sh），再執行：${brand('brew install ffmpeg')}`,
  ].join('\n'))
}

async function launch(command) {
  if (process.platform !== 'darwin' || process.arch !== 'arm64') throw new SetupError('目前只支援 Apple 晶片（M 系列）的 Mac。')
  let python = findPython()
  const programReady = fs.existsSync(path.join(dataRoot(), 'app', VERSION, '.clipen-npm'))
  const download = (python ? 0 : PYTHON.bytes) + (programReady ? 0 : 40e6)
  // Starting Clipen when everything is in place goes straight to the program, without a frame.
  const framed = command === 'install' || download > 0
  if (framed) {
    logo()
    p.intro(chalk.bgHex('#e9b44c').black(` Clipen ${VERSION} `))
  }
  // Asking to install is already the yes; only a download the person did not ask for is confirmed here.
  if (download && command !== 'install') {
    if (!process.stdin.isTTY) throw new SetupError('第一次設定需要在互動式 Terminal 中確認。')
    const proceed = await p.confirm({ message: `需要先下載 Clipen 程式（約 ${megabytes(download)} MB），要繼續嗎？`, active: '是', inactive: '否', initialValue: true })
    if (p.isCancel(proceed) || !proceed) {
      p.cancel('已取消，沒有下載任何東西。')
      return 0
    }
  }
  if (!python) python = await standalonePython()
  const target = await program()
  if (command === 'install') tools()
  else if (framed) p.outro(chalk.dim(`正在開啟 clipen ${command}…`))
  // The installer continues this frame instead of drawing its own logo.
  const env = command === 'install' ? { ...process.env, CLIPEN_FRAME_OPEN: '1' } : process.env
  // -I: the person's PYTHONPATH, PYTHONHOME and user site never reach Clipen's Python.
  const run = spawnSync(python, ['-I', path.join(target, 'clipen'), command], { stdio: 'inherit', env })
  return run.status ?? 1
}


function formatHelp(command, helper) {
  const rows = (items, term, describe) => {
    const width = Math.max(...items.map((item) => term(item).length))
    return items.map((item) => `  ${brand(term(item).padEnd(width))}  ${describe(item)}`)
  }
  return [
    `${chalk.bold('用法：')}clipen ${chalk.dim('[指令]')}`,
    '',
    command.description(),
    '',
    chalk.bold('指令：'),
    ...rows(helper.visibleCommands(command), (sub) => sub.name(), (sub) => sub.description()),
    '',
    chalk.bold('選項：'),
    ...rows(helper.visibleOptions(command), (option) => option.flags, (option) => option.description),
    '',
    chalk.dim('第一次使用：npx @clipen/clipen-cli'),
    '',
  ].join('\n')
}

async function main() {
  let status = 0
  const cli = new Command('clipen')
    .description(DESCRIPTION)
    .version(VERSION, '-v, --version', '顯示版本')
    .helpOption('-h, --help', '顯示說明')
    .helpCommand(false)
    .configureHelp({ formatHelp })
    .configureOutput({ outputError: () => {} })
    .exitOverride()
    .action(async () => { status = await launch('install') })
  for (const [name, summary] of COMMANDS) {
    cli.command(name).description(summary).helpOption(false).action(async () => { status = await launch(name) })
  }
  try {
    await cli.parseAsync()
  } catch (error) {
    if (!(error instanceof CommanderError)) throw error
    if (error.exitCode === 0) return 0
    const given = process.argv.slice(2)
    // An unknown word reaches the bare `clipen` action as an extra argument, not as an unknown command.
    const reason = error.code === 'commander.unknownOption' ? '沒有這個選項'
      : COMMANDS.some(([name]) => name === given[0]) ? '多了不需要的參數' : '沒有這個指令'
    console.error(`${chalk.red('✗')} ${reason}：${chalk.bold(given.join(' '))}`)
    console.error(chalk.dim('執行 clipen --help 查看可用指令。'))
    return 1
  }
  return status
}

try {
  process.exitCode = await main()
} catch (error) {
  active?.error('失敗')
  p.cancel(`Clipen 安裝失敗：${error instanceof Error ? error.message : String(error)}`)
  process.exitCode = 1
}
