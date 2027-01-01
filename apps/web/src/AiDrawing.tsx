import { t } from './i18n'
import { FrameWait } from './FrameWait'
import { useEffect, useRef, useState } from 'react'
import { draftingPage, getEditingFrame } from './api'
import type { Drafting, EditAgentTimeline, SavedGraphic } from './api'

type Props = { projectId: string; csrf: string; runId: string; timeline: EditAgentTimeline
  /** Where the graphic shows and sits, and how long it is. */
  drafting: Drafting
  /** The step that saved it, when its writing is replayed rather than watched live. */
  saved?: SavedGraphic
  /** How much of its page exists so far, in characters. */
  upto: number
  /** Laid over the picture of the AI's last saved step, which takes over once the drawing goes. */
  over?: boolean }

// A new page is asked for at most this often; the one showing stays until the next has drawn.
const REDRAW_MS = 150
const GIVE_UP_MS = 4000
// Its visible things (each element as it opens, each letter of its words) are drawn out over about this
// long, however fast they were written: an AI writes a short label in an instant.
const DRAW_MS = 2400
const TICK_MS = 100

/** A graphic drawn as its page is written: the page as far as it goes, playing over the picture
 * without it. A browser draws a page cut part way as far as it goes, so the frame fills in as the
 * AI writes its shapes, words and colours. */
export function AiDrawing({ projectId, csrf, runId, timeline, drafting, saved, upto, over = false }: Props) {
  const { width, height } = timeline.canvas
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const duration = drafting.duration_frames ?? Math.round(3 * fps)
  // Midway: past its entrance, before it leaves.
  const relative = Math.floor(duration / 2)
  const at = Math.min(timeline.duration_frames - 1, (drafting.start_frame ?? 0) + relative)
  const under = saved?.revisionId ?? drafting.revision_id ?? null
  const [still, setStill] = useState<string | null>(null)
  const [pages, setPages] = useState<{ shown: string; next: string }>({ shown: '', next: '' })
  const [scale, setScale] = useState(1)
  const surface = useRef<HTMLDivElement>(null)
  const frames = useRef<Record<string, HTMLIFrameElement | null>>({})
  const asked = useRef(0)
  const [shown, setShown] = useState(-1)
  // Once it is complete, the last cut is the whole page, scripts and all.
  const stops = drafting.done || saved ? [...(drafting.stops ?? []), drafting.length ?? upto] : drafting.stops ?? []
  const written = stops.filter((stop) => stop <= upto).length
  const paced = shown >= 0 ? stops[shown] : 0

  // One more visible thing at a time, at an even pace that keeps up with the writing. It starts once the
  // picture is there to draw on, so none of it is drawn out of sight.
  useEffect(() => {
    if (!still || shown >= written - 1) return
    const step = Math.max(1, Math.ceil(stops.length / (DRAW_MS / TICK_MS)))
    const timer = window.setTimeout(() => setShown((now) => Math.min(written - 1, now + step)), TICK_MS)
    return () => window.clearTimeout(timer)
  }, [still, shown, written, stops.length])

  useEffect(() => {
    if (!under) return
    const abort = new AbortController()
    // The picture under the graphic, without the graphic itself when the AI is redrawing one.
    getEditingFrame(csrf, projectId, runId, under, at, abort.signal, undefined, undefined, drafting.element_id ?? undefined)
      .then((value) => { if (!abort.signal.aborted) setStill(value.image_data_url) }).catch(() => undefined)
    return () => abort.abort()
  }, [csrf, projectId, runId, under, at, drafting.element_id])

  useEffect(() => {
    if (!paced) return
    const wanted = draftingPage(projectId, runId, paced, saved)
    if (wanted === pages.shown || pages.next) return
    const timer = window.setTimeout(() => { asked.current = Date.now(); setPages((last) => ({ ...last, next: wanted })) },
      Math.max(0, asked.current + REDRAW_MS - Date.now()))
    return () => window.clearTimeout(timer)
  }, [projectId, runId, paced, saved, pages])

  useEffect(() => {
    const element = surface.current
    if (!element) return
    const observer = new ResizeObserver(() => setScale(Math.min(element.clientWidth / width, element.clientHeight / height)))
    observer.observe(element)
    return () => observer.disconnect()
  }, [width, height])

  // A page that never draws (it broke part way) is dropped, so the next one can be asked for.
  useEffect(() => {
    if (!pages.next) return
    const timer = window.setTimeout(() => setPages((last) => ({ ...last, next: '' })), GIVE_UP_MS)
    return () => window.clearTimeout(timer)
  }, [pages.next])

  // A loaded page is stepped to its resting frame before it replaces the one showing, so it never flashes its first frame.
  useEffect(() => {
    function heard(event: MessageEvent) {
      const source = Object.entries(frames.current).find(([, frame]) => frame?.contentWindow === event.source)?.[0]
      const data = event.data as { clipenReady?: boolean; clipenFrame?: number } | null
      if (!source || source !== pages.next || !data || typeof data !== 'object') return
      if (data.clipenReady) frames.current[source]?.contentWindow?.postMessage({ frame: relative, fps }, '*')
      if (typeof data.clipenFrame === 'number') setPages({ shown: source, next: '' })
    }
    window.addEventListener('message', heard)
    return () => window.removeEventListener('message', heard)
  }, [pages, relative, fps])

  const x = drafting.x ?? 0, y = drafting.y ?? 0
  return <div className={`rv-ai-stage rv-ai-drawing${over ? ' is-over' : ''}`} ref={surface}>
    {still ? <img className="rv-ai-frame" decoding="sync" src={still} alt="" aria-hidden="true" /> : <FrameWait />}
    {/* The page waits for the picture it is drawn on. */}
    <div className="rv-ai-drawing-page" style={{ width, height, transform: `translate(-50%, -50%) scale(${scale})`, visibility: still ? 'visible' : 'hidden' }}>
      {[pages.shown, pages.next].filter(Boolean).map((src) => <iframe key={src} ref={(element) => { frames.current[src] = element }} src={src}
        title={t('AI 正在製作的畫面效果', 'The graphic the AI is drawing')} sandbox="allow-scripts" referrerPolicy="no-referrer" tabIndex={-1}
        style={{ width, height, left: x * width, top: y * height, opacity: src === pages.shown ? 1 : 0 }} />)}
    </div>
  </div>
}
