import type { AutoResumePlan } from './api'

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

export function clockText(seconds: number): string {
  const total = Math.max(0, Math.ceil(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = String(total % 60).padStart(2, '0')
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${String(minutes).padStart(2, '0')}:${rest}`
}

export function countdown(plan: AutoResumePlan, now: number): Countdown | null {
  const target = plan.exact ? plan.resets_at : plan.next_check_at
  if (!target) return null
  const seconds = target - now / 1000
  const span = Math.max(1, target - plan.counting_from)
  const fraction = Math.min(1, Math.max(0, (now / 1000 - plan.counting_from) / span))
  return { mode: seconds <= 0 ? 'due' : plan.exact ? 'reset' : 'check', seconds: Math.max(0, seconds), fraction, clock: clockText(seconds), target: target * 1000 }
}
