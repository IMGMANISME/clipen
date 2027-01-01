import { useSyncExternalStore } from 'react'
import type { UnreadableProject } from './api'

/** The projects the last list could not read, beside those it could. */
let now: UnreadableProject[] = []
const listeners = new Set<() => void>()
export function noteUnreadable(next: UnreadableProject[]): void {
  if (next.map((one) => one.project_id).join() === now.map((one) => one.project_id).join()) return
  now = next
  listeners.forEach((one) => one())
}
export const useUnreadable = (): UnreadableProject[] => useSyncExternalStore((one) => { listeners.add(one); return () => listeners.delete(one) }, () => now)
