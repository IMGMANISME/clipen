import { t } from './i18n'
import { useEffect, useId, useState } from 'react'
import { getPowerStatus, setScreenAwake } from './api'
import type { PowerStatus, ScreenAwake } from './api'

/** Before AI work: warns on battery (closing the lid then sleeps the Mac and pauses production), and
 * lets the person choose when the screen stays on while Clipen works. `compact` is the same choice
 * alone, for the status line while the AI works: the choice can change at any time and takes effect
 * at once. */
export function PowerNotice({ csrf, compact = false }: { csrf: string; compact?: boolean }) {
  const id = useId()
  const [power, setPower] = useState<PowerStatus | null>(null)
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let disposed = false
    const load = () => void getPowerStatus().then((value) => { if (!disposed) setPower(value) }).catch(() => {})
    load()
    const timer = window.setInterval(load, 60000)
    window.addEventListener('focus', load)
    return () => { disposed = true; window.clearInterval(timer); window.removeEventListener('focus', load) }
  }, [])
  // Not a Mac, or the power source cannot be told: nothing to warn about or keep on.
  if (!power || power.on_battery === null) return null
  const choose = (value: ScreenAwake) => {
    const previous = power.screen_awake
    setSaving(true)
    setFailed(false)
    setPower({ ...power, screen_awake: value })
    void setScreenAwake(csrf, value)
      .catch(() => { setFailed(true); setPower((current) => current && { ...current, screen_awake: previous }) })
      .finally(() => setSaving(false))
  }
  const options = <>
    <option value="plugged_in">{t(`${compact ? '螢幕：' : ''}接著電源時保持亮著`, `${compact ? 'Screen: ' : ''}Keep on while plugged in`)}</option>
    <option value="always">{t(`${compact ? '螢幕：' : ''}一律保持亮著（較耗電）`, `${compact ? 'Screen: ' : ''}Always keep on (uses more battery)`)}</option>
    <option value="system">{t(`${compact ? '螢幕：' : ''}照系統設定`, `${compact ? 'Screen: ' : ''}Follow system settings`)}</option>
  </>
  if (compact) return <select className="production-screen" aria-label={t('製作期間的螢幕', 'Screen during production')} value={power.screen_awake} disabled={saving}
    aria-invalid={failed || undefined} title={failed ? t('無法儲存這個設定，請再試一次。', 'Could not save this setting. Try again.') : undefined}
    onChange={(event) => choose(event.target.value as ScreenAwake)}>{options}</select>
  return <>
    {power.on_battery && <p className="power-notice" role="note">
      <strong>{t(`Mac 目前使用電池${power.percent !== null ? `（${power.percent}%）` : ''}。`, `Your Mac is on battery${power.percent !== null ? ` (${power.percent}%)` : ''}.`)}</strong>
      {t('製作期間闔上螢幕會讓 Mac 睡著，製作也會跟著暫停；建議先接上電源，或保持螢幕打開。', ' Closing the lid while a film is made puts the Mac to sleep and pauses the work. Plug in, or keep the lid open.')}
    </p>}
    <label htmlFor={`${id}-screen`}>{t('製作期間的螢幕', 'Screen during production')}</label>
    <select id={`${id}-screen`} value={power.screen_awake} disabled={saving} onChange={(event) => choose(event.target.value as ScreenAwake)}>{options}</select>
    <p className="production-hint">{t('保持亮著時，製作期間不會進入睡眠或螢幕保護程式；製作途中也可以從頁面上方的進度狀態列改。', 'When kept on, the screen does not sleep or start the screen saver during production. You can change this from the progress bar at the top while the AI works.')}</p>
    {failed && <p className="production-hint is-error" role="alert">{t('無法儲存這個設定，請再試一次。', 'Could not save this setting. Try again.')}</p>}
  </>
}
