import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, applySkillUpdate, getSkillVersion, chooseSkills } from './api'
import type { SkillVersion } from './api'
import { t } from './i18n'
import { StudioIcon } from './StudioIcon'
import './referenceFilms.css'

const said = (error: unknown) => error instanceof ApiError ? error.message : t('沒成功，請再試一次。', 'That did not work. Try again.')

/** Which editing Skills new films start with, beside Clipen's own version; opens where a small update file is handed over. */
export function SkillVersionButton({ csrf }: { csrf: string }) {
  const [state, setState] = useState<SkillVersion | null>(null)
  const [open, setOpen] = useState(false)
  useEffect(() => { getSkillVersion().then(setState).catch(() => undefined) }, [])
  if (!state) return null
  const using = state.using === 'update' ? state.update!.version : state.built_in.version
  return <>
    <button type="button" className="version-label" onClick={() => setOpen(true)}>
      {state.set_aside && <i className="skill-version-aside" aria-label={t('有更新檔沒在用', 'An update is not in use')} />}{using}<StudioIcon name="chevron" size={14} /></button>
    {open && <SkillVersionDialog csrf={csrf} state={state} onState={setState} onClose={() => setOpen(false)} />}
  </>
}

function SkillVersionDialog({ csrf, state, onState, onClose }: { csrf: string; state: SkillVersion; onState: (state: SkillVersion) => void; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [done, setDone] = useState('')
  useEffect(() => { dialog.current?.showModal() }, [])
  const act = useCallback(async (work: () => Promise<SkillVersion>, told: (next: SkillVersion) => string) => {
    setProblem(''); setDone(''); setBusy(true)
    try { const next = await work(); onState(next); setDone(told(next)) } catch (error) { setProblem(said(error)) } finally { setBusy(false) }
  }, [onState])
  const hand = (file: File | undefined) => { if (file) void act(() => applySkillUpdate(csrf, file), () => t('新作品會用這一版', 'New films use this version')) }
  const { update } = state
  const updated = state.using === 'update' && update
  return <dialog ref={dialog} className="rv-dialog skill-version" aria-labelledby="skill-version-title" onClose={onClose}
    onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    onDragOver={(event) => { event.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
    onDrop={(event) => { event.preventDefault(); setOver(false); if (!busy) hand(event.dataTransfer.files[0]) }}>
    <div className="rv-dialog-body">
      <div className="skill-version-head"><h3 id="skill-version-title">{t('剪輯 Skill', 'Editing Skills')}</h3>
        <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClose}>×</button></div>
      <dl className="skill-version-now">
        <dt>{t('新作品會用', 'New films use')}</dt>
        <dd><strong>{updated ? update.version : state.built_in.version}</strong> {updated ? t(`更新檔「${update.name}」`, `the update “${update.name}”`) : t('Clipen 內建的', 'the ones built into Clipen')}</dd>
        {updated && <><dt>{t('改了什麼', 'What changed')}</dt><dd>{update.notes && <p>{update.notes}</p>}<small>{update.changes.join(t('、', ', '))}</small></dd></>}
        {updated && <><dt>{t('內建的是', 'Built in')}</dt><dd>{state.built_in.version}</dd></>}
      </dl>
      {state.set_aside && update && <p className="skill-version-note">{t(`沒在用：${state.set_aside}`, `Not in use: ${state.set_aside}`)}</p>}
      <div className={`reference-films-drop ${over ? 'is-over' : ''}`}>
        <input ref={picker} type="file" accept=".clipenskill" className="sr-only" tabIndex={-1} aria-hidden="true" onChange={(event) => { hand(event.target.files?.[0]); event.target.value = '' }} />
        <p>{busy ? t('檢查中…', 'Checking…') : t('把更新檔拖到這裡，或', 'Drop an update file here, or')}</p>
        <button type="button" className="button secondary" disabled={busy} onClick={() => picker.current?.click()}>{t('選更新檔', 'Choose an update file')}</button>
      </div>
      {problem && <p className="skill-version-problem" role="alert">{problem}</p>}
      {done && <p role="status">{done}</p>}
      <div className="rv-row rv-dialog-actions">
        {updated && <button type="button" className="button secondary" disabled={busy} onClick={() => void act(() => chooseSkills(csrf, 'built_in'), (next) => t(`換回內建的 ${next.built_in.version} 了。`, `Back to the built-in ${next.built_in.version}.`))}>{t('換回內建的', 'Go back to the built-in ones')}</button>}
        {!updated && update && state.can_use_update && <button type="button" className="button secondary" disabled={busy} onClick={() => void act(() => chooseSkills(csrf, 'update'), (next) => t(`又換成 ${next.update!.version} 了。`, `Using ${next.update!.version} again.`))}>{t(`再用 ${update.version}`, `Use ${update.version} again`)}</button>}
        <button type="button" className="button primary" onClick={onClose}>{t('好', 'Done')}</button>
      </div>
    </div>
  </dialog>
}
