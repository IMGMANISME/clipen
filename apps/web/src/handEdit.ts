/** Arranging by hand what stands on the timeline: where a thing comes to lie while it is dragged or pulled, and the shots in another order. */
import type { FilmElement, HandAhead } from './api'

export type Held = { mode: 'move' | 'left' | 'right'; start: number; end: number
  /** The first and the last frame of the shot it cannot leave. */ within?: [number, number]
  /** What is heard: how many frames more its file has before it and after it; without the second, nobody knows. */ room?: number[] }
export const SHORTEST = 6  // frames

/** Where something lies that is held and taken this many frames along. snap: pulls a frame to a cut or the playhead near it. */
export function dragged(held: Held, frames: number, total: number, snap: (frame: number) => number): { start: number; end: number } {
  const [first, last] = held.within ?? [0, total], [before, after] = held.room ?? []
  let { start, end } = held
  if (held.mode === 'left') start = Math.min(end - SHORTEST, Math.max(first, before === undefined ? first : start - before, snap(start + frames)))
  else if (held.mode === 'right') end = Math.max(start + SHORTEST, Math.min(last, after === undefined ? last : end + after, snap(end + frames)))
  else {
    const length = end - start, raw = start + frames
    // Whichever end is nearer a cut or the playhead pulls it there. What is heard may go on past the end of the film, and is cut off there.
    const head = snap(raw) - raw, tail = held.room ? 0 : snap(raw + length) - raw - length
    start = raw + (head && (!tail || Math.abs(head) <= Math.abs(tail)) ? head : tail)
    start = Math.max(first, Math.min(held.room ? last - SHORTEST : Math.max(first, last - length), start)); end = Math.min(last, start + length)
  }
  return { start, end }
}

/** The shots with one of them put where the pointer is: their order, and the frame of the cut it would come to stand at. */
export function reordered(shots: readonly { id: string; start: number; end: number }[], id: string, frame: number): { order: string[]; at: number } {
  const others = shots.filter((shot) => shot.id !== id), own = shots.find((shot) => shot.id === id)
  const n = others.filter((shot) => (shot.start + shot.end) / 2 < frame).length, order = others.map((shot) => shot.id)
  order.splice(n, 0, id)
  const next = others[n], before = others[n - 1]
  return { order, at: own && shots.indexOf(own) === n ? own.start : next ? next.start : before?.end ?? 0 }
}

/** The film's shots as they will stand once what was done by hand is in it: the same clips, told by the names the film has for them. */
export function clipsAhead<T extends { item_id: string; start_frame: number; duration_frames: number }>(clips: readonly T[], names: Record<string, string | undefined>, ahead: HandAhead): T[] {
  const of = new Map(clips.map((clip) => [names[clip.item_id], clip]))
  return ahead.shots.flatMap((shot) => { const clip = of.get(shot.name); return clip ? [{ ...clip, start_frame: shot.start_frame, duration_frames: shot.duration_frames }] : [] })
}

/** What a person may do to a thing themselves, as the film tells it (onefilm/elements.py, CAN). */
export const may = (one: FilmElement | undefined, what: 'gone' | 'when' | 'place' | 'words' | 'gain') => Boolean(one?.can?.includes(what)) && !one!.lacking && !one!.waiting
