import type { AutoResumePlan } from './api'
import { english, intl } from './i18n'

/** What the usage banner counts down to: the reset the AI's account named, or the next look at the usage. */
export type Countdown = {
  /** reset: the account said when; check: nobody knows, so Clipen looks again then; due: the moment has come. */
  mode: 'reset' | 'check' | 'due'
  seconds: number
  /** How far along the wait is, 0 to 1, for the ring. */
  fraction: number
  /** 4:05:09 or 05:09. */
  clock: string
  /** The moment counted down to, in milliseconds. */
  target: number
}

/** 3:31:08; under an hour 05:09, or 0:05:09 where it stands among times of day and would be taken for one. */
export function clockText(seconds: number, whole = false): string {
  const total = Math.max(0, Math.ceil(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = String(total % 60).padStart(2, '0')
  return hours > 0 || whole ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${String(minutes).padStart(2, '0')}:${rest}`
}

const DAY = 86400
/** A moment further off than a day is told by its date; one within it is counted down to. */
export const isFar = (seconds: number, now = Date.now()) => seconds - now / 1000 > DAY

/** The moment itself, on this computer's clock: 01:38 within a day, 1/4 14:30 (Jan 4 14:30) after that. */
export function moment(seconds: number, now = Date.now()): string {
  const at = new Date(seconds * 1000), time = at.toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
  if (!isFar(seconds, now)) return time
  return `${english ? at.toLocaleDateString(intl, { month: 'short', day: 'numeric' }) : `${at.getMonth() + 1}/${at.getDate()}`} ${time}`
}

export function countdown(plan: AutoResumePlan, now: number): Countdown | null {
  const target = plan.exact ? plan.resets_at : plan.next_check_at
  if (!target) return null
  const seconds = target - now / 1000
  const span = Math.max(1, target - plan.counting_from)
  const fraction = Math.min(1, Math.max(0, (now / 1000 - plan.counting_from) / span))
  return { mode: seconds <= 0 ? 'due' : plan.exact ? 'reset' : 'check', seconds: Math.max(0, seconds), fraction, clock: clockText(seconds), target: target * 1000 }
}
