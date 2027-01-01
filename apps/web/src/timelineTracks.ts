/**
 * Semantic track classification and greedy interval packing for the review timeline.
 *
 * Replaces vague "疊在上面 / 畫面效果" lanes with content-based tracks
 * (字幕／字卡, 地點標籤, 轉場, 光影特效, 貼圖疊加) while preserving
 * every clip from legacy multi-lane projects with zero data loss.
 */

import type { FilmEdit, FilmElement, ShotFact } from './api'
import { changedHere, editText, factName, factText } from './filmFacts'

export type TrackCategory =
  | 'sticker'
  | 'light_fx'
  | 'transition'
  | 'location'
  | 'title_card'
  | 'painted'
  | 'graphic'
  | 'inset'
  | 'picture'
  | 'shot_fx'
  | 'caption'
  | 'shot'
  | 'music'
  | 'voice'
  | 'effect'

type ComponentCategory = 'sticker' | 'light_fx' | 'transition' | 'location' | 'title_card' | 'painted' | 'graphic' | 'inset' | 'picture' | 'shot_fx'

export type PackableSpan = {
  id: string
  start: number
  end: number
  label: string
  kind?: string
  sourceLane: number
  selectable?: boolean
  watchable?: boolean
  tone?: string
  unchecked?: boolean
  /** Drawn into the picture itself frame by frame: nothing of it can be changed by hand. */
  painted?: boolean
  /** Why it cannot be changed by hand. */
  fixed?: string
  /** Not in the picture yet. */
  waiting?: boolean
  /** What is drawn there could not be made. */
  lacking?: boolean
  /** What a note about it would be about. */
  about?: 'music' | 'picture'
  /** Heard, and written in the film: how loud it is, in dB. It can be moved, turned up or down and taken out by hand. */
  gain?: number
  /** What it does, with how much, and what of it the AI's last change made different. */
  facts?: string[]
  changed?: string[]
  /** It stands in the picture by itself: a click opens it there. */
  movable?: boolean
  /** What a person may do to it themselves, the shot it cannot leave, how much more its file has, and what each of its facts is. */
  can?: readonly string[]; within?: [number, number]; room?: number[]; factKeys?: string[]
  /** What it is, where that is known and need not be read from its name. */
  category?: ComponentCategory
}

type GroupedTrack<T extends PackableSpan = PackableSpan> = {
  id: string
  category: ComponentCategory
  /** 1-based index within the same category (1 = first lane, 2 = overflow lane 2, etc.) */
  index: number
  /** Default localized display name before user custom rename */
  defaultName: string
  spans: T[]
}

const TRANSITION_RE =
  /轉場|切換|過場|閃白|閃黑|快門|撕紙|遮罩|拉鏡|推進|甩鏡|橫移|fade|wipe|dissolve|transition|cut[-_\s]?fx|glitch|shutter|whip|blur[-_\s]?cut|zoom[-_\s]?cut|tear/i

const LOCATION_RE =
  /地點|地標|座標|位置|取景|景點|打卡|路牌|地圖|location|place|landmark|geo|pin|map|spot|venue|address/i

const LIGHT_FX_RE =
  /光影|光暈|粒子|金粉|雪花|冰雪|星光|閃爍|霓虹|濾鏡|漏光|膠片|顆粒|殘影|特效|火焰|煙霧|雨滴|散景|輝光|炫光|glow|particle|sparkle|bokeh|flare|light|snow|dust|grain|vfx|fx|filter|neon|shimmer|trail|echo|beam/i

const STICKER_RE =
  /貼圖|疊加|徽章|印章|圖示|標章|圖標|箭頭|指標|手繪|插畫|星星|通緝|角色|頭像|邊框|畫中畫|相框|拍立得|反應|爆點|sticker|overlay|badge|stamp|icon|emoji|arrow|sketch|draw|star|wanted|pip|polaroid|reaction|punch|callout|pointer/i

/** Display order of semantic component categories from top to bottom above Captions/Picture/Music. */
const COMPONENT_CATEGORY_ORDER: readonly ComponentCategory[] = [
  'sticker',
  'light_fx',
  'transition',
  'location',
  'title_card',
  'graphic',
  'picture',
  'inset',
  'shot_fx',
  // What cannot be changed by hand lies on tracks of its own, next to the picture it is part of.
  'painted',
]

/**
 * Classify a graphic/overlay item into one of the five semantic categories.
 * Priority: transition -> light_fx -> location -> sticker -> title_card (default fallback).
 */
export function classifyComponent(input: {
  label?: string
  lookName?: string
  itemId?: string
}): ComponentCategory {
  const look = (input.lookName ?? '').trim()
  const label = (input.label ?? '').trim()
  const id = (input.itemId ?? '').trim()
  // Check look name first (strongest semantic signal), then clip label & id.
  for (const text of [look, label, id]) {
    if (!text) continue
    if (TRANSITION_RE.test(text)) return 'transition'
    if (LIGHT_FX_RE.test(text)) return 'light_fx'
    if (LOCATION_RE.test(text)) return 'location'
    if (STICKER_RE.test(text)) return 'sticker'
  }
  return 'title_card'
}

export function categoryBaseName(
  category: TrackCategory,
  translate: (zh: string, en: string) => string,
): string {
  switch (category) {
    case 'title_card':
      return translate('字幕／字卡', 'Title cards')
    case 'painted':
      return translate('畫筆特效', 'Painted effects')
    case 'graphic':
      return translate('圖形', 'Graphics')
    case 'inset':
      return translate('疊上去的影片', 'Inset footage')
    case 'picture':
      return translate('疊上去的圖', 'Inset pictures')
    case 'shot_fx':
      return translate('鏡頭效果', 'Shot effects')
    case 'caption':
      return translate('字幕', 'Captions')
    case 'location':
      return translate('地點標籤', 'Locations')
    case 'transition':
      return translate('轉場', 'Transitions')
    case 'light_fx':
      return translate('光影特效', 'Light FX')
    case 'sticker':
      return translate('貼圖疊加', 'Stickers')
    case 'shot':
      return translate('主畫面', 'Picture')
    case 'music':
      return translate('配樂', 'Music')
    case 'voice':
      return translate('旁白', 'Voice-over')
    case 'effect':
      return translate('音效', 'Sounds')
  }
}

function formatCategoryTrackName(
  category: ComponentCategory,
  index: number,
  translate: (zh: string, en: string) => string,
): string {
  const base = categoryBaseName(category, translate)
  return index <= 1 ? base : `${base} ${index}`
}

/**
 * Group all graphic/overlay spans (regardless of their legacy lane) by semantic category,
 * and pack non-overlapping spans of the same category onto a single track.
 * Opens a numbered overflow track (e.g. "字幕／字卡 2") only when spans overlap in time.
 */
export function groupComponentTracks<T extends PackableSpan>(
  spans: readonly T[],
  translate: (zh: string, en: string) => string,
): GroupedTrack<T>[] {
  const buckets = new Map<ComponentCategory, T[]>()
  for (const cat of COMPONENT_CATEGORY_ORDER) buckets.set(cat, [])

  for (const span of spans) {
    const category = span.category ? span.category : span.painted ? 'painted' : classifyComponent({
      label: span.label,
      lookName: span.kind,
      itemId: span.id,
    })
    buckets.get(category)!.push(span)
  }

  const result: GroupedTrack<T>[] = []
  for (const category of COMPONENT_CATEGORY_ORDER) {
    const items = buckets.get(category)!
    if (!items.length) continue
    // Sort deterministically by start, then end, then id.
    const sorted = [...items].sort((a, b) => a.start - b.start || a.end - b.end || a.id.localeCompare(b.id))
    inLanes(sorted).forEach((laneSpans, idx) => {
      const index = idx + 1
      result.push({
        id: `cat-${category}-${index}`,
        category,
        index,
        defaultName: formatCategoryTrackName(category, index, translate),
        spans: laneSpans,
      })
    })
  }
  return result
}

/** On as few lanes as they fit on without lying over each other, in the order they come. */
export function inLanes<T extends { start: number; end: number }>(sorted: readonly T[]): T[][] {
  const packed: T[][] = []
  for (const span of sorted) {
    const lane = packed.find((some) => some[some.length - 1].end <= span.start)
    if (lane) lane.push(span)
    else packed.push([span])
  }
  return packed
}

const STORAGE_PREFIX = 'clipen.timeline.trackNames.'

export function loadCustomTrackNames(storageKey: string): Record<string, string> {
  if (!storageKey || typeof window === 'undefined') return {}
  try {
    const raw = window.localStorage.getItem(`${STORAGE_PREFIX}${storageKey}`)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}
    const clean: Record<string, string> = {}
    for (const [k, v] of Object.entries(parsed)) {
      if (typeof v === 'string' && v.trim()) clean[k] = v.trim()
    }
    return clean
  } catch {
    return {}
  }
}

export function saveCustomTrackNames(storageKey: string, names: Record<string, string>): void {
  if (!storageKey || typeof window === 'undefined') return
  try {
    const clean: Record<string, string> = {}
    for (const [k, v] of Object.entries(names)) {
      if (v.trim()) clean[k] = v.trim()
    }
    window.localStorage.setItem(`${STORAGE_PREFIX}${storageKey}`, JSON.stringify(clean))
  } catch {
    // Ignore storage quota / private mode failures.
  }
}

/** How wide a line of text runs at the timeline's 14px size. */
export type MeasureText = (text: string) => number

/** A stand-in where the page cannot measure: a wide character a full em, anything else about half of one. */
const WIDE = /[\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]/
const estimate: MeasureText = (text) => Array.from(text).reduce((sum, c) => sum + (WIDE.test(c) ? 14 : 8), 0)

/** What a clip this many pixels wide can say. A shot says its whole name where it fits, else its number ("14" for
 * 鏡頭 14). Anything else says as much of its name as fits, ending in "…"; where a name cannot fit its beginning
 * and the "…", it says just that: one Chinese character, two Latin letters or one, so that nothing with words in it looks
 * empty. Where not even that fits, it says nothing; the whole name shows on hover.
 * The room is the clip less its border and its label's own padding, which a short label keeps slimmer. */
export function clipLabel(label: string, width: number, shot = false, measure: MeasureText = estimate): string {
  if (!label) return ''
  const first = Array.from(label.trim())[0] ?? ''
  if (shot) {
    if (measure(label) <= width - 18) return label
    const number = label.match(/(\d+)\s*$/)?.[1] ?? first
    return number && measure(number) <= width - 8 ? number : ''
  }
  const lead = WIDE.test(first) ? first : Array.from(label.trim()).slice(0, 2).join('')
  if (measure(label) <= width - 10 || measure(lead + '…') <= width - 10) return label
  return [lead.trim(), first].find((some) => measure(some) <= width - 6) ?? ''
}

/** A clip is drawn exactly as long as it is on screen, so in a long film it can be too narrow for its name. The name then
 * stands behind it, in the free room before the next clip, where that says more than the clip itself can. Returns the
 * room the name takes in pixels, or 0 when it stays in the clip (or is left to hovering). */
export function labelBehind(label: string, width: number, room: number, measure: MeasureText = estimate): number {
  const whole = measure(label)
  if (!label || whole <= width - 10) return 0
  const wanted = Math.min(Math.ceil(whole * 1.06) + 4, Math.floor(room) - 8)
  return wanted >= 30 && wanted > width - 10 ? wanted : 0
}

const DOES = { camera: { is: 'camera' }, speed: { is: 'speed', from: 0, to: 0, least: 0, most: 1 }, look: { is: 'look' } } as const

const HAN = /[\u3400-\u9fff]/

/** What each component is called on the page: its own words or the person's file it shows, else a name a person can read. A name the AI only used to find
 * it again ("sun", "rays") says nothing to who reads Chinese, so it is called what it is, with a number where there are more. */
export function elementLabels(elements: readonly FilmElement[], t: (zh: string, en: string) => string): Record<string, string> {
  const kinds = { words: t('文字', 'Text'), graphic: t('圖形', 'Graphic'), footage: t('影片', 'Inset') } as const
  const chinese = HAN.test(kinds.graphic), labels: Record<string, string> = {}, nameless: Record<string, string[]> = {}
  for (const one of elements) {
    if (one.kind !== 'words' && one.kind !== 'graphic' && one.kind !== 'footage') continue
    const own = one.text?.trim() || one.file || (one.name && (!chinese || HAN.test(one.name)) ? one.name : '')
    if (own) labels[one.id] = own
    else (nameless[one.kind] ??= []).push(one.id)
  }
  for (const [kind, ids] of Object.entries(nameless)) ids.forEach((id, index) => { labels[id] = kinds[kind as keyof typeof kinds] + (ids.length > 1 ? ` ${index + 1}` : '') })
  return labels
}

/** Several things said in one line: in English only the first keeps its capital. */
export function inOneLine(said: readonly string[], t: (zh: string, en: string) => string) {
  return t(said.join('、'), said.map((one, index) => index ? one.charAt(0).toLowerCase() + one.slice(1) : one).join(', '))
}

/** What is drawn into a film made whole, as spans for the timeline: components, its captions and what is heard. */
export function elementSpans(elements: readonly FilmElement[], t: (zh: string, en: string) => string, edits?: readonly FilmEdit[]) {
  const drawn = t('要請 AI 改', 'Ask the AI to change it')
  const categories = { words: 'title_card', graphic: 'graphic', footage: 'inset', join: 'transition', shot: 'shot_fx' } as const
  const labels = elementLabels(elements, t)
  const spans: PackableSpan[] = [], captions: PackableSpan[] = [], music: PackableSpan[] = [], voice: PackableSpan[] = [], effect: PackableSpan[] = []
  for (const one of elements) {
    const named = one.text || one.name
    const label = one.kind === 'join' ? t('轉場', 'Transition')
      : one.kind === 'shot' ? inOneLine((one.facts ?? (one.does ?? []).map((what): ShotFact => ({ ...DOES[what] }))).map((fact) => factName(fact, t)), t)
        : one.kind === 'caption' ? named || t('字幕', 'Captions') : one.kind === 'music' ? named || t('配樂', 'Music') : one.kind === 'voice' || one.kind === 'effect' ? named : labels[one.id]
    const span = { id: one.id, start: one.start_frame, end: one.start_frame + one.duration_frames, label, sourceLane: 0, ...(one.lacking || (one.at === undefined && !one.can?.includes('when')) ? { fixed: drawn } : { movable: true }), ...(one.tag === undefined ? {} : { gain: one.gain ?? 0 }), ...(one.waiting ? { waiting: true } : {}), ...(one.lacking ? { lacking: true } : {}),
      about: one.kind === 'music' || one.kind === 'voice' || one.kind === 'effect' ? 'music' as const : 'picture' as const, facts: (one.facts ?? []).map((fact) => factText(fact, t)), changed: changedHere(edits, one).map((change) => editText(change, t)),
      ...(one.can && !one.lacking && !one.waiting ? { can: one.can } : one.lacking && one.can?.includes('gone') ? { can: ['gone'] } : {}), ...(one.within ? { within: one.within } : {}), ...(one.room ? { room: one.room } : {}), factKeys: (one.facts ?? []).map((fact) => fact.is) }
    if (one.kind === 'caption' || one.said) captions.push(span)
    else if (one.kind === 'music') music.push(span)
    else if (one.kind === 'voice') voice.push(span)
    else if (one.kind === 'effect') effect.push(span)
    else spans.push({ ...span, category: one.file ? 'picture' : categories[one.kind] })
  }
  return { spans, captions, music, voice, effect }
}
