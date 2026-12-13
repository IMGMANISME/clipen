import { t } from './i18n'
import { useEffect, useState } from 'react'
import { getPowerStatus, setKeepScreenOn } from './api'
import type { PowerStatus } from './api'

/** Before AI work: warns on battery (closing the lid then sleeps the Mac and pauses production), and
 * lets the person choose whether the screen stays on while Clipen works plugged in. */
export function PowerNotice({ csrf }: { csrf: string }) {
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
  const choose = (value: boolean) => {
    setSaving(true)
    setFailed(false)
    setPower({ ...power, keep_screen_on: value })
    void setKeepScreenOn(csrf, value)
      .catch(() => { setFailed(true); setPower((current) => current && { ...current, keep_screen_on: !value }) })
      .finally(() => setSaving(false))
  }
  return <>
    {power.on_battery && <p className="power-notice" role="note">
      <strong>{t(`Mac 目前使用電池${power.percent !== null ? `（${power.percent}%）` : ''}。`, `Your Mac is on battery${power.percent !== null ? ` (${power.percent}%)` : ''}.`)}</strong>
      {t('製作期間闔上螢幕會讓 Mac 睡著，製作也會跟著暫停；建議先接上電源，或保持螢幕打開。', ' Closing the lid while a film is made puts the Mac to sleep and pauses the work. Plug in, or keep the lid open.')}
    </p>}
    <label className="consent-check"><input type="checkbox" checked={power.keep_screen_on} disabled={saving} onChange={(event) => choose(event.target.checked)} />
      <span>{t('接著電源時，製作期間讓螢幕保持亮著，不進入睡眠或螢幕保護程式。用電池時照系統設定。', 'While plugged in, keep the screen on during production, with no sleep or screen saver. On battery, your system settings apply.')}</span></label>
    {failed && <p className="production-hint is-error" role="alert">{t('無法儲存這個設定，請再試一次。', 'Could not save this setting. Try again.')}</p>}
  </>
}
