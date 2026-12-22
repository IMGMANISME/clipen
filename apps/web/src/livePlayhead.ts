// The live preview plays from a moment before its graphic to a moment after, in seconds.
export const PAD_SECONDS = .5

/** Where the live film starts: where it was, when that is still around this graphic (after a save loads the
 * new version's film), otherwise a moment before the graphic appears. */
export function resumeAt(playhead: number | null, at: number, duration: number, fps: number): number {
  const start = Math.max(0, at / fps - PAD_SECONDS), end = (at + duration) / fps + PAD_SECONDS
  return playhead !== null && playhead >= start && playhead < end ? playhead : start
}
