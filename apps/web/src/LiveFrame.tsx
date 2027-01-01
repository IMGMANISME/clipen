import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { prepareLiveCut } from './api'
import type { ComponentDraft, EditAgentTimeline } from './api'
import { clamp } from './componentEdit'
import { StillFrame } from './ComponentEditor'
import { PAD_SECONDS, resumeAt } from './livePlayhead'

type Box = { x: number; y: number; width: number; height: number }
type Props = {
  projectId: string; csrf: string; runId: string; revisionId: string; timeline: EditAgentTimeline; frame: number
  /** Where the design starts and how long it shows, in film frames. */
  at: number; duration: number
  /** A film frame to hold on, paused, as when the graphic was grabbed on the picture; absent, it plays around the design. */
  hold?: number
} & (
  /** A graphic as the person's changes leave it, which they can drag. */
  | { component: ComponentDraft; /** Drawn with the brush: each change is drawn again, place and all. */ drawn?: boolean; onMove: (x: number, y: number) => void; limits: { x: number[]; y: number[] }; caption?: undefined }
  /** A caption as its design draws it: watched, not moved. */
  | { caption: string; captionDraft?: { text: string; delivery: string; emphasis: string[] }; component?: undefined; onMove?: undefined; limits?: undefined }
)

// How long a double-click on the picture waits for the graphics on screen to say where they draw.
const AIM_WAIT_MS = 4000
// The page is reloaded only once typing pauses this long; a move never reloads it.
const SETTLE_MS = 250
// What the brush drew takes the computer longer, so it waits until the person has let go.
const DRAWN_SETTLE_MS = 700
// How often the player asks whether the film without its text is ready, while the server makes it.
const CUT_POLL_MS = 1500

/** The draft as the page address carries it: base64url JSON, without the place, which moves the frame
 * instead; what the brush drew is drawn for its place, in the light there. */
function encode(component: ComponentDraft, placed = false) {
  const { x: _x, y: _y, ...rest } = component
  const bytes = new TextEncoder().encode(JSON.stringify(placed ? component : rest))
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

/** A free design or a caption playing live in the browser over the film without its text, as the person edits it.
 * It is the same web page Chrome draws the film from, sealed in its own frame and stepped to the
 * player's frame, so a move shows at once and new words or colours in a moment. Without a kept cut
 * (no render yet) it falls back to the still. */
export function LiveFrame(props: Props) {
  const { projectId, runId, revisionId, timeline, component, caption, at, duration, onMove, limits, hold } = props
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const { width, height } = timeline.canvas
  const base = `/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/live`
  const drawn = 'drawn' in props && Boolean(props.drawn)
  const draft = 'captionDraft' in props && props.captionDraft ? `&draft=${encode(props.captionDraft as unknown as ComponentDraft)}` : ''
  const wanted = caption ? `${base}/caption?revision=${encodeURIComponent(revisionId)}&item=${encodeURIComponent(caption)}${draft}`
    : `${base}/page?revision=${encodeURIComponent(revisionId)}&draft=${encode(component!, drawn)}`
  // The film without its text: playing, being made by the server (a still shows meanwhile), or not to be had.
  const [cutState, setCutState] = useState<{ revision: string; state: 'live' | 'preparing' | 'failed'; progress: number }>({ revision: revisionId, state: 'live', progress: 0 })
  const now = cutState.revision === revisionId ? cutState : { revision: revisionId, state: 'live' as const, progress: 0 }
  // Each time the cut becomes ready the player loads it again; a cut that keeps failing to play is given up on.
  const [attempt, setAttempt] = useState(0)
  // Two frames: the one showing, and the next one loading behind it until it is ready.
  const [pages, setPages] = useState<{ shown: string; next: string }>({ shown: '', next: wanted })
  // The change whose first single frame is on screen.
  const [soon, setSoon] = useState('')
  const [moment, setMoment] = useState(at + Math.floor(duration / 2))
  const [box, setBox] = useState<Box | null>(null)
  // What the button shows follows the player itself: it starts on its own (unless held on a frame), and stops
  // at the film's end as the main player does.
  const [playing, setPlaying] = useState(false)
  const [scale, setScale] = useState(1)
  const cut = useRef<HTMLVideoElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const frames = useRef<Record<string, HTMLIFrameElement | null>>({})
  const waiting = useRef(false)
  // Where the film was: a save loads the film of the new version, which carries on from here.
  const playhead = useRef<number | null>(null)
  const drag = useRef<{ x: number; y: number; clientX: number; clientY: number } | null>(null)
  const x = component?.x ?? 0, y = component?.y ?? 0
  // A design showing pieces of the film moves inside its page, so those pieces stay put; the page says so.
  const [anchored, setAnchored] = useState(false)
  const shift = useRef([x * width, y * height])
  useEffect(() => { shift.current = [x * width, y * height] }, [x, y, width, height])

  useEffect(() => {
    if (wanted === pages.next || wanted === pages.shown) return
    const timer = window.setTimeout(() => {
      const now = Math.round((playhead.current ?? 0) * fps)
      setMoment(cut.current?.paused && now >= at && now < at + duration ? now : at + Math.floor(duration / 2))
      setPages((last) => ({ ...last, next: wanted }))
    }, drawn ? DRAWN_SETTLE_MS : SETTLE_MS)
    return () => window.clearTimeout(timer)
  }, [wanted, pages, drawn, at, duration, fps])

  // The page's picture is the size of the film; it is shrunk to the player's width.
  useEffect(() => {
    const element = surface.current
    if (!element) return
    const observer = new ResizeObserver(() => setScale(element.clientWidth / width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [width])

  // Only the frames' own messages count: one is ready, or one has drawn a frame and says where it drew.
  useEffect(() => {
    function heard(event: MessageEvent) {
      const source = Object.entries(frames.current).find(([, frame]) => frame?.contentWindow === event.source)?.[0]
      const data = event.data as { clipenReady?: boolean; clipenFrame?: number; box?: Box | null; anchored?: boolean } | null
      if (!source || !data || typeof data !== 'object') return
      if (data.clipenReady && source === pages.next) { setPages({ shown: source, next: '' }); waiting.current = false }
      if (typeof data.clipenFrame === 'number' && source === pages.shown) {
        waiting.current = false
        setAnchored(Boolean(data.anchored))
        if (data.box === null || (data.box && [data.box.x, data.box.y, data.box.width, data.box.height].every(Number.isFinite))) setBox(data.box ?? null)
      }
    }
    window.addEventListener('message', heard)
    return () => window.removeEventListener('message', heard)
  }, [pages])

  // The film's clock drives the page: each painted frame of the player asks the page for the same frame.
  useEffect(() => {
    let handle = 0, last = ''
    const start = Math.max(0, at / fps - PAD_SECONDS), end = Math.min(timeline.duration_frames, at + duration) / fps + PAD_SECONDS
    function tick() {
      const video = cut.current, page = frames.current[pages.shown]
      // While a saved change loads the film again, the page keeps what it shows instead of hiding.
      if (video && video.readyState >= 1) {
        if (video.currentTime < start - .05 || video.currentTime >= end) video.currentTime = start
        playhead.current = video.currentTime
        const relative = Math.round(video.currentTime * fps) - at
        const visible = relative >= 0 && relative < duration
        if (page) page.style.visibility = visible ? 'visible' : 'hidden'
        // A drag asks again for the same frame, so a design that moves inside its page redraws.
        const asked = `${relative}|${shift.current.join(',')}`
        if (visible && page?.contentWindow && !waiting.current && asked !== last) {
          waiting.current = true; last = asked
          page.contentWindow.postMessage({ frame: relative, fps, shift: shift.current }, '*')
        }
      }
      handle = requestAnimationFrame(tick)
    }
    handle = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(handle)
  }, [at, duration, fps, timeline.duration_frames, pages.shown])


  // Without a cut kept by a preview or an export, the server makes one; the still shows until it is ready.
  const csrf = props.csrf
  useEffect(() => {
    if (now.state !== 'preparing') return
    let cancelled = false, timer = 0
    async function ask() {
      try {
        const value = await prepareLiveCut(csrf, projectId, runId, revisionId)
        if (cancelled) return
        if (value.state === 'ready') { setAttempt((n) => n + 1); setCutState({ revision: revisionId, state: 'live', progress: 0 }); return }
        if (value.state === 'failed') { setCutState({ revision: revisionId, state: 'failed', progress: 0 }); return }
        setCutState({ revision: revisionId, state: 'preparing', progress: value.progress ?? 0 })
        timer = window.setTimeout(ask, CUT_POLL_MS)
      } catch {
        if (!cancelled) setCutState({ revision: revisionId, state: 'failed', progress: 0 })
      }
    }
    void ask()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [now.state, csrf, projectId, runId, revisionId])

  if (now.state !== 'live') return <div className="rv-live-fallback"><StillFrame projectId={projectId} csrf={props.csrf} runId={runId} revisionId={revisionId} timeline={timeline} frame={props.frame}
    {...(component ? { component, onMove, limits } : {})} />
    <div className="rv-motion-badge" role="status"><span>{now.state === 'preparing'
      ? t(`準備中 ${Math.round(now.progress * 100)}%`, `Getting ready ${Math.round(now.progress * 100)}%`)
      : t('只能看靜態', 'Still only')}</span></div></div>

  function down(event: PointerEvent<HTMLDivElement>) {
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x, y, clientX: event.clientX, clientY: event.clientY }
  }
  function move(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current, rect = surface.current?.getBoundingClientRect()
    if (!start || !rect || !onMove || !limits) return
    onMove(clamp(start.x + (event.clientX - start.clientX) / rect.width, limits.x), clamp(start.y + (event.clientY - start.clientY) / rect.height, limits.y))
  }
  function nudge(event: KeyboardEvent<HTMLDivElement>) {
    if (!onMove || !limits) return
    const step = event.shiftKey ? .02 : .005
    const delta = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key]
    if (!delta) return
    event.preventDefault(); event.stopPropagation()
    onMove(clamp(x + delta[0], limits.x), clamp(y + delta[1], limits.y))
  }
  const ratio = width / height
  const redrawing = drawn && Boolean(pages.next)
  // One frame of a change first, then all of them: the computer draws them one after another.
  const loading = [pages.shown, redrawing && pages.shown && soon !== pages.next ? '' : pages.next].filter(Boolean)
  return <div className="rv-live" ref={surface} style={{ aspectRatio: `${width}/${height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${ratio}))` }}>
    <video key={attempt} ref={cut} src={`${base}/cut?revision=${encodeURIComponent(revisionId)}`} muted playsInline autoPlay={hold === undefined} preload="auto"
      onLoadedMetadata={(e) => { e.currentTarget.currentTime = hold !== undefined ? hold / fps : resumeAt(playhead.current, at, duration, fps) }} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}
      onError={() => setCutState({ revision: revisionId, state: attempt < 2 ? 'preparing' : 'failed', progress: 0 })} aria-label={t('畫面效果即時預覽', 'The graphic, live')} />
    <div className="rv-live-page" style={{ width, height, transform: `scale(${scale})` }}>
      {loading.map((src) => <iframe key={src} ref={(element) => { frames.current[src] = element }} src={src} title={t('畫面效果設計', 'Graphic design')}
        sandbox="allow-scripts" referrerPolicy="no-referrer" tabIndex={-1} scrolling="no"
        style={{ width, height, left: anchored ? 0 : x * width, top: anchored ? 0 : y * height, opacity: src === pages.shown ? 1 : 0 }} />)}
    </div>
    {/* One frame of the change is there long before all of them are. */}
    {redrawing && pages.shown && <div className={`rv-live-soon${playing && soon === pages.next ? ' is-behind' : ''}`} aria-hidden="true"><StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={revisionId} timeline={timeline}
      frame={moment} component={component} onShown={() => setSoon(pages.next)} /></div>}
    {box && onMove && !(redrawing && soon === pages.next && !playing) && <div className="rv-grab" role="slider" tabIndex={0} aria-label={t('畫面效果位置，拖曳或用方向鍵移動', 'Graphic position; drag or use the arrow keys')}
      aria-valuetext={t(`水平 ${Math.round(x * 100)}%，垂直 ${Math.round(y * 100)}%`, `${Math.round(x * 100)}% across, ${Math.round(y * 100)}% down`)}
      style={{ left: `${(box.x + (anchored ? 0 : x)) * 100}%`, top: `${(box.y + (anchored ? 0 : y)) * 100}%`, width: `${box.width * 100}%`, height: `${box.height * 100}%` }}
      onPointerDown={down} onPointerMove={move} onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }} onKeyDown={nudge} />}
    <div className="rv-motion-badge" role="status">
      <span>{redrawing ? t('重畫中…', 'Drawing again…') : pages.next && !pages.shown ? t('正在載入…', 'Loading…') : t('只看這個', 'This one only')}</span>
      <button type="button" onClick={() => { const video = cut.current; if (video) void (video.paused ? video.play().catch(() => undefined) : video.pause()) }}>{playing ? t('暫停', 'Pause') : t('播放', 'Play')}</button>
    </div>
  </div>
}

/** A graphic on screen at the paused frame, as its saved settings draw it. */
type Pickable = { id: string; label: string; draft: ComponentDraft; at: number; x: number; y: number }

/** Over the review player: each graphic on screen measures where it draws at this frame, in its own
 * hidden page, so double-clicking the picture opens the graphic drawn there without blocking single clicks or player controls. */
export function PickLayer({ projectId, runId, revisionId, timeline, frame, items, aim = null, onAim }: {
  projectId: string; runId: string; revisionId: string; timeline: EditAgentTimeline; frame: number; items: Pickable[]
  /** A point on the picture (0 to 1 across and down) that was double-clicked; onAim gets the graphic drawn there, if any. */
  aim?: { x: number; y: number } | null; onAim?: (id: string | null) => void
}) {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const { width, height } = timeline.canvas
  const base = `/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/live`
  const pages = items.map((item) => ({ ...item, src: `${base}/page?revision=${encodeURIComponent(revisionId)}&draft=${encode(item.draft)}` }))
  const [boxes, setBoxes] = useState<Record<string, Box | null>>({})
  // Pages of designs showing pieces of the film draw the move themselves, so their box is already moved.
  const [anchored, setAnchored] = useState<Record<string, boolean>>({})
  const moved = (page: { src: string; x: number; y: number }) => anchored[page.src] ? { x: 0, y: 0 } : { x: page.x, y: page.y }
  const [ready, setReady] = useState<string[]>([])
  const frames = useRef<Record<string, HTMLIFrameElement | null>>({})
  const surface = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(1)
  // The pages lie over the picture at its size, unseen: Chrome stops drawing a frame it thinks is hidden.
  useEffect(() => {
    const element = surface.current
    if (!element) return
    const observer = new ResizeObserver(() => setScale(element.clientWidth / width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [width])

  useEffect(() => {
    function heard(event: MessageEvent) {
      const src = Object.entries(frames.current).find(([, element]) => element?.contentWindow === event.source)?.[0]
      const data = event.data as { clipenReady?: boolean; clipenFrame?: number; box?: Box | null; anchored?: boolean } | null
      if (!src || !data || typeof data !== 'object') return
      if (data.clipenReady) setReady((last) => last.includes(src) ? last : [...last, src])
      if (typeof data.clipenFrame === 'number') {
        setBoxes((last) => ({ ...last, [src]: data.box ?? null }))
        setAnchored((last) => last[src] === Boolean(data.anchored) ? last : { ...last, [src]: Boolean(data.anchored) })
      }
    }
    window.addEventListener('message', heard)
    return () => window.removeEventListener('message', heard)
  }, [])
  // Each ready page is asked for the paused frame; a new frame asks again.
  const key = pages.map((page) => page.src).join('|')
  useEffect(() => {
    setBoxes({})
    pages.forEach((page) => {
      if (ready.includes(page.src)) frames.current[page.src]?.contentWindow?.postMessage({ frame: frame - page.at, fps, shift: [page.x * width, page.y * height] }, '*')
    })
  }, [frame, key, ready]) // eslint-disable-line react-hooks/exhaustive-deps

  // A double-click is answered once every graphic on screen has said where it draws, or after a wait;
  // where graphics overlap, the one drawn on top wins.
  const hit = () => [...pages].reverse().find((page) => {
    const box = boxes[page.src], { x, y } = moved(page)
    return box && aim && aim.x >= box.x + x && aim.x <= box.x + x + box.width && aim.y >= box.y + y && aim.y <= box.y + y + box.height
  })?.id ?? null
  useEffect(() => {
    if (aim && pages.every((page) => page.src in boxes)) onAim?.(hit())
  }, [aim, boxes]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!aim) return
    const timer = window.setTimeout(() => onAim?.(hit()), AIM_WAIT_MS)
    return () => window.clearTimeout(timer)
  }, [aim]) // eslint-disable-line react-hooks/exhaustive-deps

  const ratio = width / height
  return <div className="rv-pick" ref={surface} style={{ aspectRatio: `${width}/${height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${ratio}))` }}>
    <div className="rv-pick-pages" aria-hidden="true" style={{ width, height, transform: `scale(${scale})` }}>
      {pages.map((page) => <iframe key={page.src} ref={(element) => { frames.current[page.src] = element }} src={page.src} title="" sandbox="allow-scripts" referrerPolicy="no-referrer" tabIndex={-1} style={{ width, height }} />)}
    </div>
    {pages.map((page) => {
      const box = boxes[page.src], { x, y } = moved(page)
      return box && <div key={page.id} className="rv-pick-box" aria-hidden="true"
        style={{ left: `${(box.x + x) * 100}%`, top: `${(box.y + y) * 100}%`, width: `${box.width * 100}%`, height: `${box.height * 100}%` }} />
    })}
  </div>
}
