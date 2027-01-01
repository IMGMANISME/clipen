/** Which of Clipen's features are on the screen and used, once a day each and only while sharing is on. What the page asks the
 * program for anyway is counted there (usage_features.py); this is for what only the page knows. */
import { useEffect } from 'react'
import { tellFeatures } from './api'

export type Feature = 'note' | 'edit_text' | 'move_item' | 'undo' | 'history' | 'template' | 'own_skill' | 'style_export' | 'find_music' | 'own_music'
  | 'resume' | 'auto_resume' | 'export_4k' | 'light_mode' | 'clean_space'

const waiting = { seen: new Set<Feature>(), used: new Set<Feature>() }
const told = new Set<string>()
const onScreen: Feature[] = []
let csrf: string | null = null
let timer: ReturnType<typeof setTimeout> | undefined

/** With a session's token it is told; with null nothing is, nor kept for later. */
export function shareFeatures(token: string | null) {
  csrf = token
  if (!token) { waiting.seen.clear(); waiting.used.clear(); return }
  onScreen.forEach((feature) => mark('seen', feature))
}

function soon() {
  if (!csrf || timer || waiting.seen.size + waiting.used.size === 0) return
  timer = setTimeout(() => {
    timer = undefined
    const seen = [...waiting.seen], used = [...waiting.used]
    waiting.seen.clear(); waiting.used.clear()
    // One that is lost is not told again: nothing here waits for it.
    if (csrf) void tellFeatures(csrf, seen, used).catch(() => undefined)
  }, 2000)
}

function mark(how: 'seen' | 'used', feature: Feature) {
  const once = `${new Date().toISOString().slice(0, 10)} ${how} ${feature}`
  if (!csrf || told.has(once)) return
  told.add(once)
  waiting[how].add(feature)
  soon()
}

export const usedFeature = (feature: Feature) => mark('used', feature)

/** Stands beside what the feature is reached by, so it counts as seen once that is on the screen. */
export function Seen({ of }: { of: Feature }) {
  useEffect(() => {
    onScreen.push(of)
    mark('seen', of)
    return () => { onScreen.splice(onScreen.indexOf(of), 1) }
  }, [of])
  return null
}
