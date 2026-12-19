/**
 * Semantic track classification and greedy interval packing for the review timeline.
 *
 * Replaces vague "疊在上面 / 畫面效果" lanes with content-based tracks
 * (字幕／字卡, 地點標籤, 轉場, 光影特效, 貼圖疊加) while preserving
 * every clip from legacy multi-lane projects with zero data loss.
 */

export type TrackCategory =
  | 'sticker'
  | 'light_fx'
  | 'transition'
  | 'location'
  | 'title_card'
  | 'caption'
  | 'shot'
  | 'music'

type ComponentCategory = 'sticker' | 'light_fx' | 'transition' | 'location' | 'title_card'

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
    const category = classifyComponent({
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
    const packed: T[][] = []
    for (const span of sorted) {
      // Find the first lane in this category where the span does not overlap existing items.
      let placed = false
      for (const lane of packed) {
        const last = lane[lane.length - 1]
        if (last.end <= span.start) {
          lane.push(span)
          placed = true
          break
        }
      }
      if (!placed) packed.push([span])
    }
    packed.forEach((laneSpans, idx) => {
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

/** About how wide a clip's text runs at the timeline's 14px size: a wide character a full em, anything else about
 * half of one, plus the room the chip's own padding takes. */
function labelWidth(text: string, padding: number): number {
  return padding + Array.from(text).reduce((sum, c) => sum + (/[\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]/.test(c) ? 14 : 8), 0)
}

/** What a clip this many pixels wide can say: its whole name when it fits, else a short one (the number at the end of
 * "鏡頭 14", or the first letter), else nothing. The whole name shows on hover either way. A shot's name sits in a
 * pill inset from the clip; a short name elsewhere sits with a slimmer margin. */
export function clipLabel(label: string, width: number, shot = false): string {
  if (!label || labelWidth(label, shot ? 16 : 10) <= width) return label
  const short = label.match(/(\d+)\s*$/)?.[1] ?? Array.from(label.trim())[0] ?? ''
  return short && labelWidth(short, shot ? 16 : 6) <= width ? short : ''
}
