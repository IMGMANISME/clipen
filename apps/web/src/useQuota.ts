import { useEffect, useState } from 'react'
import { useLocale } from './i18n'
import { getProviderAccount } from './api'
import type { ProviderAccount, QuotaWindow } from './api'

type Quota = NonNullable<ProviderAccount['quota']>

/** The AI plan's live quota, read again every so often; null where the AI does not report one. */
export function useQuota(every = 60_000): Quota | null {
  const [quota, setQuota] = useState<Quota | null>(null)
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    const load = () => void getProviderAccount().then((account) => { if (!disposed) setQuota(account.quota) }).catch(() => { /* Keep the last reading. */ })
    load()
    const timer = window.setInterval(load, every)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [every, lang])
  return quota
}

/** The window people watch: the shortest one with a live percentage. */
export function mainWindow(quota: Quota | null): QuotaWindow | undefined {
  return quota?.source === 'live' ? quota.windows[0] : undefined
}

type Mark = { kind: QuotaWindow['kind']; used: number; resets_at: number | null; late: boolean }
const key = (runId: string) => `clipen:run-quota:${runId}`

/** Note where the quota stood when a film started; late when the page only saw it after it began. */
export function markRunStart(runId: string, window: QuotaWindow | undefined, late = false) {
  if (!window) return
  try {
    if (localStorage.getItem(key(runId)) && late) return
    localStorage.setItem(key(runId), JSON.stringify({ kind: window.kind, used: window.used_percent, resets_at: window.resets_at, late } satisfies Mark))
  } catch { /* The film's own usage is then simply not shown. */ }
}

/** How much of the window this film has used so far, or null when it cannot be told (the window reset). */
export function runSpent(runId: string, window: QuotaWindow | undefined): { percent: number; late: boolean } | null {
  if (!window) return null
  try {
    const mark = JSON.parse(localStorage.getItem(key(runId)) ?? 'null') as Mark | null
    if (!mark || mark.kind !== window.kind) return null
    // A window that rolled over mid-film restarts its count; the difference would mean nothing.
    if (mark.resets_at && window.resets_at && Math.abs(mark.resets_at - window.resets_at) > 120) return null
    return { percent: Math.max(0, window.used_percent - mark.used), late: mark.late }
  } catch { return null }
}

// What each AI round on a film used, by when it started, so History can say 「額度約用掉 Y%」 for it.
type Round = { since: string; percent: number }
const rounds = (runId: string) => `clipen:run-rounds:${runId}`

/** Keep what one AI round on this film used; `since` is when it started. */
export function rememberRound(runId: string, since: string, percent: number) {
  try {
    const list = JSON.parse(localStorage.getItem(rounds(runId)) ?? '[]') as Round[]
    localStorage.setItem(rounds(runId), JSON.stringify([...list.filter((round) => round.since !== since), { since, percent }].slice(-30)))
  } catch { /* That round's share is then simply not shown. */ }
}

/** The share of the window used by the round that produced a version made at `createdAt`, if this Mac saw it. */
export function roundSpent(runId: string, createdAt: string): number | null {
  try {
    const made = Date.parse(createdAt)
    const list = (JSON.parse(localStorage.getItem(rounds(runId)) ?? '[]') as Round[]).filter((round) => Date.parse(round.since) <= made)
    if (!list.length) return null
    return list.reduce((latest, round) => Date.parse(round.since) > Date.parse(latest.since) ? round : latest).percent
  } catch { return null }
}
