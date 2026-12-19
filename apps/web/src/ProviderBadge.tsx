import { english, intl, localized, t, useLocale } from './i18n'
import { AnimatedNumber } from './AnimatedNumber'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, ReactNode } from 'react'
import { HelpPopover } from './HelpPopover'
import { ApiError, chooseProviderModel, getModelSelectionStatus, getProviderAccount } from './api'
import type { ProviderAccount, QuotaWindow } from './api'

type Props = { label: string; ready: boolean; providerReady: boolean; providerName: string; csrf: string; footer?: ReactNode }

type ModelOption = { value: string; label: string; disabled?: boolean }

const EFFORTS: Record<string, string> = localized(() => english
  ? { minimal: 'minimal', low: 'low', medium: 'medium', high: 'high', xhigh: 'very high', max: 'max', ultra: 'ultra' }
  : { minimal: '最低', low: '低', medium: '中', high: '高', xhigh: '很高', max: '最高', ultra: '極高' })
const WINDOWS: Record<string, string> = localized(() => english
  ? { five_hour: '5-hour limit', weekly: 'Weekly limit', other: 'Usage' }
  : { five_hour: '5 小時額度', weekly: '每週額度', other: '額度' })

function resetLabel(seconds: number | null | undefined): string | null {
  if (!seconds) return null
  const date = new Date(seconds * 1000)
  const soon = date.getTime() - Date.now() < 24 * 3600 * 1000
  const text = soon ? date.toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString(intl, { month: 'numeric', day: 'numeric' })
  return t(`${text} 重置`, `resets ${text}`)
}

function remaining(window: QuotaWindow): number { return Math.max(0, 100 - window.used_percent) }

/** Which AI, which model and how much quota is left; nothing here calls a model. */
export function ProviderBadge({ label, ready, providerReady, providerName, csrf, footer }: Props) {
  const [account, setAccount] = useState<ProviderAccount | null>(null)
  const [open, setOpen] = useState(false)
  const [modelOpen, setModelOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const [locked, setLocked] = useState<boolean | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const badgeRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const modelSelectRef = useRef<HTMLDivElement>(null)
  const modelTriggerRef = useRef<HTMLButtonElement>(null)
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([])
  const lang = useLocale()
  const requestVersion = useRef(0)
  const invalidate = useCallback(() => { requestVersion.current++ }, [])
  const load = useCallback(async () => {
    const version = ++requestVersion.current
    try {
      const value = await getProviderAccount()
      if (version === requestVersion.current) setAccount(value)
    } catch {
      // Keep the last known account until the next refresh.
    }
  }, [])

  useEffect(() => {
    if (!providerReady) return
    const initial = window.setTimeout(load, 0)
    const timer = window.setInterval(load, 120000)
    window.addEventListener('focus', load)
    return () => {
      invalidate()
      window.clearTimeout(initial)
      window.clearInterval(timer)
      window.removeEventListener('focus', load)
    }
  }, [providerReady, load, invalidate, lang])

  useEffect(() => {
    if (!providerReady || !open) return
    let disposed = false
    const refreshLock = async () => {
      try {
        const status = await getModelSelectionStatus()
        if (!disposed) setLocked(status.locked)
      } catch {
        if (!disposed) setLocked(null)
      }
    }
    void refreshLock()
    const timer = window.setInterval(refreshLock, 1000)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [open, providerReady])

  // Close custom model dropdown and/or outer quota popover on outside click or Escape.
  useEffect(() => {
    if (!open) return
    function onPointerDown(event: PointerEvent) {
      const target = event.target as Node | null
      if (!target) return
      if ((target as Element).closest?.('.help-panel')) return
      if (badgeRef.current && !badgeRef.current.contains(target)) {
        setModelOpen(false)
        setOpen(false)
        return
      }
      if (modelOpen && modelSelectRef.current && !modelSelectRef.current.contains(target)) {
        setModelOpen(false)
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      if (modelOpen) {
        setModelOpen(false)
        modelTriggerRef.current?.focus()
      } else {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open, modelOpen])

  useEffect(() => {
    if (!modelOpen) return
    optionRefs.current[activeIndex]?.scrollIntoView({ block: 'nearest' })
  }, [modelOpen, activeIndex])

  const app = providerName === 'Claude' ? 'Claude Code' : providerName
  const selectedValue = account?.selected_model ?? ''
  const modelDisabled = saving || locked !== false || !csrf

  const modelOptions: ModelOption[] = (() => {
    if (!account) return []
    const items: ModelOption[] = [
      { value: '', label: t(`沿用 ${app} 設定`, `Use ${app} settings`) },
    ]
    if (account.selected_model && !account.models?.some(({ id }) => id === account.selected_model)) {
      items.push({ value: account.selected_model, label: account.selected_model, disabled: true })
    }
    for (const entry of account.models ?? []) {
      items.push({ value: entry.id, label: entry.name })
    }
    return items
  })()

  const currentOption = modelOptions.find((opt) => opt.value === selectedValue) ?? modelOptions[0]

  function findNextEnabled(start: number, delta: 1 | -1): number {
    const count = modelOptions.length
    if (count === 0) return 0
    for (let step = 0; step < count; step += 1) {
      const idx = (start + delta * step + count) % count
      if (!modelOptions[idx]?.disabled) return idx
    }
    return 0
  }

  function openModelMenu(preferredIndex?: number) {
    if (modelDisabled || modelOptions.length === 0) return
    const selectedIdx = modelOptions.findIndex((opt) => opt.value === selectedValue && !opt.disabled)
    const fallbackIdx = findNextEnabled(0, 1)
    setActiveIndex(preferredIndex ?? (selectedIdx >= 0 ? selectedIdx : fallbackIdx))
    setModelOpen(true)
  }

  async function chooseModel(value: string) {
    if (locked !== false || saving) return
    setModelOpen(false)
    if (value === selectedValue) {
      modelTriggerRef.current?.focus()
      return
    }
    setSaving(true)
    setSaveError('')
    try {
      await chooseProviderModel(csrf, value || null)
      invalidate()
      setAccount((previous) => previous && { ...previous, selected_model: value || null })
      await load()
    } catch (error) {
      if (error instanceof ApiError && error.code === 'model_selection_locked') {
        setLocked(true)
        return
      }
      setSaveError(error instanceof Error ? error.message : t('無法儲存模型選擇。', 'Could not save the model selection.'))
    } finally {
      setSaving(false)
      window.requestAnimationFrame(() => modelTriggerRef.current?.focus())
    }
  }

  function onModelTriggerKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>) {
    if (modelDisabled) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (!modelOpen) openModelMenu()
      else setActiveIndex((idx) => findNextEnabled(idx + 1, 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (!modelOpen) openModelMenu(findNextEnabled(modelOptions.length - 1, -1))
      else setActiveIndex((idx) => findNextEnabled(idx - 1, -1))
    } else if (event.key === 'Home' && modelOpen) {
      event.preventDefault()
      setActiveIndex(findNextEnabled(0, 1))
    } else if (event.key === 'End' && modelOpen) {
      event.preventDefault()
      setActiveIndex(findNextEnabled(modelOptions.length - 1, -1))
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!modelOpen) {
        openModelMenu()
      } else {
        const picked = modelOptions[activeIndex]
        if (picked && !picked.disabled) void chooseModel(picked.value)
      }
    } else if (event.key === 'Tab' && modelOpen) {
      setModelOpen(false)
    }
  }

  const model = account?.model
  const quota = account?.quota
  const primary = quota?.windows[0]
  const low = quota?.limited || (primary !== undefined && remaining(primary) < 20)
  const summary = ready ? (providerReady ? [providerName, model?.name].filter(Boolean).join(' · ') : t(`${providerName} 需要處理`, `${providerName} needs attention`)) : label
  // The pill shows only the percentage; which window it is and when it fills up again live in the tooltip.
  const reset = primary ? resetLabel(primary.resets_at) : null
  const pill = quota?.limited ? t('額度已用完', 'Limit reached') : primary ? `${Math.round(remaining(primary))}%` : null
  const pillTip = quota?.limited ? t('額度已用完', 'Limit reached')
    : primary ? `${WINDOWS[primary.kind]} · ${t(`剩 ${Math.round(remaining(primary))}%`, `${Math.round(remaining(primary))}% left`)}${reset ? ` · ${reset}` : ''}` : undefined

  // Everything that only explains stays behind the "?"; what needs a decision stays on the panel.
  const notes: string[] = []
  if (account?.provider.id === 'codex' && !account.models?.length) notes.push(t('暫時讀不到 Codex 模型清單。', 'The Codex model list is temporarily unavailable.'))
  if (quota?.source === 'last_run') notes.push(t('Claude Code 不提供剩餘百分比，這是最近一次製作時回報的狀態。', 'Claude Code does not report a percentage left; this is what it said during the last film.'))
  if (model && !model.unavailable && (model.source === 'codex_config' || model.source === 'claude_config' || model.source === 'antigravity_config')) notes.push(t(`沿用你在 ${app} 設定的模型與推理強度。`, `Uses the model and reasoning you set in ${app}.`))
  if (model && !model.unavailable && model.source === 'default') notes.push(t(`你沒有在 ${app} 設定模型，使用帳號的預設模型。`, `No model is set in ${app}, so your account's default is used.`))
  if (!model && providerName === 'Claude') notes.push(t('你沒有在 Claude Code 設定模型；第一次製作後會顯示實際使用的模型。', 'No model is set in Claude Code; the model actually used shows after the first film.'))

  if (!ready || !providerReady) {
    return <div className="connection-badge" aria-live="polite"><span aria-hidden="true" />{summary}</div>
  }
  return <div className={`provider-badge${open ? ' is-open' : ''}`} ref={badgeRef}>
    <button
      ref={triggerRef}
      type="button"
      className={`connection-badge provider-trigger is-ready ${low ? 'is-low' : ''}`}
      aria-expanded={open}
      aria-haspopup="dialog"
      data-tip={open ? undefined : pillTip}
      aria-label={t(`目前使用 ${summary}${pillTip ? `，${pillTip}` : ''}，查看模型與額度`, `Using ${summary}${pillTip ? `, ${pillTip}` : ''}. See model and usage`)}
      onClick={() => {
        if (open) {
          setModelOpen(false)
          setOpen(false)
        } else {
          setLocked(null)
          setOpen(true)
        }
      }}
    >
      <span aria-hidden="true" />{summary}{pill && <em className={`provider-quota-pill${quota?.limited ? ' is-limited' : ''}`}>{pill}</em>}
    </button>
    {open && <div className="provider-popover" role="dialog" aria-label={t('模型與額度', 'Model and usage')}>
      {account && (Boolean(account.models?.length) || account.selected_model) && <div className="provider-model-setting">
        <span id="provider-model-label" className="provider-model-label">{t('下次啟動的模型', 'Model for new AI runs')}</span>
        <div className={`provider-model-select${modelOpen ? ' is-open' : ''}`} ref={modelSelectRef}>
          <button
            ref={modelTriggerRef}
            id="provider-model"
            type="button"
            role="combobox"
            className="provider-model-trigger"
            disabled={modelDisabled}
            aria-labelledby="provider-model-label provider-model"
            aria-haspopup="listbox"
            aria-expanded={modelOpen}
            aria-controls="provider-model-listbox"
            aria-activedescendant={modelOpen ? `provider-model-opt-${activeIndex}` : undefined}
            onClick={() => (modelOpen ? setModelOpen(false) : openModelMenu())}
            onKeyDown={onModelTriggerKeyDown}
          >
            <span className="provider-model-value">{currentOption?.label ?? ''}</span>
            <span className="provider-model-caret" aria-hidden="true">▾</span>
          </button>
          {modelOpen && (
            <div id="provider-model-listbox" role="listbox" aria-labelledby="provider-model-label" className="provider-model-menu">
              {modelOptions.map((opt, idx) => {
                const isSelected = opt.value === selectedValue
                const isActive = idx === activeIndex
                return (
                  <button
                    key={opt.value || '__default__'}
                    ref={(el) => { optionRefs.current[idx] = el }}
                    id={`provider-model-opt-${idx}`}
                    type="button"
                    role="option"
                    tabIndex={-1}
                    disabled={opt.disabled}
                    aria-selected={isSelected}
                    aria-disabled={opt.disabled || undefined}
                    className={`provider-model-option${isSelected ? ' is-selected' : ''}${isActive ? ' is-active' : ''}`}
                    onMouseEnter={() => { if (!opt.disabled) setActiveIndex(idx) }}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => { if (!opt.disabled) void chooseModel(opt.value) }}
                  >
                    <span className="provider-model-option-label">{opt.label}</span>
                    {isSelected && <span className="provider-model-check" aria-hidden="true">✓</span>}
                  </button>
                )
              })}
            </div>
          )}
        </div>
        {locked === true && <p role="status">{t('AI 正在執行，完成後即可切換。', 'You can switch models when the AI finishes.')}</p>}
        {saving && <p role="status">{t('正在儲存…', 'Saving…')}</p>}
        {saveError && <p role="alert">{saveError}</p>}
      </div>}
      <dl>
        <div><dt>AI</dt><dd className="provider-ai-line"><span>{providerName}{quota?.plan ? t(`（${quota.plan.charAt(0).toUpperCase()}${quota.plan.slice(1)} 方案）`, ` (${quota.plan.charAt(0).toUpperCase()}${quota.plan.slice(1)} plan)`) : ''}</span>{notes.length > 0 && <HelpPopover label={t('模型與額度說明', 'About model and usage')}>{notes.map((note) => <p key={note}>{note}</p>)}</HelpPopover>}</dd></div>
        <div><dt>{t('模型', 'Model')}</dt><dd>{model ? <>{model.name}{model.effort ? t(`，推理強度${EFFORTS[model.effort] ?? model.effort}`, `, ${EFFORTS[model.effort] ?? model.effort} reasoning`) : ''}</> : t('第一次製作後顯示', 'Shown after the first film')}</dd></div>
        {quota?.source === 'live' && quota.windows.map((window) => {
          const when = resetLabel(window.resets_at)
          return <div key={window.kind} data-tip={when ?? undefined}>
            <dt>{WINDOWS[window.kind]}</dt>
            <dd><meter min={0} max={100} low={20} high={50} optimum={100} value={remaining(window)} aria-label={t(`${WINDOWS[window.kind]}剩 ${remaining(window)}%${when ? `，${when}` : ''}`, `${WINDOWS[window.kind]}: ${remaining(window)}% left${when ? `, ${when}` : ''}`)} />
              <span><AnimatedNumber value={remaining(window)} />%</span></dd>
          </div>
        })}
        {quota?.source === 'last_run' && <div data-tip={resetLabel(quota.resets_at) ?? undefined}><dt>{t('額度', 'Usage')}</dt><dd>{quota.limited ? t('已達上限', 'Limit reached') : quota.warning ? t('快用完了', 'Almost used up') : t('可以使用', 'Available')}</dd></div>}
        {!quota && <div><dt>{t('額度', 'Usage')}</dt><dd>{providerName === 'Claude' ? t('等下次製作時回報', 'Reported on the next film') : t('暫時讀不到', 'Not available right now')}</dd></div>}
      </dl>
      {model?.source === 'clipen' && model.unavailable && <p>{t('此模型已不在帳號清單中，請選擇其他模型。', 'This model is no longer listed for your account. Select another model.')}</p>}
      {model?.source !== 'clipen' && model?.unavailable && <p>{t(`你在 ${app} 設定的模型 ${model.unavailable} 目前不能用在這個帳號，改用預設模型${model.source === 'codex_config' ? '；推理強度沿用你的設定' : ''}。`,
        `The model you set in ${app}, ${model.unavailable}, is not available on this account, so the default model is used${model.source === 'codex_config' ? ' with your reasoning setting' : ''}.`)}</p>}
      {footer}
    </div>}
  </div>
}
