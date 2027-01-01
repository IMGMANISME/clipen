import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import { AIMark } from './AIMark'
import { AnimatedNumber } from './AnimatedNumber'
import { ApiError, chooseProviderEffort, chooseProviderModel, getModelSelectionStatus, getProviderAccount, getProviderChoice, switchProvider } from './api'
import type { ProviderAccount, ProviderChoice, ProviderState, QuotaWindow } from './api'
import { desktop } from './desktop'
import { effortName, longText } from './effort'
import { english, t, useLocale } from './i18n'
import { listKeys, Pop } from './Pop'
import { thinksLong } from './productionEstimate'
import { StudioIcon } from './StudioIcon'
import { AIContext, effortOf, modelInUse, modelsOf, modelText, useAI } from './useAI'
import type { AI } from './useAI'
import { ResetClock, resetText, useSecond } from './UsageCountdown'
import { moment } from './usageClock'
import { firstToRunOut, isOver, isUsedUp, useAtReset } from './useQuota'
import './ai.css'

const AIS = [
  { id: 'claude', name: 'Claude', app: 'Claude Code' },
  { id: 'codex', name: 'Codex', app: 'Codex' },
  { id: 'antigravity', name: 'Antigravity', app: 'Antigravity' },
]
/** An AI's models and quota, of the one in use or of another. */
type Known = Omit<ProviderAccount, 'provider'>
const TOLD = 'clipen:model-replaced'

/** Reads the AI that is used every minute and changes what is chosen of it; nothing here calls a model. */
export function AIProvider({ id, name, next, state, why, csrf, onSwitched, onLook, children }: {
  id: string; name: string; next: string; state: ProviderState; why: string; csrf: string; onSwitched: () => Promise<void>; onLook: () => Promise<void>; children: ReactNode
}) {
  const ready = state === 'ready'
  const [account, setAccount] = useState<ProviderAccount | null>(null)
  const [locked, setLocked] = useState<boolean | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const asked = useRef(0)
  const lang = useLocale()

  const usedUp = useRef(false)
  const load = useCallback(async (again = false) => {
    const turn = ++asked.current
    try {
      for (let tries = 0; tries < 12; tries += 1) {
        const value = await getProviderAccount(again && !tries)
        if (turn !== asked.current) return
        usedUp.current = isUsedUp(value.quota)
        setAccount(value)
        if (!value.refreshing) return
        // What was seen last is told at once; the new reading is there in a moment.
        await new Promise((resolve) => window.setTimeout(resolve, 1500))
        if (turn !== asked.current) return
      }
    } catch { /* The last reading stays until the next. */ }
  }, [])
  useEffect(() => {
    if (!ready) return
    const first = window.setTimeout(load, 0), timer = window.setInterval(load, 60_000)
    // With nothing left, they may come back from signing in to another account.
    const back = () => void load(usedUp.current)
    window.addEventListener('focus', back)
    return () => { asked.current += 1; window.clearTimeout(first); window.clearInterval(timer); window.removeEventListener('focus', back) }
  }, [ready, load, lang])

  useAtReset(account?.quota, load)

  const watch = useCallback(() => {
    let over = false
    const see = () => { getModelSelectionStatus().then((status) => { if (!over) setLocked(status.locked) }, () => { if (!over) setLocked(null) }) }
    see()
    const timer = window.setInterval(see, 1000)
    return () => { over = true; window.clearInterval(timer) }
  }, [])

  const save = useCallback(async (work: () => Promise<unknown>, shown: (before: ProviderAccount) => ProviderAccount) => {
    setSaving(true); setError('')
    try {
      await work()
      asked.current += 1
      setAccount((before) => before && shown(before))
      await load()
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'model_selection_locked') setLocked(true)
      else setError(caught instanceof Error ? caught.message : t('沒有存到，請再試一次。', 'That was not saved; try again.'))
    } finally { setSaving(false) }
  }, [load])
  const chooseModel = useCallback((model: string | null) => save(() => chooseProviderModel(csrf, model),
    (before) => ({ ...before, selected_model: model })), [save, csrf])
  const chooseEffort = useCallback((effort: string | null) => save(() => chooseProviderEffort(csrf, effort),
    (before) => before.effort_models && effort ? { ...before, selected_model: before.effort_models[effort], model: before.model && { ...before.model, effort } } : { ...before, selected_effort: effort }), [save, csrf])
  const change = useCallback(async (next: string, model: string | null, known: ProviderAccount | null) => {
    if (!await switchProvider(csrf, next, model)) return false
    desktop?.tookAI(next)
    asked.current += 1
    await onSwitched()
    // What the list already knew of it stands until its own reading is in.
    setAccount(known && { ...known, selected_model: model })
    setError('')
    void load()
    return true
  }, [csrf, onSwitched, load])

  const value = useMemo<AI>(() => ({ account: account?.provider.id === id ? account : null, id, name, next, state, why, ready, locked, saving, error, watch, chooseModel, chooseEffort, change, look: onLook }),
    [account, id, name, next, state, why, ready, locked, saving, error, watch, chooseModel, chooseEffort, change, onLook])
  return <AIContext.Provider value={value}>{children}<Replaced account={value.account} /></AIContext.Provider>
}

/** A model chosen by its full name in an earlier Clipen is not on the list: which one takes its place is said once. */
function Replaced({ account }: { account: ProviderAccount | null }) {
  const was = account?.replaced
  const [told, setTold] = useState(() => { try { return localStorage.getItem(TOLD) } catch { return null } })
  if (!was || told === was.from) return null
  return <div className="ai-replaced" role="status"><span>{t(`${was.from} 不在清單，改用 ${was.to}`, `${was.from} is not listed; using ${was.to}`)}</span>
    <button type="button" className="button secondary" onClick={() => { try { localStorage.setItem(TOLD, was.from) } catch { /* Said again next time. */ } setTold(was.from) }}>{t('好', 'OK')}</button></div>
}

const Tick = () => <StudioIcon name="check" size={16} />
const Caret = () => <span className="ai-caret" aria-hidden="true"><StudioIcon name="chevron" size={14} /></span>

/** Which model edits. With the desktop app the other AIs are at its left; looking at one changes nothing, picking a model of it does.
 * What is left of the plan (QuotaButton) opens the same list, under the figures of the one that is looked at. */
export function ModelButton({ disabled }: { disabled?: boolean }) {
  const ai = useAI()
  const text = modelText(ai.account) || ai.name
  return <Pop className="ai-chip ai-chip-model" width={desktop ? 288 : 240} panelClass="ai-models" disabled={disabled}
    label={t(`模型：${text}`, `Model: ${text}`)} tip={disabled ? t('剪完才能換', 'Change it when the AI finishes') : text}
    face={<><AIMark id={ai.id} /><span className="ai-chip-text">{text}</span><Caret /></>}>
    {(close) => <Models close={close} />}
  </Pop>
}

/** In the app, where a film stopped: another AI is a press away. Picking one spends nothing; what goes on with it is a button of its own. */
export function AnotherAI({ disabled }: { disabled?: boolean }) {
  if (!desktop) return null
  return <Pop end className="button secondary ai-another" width={(english ? 344 : 300) + 46} panelClass="ai-models" disabled={disabled} label={t('換 AI', 'Change AI')} face={<>{t('換 AI', 'Change AI')}<Caret /></>}>
    {(close) => <Models quota close={close} />}
  </Pop>
}

function Models({ close, quota }: { close: () => void; quota?: boolean }) {
  const ai = useAI()
  const [shownId, setShownId] = useState(ai.id)
  const [choices, setChoices] = useState<Record<string, ProviderChoice | 'failed' | undefined>>({})
  const [switching, setSwitching] = useState(false)
  const { watch, look } = ai
  useEffect(() => watch(), [watch])

  const check = useCallback(async (id: string) => {
    if (id === ai.id && ai.ready) return
    try {
      const choice = await getProviderChoice(id)
      setChoices((all) => ({ ...all, [id]: choice }))
      if (id === ai.id && choice.provider.state === 'ready') void look()
    } catch { setChoices((all) => ({ ...all, [id]: all[id] ?? 'failed' })) }
  }, [ai.id, ai.ready, look])
  useEffect(() => {
    if (!desktop) return
    const all = () => AIS.forEach(({ id }) => void check(id))
    const first = window.setTimeout(all, 0)
    // Someone comes back from signing in or installing in another window.
    window.addEventListener('focus', all)
    return () => { window.clearTimeout(first); window.removeEventListener('focus', all) }
  }, [check])

  // What was seen last of another AI is there at once; where its figures are shown they are asked for again until the new ones are in.
  const looks = useRef<Record<string, number>>({})
  const waited = choices[shownId]
  useEffect(() => {
    if (!quota || !waited || waited === 'failed' || !waited.refreshing) return
    const turn = looks.current[shownId] = (looks.current[shownId] ?? 0) + 1
    const timer = window.setTimeout(() => {
      if (turn < 12) void check(shownId)
      else setChoices((all) => ({ ...all, [shownId]: { ...waited, refreshing: false } }))
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [quota, waited, shownId, check])

  const shownAI = AIS.find(({ id }) => id === shownId) ?? AIS[0]
  const live = shownId === ai.id && ai.ready
  const choice = choices[shownId]
  const shown = live ? ai.account : choice && choice !== 'failed' && choice.provider.state === 'ready' ? choice : null
  useAtReset(quota && !live ? shown?.quota : null, useCallback(() => check(shownId), [check, shownId]))
  const usable = (id: string) => id === ai.id && ai.ready || choices[id] === undefined || (choices[id] !== 'failed' && (choices[id] as ProviderChoice).provider.state === 'ready')
  const using = live ? modelInUse(ai.account)?.id : undefined
  const busy = switching || (live && (ai.saving || ai.locked !== false))

  async function pick(id: string) {
    if (busy) return
    if (live) {
      if (id !== ai.account?.selected_model) void ai.chooseModel(id)
      close()
      return
    }
    setSwitching(true)
    if (await ai.change(shownId, id, shown).catch(() => false)) { close(); return }
    // Clipen could not change by itself, such as while an AI edits: the window asks, and starts it again. On yes it
    // leaves this page; on no everything is as it was.
    const switched = await desktop?.changeAI(shownId, id).catch(() => false)
    if (!switched) setSwitching(false)
  }

  const list = <div className="ai-list" role="listbox" aria-label={t(`${shownAI.name} 的模型`, `${shownAI.name} models`)} onKeyDown={listKeys}>
    {shown ? modelsOf(shown).map((one) => <button key={one.id} type="button" role="option" aria-selected={one.id === using} aria-disabled={busy || undefined} onClick={() => void pick(one.id)}>
      <span>{one.name}</span>{one.id === using && <Tick />}</button>)
      : <NotReady ai={shownAI} choice={choice} onCheck={() => { setChoices((all) => ({ ...all, [shownId]: undefined })); void check(shownId) }} />}
    {live && ai.locked === true && <p role="status">{t('剪完才能換', 'Change it when the AI finishes')}</p>}
    {live && ai.error && <p role="alert">{ai.error}</p>}
    {shown && !modelsOf(shown).length && <p>{t('讀不到清單', 'The list could not be read')}</p>}
  </div>
  return <>
    {desktop && <div className="ai-rail" role="tablist" aria-orientation="vertical" aria-label="AI" onKeyDown={listKeys}>
      {AIS.map(({ id, name }) => <button key={id} type="button" role="tab" aria-selected={id === shownId} aria-label={name} data-tip={name}
        className={usable(id) ? '' : 'is-off'} onClick={() => setShownId(id)}><AIMark id={id} size={18} /></button>)}
    </div>}
    {quota ? <div className="ai-side"><Quota name={shownAI.name} account={shown} />{list}</div> : list}
  </>
}

/** One line on why an AI cannot be used, and the one thing to press. */
function NotReady({ ai, choice, onCheck }: { ai: (typeof AIS)[number]; choice: ProviderChoice | 'failed' | undefined; onCheck: () => void }) {
  if (choice === undefined) return <p role="status">{t('檢查中…', 'Checking…')}</p>
  const state = choice === 'failed' ? 'failed' : choice.provider.state
  const step = state === 'unavailable' ? 'install' : state === 'login_required' ? 'sign-in' : state === 'unsupported' ? 'update' : null
  const why = state === 'login_required' ? t('還沒登入', 'Not signed in') : state === 'unsupported' ? t('版本太舊', 'Too old')
    : state === 'unavailable' ? t('還沒安裝', 'Not installed') : state === 'confinement_failed' ? (choice as ProviderChoice).provider.message : t('查不到狀態', 'Could not be checked')
  return <div className="ai-not-ready">
    <span>{why}</span>
    {step && desktop ? <button type="button" className="button secondary" onClick={() => desktop?.getAI(step, ai.id)}>{step === 'install' ? t('安裝', 'Install') : step === 'update' ? t('更新', 'Update') : t('登入', 'Sign in')}</button> : null}
    <button type="button" className="button ghost icon-btn" aria-label={t('重新檢查', 'Check again')} data-tip={t('重新檢查', 'Check again')} onClick={onCheck}><StudioIcon name="refresh" size={16} /></button>
  </div>
}

/** How hard the model thinks from the next film on; which levels there are is what the AI itself says of its model. */
export function EffortButton({ disabled }: { disabled?: boolean }) {
  const ai = useAI()
  const efforts = ai.account?.efforts ?? []
  if (!efforts.length) return null
  const now = effortOf(ai.account)
  const text = now ? effortName(now) : t('預設', 'Default')
  return <Pop className="ai-chip" width={184} panelClass="ai-efforts" disabled={disabled} label={t(`推理強度：${text}`, `Reasoning: ${text}`)}
    tip={disabled ? t('剪完才能換', 'Change it when the AI finishes') : t('推理強度', 'Reasoning')} face={<><span className="ai-chip-text">{text}</span><Caret /></>}>
    {(close) => <Efforts efforts={efforts} now={now} close={close} />}
  </Pop>
}

function Efforts({ efforts, now, close }: { efforts: string[]; now: string | null; close: () => void }) {
  const ai = useAI()
  const { watch } = ai
  useEffect(() => watch(), [watch])
  const busy = ai.saving || ai.locked !== false
  return <div className="ai-list" role="listbox" aria-label={t('推理強度', 'Reasoning')} onKeyDown={listKeys}>
    {efforts.map((effort) => <button key={effort} type="button" role="option" aria-selected={effort === now} aria-disabled={busy || undefined}
      onClick={() => { if (!busy) { if (effort !== ai.account?.selected_effort) void ai.chooseEffort(effort); close() } }}>
      <span>{effortName(effort)}{thinksLong(effort) && effort === efforts[efforts.length - 1] && <small>{longText()}</small>}</span>{effort === now && <Tick />}</button>)}
    {ai.locked === true && <p role="status">{t('剪完才能換', 'Change it when the AI finishes')}</p>}
    {ai.error && <p role="alert">{ai.error}</p>}
  </div>
}

const left = (window: QuotaWindow) => Math.max(0, Math.round(100 - window.used_percent))
function ago(at: number): string {
  const minutes = Math.max(1, Math.round((Date.now() / 1000 - at) / 60))
  return minutes < 60 ? t(`${minutes} 分鐘前`, `${minutes} min ago`) : minutes < 1440 ? t(`${Math.round(minutes / 60)} 小時前`, `${Math.round(minutes / 60)} h ago`) : t(`${Math.round(minutes / 1440)} 天前`, `${Math.round(minutes / 1440)} days ago`)
}
/** A window that is neither of the two: by how long it is, where that is told. */
const lengthOf = (minutes: number | null) => !minutes ? t('額度', 'Usage')
  : minutes < 1440 ? t(`${Math.round(minutes / 60)} 小時`, `${Math.round(minutes / 60)} hours`) : t(`${Math.round(minutes / 1440)} 天`, `${Math.round(minutes / 1440)} days`)
const windowText = (window: QuotaWindow) => {
  const span = window.kind === 'five_hour' ? t('5 小時', '5 hours') : window.kind === 'weekly' ? t('每週', 'Weekly') : lengthOf(window.minutes)
  return window.model ? `${window.model.charAt(0).toUpperCase()}${window.model.slice(1)} ${span.toLowerCase()}` : span
}

/** Said where the plan is used up, with when there is more of it; null while there is some left. */
export function usedUpText(account: ReturnType<typeof useAI>['account']): string | null {
  const quota = account?.quota
  if (!isUsedUp(quota)) return null
  const full = quota!.windows.filter((one) => one.used_percent >= 100).reduce<number | null>((last, one) => Math.max(last ?? 0, one.resets_at ?? 0) || null, null) ?? quota!.resets_at ?? null
  return full ? t(`用完，${moment(full)} 重置`, `Used up, resets ${moment(full)}`) : t('用完了', 'Used up')
}

/** What there is to do first where no AI can be used: only somebody who is known not to be signed in is told to sign in. */
export const getAIText = (state: ProviderState | null) => state === 'login_required' ? t('登入 AI', 'Sign in to AI') : t('接上 AI', 'Connect an AI')

/** Before an AI is started that nobody is signed in to: how to, instead of a start that comes to nothing. */
export function SignInWindow({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { ready, state } = useAI()
  const title = getAIText(state)
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (open && !ready && !ref.current?.open) ref.current?.showModal()
    if ((!open || ready) && ref.current?.open) ref.current.close()
  }, [open, ready])
  return <dialog ref={ref} className="rv-dialog ai-sign-in" aria-label={title} onClose={onClose} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    {open && <div className="rv-dialog-body"><h3>{title}</h3><SignIn />
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={onClose}>{t('關閉', 'Close')}</button></div></div>}
  </dialog>
}

const isOld = (account: Known | null) => account?.quota?.source === 'earlier' && !account.refreshing

/** What is left of the plan and whose it is; pressed, the figures of any AI with its models under them. Where no AI can be used it is
 * the way to one instead. */
export function QuotaButton() {
  const ai = useAI()
  if (!ai.ready) return <Pop end className="ai-chip is-asking" width={320} panelClass="ai-sign-in" label={getAIText(ai.state)} face={<span className="ai-chip-text">{getAIText(ai.state)}</span>}>{() => <SignIn />}</Pop>
  const quota = ai.account?.quota ?? null
  const first = firstToRunOut(ai.account)
  const text = usedUpText(ai.account) ?? (first ? `${left(first)}%` : null)
  return <Pop end className={`ai-chip ai-quota${isUsedUp(quota) || (first && left(first) < 20) ? ' is-low' : ''}${isOld(ai.account) ? ' is-old' : ''}`} width={(english ? 344 : 300) + (desktop ? 46 : 0)} panelClass="ai-models"
    label={text ? t(`${ai.name} 剩餘額度 ${text}`, `${ai.name} usage left: ${text}`) : t(`${ai.name} 剩餘額度`, `${ai.name} usage left`)} tip={`${ai.name} ${first ? `${windowText(first)} ${left(first)}%` : t('剩餘額度', 'usage left')}`}
    face={<><AIMark id={ai.id} /><i className="ai-ring" style={{ '--left': `${isUsedUp(quota) ? 0 : first ? left(first) : 0}%` } as CSSProperties} aria-hidden="true" />{text && <span className="ai-chip-text">{text}</span>}</>}>
    {(close) => <Models quota close={close} />}
  </Pop>
}

/** The figures of one AI, the one in use or one that is only looked at. Without an account the line under it says why. */
function Quota({ name, account }: { name: string; account: Known | null }) {
  const quota = account?.quota
  return <div className="ai-left">
    <header><b>{t('剩餘額度', 'Usage left')}</b><span>{name}{quota?.plan && ` ${quota.plan.charAt(0).toUpperCase()}${quota.plan.slice(1)}`}{isOld(account) && quota?.observed_at && ` · ${ago(quota.observed_at)}`}{quota?.unsure && !isOld(account) && t(' · 可能不是最新', ' · may be older')}</span></header>
    {(quota?.windows ?? []).map((one) => <Left key={`${one.kind}${one.model ?? ''}`} window={one} />)}
    {account && !quota?.windows.length && <p role="status">{quota?.limited ? t('用完了', 'Used up') : account.refreshing ? t('讀取中', 'Reading') : quota?.source === 'last_run' ? t('可以用，讀不到剩多少', 'Available; how much is left could not be read') : t('讀不到', 'Could not be read')}</p>}
  </div>
}

/** What is left of one window. Its figure is of no use once it began anew: until the new one is read it says so. */
function Left({ window: one }: { window: QuotaWindow }) {
  const now = useSecond(), over = isOver(one, now), at = over ? null : one.resets_at
  return <div className={`ai-window${!over && left(one) < 20 ? ' is-low' : ''}`} data-tip={at ? resetText(at, now) : undefined}>
    <span>{windowText(one)}</span>{over ? <span className="ai-window-over">{t('讀取中', 'Reading')}</span>
      : <><meter min={0} max={100} low={20} high={50} optimum={100} value={left(one)} aria-label={`${windowText(one)} ${left(one)}%`} /><em><AnimatedNumber value={left(one)} />%</em>{at ? <ResetClock at={at} now={now} /> : <span />}</>}
  </div>
}

function SignIn() {
  const ai = useAI()
  const [choices, setChoices] = useState<Record<string, ProviderChoice | 'failed' | undefined>>({})
  const { look } = ai
  const check = useCallback(async (id: string) => {
    // Outside the app there is the one AI, whose state the page itself keeps.
    if (!desktop) return void look()
    try { const choice = await getProviderChoice(id); setChoices((all) => ({ ...all, [id]: choice })); if (choice.provider.state === 'ready' && id === ai.id) void look() }
    catch { setChoices((all) => ({ ...all, [id]: 'failed' })) }
  }, [ai.id, look])
  const shown = desktop ? AIS : AIS.filter(({ id }) => id === ai.id)
  useEffect(() => {
    const all = () => shown.forEach(({ id }) => void check(id))
    const first = window.setTimeout(all, 0)
    window.addEventListener('focus', all)
    return () => { window.clearTimeout(first); window.removeEventListener('focus', all) }
  }, [check]) // eslint-disable-line react-hooks/exhaustive-deps
  return <ul>{shown.map((one) => {
    const choice = desktop || !ai.state ? choices[one.id] : { provider: { id: ai.id, name: ai.name, state: ai.state, message: ai.why } } as ProviderChoice
    const ready = choice && choice !== 'failed' && choice.provider.state === 'ready'
    return <li key={one.id}><AIMark id={one.id} size={18} /><strong>{one.name}</strong>
      {ready ? <button type="button" className="button secondary" onClick={() => void ai.change(one.id, null, choice)}>{t('使用', 'Use')}</button>
        : <NotReady ai={one} choice={choice} onCheck={() => { setChoices((all) => ({ ...all, [one.id]: undefined })); void check(one.id) }} />}
      {!desktop && !ready && <p>{ai.next.split(/(https:\/\/[\w./-]*\w)/).map((part, n) => n % 2 ? <a key={n} href={part} target="_blank" rel="noreferrer">{part}</a> : part)}</p>}</li>
  })}</ul>
}

/** The model and the level as they stand, where they are only told: beside a button that starts an AI. */
export function AIText() {
  const { account } = useAI()
  const effort = effortOf(account)
  return <>{[modelText(account), effort && effortName(effort)].filter(Boolean).join(' · ')}</>
}
