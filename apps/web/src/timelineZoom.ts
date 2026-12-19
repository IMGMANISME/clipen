/** Timeline zoom: 0 shows the whole film, each step doubles the scale, up to 64 times. */
export const ZOOM_MAX = 6

export function clampZoom(zoom: number): number {
  return Number.isFinite(zoom) ? Math.max(0, Math.min(ZOOM_MAX, zoom)) : 0
}

/** One press of + or −: to the next whole step, so a pinch that left the zoom between steps lands back on one. */
export function stepZoom(zoom: number, direction: 1 | -1): number {
  return clampZoom(direction > 0 ? Math.floor(zoom + 1e-6) + 1 : Math.ceil(zoom - 1e-6) - 1)
}

/** A Cmd/Ctrl wheel or a trackpad pinch: scrolling up (or spreading fingers) zooms in. Lines and pages count as more. */
export function wheelZoom(zoom: number, deltaY: number, deltaMode = 0): number {
  const pixels = deltaMode === 1 ? deltaY * 16 : deltaMode === 2 ? deltaY * 400 : deltaY
  // A mouse wheel moves about 100 px a notch, one step; a pinch sends many small moves, so each counts for more.
  return clampZoom(zoom - (Math.abs(pixels) < 40 ? pixels / 25 : pixels / 100))
}

/** Safari's pinch reports a scale from the gesture's start; doubling the scale is one zoom step. */
export function pinchZoom(startZoom: number, scale: number): number {
  return scale > 0 ? clampZoom(startZoom + Math.log2(scale)) : clampZoom(startZoom)
}

/**
 * The scroll position that keeps a moment (the playhead) at the same place on screen when the scale changes,
 * in pixels per second before and after.
 */
export function anchoredScroll(at: number, before: number, after: number, scroll: number, max: number): number {
  const onScreen = at * before - scroll
  return Math.max(0, Math.min(Math.max(0, max), at * after - onScreen))
}

/** How much the timeline is enlarged, for the toolbar: "2×", "2.8×", "64×". */
export function zoomFactor(zoom: number): string {
  const scale = 2 ** clampZoom(zoom)
  return scale >= 10 ? String(Math.round(scale)) : String(Math.round(scale * 10) / 10)
}
