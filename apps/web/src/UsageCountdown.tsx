import { useEffect, useState } from 'react'
import type { AutoResumePlan } from './api'
import { intl, t } from './i18n'
import { countdown } from './usageCountdown'

const RADIUS = 7
const CIRCUMFERENCE = 2 * Math.PI * RADIUS

function timeOfDay(ms: number): string {
  return new Date(ms).toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
}

/** One line in the usage banner: a ring that fills as the wait passes and a clock whose digits roll over. */
export function UsageCountdown({ plan, providerName }: { plan: AutoResumePlan; providerName: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const value = countdown(plan, now)
  if (!value) return <span className="usage-countdown">{plan.enabled
    ? t('不知道額度何時重置，會定期檢查，恢復就自動繼續', 'The reset time is unknown; Clipen checks now and then and continues when usage is back')
    : t('不知道額度何時重置，自動繼續已關閉', 'The reset time is unknown; continuing by itself is off')}</span>
  const at = timeOfDay(value.target)
  const label = value.mode === 'due'
    ? plan.enabled ? t('正在檢查額度，恢復就接著做…', 'Checking usage; continuing once it is back…')
      : plan.exact ? t('額度應該已重置，可以繼續這份草稿', 'Usage should be back; you can continue this draft') : t('可以再試一次繼續這份草稿', 'You can try continuing this draft again')
    : value.mode === 'reset'
      ? plan.enabled ? t('後額度重置，恢復後自動繼續', 'until usage resets, then it continues by itself') : t('後額度重置', 'until usage resets')
      : plan.enabled ? t('後再檢查額度，恢復就自動繼續', 'until the next usage check; it continues once usage is back') : t('後再檢查額度', 'until the next usage check')
  const tip = value.mode === 'reset' ? t(`${providerName} 帳號回報 ${at} 重置`, `${providerName} says usage resets at ${at}`)
    : value.mode === 'check' ? t(`${providerName} 沒有回報重置時間，${at} 會再檢查一次`, `${providerName} did not say when usage resets; Clipen checks again at ${at}`) : undefined
  return <span className={`usage-countdown is-${value.mode}`} data-tip={tip}>
    <svg className="usage-ring" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
      <circle className="usage-ring-track" cx="10" cy="10" r={RADIUS} />
      <circle className="usage-ring-fill" cx="10" cy="10" r={RADIUS} transform="rotate(-90 10 10)"
        strokeDasharray={CIRCUMFERENCE} strokeDashoffset={CIRCUMFERENCE * (1 - value.fraction)} />
    </svg>
    {value.mode !== 'due' && <span className="usage-clock" aria-hidden="true">
      {[...value.clock].map((char, index) => <span key={`${index}-${char}`} className={char === ':' ? 'usage-colon' : 'usage-digit'}>{char}</span>)}
    </span>}
    <span className="usage-countdown-label">{label}</span>
    {value.mode !== 'due' && <span className="sr-only">{value.mode === 'reset' ? t(`${at} 重置`, `resets at ${at}`) : t(`${at} 再檢查`, `next check at ${at}`)}</span>}
  </span>
}
