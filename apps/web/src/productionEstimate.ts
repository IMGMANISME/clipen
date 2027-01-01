import { t } from './i18n'
import type { FilmRound, ProviderAccount, QuotaWindow } from './api'

/** What the next round may take. rough: nothing like it was made on this computer yet, so the range is wide. */
export type Expected = { percent: [number, number] | null; seconds: [number, number] | null; rough: boolean; of: number }

const LAST = 5
/** The levels that take much longer and much more of the plan than the others. */
export const thinksLong = (effort: string | null | undefined) => ['xhigh', 'max', 'ultra'].includes(effort ?? '')
// Until this computer has made one: what the first new films took on one Mac with Codex, wide enough for others.
const START: Record<'film' | 'change', Expected> = {
  film: { percent: [3, 12], seconds: [150, 600], rough: true, of: 0 }, change: { percent: [1, 8], seconds: [60, 480], rough: true, of: 0 },
}

function range(values: number[]): [number, number] | null {
  if (!values.length) return null
  const [low, high] = [Math.min(...values), Math.max(...values)]
  // One film says little about the next: a quarter to either side of it.
  return values.length > 1 ? [low, high] : [low * 0.75, high * 1.25]
}

/** From the last rounds of the same kind with the same AI, model and effort; the share of the plan by the window it is told in. */
export function expected(rounds: FilmRound[] | undefined, account: ProviderAccount | null, change: boolean, window?: QuotaWindow): Expected | null {
  const provider = account?.provider?.id
  if (!provider) return null
  const model = account.selected_model ?? account.model?.id ?? null, effort = account.selected_effort ?? account.model?.effort ?? null
  const alike = (rounds ?? []).filter((one) => one.provider === provider && one.model === model && (one.effort ?? null) === effort)
  const own = alike.filter((one) => one.change === change).slice(0, LAST)
  const used = (list: FilmRound[]) => list.flatMap((one) => window && one.used[window.kind] !== undefined ? [one.used[window.kind]!] : [])
  const took = (list: FilmRound[]) => list.flatMap((one) => one.seconds.watch ? [one.seconds.watch] : [])
  if (own.length) return { percent: range(used(own)), seconds: range(took(own)), rough: false, of: own.length }
  // Thinking hardest takes many times as long, and nothing made here says how many.
  if (thinksLong(effort)) return { percent: null, seconds: null, rough: true, of: 0 }
  const start = START[change ? 'change' : 'film'], codex = provider === 'codex' && window?.kind === 'five_hour'
  const films = change ? alike.filter((one) => !one.change).slice(0, LAST) : []
  // A change looks at less than the film took from nothing, and makes less of it.
  const most = (values: number[]): [number, number] | null => values.length ? [Math.max(...values) * 0.15, Math.max(...values)] : null
  return { percent: most(used(films)) ?? (codex ? start.percent : null), seconds: most(took(films)) ?? start.seconds, rough: true, of: 0 }
}

export function percentText([low, high]: [number, number]): string {
  const [a, b] = [Math.round(low), Math.max(1, Math.round(high))]
  return a >= b ? `${b}%` : a < 1 ? t(`${b}% 以內`, `up to ${b}%`) : `${a}–${b}%`
}

export function minutesText([low, high]: [number, number]): string {
  const [a, b] = [Math.max(1, Math.round(low / 60)), Math.max(1, Math.round(high / 60))]
  return a >= b ? t(`約 ${b} 分鐘`, `about ${b} min`) : t(`約 ${a}–${b} 分鐘`, `about ${a}–${b} min`)
}

/** 「約 3–5 分鐘 · 額度 4–6%」 */
export function expectedText(next: Expected | null): string | null {
  if (!next) return null
  const facts = [next.seconds && minutesText(next.seconds), next.percent && t(`額度 ${percentText(next.percent)}`, `usage ${percentText(next.percent)}`)].filter(Boolean).join(' · ')
  return facts || null
}

/**
 * A round limited to part of the film: it still reads the film and checks its work, about two fifths of a round,
 * and the rest scales with how much of the film it may change.
 */
export function scopedEstimate(round: [number, number], filmFrames: number, scopeFrames: number): [number, number] {
  const share = filmFrames > 0 ? Math.min(1, Math.max(0, scopeFrames / filmFrames)) : 1
  const part = .4 + .6 * share
  const low = Math.max(1, Math.round(round[0] * part))
  return [low, Math.max(low, Math.round(round[1] * part))]
}
