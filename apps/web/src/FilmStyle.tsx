import { useEffect, useState } from 'react'
import { t, useLocale } from './i18n'
import { filmStyle } from './api'
import { filmCard, saidOf, TemplateCard, templateFile } from './TemplateCard'
import type { TemplateLook } from './TemplateCard'
import type { FilmStyleState } from './api'
import { useProvider } from './providerContext'

/** The editing style of this film as a template: the AI writes it once when asked, then it is kept with the version. */
export function FilmStyle({ projectId, runId, csrf, onClose }: { projectId: string; runId: string; csrf: string; onClose: () => void }) {
  const [state, setState] = useState<FilmStyleState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [kept, setKept] = useState(false)
  const [look, setLook] = useState<TemplateLook | null>(null)
  const provider = useProvider()
  useLocale()
  const run = async (work: () => Promise<void>) => {
    setBusy(true); setError('')
    try { await work() } catch (e) { setError(saidOf(e)) } finally { setBusy(false) }
  }
  useEffect(() => {
    let gone = false
    const look = () => filmStyle(csrf, projectId, runId).then((next) => { if (!gone) setState(next) }).catch((e) => { if (!gone) setError(saidOf(e)) })
    void look()
    const timer = state?.state === 'asking' ? window.setInterval(look, 1500) : 0
    return () => { gone = true; window.clearInterval(timer) }
  }, [csrf, projectId, runId, state?.state])
  const write = () => run(async () => setState(await filmStyle(csrf, projectId, runId, '_write')))
  const save = () => run(async () => {
    await filmStyle(csrf, projectId, runId, '_save', look ?? {})
    setKept(true)
    setState(await filmStyle(csrf, projectId, runId))
  })
  const base = filmCard(projectId, runId), named = Boolean(look?.title.trim()) && !busy
  const now = state?.state, cost = t('會用一點額度', 'Uses a little quota')
  return <div className="film-style">
    <h3>{t('匯出剪輯風格', 'Export the editing style')}</h3>
    {!state && !error && <p>{t('讀取中…', 'Loading…')}</p>}
    {now === 'waiting' && <p>{t('剪好才能寫', 'Once the film is done')}</p>}
    {(now === 'none' || now === 'failed') && <>
      <p>{t('只寫剪法，不寫這支片的內容', 'Only how it is cut, not what is in it')}</p>
      {state?.error && <p className="error" role="alert">{state.error}</p>}
      <p className="film-style-note">{cost}</p></>}
    {now === 'asking' && <>
      <p role="status">{t(`${provider.name} 正在寫…`, `${provider.name} is writing…`)}</p>
      <div className="film-style-moving" aria-hidden="true"><i /></div></>}
    {now === 'ready' && state && <>
      <TemplateCard base={base} csrf={csrf} disabled={busy} look={look} onLook={(next) => { setLook(next); setKept(false) }} />
      <p className="film-style-says">{state.description}</p>
      {Boolean(state.left?.length) && <details className="film-style-left"><summary>{t(`${state.left!.length} 句可能還帶著這支片的內容`, `${state.left!.length} lines may still hold something of this film`)}</summary>
        <ul>{state.left!.map((line) => <li key={line}>{line}</li>)}</ul></details>}
      {state.older && !kept && <p className="film-style-note">{t('會換掉舊的那份', 'Replaces the older one')}</p>}</>}
    {kept && <p className="film-style-kept" role="status">{t('已存成樣板', 'Saved as a template')}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="rv-row rv-dialog-actions">
      <button type="button" className="button ghost" onClick={onClose}>{t('關閉', 'Close')}</button>
      {(now === 'none' || now === 'failed') && <button type="button" className="button primary" disabled={busy} onClick={() => void write()}>{now === 'failed' ? t('再試一次', 'Try again') : t('開始寫', 'Write it')}</button>}
      {now === 'asking' && <button type="button" className="button secondary" disabled={busy} onClick={() => void run(async () => setState(await filmStyle(csrf, projectId, runId, '_stop')))}>{t('停止', 'Stop')}</button>}
      {now === 'ready' && <><a className="button secondary" download aria-disabled={!named} href={look && named ? templateFile(base, look) : undefined}>{t('匯出', 'Export')}</a>
        <button type="button" className="button primary" disabled={!named} onClick={() => void save()}>{t('存進我的樣板', 'Save to My templates')}</button></>}
    </div>
  </div>
}
