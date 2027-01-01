import { useEffect, useMemo, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { pieceUrl } from './api'
import type { AiCall, Doing, EditAgentTimeline, FilmElement } from './api'
import { spotsOf, useWalk } from './doing'
import type { Stop } from './doing'
import { t } from './i18n'
import { clips } from './reviewModel'

/** What the timeline lights while the AI changes the film. swept: what its newest call changed, all at once, in the order of the film. */
export type AiAt = { looking: string[]; changed: string[]; gone: string[]; ready: string[]; swept: { key: number; ids: string[] } }
type Piece = { id: string; src: string; start: number; end: number }

/** Where the AI is in the film on the page, while it changes it: the lights on the timeline, the one place to show now, the
 * second it is at, and the changed shots that are there already. */
export function useAiAt(doing: Doing | null, timeline: EditAgentTimeline, elements: readonly FilmElement[], projectId: string, runId: string) {
  const calls = doing?.calls, last = calls?.at(-1)?.id
  const step = useWalk(calls, t), stop = step?.stop ?? null
  // Where the AI itself was last: that a shot was made is Clipen's own doing.
  const [own, setOwn] = useState<Stop | null>(null)
  // Not once it is over: the last stop stands a moment longer than what it is of.
  const mine = !calls ? null : stop && stop.kind !== 'made' ? stop : own
  if (mine !== own) setOwn(mine)
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  return useMemo(() => {
    if (!calls) return null
    const shots = clips(timeline), ids = shots.map((shot) => shot.item_id)
    const spots = spotsOf(calls, ids, elements), newest = calls.findLast((call) => call.is === 'at' && call.edits?.length)
    const pieces = Object.entries(spots.ready).flatMap(([id, call]): Piece[] => {
      const shot = shots.find((one) => one.item_id === id)!, seconds = shot.duration_frames / fps
      // One that became longer or shorter would not fit over the film there is: it comes with the new film.
      return Math.abs(call.seconds - seconds) > .04 ? [] : [{ id, src: pieceUrl(projectId, runId, call.piece), start: shot.start_frame / fps, end: shot.start_frame / fps + seconds }]
    })
    const at: AiAt = { looking: spots.looking, changed: spots.changed, gone: spots.gone, ready: Object.keys(spots.ready), swept: { key: newest?.id ?? 0, ids: newest ? spotsOf([newest], ids, elements).changed : [] } }
    return { at, pieces, stop, of: step?.of ?? 0, jump: step !== null && (step.ms >= 500 || step.last), pointed: own ? pointedAt(own, calls, ids, elements) : null, second: stop ? secondOf(stop, calls, shots.map((shot) => ({ start: shot.start_frame / fps, length: shot.duration_frames / fps })), elements, fps) : null, changedShots: ids.flatMap((id, n) => spots.changed.includes(id) ? [n + 1] : []) }
  }, [last, step, own, timeline, elements, Boolean(calls)]) // eslint-disable-line react-hooks/exhaustive-deps
}

/** The edit a stop is of. */
function editOf(stop: Stop, calls: readonly AiCall[]) {
  const [id, n] = stop.key.split('-').map(Number), call = calls.find((one) => one.id === id)
  return call?.is === 'at' ? call.edits?.[n] : undefined
}

/** What of the timeline a stop is about: the component that was changed, else its shot. drawn: a component that stands in the picture, by its
 * id: it is pointed at there. */
function pointedAt(stop: Stop, calls: readonly AiCall[], shots: readonly string[], elements: readonly FilmElement[]): { clips: string[]; drawn?: string } {
  const shot = stop.here ? shots[stop.here - 1] : undefined, edit = stop.kind === 'edit' ? editOf(stop, calls) : undefined
  // A new shot is not on the timeline yet: the one it comes after is.
  if (stop.away && edit) return { clips: shots.length ? [shots[Math.min(shots.length, Math.max(1, edit.n! - 1)) - 1]] : [] }
  if (!edit) return { clips: shot ? [shot] : [] }
  const first = edit.changes[0]
  const own = first ? spotsOf([{ id: 0, at: '', is: 'at', tool: '', edits: [{ ...edit, changes: [first] }] }], shots, elements).changed.filter((id) => id !== shot) : []
  const drawn = first?.what === 'layer' && first.is !== 'new' ? own[0] : undefined
  return { clips: [...own, ...(shot ? [shot] : [])], ...(drawn ? { drawn } : {}) }
}

/** The second that shows it best: the middle of a component that was changed, else a little into its shot. */
function secondOf(stop: Stop, calls: readonly AiCall[], shots: { start: number; length: number }[], elements: readonly FilmElement[], fps: number): number | null {
  const shot = stop.here ? shots[stop.here - 1] : undefined
  if (stop.kind === 'edit') {
    const edit = editOf(stop, calls), layer = edit?.changes[0]
    const one = layer?.what === 'layer' ? elements.find((each) => (each.shot ?? null) === edit!.shot && each.name === layer.name && each.kind !== 'shot') : undefined
    if (one) return (one.start_frame + one.duration_frames / 2) / fps
  }
  return shot ? shot.start + Math.min(.6, shot.length / 3) : null
}

/** The changed shots that are there already, each over its own place in the film that still plays: seen before the whole film is made. */
export function Pieces({ player, pieces, now }: { player: RefObject<HTMLVideoElement | null>; pieces: Piece[]; now: number }) {
  // The one that is on and the one that is next: no more are read than are about to be seen.
  const near = pieces.filter((piece) => piece.end > now - .3).sort((a, b) => a.start - b.start).slice(0, 2)
  return <>{near.map((piece) => <PieceOver key={piece.src} player={player} piece={piece} />)}</>
}

function PieceOver({ player, piece }: { player: RefObject<HTMLVideoElement | null>; piece: Piece }) {
  const over = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    let frame = 0
    const follow = () => {
      const film = player.current, own = over.current
      if (film && own) {
        const at = film.currentTime - piece.start, on = at >= -.001 && film.currentTime < piece.end - .001 && own.readyState >= 2
        if (own.classList.contains('is-on') !== on) own.classList.toggle('is-on', on)
        if (on && !film.paused) {
          if (own.paused) void own.play().catch(() => undefined)
          if (Math.abs(own.currentTime - at) > .12) own.currentTime = at
        } else {
          if (!own.paused) own.pause()
          if (on && Math.abs(own.currentTime - at) > .02 && !own.seeking) own.currentTime = at
        }
      }
      frame = window.requestAnimationFrame(follow)
    }
    follow()
    return () => window.cancelAnimationFrame(frame)
  }, [player, piece.start, piece.end])
  return <video ref={over} className="rv-piece" src={piece.src} muted playsInline preload="auto" aria-hidden="true" />
}
