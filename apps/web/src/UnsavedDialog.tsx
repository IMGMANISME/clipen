import { useEffect, useRef, useState } from 'react'
import { t } from './i18n'
import { dropUnsaved, onAsk, saveUnsaved } from './unsaved'

/** Asked before going somewhere that takes the editing off the page, in the words the desktop app's window uses
 *  before it closes (desktop/app/main.cjs). */
export function UnsavedDialog() {
  const [asked, setAsked] = useState<{ labels: string[]; go: () => void } | null>(null)
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => onAsk((next) => { setFailed(false); setAsked(next) }), [])
  useEffect(() => {
    if (asked && dialog.current && !dialog.current.open) dialog.current.showModal()
    dialog.current?.querySelector<HTMLButtonElement>('.primary')?.focus()
  }, [asked, failed])
  const close = () => { if (!saving) setAsked(null) }

  async function save(go: () => void) {
    setSaving(true)
    const saved = await saveUnsaved().catch(() => false)
    setSaving(false)
    if (!saved) { setFailed(true); return }
    setAsked(null)
    go()
  }

  if (!asked) return null
  const { labels, go } = asked
  return <dialog ref={dialog} className="rv-dialog" aria-labelledby="unsaved-title" onCancel={(event) => { event.preventDefault(); close() }}
    onClick={(event) => { if (event.target === event.currentTarget) close() }}>
    <div className="rv-dialog-body">
      {failed ? <>
        <h3 id="unsaved-title">{t('沒有儲存成功', 'It could not be saved')}</h3>
        <p role="alert">{t('還沒存，先留在這裡。', 'Not saved yet, so you stay here.')}</p>
        <div className="rv-row rv-dialog-actions"><button type="button" className="button primary" onClick={close}>{t('好', 'OK')}</button></div>
      </> : <>
        <h3 id="unsaved-title">{t('還有修改沒儲存', 'Some changes are not saved')}</h3>
        <ul className="unsaved-list">{labels.map((label) => <li key={label}>{label}</li>)}</ul>
        <p>{t('不存就會不見。', 'Unsaved changes are lost.')}</p>
        <div className="rv-row rv-dialog-actions">
          <button type="button" className="button ghost" disabled={saving} onClick={close}>{t('取消', 'Cancel')}</button>
          <button type="button" className="button secondary" disabled={saving} onClick={() => { dropUnsaved(); setAsked(null); go() }}>{t('不儲存', "Don't save")}</button>
          <button type="button" className="button primary" disabled={saving} onClick={() => void save(go)}>{saving ? t('儲存中…', 'Saving…') : t('儲存並離開', 'Save and leave')}</button>
        </div>
      </>}
    </div>
  </dialog>
}
