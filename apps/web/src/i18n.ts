/**
 * The interface language: Traditional Chinese or English.
 *
 * Detected from the browser the first time, then whatever the person picks in the top bar. Each
 * string is written in place in both languages, `t('中文', 'English')`, so the two read side by
 * side and neither can go missing. Switching reloads the page: every view, date and message the
 * server sends comes back in the new language at once.
 */
export type Locale = 'zh-TW' | 'en'

const KEY = 'clipen:locale'

function detect(): Locale {
  // Outside a browser (the unit tests) the source language is the one to read.
  if (typeof window === 'undefined') return 'zh-TW'
  const asked = new URLSearchParams(window.location.search).get('lang')
  if (asked === 'zh-TW' || asked === 'en') return asked
  try {
    const saved = localStorage.getItem(KEY)
    if (saved === 'zh-TW' || saved === 'en') return saved
  } catch { /* Storage can be unavailable; detection still works. */ }
  const languages = navigator.languages?.length ? navigator.languages : [navigator.language]
  // The first language the browser names that Clipen speaks wins; anything else reads English.
  for (const language of languages) {
    const lower = (language ?? '').toLowerCase()
    if (lower.startsWith('zh')) return 'zh-TW'
    if (lower.startsWith('en')) return 'en'
  }
  return 'en'
}

export const locale: Locale = detect()
export const english = locale === 'en'
/** The BCP 47 tag for dates and numbers. */
export const intl = english ? 'en-US' : 'zh-TW'

if (typeof document !== 'undefined') document.documentElement.lang = locale

export function t(zh: string, en: string): string {
  return english ? en : zh
}

export function setLocale(next: Locale) {
  if (next === locale) return
  const url = new URL(window.location.href)
  try {
    localStorage.setItem(KEY, next)
    url.searchParams.delete('lang')
  } catch {
    // Without storage the choice rides in the address instead.
    url.searchParams.set('lang', next)
  }
  window.location.replace(url)
}

/** "1 clip", "3 clips". */
export function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many
}
