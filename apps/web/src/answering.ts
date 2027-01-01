import { useSyncExternalStore } from 'react'

/** Whether the program behind the page answers. One place knows it: every request tells it, and while nothing is asked a small
 * question is put every few seconds. Without this a page whose program is gone or stuck looks as if all were well. */
const EVERY_MS = 4000, WAIT_MS = 4000
/** So long without one answer, though asked: a slow disk holds single answers back, never the one that needs no disk. */
export const SILENT_AFTER_MS = 8000

let heard = Date.now(), silent = false
const listeners = new Set<() => void>()
const tell = (next: boolean) => { if (next !== silent) { silent = next; listeners.forEach((one) => one()) } }

export function answered(now = Date.now()): void { heard = now; tell(false) }
/** Nothing could be reached at all: that is known at once and needs no waiting. */
export function refused(): void { tell(true) }
/** Asked, and no answer yet. */
export function unanswered(now = Date.now()): void { if (now - heard >= SILENT_AFTER_MS) tell(true) }

export const isSilent = () => silent
export function useSilent(): boolean {
  return useSyncExternalStore((one) => { listeners.add(one); return () => listeners.delete(one) }, isSilent)
}

/** Asks for as long as the page is open. A page nobody looks at asks nothing, and does not count the time it was away or the
 * computer slept as silence. */
export function listenForAnswers(): () => void {
  let timer = 0, over = false, last = Date.now()
  const ask = async () => {
    const now = Date.now()
    let late = false
    if (now - last > EVERY_MS + WAIT_MS + 5000) heard = now
    last = now
    if (!document.hidden) {
      try { if ((await fetch('/api/health', { cache: 'no-store', signal: AbortSignal.timeout(WAIT_MS) })).ok) answered() } catch (error) {
        if (error instanceof DOMException && error.name === 'TimeoutError') { late = true; unanswered() } else refused()
      }
    }
    if (!over) timer = window.setTimeout(() => void ask(), silent ? 1500 : late ? 500 : EVERY_MS)
  }
  const back = () => { if (!document.hidden) { heard = Date.now(); last = heard; window.clearTimeout(timer); void ask() } }
  timer = window.setTimeout(() => void ask(), EVERY_MS)
  document.addEventListener('visibilitychange', back)
  return () => { over = true; window.clearTimeout(timer); document.removeEventListener('visibilitychange', back) }
}
