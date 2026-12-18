/**
 * When the browser shows the film full screen (Safari's player, or ⌃⌘F / F11), Chromium's Keyboard Lock keeps
 * a single Escape for Clipen, so it cancels what is in progress, and leaves a held Escape to the browser;
 * browsers without it simply skip the lock.
 */
type KeyboardLock = { lock?: (codes?: string[]) => Promise<void>; unlock?: () => void }
type Prefixed = { webkitFullscreenElement?: Element | null }

/** The element the browser shows full screen, prefixed or not; null outside browser full screen. */
export function fullscreenElement(doc: Document & Prefixed): Element | null {
  return doc.fullscreenElement ?? doc.webkitFullscreenElement ?? null
}

/** Ask the browser to hand a single Escape to the page while it is full screen; false where it can't. */
export function lockEscape(nav: Navigator): boolean {
  const keyboard = (nav as Navigator & { keyboard?: KeyboardLock }).keyboard
  if (typeof keyboard?.lock !== 'function') return false
  keyboard.lock(['Escape']).catch(() => undefined)
  return true
}

export function unlockEscape(nav: Navigator) {
  const keyboard = (nav as Navigator & { keyboard?: KeyboardLock }).keyboard
  if (typeof keyboard?.unlock === 'function') keyboard.unlock()
}
