import { useEffect, useRef, useState } from 'react'
import { Seen } from './features'
import { t } from './i18n'
import { redoKey, WINDOWS } from './system'

const ASKED = 'clipen:shortcuts'
/** Opens the list from anywhere: the settings, the desktop app's menu, or the ? key. */
export const showShortcuts = () => window.dispatchEvent(new Event(ASKED))

export function Shortcuts() {
  const [open, setOpen] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const show = () => setOpen(true)
    const key = (event: KeyboardEvent) => {
      if (event.key !== '?' || event.metaKey || event.ctrlKey || (event.target as HTMLElement | null)?.closest('input, textarea, select, dialog, [contenteditable="true"]')) return
      event.preventDefault(); show()
    }
    window.addEventListener(ASKED, show)
    window.addEventListener('keydown', key)
    return () => { window.removeEventListener(ASKED, show); window.removeEventListener('keydown', key) }
  }, [])
  useEffect(() => { if (open && !dialog.current?.open) dialog.current?.showModal() }, [open])
  if (!open) return null
  const command = WINDOWS ? 'Ctrl' : '⌘'
  const rows: [string, string[]][] = [
    [t('播放、暫停', 'Play, pause'), [t('空白鍵', 'Space')]], [t('前後 1 秒', 'Back or on 1 second'), ['←', '→']], [t('前後一格', 'Back or on one frame'), ['⇧', '←', '→']],
    [t('記一筆', 'Leave a note'), ['M']], [t('換片段', 'Slip a shot'), ['Y']], [t('退一步、重做', 'Undo, redo'), [`${command} Z`, redoKey()]],
    [t('縮放時間軸', 'Zoom the timeline'), [command, t('滾輪', 'wheel')]], [t('拖的時候不吸對齊線', 'Drag free of the guides'), [command]], [t('取消', 'Cancel'), ['Esc']],
  ]
  return <dialog ref={dialog} className="rv-dialog shortcuts" aria-labelledby="shortcuts-title" onClose={() => setOpen(false)} onClick={(event) => { if (event.target === event.currentTarget) setOpen(false) }}>
    <div className="rv-dialog-body">
      <div className="set-window-head"><h3 id="shortcuts-title">{t('快捷鍵', 'Shortcuts')}</h3><button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setOpen(false)}>×</button></div>
      <Seen of="undo" />
      <dl>{rows.map(([name, keys]) => <div key={name}><dt>{name}</dt><dd>{keys.map((one) => <kbd key={one}>{one}</kbd>)}</dd></div>)}</dl>
    </div>
  </dialog>
}
