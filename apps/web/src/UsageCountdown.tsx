import { useEffect, useState } from 'react'
import type { AutoResumePlan } from './api'
import { t } from './i18n'
import { StudioIcon } from './StudioIcon'
import { clockText, countdown, isFar, moment } from './usageClock'

const RADIUS = 7
const CIRCUMFERENCE = 2 * Math.PI * RADIUS

/** The time, told anew as each second begins, while whatever shows it is there. */
export function useSecond(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    let timer = 0
    const next = () => { timer = window.setTimeout(() => { setNow(Date.now()); next() }, 1000 - Date.now() % 1000) }
    next()
    return () => window.clearTimeout(timer)
  }, [])
  return now
}

/** A clock whose digits roll over as they change. Not read out: it would be read every second. */
function Digits({ text }: { text: string }) {
  return <span className="usage-clock" aria-hidden="true">
    {[...text].map((char, index) => <span key={`${text.length - index}-${char}`} className={char === ':' ? 'usage-colon' : 'usage-digit'}>{char}</span>)}
  </span>
}

/** When there is more of a plan again: counted down to within a day, by its date after that. The words are in the tip. */
export function ResetClock({ at, now }: { at: number; now: number }) {
  return <span className="usage-reset"><StudioIcon name="clock" size={13} />{isFar(at, now) ? <span aria-hidden="true">{moment(at, now)}</span> : <Digits text={clockText(at - now / 1000, true)} />}
    <span className="sr-only">{resetText(at, now)}</span></span>
}
export const resetText = (at: number, now?: number) => t(`${moment(at, now)} 重置`, `Resets ${moment(at, now)}`)

/** One line in the usage banner: a ring that fills as the wait passes and a clock whose digits roll over. */
export function UsageCountdown({ plan }: { plan: AutoResumePlan }) {
  const now = useSecond()
  const value = countdown(plan, now)
  if (!value) return <span className="usage-countdown">{plan.enabled
    ? t('額度恢復就自動繼續', 'Continues when quota is back')
    : t('額度用完了', 'Out of quota')}</span>
  const at = moment(value.target / 1000, now), far = isFar(value.target / 1000, now)
  const label = value.mode === 'due'
    ? plan.enabled ? t('檢查額度中…', 'Checking quota…')
      : plan.exact ? t('額度回來了', 'Quota is back') : t('可以再試', 'You can try again')
    : value.mode === 'reset' && far ? plan.enabled ? t('自動繼續', 'it continues') : t('額度重置', 'the quota resets')
    : value.mode === 'reset'
      ? plan.enabled ? t('後自動繼續', 'until it continues') : t('後額度重置', 'until the quota resets')
      : t('後再看一次', 'until the next look')
  return <span className={`usage-countdown is-${value.mode}`} data-tip={at}>
    <svg className="usage-ring" width="1.25rem" height="1.25rem" viewBox="0 0 20 20" aria-hidden="true">
      <circle className="usage-ring-track" cx="10" cy="10" r={RADIUS} />
      <circle className="usage-ring-fill" cx="10" cy="10" r={RADIUS} transform="rotate(-90 10 10)"
        strokeDasharray={CIRCUMFERENCE} strokeDashoffset={CIRCUMFERENCE * (1 - value.fraction)} />
    </svg>
    {value.mode !== 'due' && (far ? <span className="usage-clock" aria-hidden="true">{at}</span> : <Digits text={value.clock} />)}
    <span className="usage-countdown-label">{label}</span>
    {value.mode !== 'due' && <span className="sr-only">{value.mode === 'reset' ? t(`${at} 重置`, `resets at ${at}`) : t(`${at} 再檢查`, `next check at ${at}`)}</span>}
  </span>
}
