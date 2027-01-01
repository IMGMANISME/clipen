import { t } from './i18n'

/** The computer Clipen runs on: the browser is on the same computer, so its own report says which. */
export const WINDOWS = typeof navigator !== 'undefined' && /Windows/i.test(navigator.userAgent ?? '')

/** Where files are shown: Finder on a Mac, File Explorer on Windows. */
export const fileBrowser = () => (WINDOWS ? t('檔案總管', 'File Explorer') : 'Finder')

/** 「在…」 of it, for a Chinese sentence: a space only around the English name. */
export const inFileBrowser = () => (WINDOWS ? '在檔案總管' : '在 Finder ')

/** What the person calls the machine: their Mac, or their computer on Windows. */
export const machine = () => (WINDOWS ? t('電腦', 'computer') : 'Mac')

/** The window that picks folders: the system's own on either. */
export const pickerOwner = () => (WINDOWS ? 'Windows' : 'macOS')

/** The modifier key shortcuts use: ⌘ on a Mac, Ctrl on Windows. */
export const command = () => (WINDOWS ? 'Ctrl+' : '⌘')

/** Redo after undo: ⇧⌘Z on a Mac, Ctrl+Y on Windows (Ctrl+Shift+Z works too). */
export const redoKey = () => (WINDOWS ? 'Ctrl+Y' : '⇧⌘Z')

/** Whether this page is shown in the Clipen app's own window (desktop/app/preload.cjs) rather than in a browser, where
 * Clipen was started by typing `clipen` in a terminal. */
export const inApp = () => typeof window !== 'undefined' && 'clipenApp' in window
