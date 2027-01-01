import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, chooseUsageData, forgetUsageData, getUsageData } from './api'
import type { RefObject } from 'react'
import type { NoUsageData, UsageData } from './api'
import { t } from './i18n'
import { shareFeatures } from './features'
import { privacy, told, who } from './usageTold'
import type { Told } from './usageTold'
import './usageData.css'

type OnState = (state: UsageData | NoUsageData) => void
const ISSUES = 'https://github.com/IMGMANISME/clipen/issues'
const said = (error: unknown) => error instanceof ApiError ? error.message : t('沒有存到，請再試一次。', 'That was not saved; try again.')

/** Whether usage data is on and whether the person has been told; null until known, or where there is none: in the settings too it is not
 * spoken of then. */
export function useUsageData(ready: boolean, csrf: string) {
  const [state, keep] = useState<UsageData | null>(null)
  const setState = useCallback((value: UsageData | NoUsageData) => keep(value.available ? value : null), [])
  const load = useCallback(() => getUsageData().then(setState).catch(() => undefined), [setState])
  useEffect(() => { if (ready) void load() }, [ready, load])
  const sharing = Boolean(state?.told && state.on)
  useEffect(() => { shareFeatures(sharing ? csrf : null) }, [sharing, csrf])
  return { state, setState, load }
}

const Icon = ({ name }: { name: StudioIconName }) => <i className="usage-data-icon" aria-hidden="true"><StudioIcon name={name} size={20} /></i>

const Lines = ({ lines }: { lines: Told[] }) => <dl className="usage-data-told">
  {lines.map(({ icon, name, said }) => <div key={name}><dt><Icon name={icon} />{name}</dt><dd>{said}</dd></div>)}</dl>

const More = ({ onClick }: { onClick: () => void }) => <button type="button" className="link-button usage-data-link" onClick={onClick}>{t('隱私說明', 'Privacy')}</button>

/** All that is told, in place of what opened it; the same words stand in PRIVACY.md. Nothing is fetched for it. */
function Privacy({ state, id, onBack }: { state: UsageData; id: string; onBack: () => void }) {
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => { title.current?.focus() }, [])
  const ask = state.destination.contact || ISSUES, { lead, lines } = privacy(state.destination)
  return <div className="rv-dialog-body">
    <header><h3 ref={title} id={id} tabIndex={-1}>{t('隱私說明', 'Privacy')}</h3><p>{lead}</p></header>
    <Lines lines={lines} />
    <div className="rv-row rv-dialog-actions">
      <a className="link-button usage-data-link" href={ask.includes('@') ? `mailto:${ask}` : ask} target="_blank" rel="noreferrer">{t('問開發者', 'Ask the maker')}</a>
      <button type="button" className="button secondary" onClick={onBack}>{t('返回', 'Back')}</button>
    </div>
  </div>
}

export function UsageSwitch({ on, disabled, icon, note, onChange }: { on: boolean; disabled: boolean; icon?: StudioIconName; /** What came of the last press. */ note?: string; onChange: (on: boolean) => void }) {
  return <button type="button" role="switch" className="usage-data-row usage-data-switch" aria-checked={on} disabled={disabled} onClick={() => onChange(!on)}>
    {icon && <Icon name={icon} />}<span>{t('分享使用資料', 'Share usage data')}{note && <small role="status">{note}</small>}</span><b aria-hidden="true" />
  </button>
}

/** Shown once before anything is noted, to people who had Clipen already as well. Only its button closes it. */
export function UsageNotice({ csrf, state, onState }: { csrf: string; state: UsageData | null; onState: OnState }) {
  if (!state || state.told) return null
  return <UsageNoticeDialog csrf={csrf} state={state} onState={onState} />
}

/** Opens it with its title in focus: nothing in it is about to be pressed. */
function useOpened(dialog: RefObject<HTMLDialogElement | null>) {
  useEffect(() => {
    if (!dialog.current || dialog.current.open) return
    dialog.current.showModal()
    dialog.current.querySelector('h3')?.focus()
  }, [dialog])
}

function UsageNoticeDialog({ csrf, state, onState }: { csrf: string; state: UsageData; onState: OnState }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [on, setOn] = useState(state.on)
  const [busy, setBusy] = useState(false)
  const [reading, setReading] = useState(false)
  const [problem, setProblem] = useState('')
  useOpened(dialog)
  async function answer() {
    setBusy(true); setProblem('')
    try { onState(await chooseUsageData(csrf, on)) } catch (error) { setProblem(said(error)); setBusy(false) }
  }
  return <dialog ref={dialog} className="rv-dialog usage-data" aria-labelledby="usage-notice-title" onCancel={(event) => event.preventDefault()}
    // Some browsers let a second Escape past onCancel; it comes back until it is answered.
    onClose={() => dialog.current?.showModal()}>
    {reading ? <Privacy id="usage-notice-title" state={state} onBack={() => setReading(false)} /> : <div className="rv-dialog-body">
      <header><h3 id="usage-notice-title" tabIndex={-1}>{state.ask_first ? t('要不要分享使用資料？', 'Share usage data?') : t('Clipen 會收集使用資料', 'Clipen collects usage data')}</h3>
        {state.ask_first && <p>{who()}</p>}</header>
      <Lines lines={told()} />
      <UsageSwitch on={on} disabled={busy} onChange={setOn} />
      {problem && <p className="form-error" role="alert">{problem}</p>}
      <div className="rv-row rv-dialog-actions">
        {state.ask_first && <More onClick={() => setReading(true)} />}
        <button type="button" className="button primary" disabled={busy} onClick={() => void answer()}>{on ? t('分享並繼續', 'Share and continue') : t('不分享，繼續', 'Continue without it')}</button>
      </div>
    </div>}
  </dialog>
}

/** In the settings: says whether it is on, and opens where it is turned off and deleted. */
export function UsageDataButton({ csrf, usage }: { csrf: string; usage: ReturnType<typeof useUsageData> }) {
  const [open, setOpen] = useState(false)
  const { state, setState, load } = usage
  if (!state) return null
  return <>
    <button type="button" className="version-label" onClick={() => { void load(); setOpen(true) }}>
      {state.on && state.told ? t('開', 'On') : t('關', 'Off')}<StudioIcon name="chevron" size={14} /></button>
    {open && <UsageDataDialog csrf={csrf} state={state} onState={setState} onClose={() => setOpen(false)} />}
  </>
}

export function UsageDataDialog({ csrf, state, onState, onClose }: { csrf: string; state: UsageData; onState: OnState; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [reading, setReading] = useState(false)
  const [problem, setProblem] = useState('')
  const [done, setDone] = useState('')
  useOpened(dialog)
  async function act(work: Promise<UsageData | NoUsageData>, told: string) {
    setBusy(true); setProblem(''); setDone('')
    try { onState(await work); setDone(told) } catch (error) { setProblem(said(error)) } finally { setBusy(false) }
  }
  const deletion = state.forgetting ? t('正在刪除，沒網路就晚點再刪', 'Being deleted; without a connection, later') : state.forgot ? t(`${state.forgot} 刪掉了`, `Deleted on ${state.forgot}`) : ''
  return <dialog ref={dialog} className="rv-dialog usage-data" aria-labelledby="usage-data-title" onClose={onClose}
    onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    {reading ? <Privacy id="usage-data-title" state={state} onBack={() => setReading(false)} /> : <div className="rv-dialog-body">
      <header><h3 id="usage-data-title" tabIndex={-1}>{t('使用資料', 'Usage data')}</h3></header>
      <div className="usage-data-rows">
        <UsageSwitch icon="chart" note={state.here ? done : t('這個地區不收', 'Not collected here')} on={state.on} disabled={busy || !state.here} onChange={(on) => void act(chooseUsageData(csrf, on), on ? t('從現在開始記', 'Noted from now on') : t('關掉了，沒送的已經丟掉', 'Off; what was not sent is gone'))} />
        <div className="usage-data-row"><Icon name="trash" /><span>{t('送過的資料', 'What was sent')}{deletion && <small role="status">{deletion}</small>}</span>
          <button type="button" className="button secondary" disabled={busy || !state.can_forget} onClick={() => void act(forgetUsageData(csrf), '')}>{t('刪除', 'Delete')}</button></div>
      </div>
      {problem && <p className="form-error" role="alert">{problem}</p>}
      <div className="rv-row rv-dialog-actions">
        <More onClick={() => setReading(true)} />
        <button type="button" className="button primary" onClick={onClose}>{t('好', 'Done')}</button>
      </div>
    </div>}
  </dialog>
}
