import { t, useLocale } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { getPowerStatus, setScreenAwake } from './api'
import { StudioIcon } from './StudioIcon'
import type { PowerStatus, ScreenAwake } from './api'

type PowerOption = { value: ScreenAwake; label: string }

/** Before AI work: warns on battery (closing the lid then sleeps the Mac and pauses production), and
 * lets the person choose when the screen stays on while Clipen works. `compact` is the same choice
 * alone, for the status line while the AI works: the choice can change at any time and takes effect
 * at once. */
export function PowerNotice({ csrf, compact = false }: { csrf: string; compact?: boolean }) {
  const id = useId()
  const [power, setPower] = useState<PowerStatus | null>(null)
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(0)
  const wrapRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    const load = () => void getPowerStatus().then((value) => { if (!disposed) setPower(value) }).catch(() => {})
    load()
    const timer = window.setInterval(load, 60000)
    window.addEventListener('focus', load)
    return () => { disposed = true; window.clearInterval(timer); window.removeEventListener('focus', load) }
  }, [lang])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) setOpen(false)
    }
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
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
  }, [open])

  const options: PowerOption[] = [
    { value: 'plugged_in', label: t('接著電源時保持亮著', 'Keep on while plugged in') },
    { value: 'always', label: t('一律保持亮著（較耗電）', 'Always keep on (uses more battery)') },
    { value: 'system', label: t('照系統設定', 'Follow system settings') },
  ]

  // Not a Mac, or the power source cannot be told: nothing to warn about or keep on.
  if (!power || power.on_battery === null) return null

  const currentIndex = Math.max(0, options.findIndex((opt) => opt.value === power.screen_awake))
  const currentOption = options[currentIndex] ?? options[0]

  const choose = (value: ScreenAwake) => {
    setOpen(false)
    if (value === power.screen_awake) return
    const previous = power.screen_awake
    setSaving(true)
    setFailed(false)
    setPower({ ...power, screen_awake: value })
    void setScreenAwake(csrf, value)
      .catch(() => { setFailed(true); setPower((current) => current && { ...current, screen_awake: previous }) })
      .finally(() => setSaving(false))
  }

  const openMenu = (preferred?: number) => {
    if (saving) return
    setActiveIndex(preferred ?? currentIndex)
    setOpen(true)
  }

  const onTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (saving) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (!open) openMenu((currentIndex + 1) % options.length)
      else setActiveIndex((prev) => (prev + 1) % options.length)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) openMenu((currentIndex - 1 + options.length) % options.length)
      else setActiveIndex((prev) => (prev - 1 + options.length) % options.length)
    } else if (event.key === 'Home' && open) {
      event.preventDefault()
      setActiveIndex(0)
    } else if (event.key === 'End' && open) {
      event.preventDefault()
      setActiveIndex(options.length - 1)
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!open) openMenu()
      else {
        choose(options[activeIndex]?.value ?? currentOption.value)
        triggerRef.current?.focus()
      }
    } else if (event.key === 'Tab' && open) {
      setOpen(false)
    }
  }

  const menuControl = (
    <div ref={wrapRef} className={`provider-model-select power-select${compact ? ' is-compact' : ''}${open ? ' is-open' : ''}`}>
      <button
        ref={triggerRef}
        id={`${id}-screen`}
        type="button"
        role="combobox"
        className="provider-model-trigger"
        disabled={saving}
        aria-label={compact ? t(`製作期間的螢幕：${currentOption.label}`, `Screen during production: ${currentOption.label}`) : t('製作期間的螢幕', 'Screen during production')}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={`${id}-listbox`}
        aria-invalid={failed || undefined}
        data-tip={failed ? t('無法儲存這個設定，請再試一次。', 'Could not save this setting. Try again.') : compact && !open ? t(`製作期間的螢幕：${currentOption.label}`, `Screen during production: ${currentOption.label}`) : undefined}
        onClick={() => (open ? setOpen(false) : openMenu())}
        onKeyDown={onTriggerKeyDown}
      >
        {compact ? <StudioIcon name="screen" size={16} /> : <span className="provider-model-value">{currentOption.label}</span>}
        <span className="provider-model-caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div id={`${id}-listbox`} role="listbox" aria-label={t('製作期間的螢幕', 'Screen during production')} className="provider-model-menu">
          {options.map((opt, idx) => {
            const selected = opt.value === power.screen_awake
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                tabIndex={-1}
                aria-selected={selected}
                className={`provider-model-option${selected ? ' is-selected' : ''}${idx === activeIndex ? ' is-active' : ''}`}
                onMouseEnter={() => setActiveIndex(idx)}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => { choose(opt.value); triggerRef.current?.focus() }}
              >
                <span className="provider-model-option-label">{opt.label}</span>
                {selected && <span className="provider-model-check" aria-hidden="true">✓</span>}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )

  if (compact) return menuControl
  return <>
    {power.on_battery && <p className="power-notice" role="note">
      <strong>{t(`使用電池（${power.percent !== null ? `${power.percent}%` : ''}）`, `On battery${power.percent !== null ? ` (${power.percent}%)` : ''}`)}</strong>
      {t('：闔上螢幕會暫停製作，建議接上電源。', ': closing the lid pauses production; plug in if you can.')}
    </p>}
    <label htmlFor={`${id}-screen`}>{t('製作期間的螢幕', 'Screen during production')}</label>
    {menuControl}
    <p className="production-hint">{t('保持亮著可避免睡眠中斷，製作中也可隨時切換。', 'Prevents sleep during production; changeable anytime while running.')}</p>
    {failed && <p className="production-hint is-error" role="alert">{t('無法儲存這個設定，請再試一次。', 'Could not save this setting. Try again.')}</p>}
  </>
}
