/** Light or dark: as the computer is, until the person picks one. Only colours differ (index.css, [data-look]), and the film,
 * what is exported and the small pictures of it are the same in both. public/look.js sets it before the page is drawn. */
import { useSyncExternalStore } from 'react'

export type Look = 'system' | 'light' | 'dark'

const KEY = 'clipen:look'
const listeners = new Set<() => void>()

function saved(): Look {
  try {
    const kept = localStorage.getItem(KEY)
    if (kept === 'light' || kept === 'dark') return kept
  } catch { /* Storage can be unavailable; it follows the computer then. */ }
  return 'system'
}

let look: Look = typeof window === 'undefined' ? 'system' : saved()

/** What is shown for a pick on a computer that is light or not. */
export function shownAs(pick: Look, lightComputer: boolean): 'light' | 'dark' {
  return pick === 'system' ? (lightComputer ? 'light' : 'dark') : pick
}

const app = () => (window as { clipenApp?: { setLook?(look: Look): void } }).clipenApp
const computer = () => window.matchMedia('(prefers-color-scheme: light)')

function show() {
  document.documentElement.dataset.look = shownAs(look, computer().matches)
}

export function setLook(next: Look) {
  if (next === look) return
  look = next
  try {
    if (next === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, next)
  } catch { /* It holds until the page is closed. */ }
  // The app's own window follows, and tells the page what the computer is once that is asked for again.
  app()?.setLook?.(next)
  show()
  listeners.forEach((listener) => listener())
}

export function useLook(): Look {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }, () => look, () => look)
}

if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
  app()?.setLook?.(look)
  computer().addEventListener('change', show)
  // Picked in another window of the same browser.
  window.addEventListener('storage', (event) => {
    if (event.key !== KEY) return
    look = saved()
    show()
    listeners.forEach((listener) => listener())
  })
}
