import { intl, t } from './i18n'
import { useEffect, useState } from 'react'
import { getProductionPrompts, saveProductionPrompt } from './api'
import type { SavedPrompt } from './api'
import { Pop } from './Pop'
import { StudioIcon } from './StudioIcon'
import { IconButton } from './Tip'

type Kind = 'production' | 'refinement'

/** Beside a request: what was asked before, here and in the other projects, and keeping this one. */
export function PromptHistory({ projectId, csrf, kind, text, onUse, disabled }: { projectId: string; csrf: string; kind: Kind; text: string; onUse: (text: string) => void; disabled: boolean }) {
  const [kept, setKept] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const now = text.trim()
  async function save() {
    setFailed(false)
    try { await saveProductionPrompt(csrf, projectId, kind, text); setKept(now) } catch { setFailed(true) }
  }
  return <>
    <Pop end width={340} className="button ghost icon-btn" label={t('以前寫過的', 'Earlier requests')} tip={t('以前寫過的', 'Earlier requests')} disabled={disabled} panelClass="ask-history" face={<StudioIcon name="history" size={16} />}>
      {(close) => <Earlier projectId={projectId} onUse={(entry) => { onUse(entry); close() }} />}
    </Pop>
    <IconButton tone="ghost" icon={kept === now && now ? 'check' : 'star'} disabled={disabled || !now} onClick={() => void save()}
      label={failed ? t('沒存到，再按一次', 'Not saved; press again') : kept === now && now ? t('已存', 'Saved') : t('存起來', 'Save this request')} />
  </>
}

function Earlier({ projectId, onUse }: { projectId: string; onUse: (text: string) => void }) {
  const [entries, setEntries] = useState<SavedPrompt[] | null>(null)
  const [read, setRead] = useState(0)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let disposed = false
    // This project's come first, then the others'.
    void Promise.all([getProductionPrompts(projectId), getProductionPrompts()]).then(([here, all]) => {
      if (disposed) return
      const known = new Set(here.prompts.map((one) => one.prompt_id))
      setEntries([...here.prompts, ...all.prompts.filter((one) => !known.has(one.prompt_id))]); setTotal(all.total); setRead(all.prompts.length)
    }).catch((caught) => { if (!disposed) { setEntries([]); setError(caught instanceof Error ? caught.message : String(caught)) } })
    return () => { disposed = true }
  }, [projectId])
  async function more() {
    if (!entries) return
    setBusy(true)
    try {
      const next = await getProductionPrompts(undefined, read)
      const known = new Set(entries.map((one) => one.prompt_id))
      setEntries([...entries, ...next.prompts.filter((one) => !known.has(one.prompt_id))]); setTotal(next.total); setRead(read + next.prompts.length)
    } catch (caught) { setError(caught instanceof Error ? caught.message : String(caught)) } finally { setBusy(false) }
  }
  const seen = new Set<string>()
  const shown = (entries ?? []).filter((one) => !seen.has(one.text) && Boolean(seen.add(one.text)))
  return <>
    <h3>{t('以前寫過的', 'Earlier requests')}</h3>
    {error && <p role="alert">{error}</p>}
    {!entries ? <p role="status">{t('讀取中…', 'Loading…')}</p> : !shown.length && !error && <p>{t('還沒有', 'None yet')}</p>}
    {shown.length > 0 && <ol>{shown.map((entry) => <li key={`${entry.project_id}:${entry.prompt_id}`}><button type="button" onClick={() => onUse(entry.text)}>
      <span>{entry.text}</span><small>{entry.project_name} · {new Date(entry.created_at).toLocaleDateString(intl, { month: 'short', day: 'numeric' })}{Boolean(entry.references?.items.length) && <span data-tip={entry.references!.items.map((note) => note.note).filter(Boolean).join('\n')}>{t(` · 註記 ${entry.references!.items.length} 筆`, ` · ${entry.references!.items.length} notes`)}</span>}</small></button></li>)}</ol>}
    {entries && read < total && <button type="button" className="button ghost" disabled={busy} onClick={() => void more()}>{t('更早的', 'Earlier')}</button>}
  </>
}
