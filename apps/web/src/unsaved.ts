import { useEffect } from 'react'

/** A change that is only on screen: gone when the page goes, unless it is saved first. */
export type Unsaved = {
  label: string
  /** Save it as its own button does; false when it could not be saved, with the reason on the page. */
  save: () => Promise<boolean>
  /** Being saved right now. */
  pending?: boolean
  /** It saves itself a moment later anyway, so nobody is asked. */
  quiet?: boolean
  /** What is to go with it where the person says not to save it. */
  drop?: () => void
}

const items = new Map<string, Unsaved>()

/** Note a change that is not saved yet; what it returns takes the note back. */
export function noteUnsaved(key: string, item: Unsaved) {
  items.set(key, item)
  return () => { if (items.get(key) === item) items.delete(key) }
}

/** Tell the desktop app's window about a change that is not saved yet; null when there is none. */
export function useUnsaved(key: string, item: Unsaved | null) {
  useEffect(() => (item ? noteUnsaved(key, item) : undefined))
}

const PENDING_WAIT_MS = 8000
/** Long enough for React to put on screen what just changed. */
const settle = (ms = 40) => new Promise<void>((resolve) => { setTimeout(resolve, ms) })

/** What would be lost if the page went now, in the person's words. */
export async function listUnsaved(): Promise<string[]> {
  // A field still being typed in hands over its value when it is left.
  const field = typeof document === 'undefined' ? null : document.activeElement
  if (field?.matches('input, textarea')) (field as HTMLElement).blur()
  await settle()
  for (const until = Date.now() + PENDING_WAIT_MS; [...items.values()].some((item) => item.pending) && Date.now() < until;) await settle(100)
  for (const item of [...items.values()].filter((each) => each.quiet)) await item.save()
  await settle()
  return [...items.values()].map((item) => item.label)
}

/** Save all of it, one after another; false as soon as one could not be saved. */
export async function saveUnsaved(): Promise<boolean> {
  // Saving one makes a new version of the film, which the next is saved on.
  for (let round = 0; items.size > 0 && round < 20; round++) {
    const [item] = items.values()
    if (!(await item.save())) return false
    await settle()
  }
  return items.size === 0
}

/** The person chose not to save any of it. */
export function dropUnsaved() { for (const item of [...items.values()]) item.drop?.() }

type Asked = { labels: string[]; go: () => void }
let ask: ((asked: Asked) => void) | null = null
/** Where the question below is shown (UnsavedDialog.tsx). */
export function onAsk(show: typeof ask) {
  ask = show
  return () => { if (ask === show) ask = null }
}

let leaving = false
/** Go on to what takes the editing off the page, after asking about what is not saved there yet. */
export async function leaveSafely(go: () => void) {
  if (items.size === 0 || !ask) { go(); return }
  if (leaving) return
  leaving = true
  try {
    const labels = await listUnsaved()
    if (labels.length > 0) ask?.({ labels, go })
    else go()
  } finally { leaving = false }
}
export const hasUnsaved = () => items.size > 0

declare global { interface Window { clipenUnsaved?: { list: typeof listUnsaved; save: typeof saveUnsaved; drop: typeof dropUnsaved } } }
// Read by the desktop app before it closes, reloads or changes AI (desktop/app/main.cjs).
if (typeof window !== 'undefined') window.clipenUnsaved = { list: listUnsaved, save: saveUnsaved, drop: dropUnsaved }
