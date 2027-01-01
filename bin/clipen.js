#!/usr/bin/env node
// `npx @clipen/clipen-cli`: sets Clipen up on an Apple-silicon Mac, or 64-bit Windows, with nothing installed beforehand.
//
// npx unpacks this package into a cache that may be cleared at any time, so the program is
// copied into Clipen's own folder first; the `clipen` command then runs from there. Clipen runs on
// its own fixed standalone Python, downloaded and checked into its folder: a Python the person
// installed (system, Homebrew, pyenv) is never used, so changing or removing it cannot break Clipen. Fonts are not in the package; they are downloaded from the sources pinned in
// fonts/manifest.json and checked against their SHA-256. Then the Python installer takes over, fetching
// ffmpeg too when the Mac has none.
import * as p from '@clack/prompts'
import chalk from 'chalk'
import { Command, CommanderError } from 'commander'
import { execFile, spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const PACKAGE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const { version: VERSION, description: DESCRIPTION } = JSON.parse(fs.readFileSync(path.join(PACKAGE, 'package.json'), 'utf8'))
// Clipen's own Python for each system it runs on, checked against the SHA-256 the release publishes.
const PYTHONS = {
  'darwin-arm64': {
    tag: '3.12.16+20261026',
    url: 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.12.16%2B20261026-aarch64-apple-darwin-install_only_stripped.tar.gz',
    sha256: '353d5f1b4fd2715e7053f12f068435d5bbad16b91e057006b5d01e0925709a7e',
    bytes: 25035343,
    executable: path.join('bin', 'python3'),
  },
  'win32-x64': {
    tag: '3.12.16+20261026',
    url: 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.12.16%2B20261026-x86_64-pc-windows-msvc-install_only_stripped.tar.gz',
    sha256: '1f2ab53880fc67ea323398c6388e05af28addc99a8e389209f08a51fdff4b149',
    bytes: 22014416,
    executable: 'python.exe',
  },
}
const PYTHON = PYTHONS[`${process.platform}-${process.arch}`]
// What the program needs at run time; the rest of the package (this launcher) stays in npx's cache.
const PROGRAM = ['src', 'apps/web/dist', 'requirements', 'pyproject.toml', 'clipen', 'desktop/app/report.cjs', 'README.md', 'LICENSE']
const FONTS = 'src/clipen/rendering/fonts'
const COMMANDS = [
  ['install', ['安裝 Clipen（預設）', 'Install Clipen (default)']],
  ['update', ['更新到最新版', 'Update to the latest version']],
  ['codex', ['在目前目錄用 Codex 開啟 Clipen', 'Open Clipen here with Codex']],
  ['claude', ['在目前目錄用 Claude Code 開啟 Clipen', 'Open Clipen here with Claude Code']],
  ['antigravity', ['在目前目錄用 Antigravity 開啟 Clipen', 'Open Clipen here with Antigravity']],
  ['stop', ['關閉正在執行的 Clipen', 'Close the Clipen that is running']],
  ['report', ['回報問題：把紀錄整理成一個檔案', 'Report a problem: put the logs into one file']],
  ['uninstall', ['移除 Clipen 程式與執行環境（作品資料保留）', 'Remove the Clipen program and runtime (projects are kept)']],
]
const PROVIDERS = ['codex', 'claude', 'antigravity']
// Free space setup needs on the disk with the home folder; the Python installer checks the same.
const MIN_FREE_BYTES = 4e9
// With no terminal on screen (an AI running the command, a pipe, a log), progress is plain lines.
const LIVE = Boolean(process.stdout.isTTY)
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
// The npm page shows the English description from package.json; Clipen's Chinese help says it in Chinese.
const CHINESE_DESCRIPTION = '讓 AI 用 Claude Code、Codex 或 Antigravity 幫你剪影片，再用時間線上的審片注記修改'
const megabytes = (bytes) => Math.round(bytes / 1e6)
// A test version is x.y.z-rc.N; anything else is a release. The desktop app tells them apart the same way.
const TEST_VERSION = VERSION.includes('-rc.')

/**
 * What Clipen's own program is started with. The CLIPEN_ settings swap its parts for trying things out, so a
 * release leaves out any that came from outside, except the language the person may choose; a test version
 * takes them all. Windows names a setting in any case.
 */
function programEnvironment(outside) {
  if (TEST_VERSION) return { ...outside }
  return Object.fromEntries(Object.entries(outside).filter(([name]) => !/^CLIPEN_(?!LANG$)/i.test(name)))
}

class SetupError extends Error {}

// The language Clipen speaks, chosen as the Python side chooses it (src/clipen/i18n.py): CLIPEN_LANG,
// then the choice saved with `clipen language`, then the Mac's preferred language, then LANG.
function normalize(value) {
  const lower = String(value ?? '').trim().toLowerCase().replaceAll('_', '-')
  return lower.startsWith('zh') ? 'zh-TW' : lower.startsWith('en') ? 'en' : null
}
function settingsPath() { return path.join(dataRoot(), 'settings.json') }
function savedLanguage() {
  try { return normalize(JSON.parse(fs.readFileSync(settingsPath(), 'utf8')).language) } catch { return null }
}
function macLanguage() {
  // Windows: the display language the system reports to programs.
  if (process.platform === 'win32') return normalize(Intl.DateTimeFormat().resolvedOptions().locale)
  if (process.platform !== 'darwin') return null
  const read = spawnSync('/usr/bin/defaults', ['read', '-g', 'AppleLanguages'], { encoding: 'utf8', timeout: 2000 })
  for (const entry of (read.stdout ?? '').replace(/[()]/g, ' ').split(',')) {
    const found = normalize(entry.trim().replace(/^"|"$/g, ''))
    if (found) return found
  }
  return null
}
const LANGUAGE = normalize(process.env.CLIPEN_LANG) ?? savedLanguage() ?? macLanguage()
  ?? normalize(process.env.LC_ALL) ?? normalize(process.env.LC_MESSAGES) ?? normalize(process.env.LANG) ?? 'en'
const t = (zh, en) => (LANGUAGE === 'en' ? en : zh)
const NPX = process.platform === 'win32' ? 'npx.cmd' : 'npx'

// The spinner or progress bar on screen, so a failure can close it before the message is shown.
let active = null

/** A spinner or progress bar that writes one plain line per change instead of redrawing a line. */
function plainIndicator() {
  let current = ''
  let done = 0
  let shownTenth = -1
  const line = (symbol, message) => console.log(`${symbol}  ${message}`)
  return {
    start(message) { current = message; line('◒', message) },
    message(message) { if (message !== current) { current = message; line('│', message) } },
    // A progress bar counts to 100; one line each time it passes another tenth.
    advance(step) {
      done += step
      const tenth = Math.min(10, Math.floor(done / 10))
      if (tenth > shownTenth) { shownTenth = tenth; line('│', `${tenth * 10}%  ${current}`) }
    },
    stop(message) { line('◇', message) },
    error(message) { line('■', message) },
  }
}
const spinner = () => (LIVE ? p.spinner() : plainIndicator())
const progress = (options) => (LIVE ? p.progress(options) : plainIndicator())

function freeBytes() {
  try {
    const stats = fs.statfsSync(os.homedir())
    return Number(stats.bavail) * Number(stats.bsize)
  } catch {
    return null
  }
}
const gigabytes = (bytes) => `${(bytes / 1e9).toFixed(1)} GB`

/** Stop before anything is downloaded when the disk cannot hold the setup. */
function checkFreeSpace() {
  const free = freeBytes()
  if (free === null || free >= MIN_FREE_BYTES) return
  throw new SetupError(t(
    `硬碟空間不夠：Clipen 需要至少 ${gigabytes(MIN_FREE_BYTES)} 可用空間，目前剩 ${gigabytes(free)}，還差 ${gigabytes(MIN_FREE_BYTES - free)}。清出空間後再安裝一次。`,
    `Not enough disk space: Clipen needs at least ${gigabytes(MIN_FREE_BYTES)} free and ${gigabytes(free)} is left, ${gigabytes(MIN_FREE_BYTES - free)} short. Free some space and install again.`,
  ))
}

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
  console.log(`  ${chalk.dim(`v${VERSION} · ${t('AI 剪輯工作台', 'AI video editing studio')}`)}\n`)
}

function dataRoot() {
  if (process.platform === 'win32') return path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'Clipen')
  return path.join(os.homedir(), 'Library', 'Application Support', 'Clipen')
}

/** Download to a file and check it; nothing unchecked is ever kept. */
async function download(url, target, expected, onProgress = () => {}) {
  const response = await fetch(url, { redirect: 'follow' })
  if (!response.ok) throw new SetupError(t(`無法下載 ${url}（HTTP ${response.status}）`, `Could not download ${url} (HTTP ${response.status})`))
  const total = Number(response.headers.get('content-length')) || 0
  const partial = `${target}.part`
  const hash = crypto.createHash('sha256')
  const file = await fs.promises.open(partial, 'w')
  let received = 0
  try {
    for await (const chunk of response.body) {
      hash.update(chunk)
      await file.writeFile(chunk)
      received += chunk.length
      onProgress(received, total)
    }
  } catch (error) {
    if (error?.code !== 'ENOSPC') throw error
    fs.truncateSync(partial)
    throw new SetupError(t('磁碟空間不足，無法下載。釋出空間後再執行一次。', 'The disk is full, so this could not be downloaded. Free some space, then run it again.'))
  } finally {
    await file.close()
  }
  if (hash.digest('hex') !== expected) {
    fs.rmSync(partial, { force: true })
    throw new SetupError(t(`${path.basename(target)} 的檢查碼不符，已刪除下載的檔案；請稍後再試或回報問題。`, `${path.basename(target)} failed its checksum and was deleted; try again later or report the problem.`))
  }
  fs.renameSync(partial, target)
}

/** Clipen's own Python, if it was fetched before. */
function findPython() {
  const managed = path.join(dataRoot(), 'python', PYTHON.tag, PYTHON.executable)
  return fs.existsSync(managed) ? managed : null
}

async function standalonePython() {
  const root = path.join(dataRoot(), 'python')
  const target = path.join(root, PYTHON.tag)
  fs.mkdirSync(root, { recursive: true, mode: 0o700 })
  const archive = path.join(root, `cpython-${PYTHON.tag}.tar.gz`)
  const label = t('正在下載 Clipen 安裝程式', 'Downloading the Clipen installer')
  const bar = begin(progress({ max: 100, style: 'heavy' }), label)
  let shown = 0
  await download(PYTHON.url, archive, PYTHON.sha256, (received, total) => {
    const percent = Math.floor((received * 100) / (total || PYTHON.bytes))
    if (percent > shown && percent <= 100) {
      bar.advance(percent - shown, `${label}  ${chalk.dim(`${megabytes(received)} / ${megabytes(total || PYTHON.bytes)} MB`)}`)
      shown = percent
    }
  })
  bar.message(t('正在解壓縮', 'Unpacking'))
  const staging = `${target}.staging-${process.pid}`
  fs.rmSync(staging, { recursive: true, force: true })
  fs.mkdirSync(staging)
  try {
    // Windows' own tar: another tar on the PATH (Git's) reads C:\ as a remote host.
    const tar = process.platform === 'win32' ? path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe') : 'tar'
    await promisify(execFile)(tar, ['-xzf', archive, '-C', staging, '--strip-components', '1'])
  } catch (error) {
    throw new SetupError(t('Clipen 執行環境解壓縮失敗。', 'Unpacking Clipen\'s runtime failed.') + (error.stderr ? `\n${error.stderr.trim()}` : ''))
  } finally {
    fs.rmSync(archive, { force: true })
  }
  fs.renameSync(staging, target)
  finish(t('安裝程式下載完成', 'Installer downloaded'))
  return path.join(target, PYTHON.executable)
}

/** This version of the program, copied where it stays; fonts downloaded and checked into it. */
async function program() {
  const root = path.join(dataRoot(), 'app')
  const target = path.join(root, VERSION)
  if (fs.existsSync(path.join(target, '.clipen-npm'))) return target
  fs.mkdirSync(root, { recursive: true, mode: 0o700 })
  const staging = `${target}.staging-${process.pid}`
  fs.rmSync(staging, { recursive: true, force: true })
  const spin = begin(spinner(), t(`正在準備 Clipen ${VERSION}`, `Preparing Clipen ${VERSION}`))
  for (const entry of PROGRAM) {
    const from = path.join(PACKAGE, entry)
    if (!fs.existsSync(from)) throw new SetupError(t(`套件缺少 ${entry}。`, `The package is missing ${entry}.`))
    await fs.promises.cp(from, path.join(staging, entry), { recursive: true, filter: (file) => !file.includes('__pycache__') })
  }
  const fonts = path.join(staging, FONTS)
  const manifest = JSON.parse(fs.readFileSync(path.join(fonts, 'manifest.json'), 'utf8'))
  const missing = Object.values(manifest).filter((font) => !fs.existsSync(path.join(fonts, font.file)))
  for (const [index, font] of missing.entries()) {
    spin.message(`${t('正在下載字型', 'Downloading fonts')} ${chalk.dim(`${index + 1} / ${missing.length}`)}`)
    await download(font.download_url, path.join(fonts, font.file), font.sha256)
  }
  fs.writeFileSync(path.join(staging, '.clipen-npm'), `${VERSION}\n`)
  fs.renameSync(staging, target)
  finish(t(`Clipen ${VERSION} 準備完成`, `Clipen ${VERSION} ready`))
  return target
}

/**
 * Hands the terminal back in its ordinary line mode before Clipen's own program reads from it. On Windows the
 * spinner (@clack/core) puts the console in raw mode and never takes it out of it there, so the installer's
 * question waited forever for an Enter it could not see, and Ctrl+C reached nobody.
 */
function releaseInput() {
  if (process.stdin.isTTY && typeof process.stdin.setRawMode === 'function') process.stdin.setRawMode(false)
  process.stdin.pause()
}

/**
 * `yes`: the person agreed to the whole setup up front (--yes), so nothing is asked; having no terminal
 * never counts as agreeing. `extra`: what follows the command, such as --detach.
 */
async function launch(command, { yes = false, extra = [] } = {}) {
  if (!PYTHON) throw new SetupError(t('目前只支援 Apple 晶片（M 系列）的 Mac 和 64 位元的 Windows。', 'Clipen runs on Apple silicon (M-series) Macs and 64-bit Windows.'))
  let python = findPython()
  const programReady = fs.existsSync(path.join(dataRoot(), 'app', VERSION, '.clipen-npm'))
  // Nothing was set up, so nothing is running to stop.
  if (command === 'stop' && !(python && programReady)) {
    console.log(`${chalk.green('◇')}  ${t('Clipen 沒有在執行', 'Clipen is not running')}`)
    return 0
  }
  const download = (python ? 0 : PYTHON.bytes) + (programReady ? 0 : 40e6)
  if (download) checkFreeSpace()
  // Starting Clipen when everything is in place goes straight to the program, without a frame.
  const framed = command === 'install' || download > 0
  if (framed) {
    logo()
    p.intro(chalk.bgHex('#e9b44c').black(` Clipen ${VERSION} `))
  }
  // Asking to install is already the yes; only a download the person did not ask for is confirmed here.
  if (download && command !== 'install' && !yes) {
    if (!process.stdin.isTTY) throw new SetupError(t('第一次設定需要在互動式終端機中確認，或加上 --yes 一次同意。', 'First-time setup needs confirming in an interactive terminal, or agreeing up front with --yes.'))
    const proceed = await p.confirm({ message: t(`需要先下載 Clipen 程式（約 ${megabytes(download)} MB），要繼續嗎？`, `Clipen needs to download its program first (about ${megabytes(download)} MB). Continue?`), active: t('是', 'Yes'), inactive: t('否', 'No'), initialValue: true })
    if (p.isCancel(proceed) || !proceed) {
      p.cancel(t('已取消，沒有下載任何東西。', 'Cancelled; nothing was downloaded.'))
      return 0
    }
  }
  if (!python) python = await standalonePython()
  const target = await program()
  if (command !== 'install' && framed) p.outro(chalk.dim(t(`正在開啟 clipen ${command}…`, `Opening clipen ${command}…`)))
  // What happened here is told after the command (bootstrap.py's _from_the_launcher takes it off again): a release
  // takes no CLIPEN_ setting for it. The installer continues this frame instead of drawing its own logo.
  const told = [...(yes ? ['--agreed'] : []), ...(command === 'install' ? ['--frame-open'] : [])]
  // -I: the person's PYTHONPATH, PYTHONHOME and user site never reach Clipen's Python.
  // -X utf8: Windows otherwise reads and writes text in its code page (cp950 for Traditional Chinese).
  releaseInput()
  const run = spawnSync(python, ['-I', '-X', 'utf8', path.join(target, 'clipen'), command, ...extra, ...told], { stdio: 'inherit', env: programEnvironment(process.env) })
  return run.status ?? 1
}


/** `clipen language`: say which language Clipen speaks; with en, zh-TW or auto, change it for every Clipen command. */
function language(choice) {
  if (choice !== undefined) {
    const chosen = choice.trim().toLowerCase() === 'auto' ? null : normalize(choice)
    if (chosen === null && choice.trim().toLowerCase() !== 'auto') {
      console.error(`${chalk.red('✗')} ${t('請選 en、zh-TW 或 auto', 'Choose en, zh-TW or auto')}`)
      return 2
    }
    let settings = {}
    try { settings = JSON.parse(fs.readFileSync(settingsPath(), 'utf8')) } catch { /* A first setting starts the file. */ }
    if (chosen) settings.language = chosen
    else delete settings.language
    fs.mkdirSync(dataRoot(), { recursive: true, mode: 0o700 })
    fs.writeFileSync(settingsPath(), `${JSON.stringify(settings, null, 2)}\n`)
  }
  const now = normalize(process.env.CLIPEN_LANG) ?? savedLanguage() ?? macLanguage() ?? normalize(process.env.LANG) ?? 'en'
  const speak = (zh, en) => (now === 'en' ? en : zh)
  const name = now === 'en' ? 'English' : '繁體中文'
  console.log(`${chalk.green('◇')}  ${speak(`Clipen 使用 ${name}`, `Clipen speaks ${name}`)} ${chalk.dim(savedLanguage() ? speak('（手動設定）', '(set by you)') : speak('（跟著系統）', '(following the system)'))}`)
  return 0
}

/** `clipen speech`: on Windows, say which recognizer Clipen sets up; with gpu, cpu or auto, choose it. The next
 *  start sets up the chosen one and removes the other. */
function speech(choice) {
  const say = (zh, en) => t(zh, en)
  if (process.platform !== 'win32') {
    console.log(`${chalk.green('◇')}  ${say('Mac 只有一種語音辨識，這個設定只在 Windows 用得到', 'A Mac has one kind of speech recognition; this setting is for Windows')}`)
    return 0
  }
  let settings = {}
  try { settings = JSON.parse(fs.readFileSync(settingsPath(), 'utf8')) } catch { /* A first setting starts the file. */ }
  if (choice !== undefined) {
    const chosen = choice.trim().toLowerCase()
    if (!['gpu', 'cpu', 'auto'].includes(chosen)) {
      console.error(`${chalk.red('✗')} ${say('請選 gpu、cpu 或 auto', 'Choose gpu, cpu or auto')}`)
      return 2
    }
    if (chosen === 'auto') delete settings.speech_device
    else settings.speech_device = chosen
    fs.mkdirSync(dataRoot(), { recursive: true, mode: 0o700 })
    fs.writeFileSync(settingsPath(), `${JSON.stringify(settings, null, 2)}\n`)
    // A new choice tries the graphics card again, even if it failed before.
    fs.rmSync(path.join(dataRoot(), 'asr', 'gpu-unusable.json'), { force: true })
  }
  const now = settings.speech_device
  const shown = now === 'gpu' ? say('顯示卡（你選的）', 'the graphics card (your choice)')
    : now === 'cpu' ? say('處理器（你選的）', 'the processor (your choice)')
      : say('自動：顯示卡夠用就用顯示卡，否則用處理器', 'automatic: the graphics card when it is up to it, otherwise the processor')
  console.log(`${chalk.green('◇')}  ${say('語音辨識：', 'Speech recognition: ')}${shown}`)
  if (choice !== undefined) console.log(chalk.dim(say('下次啟動 Clipen 時會照這個設定重新安裝語音辨識。', 'Clipen sets up speech recognition this way the next time it starts.')))
  return 0
}

function formatHelp(command, helper) {
  const rows = (items, term, describe) => {
    const width = Math.max(...items.map((item) => term(item).length))
    return items.map((item) => `  ${brand(term(item).padEnd(width))}  ${describe(item)}`)
  }
  return [
    `${chalk.bold(t('用法：', 'Usage: '))}clipen ${chalk.dim(t('[指令]', '[command]'))}`,
    '',
    command.description(),
    '',
    chalk.bold(t('指令：', 'Commands:')),
    ...rows(helper.visibleCommands(command), (sub) => sub.name(), (sub) => sub.description()),
    '',
    chalk.bold(t('選項：', 'Options:')),
    ...rows(helper.visibleOptions(command), (option) => option.flags, (option) => option.description),
    '',
    // npx.cmd on Windows: PowerShell refuses npx.ps1 under its default settings.
    chalk.dim(t(`第一次使用：${NPX} @clipen/clipen-cli`, `First time: ${NPX} @clipen/clipen-cli`)),
    chalk.dim(t('在背景執行：clipen claude --detach，用 clipen stop 關閉', 'In the background: clipen claude --detach; clipen stop closes it')),
    `${brand('★')} ${chalk.dim(t('喜歡 Clipen 的話，到 GitHub 給顆星：', 'Like Clipen? Give it a star on GitHub: '))}https://github.com/IMGMANISME/clipen`,
    '',
  ].join('\n')
}

async function main() {
  let status = 0
  const cli = new Command('clipen')
    .description(t(CHINESE_DESCRIPTION, DESCRIPTION))
    .version(VERSION, '-v, --version', t('顯示版本', 'Show the version'))
    .helpOption('-h, --help', t('顯示說明', 'Show help'))
    .helpCommand(false)
    .configureHelp({ formatHelp })
    .configureOutput({ outputError: () => {} })
    .exitOverride()
    .option('-y, --yes', t('一次同意安裝和設定，不再逐項詢問', 'Agree to the install and setup up front, without being asked'))
    .action(async () => { status = await launch('install', { yes: Boolean(cli.opts().yes) }) })
  for (const [name, summary] of COMMANDS) {
    const command = cli.command(name).description(t(...summary)).helpOption(false)
    // --detach: run Clipen in the background, so it keeps going after the terminal closes; clipen stop closes it.
    if (PROVIDERS.includes(name)) command.option('--detach', t('在背景執行，關掉終端機也照跑', 'Run in the background, even after the terminal closes'))
    command.action(async (options) => {
      status = await launch(name, { yes: Boolean(cli.opts().yes), extra: options.detach ? ['--detach'] : [] })
    })
  }
  // Only Windows has a choice to make; elsewhere the command still answers, and the help leaves it out.
  cli.command('speech', { hidden: process.platform !== 'win32' }).argument('[choice]').description(t('Windows 語音辨識用顯示卡或處理器：gpu、cpu 或 auto', 'Windows speech recognition on the graphics card or processor: gpu, cpu or auto')).helpOption(false)
    .action((choice) => { status = speech(choice) })
  cli.command('models').argument('[step]').argument('[job]').description(t('看語音、字幕和去背的模型，換新或換回', 'See, renew or put back the local models')).helpOption(false)
    .action(async (step, job) => { status = await launch('models', { yes: Boolean(cli.opts().yes), extra: [step, job].filter(Boolean) }) })
  cli.command('language').argument('[choice]').description(t('顯示或設定介面語言：en、zh-TW 或 auto', 'Show or set the language: en, zh-TW or auto')).helpOption(false)
    .action((choice) => { status = language(choice) })
  try {
    await cli.parseAsync()
  } catch (error) {
    if (!(error instanceof CommanderError)) throw error
    if (error.exitCode === 0) return 0
    const given = process.argv.slice(2)
    // An unknown word reaches the bare `clipen` action as an extra argument, not as an unknown command.
    const reason = error.code === 'commander.unknownOption' ? t('沒有這個選項', 'No such option')
      : COMMANDS.some(([name]) => name === given[0]) ? t('多了不需要的參數', 'Unexpected argument') : t('沒有這個指令', 'No such command')
    console.error(`${chalk.red('✗')} ${reason}${t('：', ': ')}${chalk.bold(given.join(' '))}`)
    console.error(chalk.dim(t('執行 clipen --help 查看可用指令。', 'Run clipen --help to see the commands.')))
    return 1
  }
  return status
}

try {
  process.exitCode = await main()
} catch (error) {
  active?.error(t('失敗', 'Failed'))
  p.cancel(`${t('Clipen 安裝失敗：', 'Clipen install failed: ')}${error instanceof Error ? error.message : String(error)}`)
  process.exitCode = 1
}
