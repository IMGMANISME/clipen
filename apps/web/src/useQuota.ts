import { useEffect } from 'react'
import { english, localized, t } from './i18n'
import type { AISpent, ProviderAccount, QuotaWindow, RoundSpent } from './api'

/** The limits a plan has, as they are called on the page. */
const WINDOWS: Record<string, string> = localized(() => english
  ? { five_hour: '5-hour limit', weekly: 'Weekly limit', other: 'Usage' }
  : { five_hour: '5 小時額度', weekly: '每週額度', other: '額度' })
/** A model's own limit says whose it is: "Fable 每週". */
export function windowName(window: QuotaWindow): string { return window.model ? `${window.model.charAt(0).toUpperCase()}${window.model.slice(1)} ${WINDOWS[window.kind]}` : WINDOWS[window.kind] }
export function shortName(window: QuotaWindow): string { return window.model ? `${window.model.charAt(0).toUpperCase()}${window.model.slice(1)}` : window.kind === 'weekly' ? t('每週', 'week') : window.kind === 'five_hour' ? t('5 小時', '5 h') : '' }

type Quota = NonNullable<ProviderAccount['quota']>

/** The window people watch: the shortest one with a live percentage. */
export function mainWindow(quota: Quota | null): QuotaWindow | undefined {
  if (quota?.source !== 'live' || !quota.windows[0]) return undefined
  let one = read.get(quota)
  if (!one) read.set(quota, one = { ...quota.windows[0], ...(quota.observed_at ? { seen: quota.observed_at } : {}) })
  return one
}
const read = new WeakMap<Quota, QuotaWindow>()

/** This one began anew since it was read: what it says is of the one before. */
export const isOver = (window: QuotaWindow, now = Date.now()) => window.resets_at !== null && window.resets_at * 1000 <= now

/** There is nothing left, and what ran out has not begun anew since. */
export function isUsedUp(quota: Quota | null | undefined): boolean {
  const full = quota?.windows.filter((one) => one.used_percent >= 100) ?? []
  return Boolean(quota?.limited) && !(full.length && full.every((one) => isOver(one)))
}

/** The figures are asked for again as soon as one of their windows began anew. */
export function useAtReset(quota: Quota | null | undefined, again: () => unknown) {
  const next = Math.min(...(quota?.windows ?? []).filter((one) => one.resets_at && !isOver(one)).map((one) => one.resets_at!))
  useEffect(() => {
    if (!Number.isFinite(next)) return
    const timer = window.setTimeout(again, next * 1000 - Date.now() + 1000)
    return () => window.clearTimeout(timer)
  }, [next, again])
}

/** The limit that stops this model first: the one with the least left. A model's own limit counts for that model alone. */
export function firstToRunOut(account: ProviderAccount | null): QuotaWindow | undefined {
  const model = `${account?.selected_model ?? ''} ${account?.model?.id ?? ''} ${account?.model?.name ?? ''}`.toLowerCase()
  return (account?.quota?.windows ?? []).filter((one) => !isOver(one) && (!one.model || model.includes(one.model.toLowerCase())))
    .reduce<QuotaWindow | undefined>((first, one) => !first || one.used_percent > first.used_percent ? one : first, undefined)
}

type Mark = { kind: QuotaWindow['kind']; used: number; resets_at: number | null; late: boolean; seen?: number }
// A plan's figure follows what was used by about this long.
const SETTLES = 60
const key = (runId: string) => `clipen:run-quota:${runId}`

/** Note where the quota stood when a film started; late when the page only saw it after it began. */
export function markRunStart(runId: string, window: QuotaWindow | undefined, late = false) {
  if (!window) return
  try {
    if (localStorage.getItem(key(runId)) && late) return
    localStorage.setItem(key(runId), JSON.stringify({ kind: window.kind, used: window.used_percent, resets_at: window.resets_at, late, seen: window.seen } satisfies Mark))
  } catch { /* The film's own usage is then simply not shown. */ }
}

/** Another AI goes on with the film: what the one before used of its own plan says nothing of this one's. */
export function markHandedOver(runId: string, window: QuotaWindow | undefined) {
  try { localStorage.removeItem(key(runId)) } catch { /* As above. */ }
  markRunStart(runId, window)
}

/** How much of the window this film has used so far, or null when it cannot be told: the window reset, or nothing newer was read
 * since it began. */
export function runSpent(runId: string, window: QuotaWindow | undefined): { percent: number; late: boolean } | null {
  if (!window) return null
  try {
    const mark = JSON.parse(localStorage.getItem(key(runId)) ?? 'null') as Mark | null
    if (!mark || mark.kind !== window.kind) return null
    // A window that rolled over mid-film restarts its count; the difference would mean nothing.
    if (mark.resets_at && window.resets_at && Math.abs(mark.resets_at - window.resets_at) > 120) return null
    if (window.used_percent <= mark.used && !(window.seen && mark.seen && window.seen > mark.seen + SETTLES)) return null
    return { percent: Math.max(0, window.used_percent - mark.used), late: mark.late }
  } catch { return null }
}

const KINDS: QuotaWindow['kind'][] = ['five_hour', 'weekly', 'other']
const windowOf = (kind: QuotaWindow['kind']) => shortName({ kind } as QuotaWindow) || WINDOWS[kind]
const unread = () => t('讀不到', 'unknown')
const share = (percent: number | null | undefined, least: boolean) => percent == null ? unread() : percent < 1 ? t('不到 1%', '<1%') : `${Math.round(percent)}%${least ? '+' : ''}`
/** Beside the mark of an AI: one figure of its plan's shortest window, and in the tip which window that is and the others. */
export type Share = { text: string; tip: string }
const list = (words: string[]) => words.join(t('，', ', '))

/** What a round took of its plan; one that could not be read says so, it is never 0. */
export function spentShare(spent: RoundSpent | null | undefined): Share | null {
  if (!spent) return null
  const kinds = KINDS.filter((kind) => kind in spent.used)
  const text = spent.waits ? '…' : share(kinds.length ? spent.used[kinds[0]] : null, spent.least)
  return { text, tip: spent.waits ? t('額度讀取中', 'Reading the usage') : list(kinds.length ? kinds.map((kind) => `${windowOf(kind)} ${share(spent.used[kind], spent.least)}`) : [t('額度讀不到', 'Usage unknown')]) }
}

/** What an AI took of its plan for the whole film. + : some of its rounds are not in it, and the tip says how many. */
export function filmShare(spent: AISpent): Share | null {
  if (!spent.rounds) return null
  const kinds = KINDS.filter((kind) => kind in spent.used), first = spent.used[kinds[0]]
  const missing = first ? first.missing : spent.rounds
  return { text: share(first?.percent, Boolean(first && (first.least || missing))),
    tip: list([...kinds.map((kind) => `${windowOf(kind)} ${share(spent.used[kind]!.percent, spent.used[kind]!.least || spent.used[kind]!.missing > 0)}`), ...(missing ? [t(`${missing} 次讀不到`, `${missing} unknown`)] : [])]) }
}

/** What an earlier Clipen kept of a round in this browser: the share of the shortest window, by when the round began. */
export function roundSpent(runId: string, after: string | undefined, createdAt: string): number | null {
  try {
    const list = JSON.parse(localStorage.getItem(`clipen:run-rounds:${runId}`) ?? '[]') as { since: string; percent: number }[]
    // One that began before the version before it is that one's, not this one's.
    const own = list.filter((round) => Date.parse(round.since) <= Date.parse(createdAt) && !(after && Date.parse(round.since) <= Date.parse(after)))
    return own.length ? own.reduce((latest, round) => Date.parse(round.since) > Date.parse(latest.since) ? round : latest).percent : null
  } catch { return null }
}
