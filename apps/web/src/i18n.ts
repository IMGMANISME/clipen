/**
 * The interface language: Traditional Chinese or English.
 *
 * Detected from the browser the first time, then whatever the person picks in the top bar. Each
 * string is written in place in both languages, `t('中文', 'English')`, so the two read side by
 * side and neither can go missing. Switching happens in place: the page re-renders in the new
 * language and views that show what the server wrote read it again, so nothing reloads and the
 * person keeps their place.
 */
import { useSyncExternalStore } from 'react'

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

export let locale: Locale = detect()
export let english = locale === 'en'
/** The BCP 47 tag for dates and numbers in a language. */
export function intlFor(value: Locale): string {
  return value === 'en' ? 'en-US' : 'zh-TW'
}
/** The BCP 47 tag for dates and numbers. */
export let intl = intlFor(locale)

if (typeof document !== 'undefined') document.documentElement.lang = locale

export function t(zh: string, en: string): string {
  return english ? en : zh
}

const listeners = new Set<() => void>()

export function subscribeLocale(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** The current language, re-rendering the component when it changes. Put it in the dependencies of
 * an effect that reads what the server wrote, so the effect reads it again in the new language. */
export function useLocale(): Locale {
  return useSyncExternalStore(subscribeLocale, () => locale, () => locale)
}

export function setLocale(next: Locale) {
  if (next === locale) return
  locale = next
  english = next === 'en'
  intl = intlFor(next)
  document.documentElement.lang = next
  const url = new URL(window.location.href)
  try {
    localStorage.setItem(KEY, next)
    url.searchParams.delete('lang')
  } catch {
    // Without storage the choice rides in the address instead.
    url.searchParams.set('lang', next)
  }
  window.history.replaceState(window.history.state, '', url)
  listeners.forEach((listener) => listener())
}

/**
 * A table of words built once per language. Reads like the value itself (index it, map it, spread
 * it) and follows the current language, so a module-level table never keeps the old one.
 */
export function localized<T extends object>(build: () => T): T {
  let built = { locale, value: build() }
  const current = (): T => {
    if (built.locale !== locale) built = { locale, value: build() }
    return built.value
  }
  return new Proxy((Array.isArray(built.value) ? [] : {}) as T, {
    get: (_, key) => {
      const value = current()
      const field = Reflect.get(value, key, value)
      return typeof field === 'function' && key !== 'constructor' ? field.bind(value) : field
    },
    has: (_, key) => Reflect.has(current(), key),
    ownKeys: () => Reflect.ownKeys(current()),
    getOwnPropertyDescriptor: (_, key) => {
      const descriptor = Reflect.getOwnPropertyDescriptor(current(), key)
      return descriptor && key !== 'length' ? { ...descriptor, configurable: true } : descriptor
    },
  })
}

/** "1 clip", "3 clips". */
export function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many
}
if (typeof window !== 'undefined') {
  // The app's menus and questions follow the language of its page.
  const app = (window as { clipenApp?: { setLanguage?(language: Locale): void } }).clipenApp
  app?.setLanguage?.(locale)
  subscribeLocale(() => app?.setLanguage?.(locale))
}
