// Build the desktop app from this checkout: node build.mjs mac | win | linux [--out folder] [--quick: a larger Windows installer, made in seconds]
//   [--as-release: a test version with what a version that is out has, and without what only a test version has]
//
// Runs on any system. Needs: apps/web built, what tests/preflight takes to run, and for mac `rcodesign`, for win `makensis`. Without the settings below the
// Mac app is signed "ad hoc" (no developer account), which Apple silicon needs to run it at all, and the Windows one is
// not signed. RELEASING.md says what each setting is, where it comes from and what else a signed release takes.
// A certificate that stays on its own Mac signs the finished package there instead: scripts/sign-mac.mjs.
//   mac: CLIPEN_MAC_P12 and CLIPEN_MAC_P12_PASSWORD_FILE, and CLIPEN_MAC_NOTARY_KEY to have Apple check the app
//   win: CLIPEN_WIN_SIGN, a command that signs the file whose path is put after it
// Apart from both, a Windows version that goes out is signed with Clipen's own update key, by hand (scripts/update-key.mjs).
import { extractFile } from '@electron/asar'
import { flipFuses, FuseV1Options, FuseVersion } from '@electron/fuses'
import { packager } from '@electron/packager'
import { execFileSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import os from 'node:os'
import path from 'node:path'
import { checkFiles } from './check-files.mjs'
import { listed, putProgram } from './program.mjs'
import { theVersion } from '../scripts/release.mjs'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.dirname(HERE)
const TARGETS = { mac: ['darwin', 'arm64'], win: ['win32', 'x64'], linux: ['linux', 'x64'] }
const [target] = process.argv.slice(2)
if (!(target in TARGETS)) throw new Error('node build.mjs mac | win | linux')
const [platform, arch] = TARGETS[target]
const OUT = path.resolve(process.argv.includes('--out') ? process.argv[process.argv.indexOf('--out') + 1] : path.join(HERE, 'out'))
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), 'clipen-desktop-'))
const { devDependencies } = JSON.parse(fs.readFileSync(path.join(HERE, 'package.json'), 'utf8'))
// One number for the app, the npm package and the program inside both; where any place says another, nothing is packed.
const version = theVersion(REPO)
// What the systems take for a version is numbers alone; which trial it is comes after them.
const [number, trial] = version.split('-rc.'), build = trial === undefined ? number : `${number}.${trial}`
// What only a test version has is left in it (app/trial.cjs, src/clipen/trial.py), unless it is to be tried as everybody will get it.
const asRelease = trial !== undefined && process.argv.includes('--as-release'), open = trial !== undefined && !asRelease
const ELECTRON = devDependencies.electron

/** The Python the npm launcher pins, read from it so both always carry the same one. */
function pinnedPython(system) {
  const source = fs.readFileSync(path.join(REPO, 'bin', 'clipen.js'), 'utf8')
  const block = new RegExp(`'${system}': \\{([^}]+)\\}`).exec(source)?.[1] ?? ''
  const read = (name) => new RegExp(`${name}: '([^']+)'`).exec(block)?.[1]
  const pin = { tag: read('tag'), url: read('url'), sha256: read('sha256') }
  if (!pin.tag || !pin.url || !/^[0-9a-f]{64}$/.test(pin.sha256 ?? '')) throw new Error(`no Python pinned for ${system}`)
  return pin
}

async function download(url, file, sha256) {
  const good = () => fs.existsSync(file) && crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex') === sha256
  if (good()) return file
  fs.mkdirSync(path.dirname(file), { recursive: true })
  execFileSync('curl', ['-fsSL', '-o', file, url])
  if (!good()) throw new Error(`${path.basename(file)} failed its checksum`)
  return file
}

const { CLIPEN_MAC_P12: P12, CLIPEN_MAC_P12_PASSWORD_FILE: P12_PASSWORD, CLIPEN_MAC_NOTARY_KEY: NOTARY_KEY, CLIPEN_WIN_SIGN: WIN_SIGN } = process.env
const RCODESIGN = process.env.RCODESIGN || 'rcodesign'
if (platform === 'darwin' && P12 && !P12_PASSWORD) throw new Error('CLIPEN_MAC_P12 needs CLIPEN_MAC_P12_PASSWORD_FILE')
if (platform === 'darwin' && NOTARY_KEY && !P12) throw new Error('Apple checks only a signed app: set CLIPEN_MAC_P12 too')
/** Sign as the developer. "runtime" is Apple's hardened runtime, which it asks of every app it checks. */
const signMac = (...args) => execFileSync(RCODESIGN, ['sign', '--p12-file', P12, '--p12-password-file', P12_PASSWORD,
  // Only a try with a certificate Apple does not know goes without its clock.
  ...(process.env.CLIPEN_MAC_TIMESTAMP ? ['--timestamp-url', process.env.CLIPEN_MAC_TIMESTAMP] : []), ...args], { stdio: ['ignore', 'ignore', 'inherit'] })
const signWindows = (file) => execFileSync(`${WIN_SIGN} "${file}"`, { shell: true, stdio: 'inherit' })

/** Whether a file is a 64-bit Mach-O, macOS' form of programs and libraries. */
function isProgram(file) {
  if (!fs.lstatSync(file).isFile()) return false
  const handle = fs.openSync(file, 'r')
  const magic = Buffer.alloc(4)
  try { fs.readSync(handle, magic, 0, 4, 0) } finally { fs.closeSync(handle) }
  return magic.toString('hex') === 'cffaedfe'
}

/** Apple also looks inside archives, so for a signed app the programs in Python's archive are signed one by one and it
 *  is packed anew. Without a signature it stays the file its project published. */
function signPython(archive) {
  const folder = path.join(WORK, 'python')
  fs.mkdirSync(folder)
  execFileSync('tar', ['-xzf', archive, '-C', folder])
  let signed = 0
  for (const name of fs.readdirSync(folder, { recursive: true })) {
    const file = path.join(folder, name)
    if (!isProgram(file)) continue
    const program = /(^|[\\/])bin[\\/]/.test(name)
    signMac('--code-signature-flags', 'runtime', ...(program ? ['--entitlements-xml-file', path.join(HERE, 'signing', 'python.plist')] : []), file)
    signed += 1
  }
  if (signed < 2) throw new Error('nothing to sign was found in the Python archive')
  // The same bytes for the same contents, as far as the signatures' own time allows.
  execFileSync('sh', ['-c', 'tar --sort=name --owner=0 --group=0 --numeric-owner -cf - -C "$1" python | gzip -9n > "$2"', 'sh', folder, archive])
  return crypto.createHash('sha256').update(fs.readFileSync(archive)).digest('hex')
}

/** Microsoft's C++ runtime for the Windows app's own Python: PyTorch and ONNX Runtime load it, and Windows does not
 *  come with it. The same release as the part of it that this Python already has beside it (14.44). */
const RUNTIME = {
  url: 'https://files.pythonhosted.org/packages/21/3b/134d04268ab8e35853cd007582076429b45d60d6abb1036d159be9c50342/msvc_runtime-14.44.35112-cp312-cp312-win_amd64.whl',
  sha256: '32f9c706009e16ccc319d6947ce3bffe20e5192bee52b18cf48313f9e7bedfbe',
  files: ['msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll', 'vcruntime140_threads.dll', 'concrt140.dll', 'vcomp140.dll'],
}
async function addRuntime(root) {
  const wheel = await download(RUNTIME.url, path.join(HERE, '.cache', 'msvc-runtime.whl'), RUNTIME.sha256)
  const folder = path.join(root, 'libraries')
  fs.mkdirSync(folder)
  execFileSync('python3', ['-I', '-c', `
import sys, zipfile
wheel, folder, *names = sys.argv[1:]
with zipfile.ZipFile(wheel) as packed:
    inside = {name.rsplit('/', 1)[-1]: name for name in packed.namelist()}
    for name in names:
        with open(folder + '/' + name, 'wb') as out: out.write(packed.read(inside[name]))
`, wheel, folder, ...RUNTIME.files])
  return RUNTIME.files
}

/** Nothing is packed that cannot start an AI: Start, and then a change, are pressed on a copy of the program about to
 *  be packed, with a stand-in for the AI. Needs a Python with what pyproject.toml lists, a browser and FFmpeg. */
function tryIt(program) {
  const copy = path.join(WORK, 'tried')
  fs.cpSync(program, copy, { recursive: true })
  execFileSync(process.env.CLIPEN_PREFLIGHT_PYTHON ?? 'python3', [path.join(REPO, 'tests/preflight/start_to_finish.py'), copy], { stdio: 'inherit' })
  // A whole film was made with it, and every file of it is still the one that is packed: the app's check of its files goes by them.
  const [packed, used] = [program, copy].map((folder) => listed(folder, folder))
  const changed = Object.keys(packed).filter((name) => used[name] !== packed[name])
  if (changed.length) throw new Error(`Clipen writes to its own files while it runs: ${changed.join(', ')}`)
}

/** The program as npm packs it, marked as the app's, with the Python archive beside it. */
async function makePayload() {
  // The page as the source is now: one built before the last change went into a package once.
  execFileSync('npm', ['run', 'build'], { cwd: path.join(REPO, 'apps/web'), stdio: 'inherit', shell: process.platform === 'win32' })
  const root = path.join(WORK, 'payload')
  const program = path.join(root, 'program')
  putProgram(REPO, program)
  if (asRelease) fs.writeFileSync(path.join(program, 'src/clipen/as-release'), '')
  const fonts = path.join(program, 'src/clipen/rendering/fonts')
  for (const font of Object.values(JSON.parse(fs.readFileSync(path.join(fonts, 'manifest.json'), 'utf8')))) {
    await download(font.download_url, path.join(fonts, font.file), font.sha256)
  }
  // Named after its contents: a rebuilt app never runs an earlier build's files.
  const hash = crypto.createHash('sha256')
  for (const file of fs.readdirSync(program, { recursive: true }).sort()) {
    const full = path.join(program, file)
    if (fs.statSync(full).isFile()) hash.update(file.replaceAll('\\', '/')).update('\0').update(fs.readFileSync(full))
  }
  const id = `${version}-${hash.digest('hex').slice(0, 8)}`
  fs.writeFileSync(path.join(program, '.clipen-desktop'), `${id}\n`)
  // Every file with its SHA-256, for the app's check of its files.
  const files = listed(root, program)
  const pin = pinnedPython(platform === 'win32' ? 'win32-x64' : 'darwin-arm64')
  await download(pin.url, path.join(HERE, '.cache', `python-${platform}.tar.gz`), pin.sha256)
  fs.copyFileSync(path.join(HERE, '.cache', `python-${platform}.tar.gz`), path.join(root, 'python.tar.gz'))
  if (platform === 'darwin' && P12) pin.sha256 = signPython(path.join(root, 'python.tar.gz'))
  const libraries = platform === 'win32' ? await addRuntime(root) : undefined
  fs.writeFileSync(path.join(root, 'payload.json'), JSON.stringify({
    id,
    python: { tag: pin.tag, sha256: pin.sha256, archive: 'python.tar.gz', executable: platform === 'win32' ? 'python.exe' : 'bin/python3', libraries },
    files,
  }, null, 2))
  return root
}

/** The icon in each system's own shape: macOS draws no mask, so its tile and margin are part of the picture. */
function makeIcons() {
  const svg = fs.readFileSync(path.join(HERE, 'app', 'icon.svg'), 'utf8')
  const inner = svg.replace(/^[\s\S]*?<svg[^>]*>|<\/svg>\s*$/g, '')
  const mac = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><g transform="translate(100 100) scale(25.75)">${inner}</g></svg>`
  fs.writeFileSync(path.join(WORK, 'mac.svg'), mac)
  fs.writeFileSync(path.join(WORK, 'win.svg'), svg)
  for (const name of ['mac', 'win']) execFileSync('rsvg-convert', ['-w', '1024', '-h', '1024', '-o', path.join(WORK, `${name}.png`), path.join(WORK, `${name}.svg`)])
  execFileSync('python3', ['-I', '-c', `
import sys
from PIL import Image
work = sys.argv[1]
Image.open(work + '/mac.png').save(work + '/icon.icns')
Image.open(work + '/win.png').save(work + '/icon.ico', sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
`, WORK])
  return path.join(WORK, platform === 'darwin' ? 'icon.icns' : 'icon.ico')
}

/** The icon with its own dark look, which macOS 26 takes from here; older systems use the .icns. Apple's compiler runs
 *  only on a Mac, so icon/Assets.car is compiled ahead of time and kept. When icon/Clipen.icon changes, make it again:
 *  accord icon/Clipen.icon --compile folder --app-icon Clipen --output-partial-info-plist folder/p.plist
 *    --platform macosx --minimum-deployment-target 26.0 --target-device mac --include-all-app-icons --xcode-version 26
 *  (github.com/MiloLug/dine-accord at b61b5620; actool takes the same without the last). Then see with `accord inspect`
 *  that it has three IconImageStacks: this version leaves the dark look out when the tile's fills are all solid. */
const catalog = path.join(HERE, 'icon', 'Assets.car')

// What the check of the files looks after is held against what Clipen downloads, before anything is packed.
execFileSync(process.env.CLIPEN_PREFLIGHT_PYTHON ?? 'python3', ['-m', 'unittest', 'test_desktop_files', 'test_intact'], { cwd: path.join(REPO, 'tests/python'), env: { ...process.env, PYTHONPATH: path.join(REPO, 'src') }, stdio: 'inherit' })
const payload = await makePayload()
tryIt(path.join(payload, 'program'))
const icon = makeIcons()
// The app itself: its few files and nothing else.
const source = path.join(WORK, 'source')
fs.cpSync(path.join(HERE, 'app'), path.join(source, 'app'), { recursive: true })
fs.copyFileSync(path.join(WORK, 'win.png'), path.join(source, 'app', 'icon.png'))
fs.writeFileSync(path.join(source, 'package.json'), JSON.stringify({ name: 'clipen-desktop', productName: 'Clipen', version, clipen: version, ...(asRelease ? { asRelease } : {}), main: 'app/main.cjs' }))

/** What macOS shows when it asks the person to let Clipen read a folder, in the language they use their Mac in. */
const PERMISSIONS = {
  'zh-Hant': {
    NSDesktopFolderUsageDescription: '讀取你選的毛片資料夾。',
    NSDocumentsFolderUsageDescription: '讀取你選的毛片資料夾。',
    NSDownloadsFolderUsageDescription: '讀取你選的毛片資料夾。',
    NSRemovableVolumesUsageDescription: '讀取你選的外接磁碟裡的毛片，或把作品放在那裡。',
    NSNetworkVolumesUsageDescription: '讀取你選的網路磁碟裡的毛片，或把作品放在那裡。',
  },
  en: {
    NSDesktopFolderUsageDescription: 'To read the footage folder you choose.',
    NSDocumentsFolderUsageDescription: 'To read the footage folder you choose.',
    NSDownloadsFolderUsageDescription: 'To read the footage folder you choose.',
    NSRemovableVolumesUsageDescription: 'To read footage on the external disk you choose, or to keep projects there.',
    NSNetworkVolumesUsageDescription: 'To read footage on the network disk you choose, or to keep projects there.',
  },
}
function addTranslations(bundle) {
  // Electron brings folders by these names for every language Chromium speaks; ours go in the two Clipen speaks.
  for (const [names, words] of [[['zh-Hant', 'zh_TW'], PERMISSIONS['zh-Hant']], [['en'], PERMISSIONS.en]]) {
    for (const name of names) {
      const place = path.join(bundle, 'Contents', 'Resources', `${name}.lproj`)
      fs.mkdirSync(place, { recursive: true })
      fs.writeFileSync(path.join(place, 'InfoPlist.strings'), Object.entries(words).map(([key, text]) => `${key} = "${text}";\n`).join(''))
    }
  }
}

const [folder] = await packager({
  dir: source,
  out: path.join(WORK, 'out'),
  tmpdir: path.join(WORK, 'packager'),
  platform,
  arch,
  name: 'Clipen',
  // npm's command on Windows is clipen.exe; another name keeps the two apart in Task Manager and to any script.
  ...(platform === 'win32' ? { executableName: 'ClipenApp' } : {}),
  electronVersion: ELECTRON,
  ...(process.env.ELECTRON_ZIP_DIR ? { electronZipDir: process.env.ELECTRON_ZIP_DIR } : {}),
  appVersion: number,
  buildVersion: build,
  appBundleId: 'app.clipen.desktop',
  appCategoryType: 'public.app-category.video',
  appCopyright: 'MIT License',
  icon,
  asar: true,
  prune: false,
  extraResource: [payload, ...(platform === 'darwin' ? [catalog] : [])],
  darwinDarkModeSupport: true,
  extendInfo: {
    ...(platform === 'darwin' ? { CFBundleIconName: 'Clipen' } : {}),
    CFBundleDevelopmentRegion: 'en',
    ...PERMISSIONS.en,
  },
  win32metadata: { CompanyName: 'Clipen', FileDescription: 'Clipen', ProductName: 'Clipen', InternalName: 'ClipenApp', OriginalFilename: 'ClipenApp.exe' },
})
fs.mkdirSync(OUT, { recursive: true })

/** What is left before a Windows version that goes out can install itself where an earlier one is (app/update-note.cjs). Told, never
 *  in the way: one that is not signed goes out as well and is fetched by hand. After a certificate, which changes the file. */
function tellOfTheKey(file) {
  if (trial !== undefined) return
  const keys = createRequire(import.meta.url)('./app/update-keys.cjs')
  const sha256 = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')
  console.log(keys.length ? `
！還沒用更新鑰匙簽名。沒簽也能發佈，但 Windows 使用者要自己下載安裝。
請保管鑰匙的人在自己的 Mac 跑：
  node ~/Downloads/update-key.mjs sign ~/Downloads/Clipen-app-Windows.exe ${sha256}
把得到的 Clipen-app-Windows.json 放在安裝檔旁邊，上傳前跑 node scripts/update-key.mjs check <安裝檔>`
    : '\n！App 裡還沒有更新用的公鑰（desktop/app/update-keys.cjs）。這一版之後，Windows 使用者每次都要自己下載安裝。')
}

// An app that is out cannot be started as Node or with a debugger on it: anybody could then run their own code as Clipen, with what
// the person allowed Clipen. Written into the program itself, so before it is signed. A test version keeps these (app/trial.cjs).
if (!open) {
  const program = platform === 'darwin' ? 'Clipen.app' : platform === 'win32' ? 'ClipenApp.exe' : 'Clipen'
  await flipFuses(path.join(folder, program), {
    version: FuseVersion.V1,
    [FuseV1Options.RunAsNode]: false,
    [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
    [FuseV1Options.EnableNodeCliInspectArguments]: false,
  })
}

/** What was packed says the same number everywhere: the program inside, the app's own window, and what the system reads of the app. */
function oneVersion(resources, plist) {
  const says = { program: /^__version__ = "([^"]+)"/m.exec(fs.readFileSync(path.join(resources, 'payload', 'program', 'src', 'clipen', '__init__.py'), 'utf8'))?.[1], app: JSON.parse(extractFile(path.join(resources, 'app.asar'), 'package.json')).clipen }
  if (plist) for (const key of ['CFBundleShortVersionString', 'CFBundleVersion']) says[key] = new RegExp(`<key>${key}</key>\\s*<string>([^<]*)<`).exec(fs.readFileSync(plist, 'utf8'))?.[1]
  const other = Object.entries(says).filter(([where, said]) => said !== ({ CFBundleShortVersionString: number, CFBundleVersion: build }[where] ?? version))
  if (other.length) throw new Error(`packed as ${version}, but ${other.map(([where, said]) => `${where} says ${said}`).join(', ')}`)
  console.log(`version ${version}, ${open ? 'a test version' : 'as everybody gets it'}: ${Object.keys(says).join(', ')}`)
}

if (platform === 'darwin') {
  const bundle = path.join(folder, 'Clipen.app')
  addTranslations(bundle)
  oneVersion(path.join(bundle, 'Contents', 'Resources'), path.join(bundle, 'Contents', 'Info.plist'))
  if (P12) {
    // A setting reaches only the place it names, so every bundle and program inside is named.
    const inside = fs.readdirSync(path.join(bundle, 'Contents', 'Frameworks'), { recursive: true }).map((name) => `Contents/Frameworks/${name.replaceAll('\\', '/')}`)
      .filter((name) => /\.(app|framework|framework\/Versions\/A)$/.test(name) || isProgram(path.join(bundle, name)))
    const entitlements = path.join(HERE, 'signing', 'app.plist')
    signMac(...['', ...inside.map((name) => `${name}:`)].flatMap((scope) => ['--code-signature-flags', `${scope}runtime`]), '--entitlements-xml-file', entitlements,
      ...inside.filter((name) => /Helper[^/]*\.app$/.test(name)).flatMap((name) => ['--entitlements-xml-file', `${name}:${entitlements}`]), bundle)
    if (NOTARY_KEY) execFileSync(RCODESIGN, ['notary-submit', '--api-key-file', NOTARY_KEY, '--staple', bundle], { stdio: 'inherit' })
  } else execFileSync(RCODESIGN, ['sign', bundle], { stdio: 'inherit' })
  console.log('checking its files', await checkFiles(path.join(bundle, 'Contents', 'Resources'), process.env.CLIPEN_EARLIER_APP))
  const file = path.join(OUT, `Clipen-${version}-mac.zip`)
  fs.rmSync(file, { force: true })
  // -y keeps the framework's links as links; without them the signature no longer matches.
  execFileSync('zip', ['-qry', '-9', file, 'Clipen.app'], { cwd: folder })
  console.log(file)
  if (trial === undefined && !(P12 && NOTARY_KEY)) {
    console.log('\n！還沒用 Apple 憑證簽名。這樣公開的話，第一次打開會被擋，也不能在 App 裡更新。\n請有憑證的人在自己的 Mac 跑：node ~/Downloads/sign-mac.mjs ~/Downloads/' + path.basename(file))
  }
} else if (platform === 'win32') {
  oneVersion(path.join(folder, 'resources'))
  if (WIN_SIGN) signWindows(path.join(folder, 'ClipenApp.exe'))
  console.log('checking its files', await checkFiles(path.join(folder, 'resources'), process.env.CLIPEN_EARLIER_APP))
  const file = path.join(OUT, `Clipen-${version}-windows.exe`)
  execFileSync('makensis', ['-V2', '-INPUTCHARSET', 'UTF8', ...(process.argv.includes('--quick') ? ['-DQUICK'] : []), `-DSOURCE=${folder}`, `-DOUTPUT=${file}`, ...(WIN_SIGN ? [`-DSIGN=${WIN_SIGN}`] : []), `-DVERSION=${version}`, `-DNUMBERS=${trial === undefined ? `${number}.0` : build}`, `-DICON=${icon}`, path.join(HERE, 'installer.nsi')], { stdio: 'inherit' })
  if (WIN_SIGN) signWindows(file)
  console.log(file)
  tellOfTheKey(file)
} else {
  oneVersion(path.join(folder, 'resources'))
  const kept = path.join(OUT, 'linux')
  fs.rmSync(kept, { recursive: true, force: true })
  fs.cpSync(folder, kept, { recursive: true, verbatimSymlinks: true })
  console.log(kept)
}
fs.rmSync(WORK, { recursive: true, force: true })
