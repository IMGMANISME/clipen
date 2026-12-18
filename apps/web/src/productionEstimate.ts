import { t } from './i18n'
import type { QuotaWindow } from './api'

/**
 * A rough idea, before starting, of how long the AI works and how much of the plan it uses.
 *
 * From real runs: a 58 s film took 25 minutes and read 8.8M tokens (a 5-hour window went 52% → 20%);
 * a 222 s film took 41 minutes and read 15.2M. Every film this Mac makes refines the quota figure.
 */
const MINUTES = (seconds: number) => 18 + 0.12 * seconds
const MILLION_TOKENS = (seconds: number) => 5 + 0.05 * seconds
// Percent of a five-hour window per million tokens read, as measured above; plans differ, so it is only a start.
const PERCENT_PER_MILLION = 32 / 8.81
const HISTORY = 'clipen:quota-history'

type Spent = { provider: string; kind: QuotaWindow['kind']; film_seconds: number; percent: number }

function history(provider: string, kind: QuotaWindow['kind']): Spent[] {
  try {
    const rows = JSON.parse(localStorage.getItem(HISTORY) ?? '[]') as Spent[]
    return rows.filter((row) => row.provider === provider && row.kind === kind && row.film_seconds > 0 && row.percent > 0)
  } catch { return [] }
}

/** Remember what a finished film actually used, so the next estimate starts from this plan's own numbers. */
export function rememberSpent(entry: Spent) {
  try {
    const rows = JSON.parse(localStorage.getItem(HISTORY) ?? '[]') as Spent[]
    localStorage.setItem(HISTORY, JSON.stringify([...rows, entry].slice(-12)))
  } catch { /* Estimates keep using the measured start. */ }
}

type Estimate = { minutes: [number, number]; percent: [number, number] | null; learned: boolean }

export function estimate(length: [number, number], provider: string, window?: QuotaWindow): Estimate {
  const [low, high] = length
  const minutes: [number, number] = [Math.round(MINUTES(low) * 0.8 / 5) * 5, Math.round(MINUTES(high) * 1.5 / 5) * 5]
  if (!window) return { minutes, percent: null, learned: false }
  const own = history(provider, window.kind)
  // Per second of film, the middle of what this plan has used before; otherwise the measured start, for Codex.
  const perSecond = own.length
    ? own.map((row) => row.percent / row.film_seconds).sort((a, b) => a - b)[Math.floor(own.length / 2)]
    : provider === 'codex' && window.kind === 'five_hour' ? PERCENT_PER_MILLION * MILLION_TOKENS(60) / 60 : null
  if (perSecond === null) return { minutes, percent: null, learned: false }
  const scale = (seconds: number) => own.length ? perSecond * seconds : PERCENT_PER_MILLION * MILLION_TOKENS(seconds)
  const percent: [number, number] = [Math.max(1, Math.round(scale(low) * 0.75)), Math.min(100, Math.round(scale(high) * 1.4))]
  return { minutes, percent, learned: own.length > 0 }
}

export function minutesText([low, high]: [number, number]): string {
  return t(`約 ${low}–${high} 分鐘`, `about ${low}–${high} minutes`)
}

// A change round on a finished film: far less than a first cut, but it still reads the film again.
// Until this Mac has seen a few, a wide measured-free start for Codex's five-hour window.
const REVISIONS = 'clipen:revision-quota'
type RevisionSpent = { provider: string; kind: QuotaWindow['kind']; percent: number }

/** Remember what a change round used, so the next one is estimated from this plan's own numbers. */
export function rememberRevision(entry: RevisionSpent) {
  if (!(entry.percent > 0)) return
  try {
    const rows = JSON.parse(localStorage.getItem(REVISIONS) ?? '[]') as RevisionSpent[]
    localStorage.setItem(REVISIONS, JSON.stringify([...rows, entry].slice(-12)))
  } catch { /* Estimates keep using the start. */ }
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

/** Roughly how much of the window one change round uses, or null where nothing can be said. */
export function revisionEstimate(provider: string, window?: QuotaWindow): [number, number] | null {
  if (!window) return null
  let own: RevisionSpent[] = []
  try { own = (JSON.parse(localStorage.getItem(REVISIONS) ?? '[]') as RevisionSpent[]).filter((row) => row.provider === provider && row.kind === window.kind && row.percent > 0) } catch { /* Start figure. */ }
  if (own.length) {
    const sorted = own.map((row) => row.percent).sort((a, b) => a - b)
    return [Math.max(1, Math.round(sorted[0] * 0.75)), Math.min(100, Math.round(sorted[sorted.length - 1] * 1.4))]
  }
  return provider === 'codex' && window.kind === 'five_hour' ? [3, 15] : null
}
