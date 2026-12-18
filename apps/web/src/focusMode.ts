/**
 * Focus mode fills the browser window with the edit and leaves the Fullscreen API alone, so Escape stays
 * Clipen's: it cancels what is in progress first and only then leaves focus mode. When the browser goes full
 * screen anyway (Safari's player button), Chromium's Keyboard Lock keeps a single Escape for Clipen and leaves
 * a held Escape to the browser; browsers without it simply skip the lock.
 */
type KeyboardLock = { lock?: (codes?: string[]) => Promise<void>; unlock?: () => void }
type Prefixed = { webkitFullscreenElement?: Element | null }

/** Open menus, popovers and dialogs take an Escape for themselves, so focus mode stays while one closes. */
export const ESCAPE_OWNERS = 'dialog[open], [role="dialog"], [role="menu"], [role="listbox"], .rv-menu-panel'

/** Text being typed loses focus on Escape rather than closing focus mode under it. */
export const TYPING = 'textarea, select, [contenteditable="true"], input:not([type="range"]):not([type="checkbox"]):not([type="radio"]):not([type="button"])'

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

/** The key that makes the window itself full screen, where Escape doesn't leave it. */
export function windowFullscreenKey(agent: string): string {
  return /Mac|iPhone|iPad/.test(agent) ? '⌃⌘F' : 'F11'
}
