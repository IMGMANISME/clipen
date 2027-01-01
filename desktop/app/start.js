/* The app's own screens, before the workbench: choosing an AI, setting up, what was downloaded, and what to do when
 * something is missing. */
const screen = document.getElementById('screen')
let english = false
const t = (zh, en) => (english ? en : zh)

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag)
  for (const [name, value] of Object.entries(attributes)) {
    if (name === 'onclick') node.addEventListener('click', value)
    else if (name === 'class') node.className = value
    else node.setAttribute(name, value)
  }
  node.append(...children.filter((child) => child !== null))
  return node
}
const FILES = { antigravity: 'brands/antigravity.svg', claude: 'brands/claude.svg', codex: 'brands/codex.svg' }
/** The mark of an AI, beside its name (apps/web/src/brands/README.md). Codex's takes the colour of the words beside it, as
 *  OpenAI draws it, which a picture cannot: so its shape is laid over that colour. */
const mark = (id) => (!FILES[id] ? null : id === 'codex' ? el('i', { class: 'mark codex', 'aria-hidden': 'true' }) : el('img', { class: 'mark', src: FILES[id], alt: '' }))
const act = (label, action, id, kind = '') => el('button', { type: 'button', class: kind, onclick: () => window.clipen.do(action, id) }, label)
const actions = (...buttons) => el('div', { class: 'actions' }, ...buttons.filter((button) => button !== null))
const bar = (percent) => {
  const track = el('div', { class: percent === null ? 'bar unknown' : 'bar', role: 'progressbar', 'aria-label': t('進度', 'Progress') }, el('i'))
  if (percent !== null) { track.style.setProperty('--done', `${percent}%`); track.setAttribute('aria-valuenow', percent) }
  return track
}
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : bytes === 0 ? '0 MB' : `${Math.max(1, Math.round(bytes / 1e6))} MB`)
const percentLine = (percent) => (percent === null ? t('正在開始', 'Starting') : `${percent}%`)
const count = (number, one, many) => `${number.toLocaleString('en')} ${number === 1 ? one : many}`

const PARTS = {
  app: () => [t('Clipen 的程式', 'Clipen itself'), t('跟著 app 一起來的', 'Came with the app')],
  runtime: () => [t('Clipen 用到的套件', 'Clipen’s packages'), t('打開 Clipen 就需要', 'Needed to open Clipen')],
  speech: () => [t('語音辨識', 'Speech recognition'), t('在你的電腦上聽懂人聲', 'Understands speech on your computer')],
  alignment: () => [t('字幕對時', 'Caption timing'), t('用到時才會下載', 'Downloaded when first used')],
  browser: () => [t('畫圖文用的瀏覽器', 'Browser for graphics'), t('畫出影片上的圖文', 'Draws the graphics in your films')],
  ffmpeg: () => [t('影片處理工具', 'Video tools'), t('剪接和匯出影片', 'Cuts and exports films')],
  cutout: () => [t('去背', 'Cutout'), t('用到時才會下載', 'Downloaded when first used')],
  fonts: () => [t('AI 用過的字型', 'Fonts the AI used'), t('你的影片正在用', 'Your films use them')],
  older: () => [t('舊版留下的檔案', 'Left by an earlier version'), t('這一版用不到，可以移除', 'Not used by this version; safe to remove')],
  unfinished: () => [t('沒下載完的檔案', 'Unfinished downloads'), t('留著可以接著下載', 'Kept so the download can carry on')],
}
// The kinds of work a local model does (JOBS in src/clipen/local_models/catalog.py).
const JOBS = {
  speech: () => t('語音辨識', 'speech recognition'), alignment: () => t('字幕對時', 'caption timing'), cutout: () => t('去背', 'cutout'),
}
const partName = (part) => (PARTS[part]?.() ?? [''])[0]

const screens = {
  opening: () => [el('h1', {}, t('正在打開 Clipen', 'Opening Clipen')), bar(null)],
  starting: ({ id, title }) => [el('h1', {}, t('正在打開工作台', 'Opening the workbench')), el('p', {}, mark(id), t(`正在連接 ${title}`, `Connecting to ${title}`)), bar(null)],
  closing: () => [el('h1', {}, t('正在關閉 Clipen', 'Closing Clipen')), el('p', {}, t('把工作收好就會自動關掉。', 'It closes by itself once everything is put away.')), bar(null)],
  removing: () => [el('h1', {}, t('正在移除', 'Removing')), bar(null)],
  unsupported: () => [el('h1', {}, t('這台電腦不能使用 Clipen', 'Clipen does not run on this computer')), el('p', {}, t('需要 Apple 晶片（M 系列）的 Mac，或 64 位元的 Windows。', 'It needs a Mac with Apple silicon (M series), or 64-bit Windows.'))],
  setup: ({ download_bytes: download, need_free_bytes: need, free_bytes: free, speech_device: device, resuming, id, title }) => {
    const short = free !== null && free < need
    return [
      el('h1', {}, resuming ? t('接著下載剩下的東西', 'Download what is still missing') : t('接下來下載剪片要用的東西', 'Next, download what editing needs')),
      el('p', {}, resuming ? t('已經下載的都留著，會從停下來的地方繼續。', 'What was downloaded is kept; it carries on from there.')
        : t('大部分是在你電腦上聽懂人聲的語音模型。下載一次就好。', 'Most of it is the model that understands speech on your computer. It is downloaded once.')),
      el('ul', { class: 'facts' },
        title ? el('li', {}, el('span', {}, t('剪片的 AI', 'AI that edits')), el('b', {}, mark(id), title)) : null,
        el('li', {}, el('span', {}, t('下載量', 'Download')), el('b', {}, t(`約 ${size(download)}`, `about ${size(download)}`))),
        el('li', {}, el('span', {}, t('需要的硬碟空間', 'Disk space needed')), el('b', {}, size(need))),
        free === null ? null : el('li', {}, el('span', {}, t('硬碟目前剩下', 'Free now')), el('b', { class: short ? 'warn' : '' }, size(free))),
        device === 'cuda' || device === 'cpu' ? el('li', {}, el('span', {}, t('語音辨識使用', 'Speech recognition runs on')), el('b', {}, device === 'cuda' ? t('NVIDIA 顯示卡', 'NVIDIA graphics card') : t('處理器', 'the processor'))) : null),
      short ? el('p', { class: 'warn' }, t(`空間不夠，還差 ${size(need - free)}。清出空間後按「重新檢查」。`, `${size(need - free)} short. Free some space, then press Check again.`)) : null,
      actions(short ? act(t('重新檢查', 'Check again'), 'begin', undefined, 'primary') : act(t('開始下載', 'Download'), 'setup', undefined, 'primary'), act(t('換一個 AI', 'Change AI'), 'choose', undefined, 'plain')),
    ]
  },
  'setting-up': ({ step, percent, updated }) => [
    el('h1', {}, updated ? t('正在換成新版', 'Moving to the new version') : t('正在準備 Clipen', 'Setting up Clipen')),
    el('p', {}, t('可以先去做別的事，但不要關掉這個視窗。', 'Feel free to do something else, but keep this window open.')),
    bar(percent),
    el('p', {}, [percent === null ? null : `${percent}%`, step].filter(Boolean).join('　') || t('正在開始', 'Starting')),
  ],
  choose: ({ programs, last, current, first }) => {
    const none = programs.every((program) => !program.found)
    const usable = programs.filter((program) => program.found && program.signedIn !== false)
    const picked = usable.find((program) => program.id === last) ?? usable[0] ?? programs.find((program) => program.found)
    return [
      el('h1', {}, first ? t('先選一個 AI 來剪片', 'First, choose the AI that edits') : none ? t('還需要一個 AI 來剪片', 'Clipen needs an AI to edit') : t('要用哪個 AI 剪片？', 'Which AI should edit?')),
      el('p', {}, first ? t('Clipen 用你自己的 AI 帳號剪片，會用到那個帳號的額度，有的要付費方案才能用。選好、登入之後，再下載剩下的東西。', 'Clipen edits with your own AI account and uses its allowance; some need a paid plan. Once you have chosen one and signed in, the rest is downloaded.')
        : none ? t('這台電腦上找不到下面任何一個。選一個安裝，再用你自己的帳號登入。', 'None of these is on this computer. Install one, then sign in with your own account.')
          : current ? t('作品、剪好的版本和修改紀錄都會留著，換完會回到剛才的地方。', 'Your projects, versions and requests stay, and you come back to where you were.') : t('用你自己的帳號，之後可以按右上角的 AI 名稱換。', 'With your own account. You can change it later from the AI’s name at the top right.')),
      el('div', { class: 'choices' }, ...programs.map((program) => el('div', { class: 'choice' },
        el('div', {}, el('b', {}, mark(program.id), program.title), el('span', {}, program.id === current ? program.signedIn === false ? t('使用中，還沒登入', 'In use, not signed in') : t('使用中', 'In use') : program.found ? program.signedIn ? t('已登入', 'Signed in') : program.signedIn === false ? t('已安裝，還沒登入', 'Installed, not signed in') : t('已安裝', 'Installed') : t(`還沒安裝，由 ${program.maker} 提供`, `Not installed; made by ${program.maker}`))),
        program.id === current ? act(t('繼續用', 'Keep'), 'back')
          : program.found ? act(current ? t('改用這個', 'Switch') : t('使用', 'Use'), 'open', program.id, !current && program === picked ? 'primary' : '') : act(t('安裝', 'Install'), 'install', program.id)))),
      actions(act(t('重新檢查', 'Check again'), 'choose'), current ? act(t('返回', 'Back'), 'back', undefined, 'plain') : null,
        (none || first) && !current ? act(t('先進去看看', 'Just look around'), 'open-anyway', last ?? 'claude', 'plain') : null),
    ]
  },
  'ai-not-ready': ({ id, title, state }) => [
    el('h1', {}, mark(id), {
      login_required: t(`${title} 還沒登入`, `${title} is not signed in`),
      unsupported: t(`${title} 的版本太舊`, `${title} is too old`),
      confinement_failed: t(`${title} 沒有通過安全檢查`, `${title} did not pass the safety check`),
    }[state] ?? t(`連不上 ${title}`, `Could not reach ${title}`)),
    el('p', {}, {
      login_required: t('按「登入」會打開瀏覽器，用你自己的帳號登入。登入一次就好。', 'Sign in opens your browser, where you use your own account. Once is enough.'),
      unsupported: t('更新到最新版就能用。', 'It works once it is updated.'),
      confinement_failed: t('Clipen 沒辦法把它限制在作品的資料夾裡，所以不會讓它剪片。可以先換另一個 AI。', 'Clipen cannot keep it inside the project’s folder, so it will not let it edit. You can use another AI for now.'),
    }[state] ?? t(`確認 ${title} 自己打得開，再按「重新檢查」。`, `Check that ${title} opens by itself, then press Check again.`)),
    actions(...(state === 'login_required' ? [act(t('登入', 'Sign in'), 'sign-in', id, 'primary')]
      : state === 'unsupported' ? [act(t('更新', 'Update'), 'update-ai', id, 'primary')] : [act(t('重新檢查', 'Check again'), 'open', id, 'primary')]),
    act(t('切換 AI', 'Switch AI'), 'choose'), act(t('先進去看看', 'Just look around'), 'open-anyway', id, 'plain')),
  ],
  'getting-ai': ({ id, title, maker, updating }) => [
    el('h1', {}, mark(id), updating ? t(`正在更新 ${title}`, `Updating ${title}`) : t(`正在安裝 ${title}`, `Installing ${title}`)),
    el('p', {}, t(`從 ${maker} 的官方網站下載，要等一下。`, `Downloading from ${maker}. This takes a moment.`)),
    bar(null),
    actions(act(t('取消', 'Cancel'), 'choose', undefined, 'plain')),
  ],
  'sign-in': ({ id, title, fresh }) => [
    el('h1', {}, mark(id), fresh ? t(`${title} 裝好了，接著登入`, `${title} is installed. Now sign in`) : t(`${title} 還沒登入`, `${title} is not signed in`)),
    el('p', {}, t('按「登入」會打開瀏覽器，用你自己的帳號登入。Clipen 看不到你的帳號密碼。', 'Sign in opens your browser, where you use your own account. Clipen never sees your password.')),
    actions(act(t('登入', 'Sign in'), 'sign-in', id, 'primary'), act(t('返回', 'Back'), 'choose', undefined, 'plain')),
  ],
  'signing-in': ({ id, title, apart }) => [
    el('h1', {}, mark(id), apart ? t(`在跳出的視窗登入 ${title}`, `Sign in to ${title} in the window that opened`) : t(`在瀏覽器登入 ${title}`, `Sign in to ${title} in your browser`)),
    el('p', {}, apart ? t('照著視窗裡的說明做。登入好了，回來按「登入好了」。', 'Follow what the window says. When you are signed in, come back and press Signed in.') : t('登入好會自動回到這裡。', 'It comes back here by itself.')),
    apart ? null : bar(null),
    actions(...(apart ? [act(t('登入好了', 'Signed in'), 'signed-in', id, 'primary')] : [act(t('重新打開瀏覽器', 'Open the browser again'), 'sign-in', id), act(t('瀏覽器沒反應？換個方式', 'Nothing in the browser? Another way'), 'sign-in-window', id, 'plain')]),
      act(t('取消', 'Cancel'), 'choose', undefined, 'plain')),
  ],
  'ai-failed': ({ id, title, step, message }) => [
    el('h1', {}, mark(id), { install: t(`${title} 沒有裝好`, `${title} was not installed`), update: t(`${title} 沒有更新好`, `${title} was not updated`), 'sign-in': t(`${title} 沒有登入成功`, `Signing in to ${title} did not work`) }[step]),
    el('p', {}, step === 'sign-in' ? t('可以再試一次，或換個方式登入。', 'Try again, or sign in another way.') : t('先確認網路，再試一次。還是不行的話，可以照官方的說明安裝。', 'Check your connection and try again. If it still does not work, follow the maker’s own guide.')),
    message ? el('pre', {}, message) : null,
    actions(act(t('再試一次', 'Try again'), { install: 'install', update: 'update-ai', 'sign-in': 'sign-in' }[step], id, 'primary'),
      step === 'sign-in' ? act(t('換個方式登入', 'Another way'), 'sign-in-window', id) : act(t('看官方說明', 'Maker’s guide'), 'guide', id), act(t('返回', 'Back'), 'choose', undefined, 'plain')),
  ],
  moving: ({ percent, folder, cleaning }) => [
    el('h1', {}, cleaning ? t('搬好了，正在清掉原來的那份', 'Moved. Clearing the original copies') : t('正在搬作品', 'Moving your projects')),
    el('p', {}, t(`搬到 ${folder}。不要拔掉磁碟，也不要關掉這個視窗。`, `To ${folder}. Do not unplug the disk or close this window.`)),
    bar(cleaning ? null : percent),
    el('p', {}, cleaning ? '' : percentLine(percent)),
  ],
  'no-folder': ({ folder }) => [
    el('h1', {}, t('找不到放作品的磁碟', 'The disk with your projects was not found')),
    el('p', {}, t(`作品放在 ${folder}。接上那顆磁碟，再按「重新檢查」。`, `Your projects are in ${folder}. Connect that disk, then press Check again.`)),
    actions(act(t('重新檢查', 'Check again'), 'restart', undefined, 'primary'), act(t('改放別的地方', 'Keep them elsewhere'), 'folder')),
  ],
  files: ({ parts, folder, seen, models = [], windows, device }) => {
    const broken = Object.values(seen ?? {}).reduce((sum, found) => sum + found.broken, 0)
    const read = Object.values(seen ?? {}).reduce((sum, found) => sum + found.files, 0)
    const total = parts.reduce((sum, part) => sum + part.bytes, 0)
    return [
      el('h1', {}, !seen ? t('下載的檔案', 'Downloaded files') : broken ? t(`有 ${broken} 個檔案壞了或不見了`, `${count(broken, 'file is', 'files are')} damaged or missing`) : t('檔案都完整', 'Every file is whole')),
      el('p', {}, !seen ? t('都放在 Clipen 自己的資料夾，和作品、毛片分開。檢查、修復和移除都不會動到作品和毛片。', 'They are in Clipen’s own folder, apart from your projects and footage. Checking, repairing and removing never touch those.')
        : broken ? t('按「修好」只會換掉壞的部分，作品和毛片不會動到。', 'Repair replaces only what is damaged. Your projects and footage are not touched.')
          : t(`檢查了 ${read.toLocaleString('en')} 個檔案。`, `${count(read, 'file was', 'files were')} checked.`)),
      el('ul', { class: 'facts parts' }, ...parts.map((part) => {
        const found = seen?.[part.id]
        const [name, note] = PARTS[part.id]()
        return el('li', {},
          el('div', {}, el('b', {}, name), el('span', { class: found?.broken ? 'warn' : '' }, found ? (found.broken ? t(`${found.broken} 個檔案壞了或不見了`, `${count(found.broken, 'file', 'files')} damaged or missing`) : t('完整', 'Whole')) : note)),
          el('b', { class: 'amount' }, size(part.bytes)),
          part.removable ? act(t('移除', 'Remove'), 'remove-part', part.id, 'small') : el('span', { class: 'fixed' }, t('必要', 'Needed')))
      })),
      el('p', { class: 'total' }, t(`一共 ${size(total)}`, `${size(total)} in all`), folder ? el('button', { type: 'button', class: 'link', onclick: () => window.clipen.do('open-data'), title: folder }, t('打開資料夾', 'Open the folder')) : null),
      ...models.filter((model) => model.newer || model.before).map((model) => el('p', { class: 'total' },
        model.newer ? t(`${JOBS[model.job]?.() ?? ''}有新的模型：${model.newer.name}`, `Newer model for ${JOBS[model.job]?.() ?? ''}: ${model.newer.name}`) : t(`${JOBS[model.job]?.() ?? ''}使用 ${model.name}`, `${JOBS[model.job]?.() ?? ''} uses ${model.name}`),
        model.newer ? el('button', { type: 'button', class: 'link', onclick: () => window.clipen.do('upgrade-model', model.job) }, t(`換新，下載約 ${size(model.newer.download_bytes)}`, `Change, about ${size(model.newer.download_bytes)} to download`)) : null,
        model.before ? el('button', { type: 'button', class: 'link', onclick: () => window.clipen.do('model-back', model.job) }, t(`換回 ${model.before.name}`, `Go back to ${model.before.name}`)) : null)),
      windows && device ? el('p', { class: 'total' }, device === 'cuda' ? t('語音辨識使用顯示卡', 'Speech recognition runs on the graphics card') : t('語音辨識使用處理器', 'Speech recognition runs on the processor'),
        el('button', { type: 'button', class: 'link', onclick: () => window.clipen.do('speech-device', device === 'cuda' ? 'cpu' : 'gpu') }, device === 'cuda' ? t('改用處理器', 'Use the processor') : t('改用顯示卡', 'Use the graphics card'))) : null,
      actions(broken ? act(t('修好', 'Repair'), 'repair-files', undefined, 'primary') : act(seen ? t('再檢查一次', 'Check again') : t('檢查檔案是否完整', 'Check every file'), 'check-files', undefined, seen ? '' : 'primary'),
        act(t('返回', 'Back'), 'leave-files', undefined, seen && !broken ? 'primary' : 'plain')),
    ]
  },
  'checking-files': ({ part, percent }) => [
    el('h1', {}, t('正在檢查檔案', 'Checking the files')),
    el('p', {}, t('每個檔案都會讀過一遍，檔案多的話要等一下。', 'Every file is read once, which can take a while.')),
    bar(part === 'app' ? null : percent),
    el('p', {}, part === 'app' ? partName(part) : `${percent}%　${partName(part)}`),
    actions(act(t('取消', 'Cancel'), 'cancel-check', undefined, 'plain')),
  ],
  'repairing-files': ({ part, waiting, removing }) => [
    el('h1', {}, removing ? t(`正在移除${partName(part)}`, `Removing: ${partName(part)}`) : t('正在修好檔案', 'Putting the files right')),
    el('p', {}, waiting ? t('網路斷了，接上就會自動繼續。', 'No internet. It carries on by itself once you are back online.') : t('不要關掉這個視窗。', 'Keep this window open.')),
    bar(null),
    el('p', {}, removing ? '' : partName(part)),
  ],
  'changing-model': ({ part, percent, waiting, comparing }) => [
    el('h1', {}, t(`正在換${JOBS[part]?.() ?? ''}的模型`, `Changing the model for ${JOBS[part]?.() ?? ''}`)),
    el('p', {}, waiting ? t('網路斷了，接上就會自動繼續。', 'No internet. It carries on by itself once you are back online.')
      : comparing ? t('正在用一小段樣本比對新舊模型。', 'Trying both models on short samples.')
        : t('換好之前都用現在的模型，隨時可以關掉。', 'The model in use stays until this is done, so you can close this at any time.')),
    bar(percent ?? null),
    el('p', {}, percentLine(percent ?? null)),
  ],
  failed: ({ message, retry, kind }) => [
    el('h1', {}, kind === 'offline' ? t('網路斷了', 'The internet dropped') : kind === 'disk' ? t('硬碟空間不夠', 'The disk is full') : t('沒有成功', 'It did not work')),
    el('p', {}, kind === 'offline' ? t('已經下載的都留著。網路好了會自動接著下載，你也可以按「再試一次」。', 'What was downloaded is kept. Once you are back online it carries on by itself, or press Try again.')
      : kind === 'disk' ? t('清出一些空間，再按「再試一次」。已經下載的都留著。', 'Free some space, then press Try again. What was downloaded is kept.')
        : t('可以再試一次。還是不行的話，檢查一下檔案，或回報給我們。', 'Try again. If it still does not work, check the files, or report it to us.')),
    kind === null ? el('pre', {}, message) : null,
    actions(act(t('再試一次', 'Try again'), retry, undefined, 'primary'), kind === null ? act(t('檢查檔案', 'Check the files'), 'files') : null, act(t('回報問題', 'Report a problem'), 'report', undefined, kind === null ? '' : 'plain')),
  ],
}

let shown = null
const MOVING = ['setting-up', 'moving', 'checking-files', 'repairing-files', 'changing-model']
function draw(view) {
  if (!view || !screens[view.name]) return
  english = view.language === 'en'
  document.documentElement.lang = english ? 'en' : 'zh-Hant-TW'
  // Progress comes many times a second: only its bar and words change, so nothing flickers.
  if (MOVING.includes(view.name) && shown === view.name) {
    const fresh = screens[view.name](view)
    ;[...screen.children].slice(0, 4).forEach((node, index) => node.replaceWith(fresh[index]))
    return
  }
  shown = view.name
  screen.replaceChildren(...screens[view.name](view).filter((node) => node !== null))
  screen.querySelector('button.primary')?.focus({ focusVisible: false })
}

window.clipen.onView(draw)
window.clipen.view().then(draw)
