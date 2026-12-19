/** The arithmetic of slipping a shot: it keeps its place and length in the film, and shows an earlier
 * or later stretch of its footage. Positive frames are later in the footage, negative earlier. */

/** Frames slipped for a drag along the timeline. As with an editing app's slip tool, the footage follows
 * the pointer: dragging right brings in earlier footage, dragging left later footage. */
export function slipFromDrag(base: number, dx: number, perSecond: number, fps: number): number {
  if (!(perSecond > 0) || !(fps > 0)) return base
  return base - Math.round((dx / perSecond) * fps)
}

/** A slip kept inside the footage: no further than `earlier` frames back or `later` frames on. */
export function clampSlip(frames: number, earlier: number, later: number): number {
  const rounded = Math.round(frames)
  return Math.max(-Math.max(0, earlier), Math.min(Math.max(0, later), rounded)) || 0
}

/** Which end of the footage the slip has reached, if any. */
export function slipEdge(frames: number, earlier: number, later: number): 'start' | 'end' | 'both' | null {
  if (earlier <= 0 && later <= 0) return 'both'
  if (frames <= -earlier) return 'start'
  if (frames >= later) return 'end'
  return null
}

/** The slip as an editing app shows it: signed minutes, seconds and frames, as in +0:01:05. */
export function slipLabel(frames: number, fps: number): string {
  const base = Math.max(1, Math.round(fps))
  const sign = frames > 0 ? '+' : frames < 0 ? '−' : '±'
  const count = Math.abs(Math.round(frames))
  const seconds = Math.floor(count / base), rest = count % base
  return `${sign}${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}:${String(rest).padStart(2, '0')}`
}

/** Where the shot reads from in its footage after the slip, in seconds: its new first and last moments. */
export function slippedSource(sourceStart: number, frames: number, duration: number, fps: number): [number, number] {
  const from = sourceStart + frames / fps
  return [from, from + duration / fps]
}

/** The film's shape, and where a shot's picture is kept when its footage is another shape (0 to 1 each way). */
export type Shape = { aspect: number; x: number; y: number }

/**
 * The part of a source frame that fills the film's frame, as the export cuts it: scaled to cover, the rest cut
 * away around the kept point. Without a shape, the whole frame.
 */
export function coverCrop(width: number, height: number, shape?: Shape) {
  if (!shape || !(shape.aspect > 0) || !(width > 0) || !(height > 0)) return { x: 0, y: 0, width, height }
  const wide = width / height > shape.aspect
  const cropW = wide ? height * shape.aspect : width
  const cropH = wide ? height : width / shape.aspect
  return { x: (width - cropW) * shape.x, y: (height - cropH) * shape.y, width: cropW, height: cropH }
}

const SLIP_INTRO_SEEN = 'clipen.slip-intro-seen'
/** Whether this browser has already been shown, once, where to grab a shot to use another part of it. */
export function slipIntroSeen(): boolean { try { return localStorage.getItem(SLIP_INTRO_SEEN) === '1' } catch { return true } }
export function markSlipIntroSeen() { try { localStorage.setItem(SLIP_INTRO_SEEN, '1') } catch { /* It shows once more next time. */ } }
