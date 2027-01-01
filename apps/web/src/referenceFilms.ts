import { command, request } from './api'
import type { AiSigns } from './api'
import { signText } from './doing'

type Say = (zh: string, en: string) => string

/** How one line of a learnt style is known: read from the file, seen in the stills, guessed, or written by the person. */
export type StyleSource = 'measured' | 'seen' | 'guess' | 'person'
export type StyleTopic = 'opening' | 'order' | 'shots' | 'joins' | 'camera' | 'framing' | 'words' | 'sound' | 'colour' | 'ending' | 'other'
export type StyleRule = { topic: StyleTopic; do: string; why: string; source: StyleSource }
export type LearntStyle = { name: string; summary: string; must: string[]; rules: StyleRule[]; avoid: string[]; drawn: string[]; needs: string[]; unknown: string[] }
/** close: the numbers are ranges to come near; feel: only the methods count. */
export type Follow = 'close' | 'feel'
export type ReferenceFilm = {
  study_id: string; filename: string; wish: string; state: 'measuring' | 'asking' | 'ready' | 'failed'; progress: number; error: string | null
  learned: LearntStyle | null; follow: Follow; created_at: string; numbers?: string[]; can_retry: boolean; in_library: boolean; skill_id: string
  /** The one of its pictures it is known by. */
  picture?: string | null
  /** The person stopped it themselves. */
  stopped?: boolean
  /** When what is done now, or was done last, began. */
  since?: string
  /** What the AI's program says of itself while it writes, and how many seconds this has taken with the same AI before. */
  asking?: AiSigns | null
  usually?: number | null
}
export type Likeness = { reference: string | null; follow?: Follow; rows?: { key: string; what: string; reference: string; yours: string }[] }

export const FILM_TYPES = '.mp4,.mov,.m4v,.webm,.mkv,.avi,video/*'
const ROOT = '/api/production/reference-films'

/** While the AI writes: only what is out of the ordinary, or how long it usually takes. */
export function askingText(film: ReferenceFilm, ai: string, spent: number, now: number, t: Say): string | null {
  const sign = film.asking ? signText(film.asking, now, t) : null
  if (sign?.tone === 'held') return sign.text
  const usually = film.usually
  if (spent > Math.max(180, 2.5 * (usually ?? 120))) return t(`${ai} 執行時間較長。可停止後重試，量好的剪法會保留。`, `${ai} is taking longer than usual. You can stop and try again; what was measured is kept.`)
  return usually ? t(`平常約 ${clock(usually)}`, `Usually about ${clock(usually)}`) : null
}

export const atWork = (film: ReferenceFilm | null | undefined): boolean => film?.state === 'measuring' || film?.state === 'asking'

export async function getReferenceFilms(): Promise<ReferenceFilm[]> {
  return (await request<{ films: ReferenceFilm[] }>(ROOT)).films
}
export async function getReferenceFilm(studyId: string): Promise<ReferenceFilm> {
  return (await request<{ film: ReferenceFilm }>(`${ROOT}/${studyId}`)).film
}
/** Hands the film to Clipen on this computer. It is measured there first; only stills of it go to the AI. */
export async function addReferenceFilm(csrf: string, file: File, wish: string): Promise<ReferenceFilm> {
  return (await request<{ film: ReferenceFilm }>(`${ROOT}?filename=${encodeURIComponent(file.name)}&wish=${encodeURIComponent(wish)}`,
    { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })).film
}
export async function tellReferenceFilm(csrf: string, studyId: string, name: 'retry' | 'cancel'): Promise<ReferenceFilm> {
  return (await command<{ film: ReferenceFilm }>(`${ROOT}/${studyId}/commands/${name}`, csrf, {})).film
}
export async function removeReferenceFilm(csrf: string, studyId: string): Promise<void> {
  await command(`${ROOT}/${studyId}/commands/remove`, csrf, {})
}
export async function saveLearntStyle(csrf: string, studyId: string, learned: LearntStyle, follow: Follow, picture: string | null): Promise<ReferenceFilm> {
  return (await command<{ film: ReferenceFilm }>(`${ROOT}/${studyId}/commands/save`, csrf, { learned, follow, picture })).film
}
export function getLikeness(projectId: string, runId: string): Promise<Likeness> {
  return request<Likeness>(`/api/projects/${projectId}/production/${runId}/like-reference`)
}

export const studyCard = (studyId: string) => `${ROOT}/${studyId}/card`

/** A file's name as somebody can take it in: how it begins, how it ends, and what kind it is. */
export function shortName(name: string, most = 28): string {
  const letters = [...name], dot = letters.lastIndexOf('.'), kind = dot > 0 && letters.length - dot <= 6 ? letters.slice(dot).join('') : ''
  const own = kind ? letters.slice(0, dot) : letters, room = most - [...kind].length - 1
  return own.length <= room + 1 ? name : `${own.slice(0, room - 4).join('').trimEnd()}…${own.slice(-4).join('')}${kind}`
}
/** Seconds as a clock shows them. */
export const clock = (seconds: number): string => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

/** Lines left empty while editing go away when the style is saved; a rule the person reworded is theirs. */
export function tidied(style: LearntStyle): LearntStyle {
  const lines = (list: string[]) => list.map((line) => line.trim()).filter(Boolean)
  return { ...style, name: style.name.trim(), summary: style.summary.trim(), must: lines(style.must), avoid: lines(style.avoid), drawn: lines(style.drawn),
    needs: lines(style.needs), unknown: lines(style.unknown), rules: style.rules.map((rule) => ({ ...rule, do: rule.do.trim() })).filter((rule) => rule.do) }
}
export function reworded(style: LearntStyle, index: number, words: string): LearntStyle {
  return { ...style, rules: style.rules.map((rule, at) => at === index ? { ...rule, do: words, why: '', source: 'person' } : rule) }
}
