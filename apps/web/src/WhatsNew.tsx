import { english, intl, t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { ReleaseNotes, UpdateStatus } from './api'

const DISMISSED = 'clipen:update-dismissed'
const SEEN = 'clipen:whats-new-seen'

function stored(key: string) { try { return localStorage.getItem(key) } catch { return null } }
function store(key: string, value: string) { try { localStorage.setItem(key, value) } catch { /* Shown again next time; harmless. */ } }

/** Says a newer Clipen is out and how to get it, once per version. */
export function UpdateBanner({ status }: { status: UpdateStatus | null }) {
  const [dismissed, setDismissed] = useState(() => stored(DISMISSED))
  const [open, setOpen] = useState(false)
  if (!status?.update_available || !status.latest || dismissed === status.latest) return null
  const latest = status.latest
  const notes = status.notes[latest]
  return <div className="update-banner" role="status">
    <strong>{t(`Clipen ${latest} 推出了`, `Clipen ${latest} is out`)}</strong>
    <span>{t(`你現在用的是 ${status.current}。在終端機執行`, `You have ${status.current}. In Terminal, run`)}</span>
    <code>clipen update</code>
    <span className="update-banner-end">
      {notes && <button type="button" className="button secondary" onClick={() => setOpen(true)}>{t('看更新了什麼', "See what's new")}</button>}
      <button type="button" className="button ghost" onClick={() => { store(DISMISSED, latest); setDismissed(latest) }}>{t('稍後', 'Later')}</button>
    </span>
    {notes && <WhatsNewDialog notes={notes} open={open} onClose={() => setOpen(false)} />}
  </div>
}

/** The version in the top bar. After an update it stands out as what's new until read; after that it
 * stays a quiet label that still opens this version's notes. */
export function WhatsNewButton({ status }: { status: UpdateStatus | null }) {
  const [seen, setSeen] = useState(() => stored(SEEN))
  const [open, setOpen] = useState(false)
  if (!status) return null
  const notes = status.notes[status.current]
  if (!notes) return <span className="version-label" title={t('目前的 Clipen 版本', 'The Clipen version you have')}>v{status.current}</span>
  const fresh = seen !== notes.version
  function close() { store(SEEN, notes!.version); setSeen(notes!.version); setOpen(false) }
  return <>
    {fresh
      ? <button type="button" className="whats-new-button" onClick={() => setOpen(true)}><i aria-hidden="true" />{t(`${notes.version} 更新了什麼`, `What's new in ${notes.version}`)}</button>
      : <button type="button" className="version-label" onClick={() => setOpen(true)} title={t(`看 ${notes.version} 更新了什麼`, `What's new in ${notes.version}`)}>v{notes.version}</button>}
    <WhatsNewDialog notes={notes} open={open} onClose={close} />
  </>
}

/** One version's notes as the website tells them: a summary, pictures and the list of changes. */
function WhatsNewDialog({ notes, open, onClose }: { notes: ReleaseNotes; open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  const lang = english ? 'en' : 'zh'
  const date = notes.published_at ? new Date(notes.published_at).toLocaleDateString(intl, { year: 'numeric', month: 'long', day: 'numeric' }) : ''
  return <dialog ref={ref} className="whats-new" aria-label={t(`Clipen ${notes.version} 更新了什麼`, `What's new in Clipen ${notes.version}`)}
    onClose={onClose} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    {open && <div className="whats-new-body">
      <div className="whats-new-head">
        <div><p className="eyebrow">{t('版本更新', 'Release notes')}</p><h3>{t(`Clipen ${notes.version} 更新了什麼`, `What's new in Clipen ${notes.version}`)}</h3>{date && <small>{date}</small>}</div>
        <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClose}>×</button>
      </div>
      <p className="whats-new-summary">{notes.summary[lang]}</p>
      {notes.media.map((item) => <figure key={item.src}>
        <img src={item.src} alt={item.alt[lang]} loading="lazy" />
        {item.caption && <figcaption>{item.caption[lang]}</figcaption>}
      </figure>)}
      {notes.changes[lang].length > 0 && <ul>{notes.changes[lang].map((change) => <li key={change}>{change}</li>)}</ul>}
      <div className="whats-new-foot">
        <a href={notes.url} target="_blank" rel="noreferrer">{t('在 clipen.app 看完整說明 →', 'Read it on clipen.app →')}</a>
        <button type="button" className="button primary" onClick={onClose}>{t('知道了', 'Got it')}</button>
      </div>
    </div>}
  </dialog>
}
