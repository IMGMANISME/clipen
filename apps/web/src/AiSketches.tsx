import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import { getSketches, sketchFile } from './api'
import type { Sketch } from './api'

const POLL_MS = 1200
// A still is looked at this long; one in motion plays through. A backlog goes faster, one at a time all the same.
const STILL_MS = 1500
const MOST_MS = 5000
const HURRY_MS = 900
// Pictures of one still draft, one after another.
const TURN_MS = 750

/** The draft to show now: every one the AI looked at gets its turn, in order, also when several came in one call. */
export function useAiSketches(projectId: string, runId: string, enabled: boolean, fps: number): { now: Sketch | null; waiting: number; count: number } {
  const [rows, setRows] = useState<Sketch[]>([])
  const [at, setAt] = useState(-1)
  const began = useRef<number | null>(null)
  useEffect(() => {
    setRows([]); setAt(-1); began.current = null
    if (!enabled) return
    let cancelled = false, timer = 0
    async function read() {
      try {
        const { sketches } = await getSketches(projectId, runId)
        if (cancelled) return
        // Drafts from before this page was opened are not played again.
        if (began.current === null) { began.current = sketches.at(-1)?.id ?? -1; setAt(began.current) }
        setRows((last) => JSON.stringify(last) === JSON.stringify(sketches) ? last : sketches)
      } catch { /* A missed read is retried. */ }
      if (!cancelled) timer = window.setTimeout(read, POLL_MS)
    }
    void read()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [enabled, projectId, runId])
  const fresh = began.current === null ? [] : rows.filter((row) => row.id > began.current!)
  const waiting = fresh.filter((row) => row.id > at)
  const now = fresh.find((row) => row.id === at) ?? null
  const next = waiting[0]?.id
  const stay = !now ? 0 : waiting.length > 2 ? HURRY_MS : now.moves ? Math.min(MOST_MS, Math.max(STILL_MS, now.duration_frames / fps * 1000)) : STILL_MS
  useEffect(() => {
    if (next === undefined) return
    const timer = window.setTimeout(() => setAt(next), stay)
    return () => window.clearTimeout(timer)
  }, [next, stay])
  return { now: enabled ? now : null, waiting: waiting.length, count: fresh.length }
}

/** A draft over the shot it is for, as the AI saw it: its stills in turn, then in motion once that is drawn. */
export function AiSketch({ projectId, runId, sketch, waiting }: { projectId: string; runId: string; sketch: Sketch; waiting: number }) {
  const [turn, setTurn] = useState(0)
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setTurn(0); setPlaying(false) }, [sketch.id])
  useEffect(() => {
    if (playing || sketch.pictures < 2) return
    const timer = window.setInterval(() => setTurn((value) => (value + 1) % sketch.pictures), TURN_MS)
    return () => window.clearInterval(timer)
  }, [playing, sketch.id, sketch.pictures])
  const file = (name: string) => sketchFile(projectId, runId, `${String(sketch.id).padStart(4, '0')}${name}`)
  return <div className="rv-ai-stage rv-ai-sketch" key={sketch.id}>
    {Array.from({ length: sketch.pictures }, (_, index) => <img key={index} className={`rv-ai-frame${index === turn ? ' is-turn' : ''}`} src={file(`-${index}.jpg`)} alt="" />)}
    {sketch.moves && <video className={`rv-ai-frame${playing ? ' is-turn' : ''}`} src={file('.mp4')} muted loop autoPlay playsInline onPlaying={() => setPlaying(true)} />}
    <p className={`rv-ai-sketch-tag${sketch.placed ? ' is-placed' : ''}`} role="status">
      <strong>{sketch.placed ? t('已放進片子', 'In the film') : t(`草稿 ${sketch.draft}`, `Draft ${sketch.draft}`)}</strong>
      <span>{sketch.name}</span>
      {waiting > 0 && <em>{t(`後面還有 ${waiting} 張`, `${waiting} more to show`)}</em>}
    </p>
  </div>
}
