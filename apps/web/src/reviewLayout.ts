import { px } from './size'

type ReviewOrientation = 'landscape' | 'portrait'

export type OrientationLayout = {
  /** Landscape right notes panel width (px). */
  panelWidth?: number
  /** Portrait left vertical video stage width (px). */
  stageWidth?: number
  /** The film shape the stage width was dragged for; another shape fits its stage to its own picture. */
  stageAspect?: string
  /** Bottom overall-request composer height (px). */
  composerHeight?: number
  /** Bottom NLE timeline total height (px). */
  timelineHeight?: number
  /** The timeline height was dragged by hand: it stands even where the tracks need more. */
  timelineByHand?: boolean
}

export type StoredReviewLayout = {
  landscape: OrientationLayout
  portrait: OrientationLayout
}

type StudioBounds = {
  width: number
  height: number
}

export const REVIEW_LAYOUT_KEY = 'clipen:review-layout:v1'
const SPLITTER_SIZE = 10

export function orientationFor(width: number, height: number): ReviewOrientation {
  return width <= height ? 'portrait' : 'landscape'
}

export function emptyReviewLayout(): StoredReviewLayout {
  return { landscape: {}, portrait: {} }
}

function finitePositive(value: unknown, min: number, max: number): number | undefined {
  if (typeof value !== 'number' || !Number.isFinite(value)) return undefined
  if (value < min || value > max) return undefined
  return Math.round(value)
}

function sanitizeOrientation(raw: unknown): OrientationLayout {
  if (!raw || typeof raw !== 'object') return {}
  const record = raw as Record<string, unknown>
  const out: OrientationLayout = {}
  const panelWidth = finitePositive(record.panelWidth, 200, 3000)
  const stageWidth = finitePositive(record.stageWidth, 200, 3000)
  const composerHeight = finitePositive(record.composerHeight, 48, 1200)
  const timelineHeight = finitePositive(record.timelineHeight, 100, 2400)
  if (panelWidth !== undefined) out.panelWidth = panelWidth
  if (stageWidth !== undefined) out.stageWidth = stageWidth
  if (composerHeight !== undefined) out.composerHeight = composerHeight
  if (timelineHeight !== undefined) out.timelineHeight = timelineHeight
  if (record.timelineByHand === true && timelineHeight !== undefined) out.timelineByHand = true
  if (typeof record.stageAspect === 'string' && /^\d{1,2}\.\d{3}$/.test(record.stageAspect)) out.stageAspect = record.stageAspect
  return out
}

export function parseReviewLayout(raw: string | null | undefined): StoredReviewLayout {
  if (!raw) return emptyReviewLayout()
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>
    if (!parsed || typeof parsed !== 'object') return emptyReviewLayout()
    return {
      landscape: sanitizeOrientation(parsed.landscape),
      portrait: sanitizeOrientation(parsed.portrait),
    }
  } catch {
    return emptyReviewLayout()
  }
}

export function readReviewLayout(storage: Pick<Storage, 'getItem'> | null | undefined = typeof localStorage !== 'undefined' ? localStorage : null): StoredReviewLayout {
  try {
    return parseReviewLayout(storage?.getItem(REVIEW_LAYOUT_KEY))
  } catch {
    return emptyReviewLayout()
  }
}

export function writeReviewLayout(
  layout: StoredReviewLayout,
  storage: Pick<Storage, 'setItem' | 'removeItem'> | null | undefined = typeof localStorage !== 'undefined' ? localStorage : null,
): void {
  try {
    if (!storage) return
    const empty = !hasCustomOrientationLayout(layout, 'landscape') && !hasCustomOrientationLayout(layout, 'portrait')
    if (empty) storage.removeItem(REVIEW_LAYOUT_KEY)
    else storage.setItem(REVIEW_LAYOUT_KEY, JSON.stringify(layout))
  } catch {
    /* Layout stays usable in memory when storage is unavailable. */
  }
}

export function hasCustomOrientationLayout(layout: StoredReviewLayout, orientation: ReviewOrientation): boolean {
  const entry = layout[orientation]
  if (orientation === 'portrait') {
    return entry.stageWidth !== undefined || entry.panelWidth !== undefined || entry.composerHeight !== undefined || entry.timelineHeight !== undefined
  }
  return entry.panelWidth !== undefined || entry.composerHeight !== undefined || entry.timelineHeight !== undefined
}

export function resetOrientationLayout(layout: StoredReviewLayout, orientation: ReviewOrientation): StoredReviewLayout {
  return { ...layout, [orientation]: {} }
}

/** Clamp landscape notes panel width or portrait video stage width to keep every pane usable. */
export function clampSplitWidth(orientation: ReviewOrientation, value: number, studioWidth: number): number {
  const usable = Math.max(640, studioWidth - SPLITTER_SIZE)
  if (orientation === 'portrait') {
    const min = 260
    const max = Math.max(min, Math.min(Math.round(usable * 0.62), usable - 380))
    return Math.round(Math.max(min, Math.min(max, value)))
  }
  const min = 260
  const max = Math.max(min, Math.min(Math.round(usable * 0.54), usable - 360))
  return Math.round(Math.max(min, Math.min(max, value)))
}

/** The picture keeps at least half of the studio's height, whatever sizes were saved on a taller screen. */
function stageReserve(usable: number): number {
  return Math.max(220, Math.round(usable * 0.5))
}

/** Clamp bottom composer height so the picture keeps its share and the timeline stays readable. */
export function clampComposerHeight(value: number, studioHeight: number, timelineHeight: number): number {
  const usable = Math.max(0, studioHeight - SPLITTER_SIZE * 2)
  const min = 56
  const max = Math.max(min, Math.min(280, Math.round(usable - timelineHeight - stageReserve(usable))))
  return Math.round(Math.max(min, Math.min(max, value)))
}

/** Clamp bottom timeline total height so ruler + tracks stay readable while the picture keeps its share. */
export function clampTimelineHeight(value: number, studioHeight: number, composerHeight: number): number {
  const usable = Math.max(0, studioHeight - SPLITTER_SIZE * 2)
  const min = 132
  const max = Math.max(min, Math.min(Math.round(usable * 0.4), Math.round(usable - composerHeight - stageReserve(usable))))
  return Math.round(Math.max(min, Math.min(max, value)))
}

/** The timeline's height that leaves the picture as tall as it was when the studio had `held`'s sizes. */
export function heldTimelineHeight(held: { studio: number; timeline: number }, studioHeight: number): number {
  return Math.round(Math.max(110, Math.min(studioHeight * 0.58, held.timeline + studioHeight - held.studio)))
}

/** The height that shows every track, up to the share of the studio a timeline may take; more tracks than that scroll. */
export function timelineFor(need: number, studioHeight: number): number {
  return Math.min(need, Math.round(studioHeight * 0.44))
}

/** The film's shape as a short key, so a dragged stage width applies only to films of that shape. */
export function aspectKey(width: number, height: number): string {
  return (width / height).toFixed(3)
}

/** Resolve safe pixel overrides for the active orientation against the current studio viewport size. */
export function resolveReviewLayout(
  layout: StoredReviewLayout,
  orientation: ReviewOrientation,
  bounds: StudioBounds,
): OrientationLayout {
  const entry = layout[orientation]
  const resolved: OrientationLayout = {}
  const w = bounds.width > 0 ? bounds.width : 1440
  const h = bounds.height > 0 ? bounds.height : 840
  if (orientation === 'portrait' && entry.stageWidth !== undefined) {
    resolved.stageWidth = clampSplitWidth('portrait', entry.stageWidth, w)
  }
  // An upright film's stage hugs its picture, so only a landscape film keeps a dragged notes width.
  if (orientation === 'landscape' && entry.panelWidth !== undefined) {
    resolved.panelWidth = clampSplitWidth('landscape', entry.panelWidth, w)
  }
  const estTimeline = entry.timelineHeight ?? Math.round(Math.max(176, Math.min(280, h * 0.24)))
  const estComposer = entry.composerHeight ?? 78
  if (entry.composerHeight !== undefined) {
    resolved.composerHeight = clampComposerHeight(entry.composerHeight, h, estTimeline)
  }
  if (entry.timelineHeight !== undefined) {
    resolved.timelineHeight = clampTimelineHeight(entry.timelineHeight, h, resolved.composerHeight ?? estComposer)
  }
  return resolved
}

/** Room the column beside an upright film keeps: the timeline's tools take about 620px in one row. */
const BESIDE_MIN_WIDTH = 660
/** Height the notes keep above the timeline beside an upright film. */
const NOTES_MIN_HEIGHT = 160

/** A film taller than it is wide stands in a full-height column of its own, with the notes and the timeline beside it. */
export function besideTimeline(width: number, height: number): boolean {
  return width > 0 && height > width
}

/** That column is as wide as the picture at the studio's full height, so the picture has no bars, while the column
 * beside it keeps room to work. */
export function uprightStageWidth(studioWidth: number, studioHeight: number, filmWidth: number, filmHeight: number): number {
  const fit = Math.round((studioHeight * filmWidth) / Math.max(1, filmHeight))
  const max = Math.max(240, studioWidth - SPLITTER_SIZE - px(BESIDE_MIN_WIDTH))
  return Math.max(240, Math.min(fit, max))
}

/** Beside an upright film the timeline shares its column with the notes and the request, so the notes keep a share. */
export function clampBesideTimelineHeight(value: number, studioHeight: number, composerHeight: number): number {
  const min = 132
  const max = Math.max(min, Math.round(studioHeight - composerHeight - SPLITTER_SIZE - px(NOTES_MIN_HEIGHT)))
  return Math.round(Math.max(min, Math.min(max, value)))
}

/** Room a time label on the timeline's ruler takes. */
const LABEL_ROOM = 48
const LABEL_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300]

/** The marks on the timeline's ruler, at the smallest step that leaves room for a label. A label too near the film's end
 * reads leftwards from its mark, so it never spills past the timeline; where that would run into the label before it, only
 * the mark stands, since the film's length is already written beside the playhead's time. */
export function rulerTicks(seconds: number, perSecond: number, width: number): { at: number; end: boolean; labelled: boolean }[] {
  const step = LABEL_STEPS.find((value) => value * perSecond >= 64) ?? 600
  return Array.from({ length: Math.floor(seconds / step) + 1 }, (_, index) => {
    const at = index * step
    const end = at > 0 && width - at * perSecond < LABEL_ROOM
    return { at, end, labelled: !end || step * perSecond >= 2 * LABEL_ROOM + 8 }
  })
}
