import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import { lastSign, mediaUrl, nextUnseen, shotsOf, stillUrl, tempoAt } from './aiMotion'
import type { CutShot } from './aiMotion'
import type { AiLive } from './aiLive'
import type { ProductionProgress } from './productionStages'

type Props = { projectId: string; runId: string; ai: AiLive; progress: ProductionProgress | null | undefined
  /** The change whose picture is on the stage under this; until it is there, what shows stays. */
  staged: number
  /** Something is being drawn on the picture right now, which goes first. */
  busy: boolean
  /** The frame the shot on screen begins at, for the playhead; null when none is. */
  onShot?: (frame: number | null) => void }
type Layer = { shot: CutShot; number: number; of: number; state: 'coming' | 'in' | 'out'
  /** Nothing was there for it to push away: it appears, and stays as it came when others have gone. */ alone: boolean }

// What each run has already shown, kept while the person is on another page.
const shownIn = new Map<string, Set<string>>()
const seenOf = (runId: string) => shownIn.get(runId) ?? shownIn.set(runId, new Set()).get(runId)!

// A change the AI made is looked at this long before the pass goes on.
const AFTER_CHANGE_MS = 2400
const SLIDE_MS = 600
const GIVE_UP_MS = 6000

/** While the AI thinks or checks: the shots of its cut that have not been on screen yet, each played once. When every one
 * had its turn the last stays, lifted and lit; nothing plays twice. A shot it changes shows as the change is made (AiStage). */
export function CutPass({ projectId, runId, ai, progress, staged, busy, onShot }: Props) {
  const [layers, setLayers] = useState<Layer[]>([])
  const shots = ai.timeline ? shotsOf(ai.timeline, ai.same) : []
  const read = useRef({ shots, busy, last: lastSign(progress) })
  useEffect(() => { read.current = { shots, busy, last: lastSign(progress) } })
  const since = useRef(0)
  const { step, frame, graphic } = ai
  // The AI changed something. A picture not seen before takes over; a change elsewhere (the music, a length) leaves the pass alone.
  useEffect(() => {
    if (frame === null || staged !== step) return
    const seen = seenOf(runId)
    const under = read.current.shots.find((shot) => shot.start <= frame && frame < shot.end)
    const known = !graphic && under !== undefined && seen.has(under.key)
    if (under) seen.add(under.key)
    if (known) return
    since.current = Date.now() + AFTER_CHANGE_MS
    setLayers([])
  }, [runId, step, staged, frame, graphic])
  useEffect(() => {
    const timer = window.setInterval(() => {
      const now = Date.now(), { shots: cut, busy: drawing, last } = read.current
      if (drawing || document.hidden || now < since.current || tempoAt(last, now) === 'quiet') return
      const seen = seenOf(runId), shot = nextUnseen(cut, seen)
      if (!shot) return
      seen.add(shot.key)
      // Held here until its picture is ready, then for as long as it plays.
      since.current = now + GIVE_UP_MS
      setLayers((value) => {
        const before = value.filter((layer) => layer.state === 'in')
        return [...before, { shot, number: cut.indexOf(shot) + 1, of: cut.length, state: 'coming', alone: !before.length }]
      })
    }, 300)
    return () => window.clearInterval(timer)
  }, [runId])
  const leaving = layers.some((layer) => layer.state === 'out')
  useEffect(() => {
    if (!leaving) return
    const timer = window.setTimeout(() => setLayers((value) => value.filter((layer) => layer.state !== 'out')), SLIDE_MS)
    return () => window.clearTimeout(timer)
  }, [leaving])
  function ready(shot: CutShot) {
    since.current = Date.now() + SLIDE_MS + playMs(shot)
    setLayers((value) => value.map((layer): Layer => layer.shot.key === shot.key ? { ...layer, state: 'in' } : layer.state === 'in' ? { ...layer, state: 'out' } : layer))
  }
  const now = layers.find((layer) => layer.state === 'in'), at = now?.shot.start ?? null
  // The cut may have grown since it came on.
  const place = now ? shots.findIndex((shot) => shot.key === now.shot.key) + 1 : 0, number = place || now?.number, of = place ? shots.length : now?.of
  useEffect(() => { onShot?.(at) }, [at]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onShot?.(null), []) // eslint-disable-line react-hooks/exhaustive-deps
  if (!layers.length) return null
  return <div className="ai-pass" aria-hidden="true">
    {layers.map((layer) => <PassShot key={layer.shot.key} projectId={projectId} shot={layer.shot} state={layer.state} alone={layer.alone} onReady={ready} />)}
    {now && <p key={now.shot.key}>{t(`鏡頭 ${number}／${of}`, `Shot ${number} of ${of}`)}</p>}
  </div>
}

/** How long a shot is on screen: as long as it is, within what is pleasant to look at. */
const playMs = (shot: CutShot) => Math.min(3500, Math.max(1500, shot.length * 1000))

/** The shot's first frame as a still, at once, and its footage playing over it as soon as the browser has it. Footage it
 * cannot play, or on a disk that takes too long to wake, stays a still; the stage is never empty in between. */
function PassShot({ projectId, shot, state, alone, onReady }: { projectId: string; shot: CutShot; state: Layer['state']; alone: boolean; onReady: (shot: CutShot) => void }) {
  const [plays, setPlays] = useState(true)
  const told = useRef(false)
  const tell = () => { if (told.current) return; told.current = true; onReady(shot) }
  useEffect(() => {
    if (state !== 'coming') return
    const timer = window.setTimeout(tell, GIVE_UP_MS / 2)
    return () => window.clearTimeout(timer)
  }, [state]) // eslint-disable-line react-hooks/exhaustive-deps
  const look = { objectPosition: `${shot.focus.x * 100}% ${shot.focus.y * 100}%` }
  return <div className={`ai-pass-shot is-${state}${alone ? ' is-first' : ''}`} data-shot={shot.key}>
    <img decoding="sync" style={look} src={stillUrl(projectId, shot.versionId, shot.from, 960)} alt="" onLoad={tell} />
    {plays && <video style={look} src={mediaUrl(projectId, shot.versionId)} muted playsInline preload="auto" onError={() => setPlays(false)}
      onLoadedMetadata={(event) => { event.currentTarget.currentTime = shot.from }}
      onSeeked={(event) => {
        if (!event.currentTarget.paused) return
        // A very short shot plays slower, so it is a look and not a flash.
        event.currentTarget.playbackRate = Math.max(.5, Math.min(1, shot.length * 1000 / playMs(shot)))
        if (event.currentTarget.currentTime < shot.from + shot.length - .1) void event.currentTarget.play().catch(() => undefined)
        tell()
      }}
      onTimeUpdate={(event) => { if (event.currentTarget.currentTime >= shot.from + shot.length - .04) event.currentTarget.pause() }} />}
  </div>
}
