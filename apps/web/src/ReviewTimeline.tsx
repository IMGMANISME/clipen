import { t } from './i18n'
import { IconButton } from './Tip'
import { StudioIcon } from './StudioIcon'
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { PointerEvent } from 'react'
import type { EditAgentTimeline } from './api'
import { lanes } from './componentEdit'
import { clips, clock } from './reviewModel'
import { markSlipIntroSeen, slipEdge, slipFromDrag, slipIntroSeen } from './slipMath'
import { useSourceStills } from './sourceStills'
import { ZOOM_MAX, anchoredScroll, pinchZoom, stepZoom, wheelZoom, zoomFactor } from './timelineZoom'
import {
  categoryBaseName,
  clipLabel,
  groupComponentTracks,
  loadCustomTrackNames,
  saveCustomTrackNames,
  type PackableSpan,
  type TrackCategory,
} from './timelineTracks'
import { WINDOWS } from './system'

/** A clip label's real width, measured in the page's own font, so a label is shown wherever it truly fits. */
let labelContext: CanvasRenderingContext2D | null | undefined
function measureLabel(text: string): number {
  if (labelContext === undefined) {
    labelContext = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
    if (labelContext) labelContext.font = `500 14px ${getComputedStyle(document.body).fontFamily}`
  }
  return labelContext ? labelContext.measureText(text).width : Array.from(text).length * 14
}

type Span = {
  id: string
  start: number
  end: number
  label: string
  selectable?: boolean
  watchable?: boolean
  tone?: string
  kind?: string
  unchecked?: boolean
  sourceLane?: number
}
type Place = { id: string; start: number; end: number; lane: number }
type Note = { id: string; at: number | null; label: string; kind: string }
type HoverTip = { label: string; range: string; category: string; x: number; y: number; stale?: boolean; handle?: boolean }
type Props = { timeline: EditAgentTimeline; now: number; notes: Note[]; video: string | null; onSeek: (seconds: number) => void; selected?: string | null; onSelect?: (id: string) => void
  /** The graphic being edited, where it would sit now. */
  draft?: Place | null
  /** Dragging a graphic, stretching its ends or moving it to another lane; absent when graphics cannot be moved. */
  onPlace?: (id: string, start: number, duration: number, lane: number) => void
  /** Each graphic's look, so graphics of one kind share a colour on the timeline. */
  looks?: Record<string, { name: string; index: number }>
  /** Texts and graphics the AI never looked at in a rendered still of this version. */
  unreviewed?: string[]
  /** Captions the AI designed, which can be watched live; clicking one picks it. */
  liveCaptions?: string[]; onSelectCaption?: (id: string) => void
  /** The tool for changing which part of a shot's footage is used (Y), as an editing app's slip tool. */
  slipTool?: boolean; onSlipTool?: (on: boolean) => void
  /** The shot being changed: how far it has moved and can move each way in frames, where its footage starts in seconds, and its file. */
  slip?: { id: string; frames: number; earlier: number; later: number; sourceStart: number; src?: string; focus?: { x: number; y: number } } | null
  /** A shot dragged with the tool: the frames it should move, and on the first touch the film time under the pointer. */
  onSlipDrag?: (id: string, frames: number, at?: number) => void
  /** Saving or dropping the unsaved change, and whether a save is under way. */
  onSlipSave?: () => void; onSlipCancel?: () => void; slipBusy?: boolean
  /** A one-line note in the toolbar while the tool is on: the first-time hint, or why a press did nothing. */
  slipNote?: string
  /** Captions and graphics over a slipped shot that the AI has not redone yet: they may no longer match the picture. */
  stale?: string[]
  /** Where captions were before a slip took their speech out of the shot. */
  gone?: { id: string; start: number; end: number; text: string }[]
  /** Asking the AI to redo only what plays over the slipped shots. */
  redo?: { shots: number; items: number; disabled: boolean; onRedo: () => void }
  /** Graphics left from the retired built-in templates: kept in the film's data, never drawn, so not shown. */
  hidden?: string[]
  /** What the AI just added, drawn in from its start while it is added. */
  fresh?: string[]
  /** Quick button to drop a review note at the current playhead time. */
  onMark?: () => void
  markDisabled?: boolean
  /** Fires when the user starts or finishes scrubbing the timeline. */
  onScrubChange?: (scrubbing: boolean) => void }

const HEAD = 136
const EDGE = 7  // pixels at each end of a graphic that stretch it rather than move it
const SNAP = 8  // pixels within which an edge snaps to a cut or the playhead
const overlaps = (a: { start: number; end: number }, b: { start: number; end: number }) => a.start < b.end && b.start < a.end
const STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300]

/** Small stills of each shot, cut from the review film itself so nothing extra is rendered. */
function useThumbnails(source: string | null, times: number[], ratio: number) {
  const [thumbs, setThumbs] = useState<Record<number, string>>({})
  const key = times.join(',')
  useEffect(() => {
    if (!source || !times.length) return
    let cancelled = false
    const video = document.createElement('video')
    video.muted = true; video.preload = 'auto'; video.crossOrigin = 'anonymous'; video.src = source
    // A vertical film gets narrow stills rather than squashed wide ones.
    const canvas = document.createElement('canvas'); canvas.height = 63; canvas.width = Math.round(63 * ratio)
    const pen = canvas.getContext('2d')
    let index = 0
    const found: Record<number, string> = {}
    function next() {
      if (cancelled || index >= times.length) return
      video.currentTime = Math.min(times[index], Math.max(0, (video.duration || times[index]) - .05))
    }
    video.addEventListener('loadeddata', next)
    video.addEventListener('seeked', () => {
      if (cancelled || !pen) return
      try { pen.drawImage(video, 0, 0, canvas.width, canvas.height); found[index] = canvas.toDataURL('image/jpeg', .7) } catch { /* A frame that cannot be read stays blank. */ }
      index += 1
      // Publish in batches so the strip fills in without re-rendering on every still.
      if (index % 8 === 0 || index >= times.length) setThumbs({ ...found })
      next()
    })
    return () => { cancelled = true; video.removeAttribute('src'); video.load() }
  }, [source, key, ratio]) // eslint-disable-line react-hooks/exhaustive-deps
  return thumbs
}

/** An editing-app timeline under the review player: ruler, tracks, clips, note markers and a playhead. */
export function ReviewTimeline({ timeline, now, notes, video, onSeek, selected = null, onSelect, draft = null, onPlace, looks = {}, unreviewed = [], liveCaptions = [], onSelectCaption, slipTool = false, onSlipTool, slip = null, onSlipDrag, onSlipSave, onSlipCancel, slipBusy = false, slipNote = '', stale = [], gone = [], redo, hidden = [], fresh = [], onMark, markDisabled = false, onScrubChange }: Props) {
  const unchecked = new Set(unreviewed)
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const total = Math.max(1, timeline.duration_frames)
  const seconds = total / fps
  const scroller = useRef<HTMLDivElement>(null)
  const corner = useRef<HTMLDivElement>(null)
  const [headWidth, setHeadWidth] = useState(HEAD)
  const [viewport, setViewport] = useState(800)
  const [zoom, setZoom] = useState(0)  // 0 fits the whole film; each whole step doubles the scale, a pinch can stop between steps
  const dragging = useRef(false)
  const grab = useRef<{ id: string; mode: 'move' | 'left' | 'right'; x: number; y: number; row: number; from: Place; moved: boolean } | null>(null)
  // A shot or caption pressed: a click opens it, a drag scrubs through it like the empty timeline.
  const press = useRef<{ id: string; x: number; moved: boolean } | null>(null)
  // A shot held with the slip tool: where the press began and how far it had already slipped.
  const slipGrab = useRef<{ id: string; x: number; base: number } | null>(null)
  const slipping = slipTool && Boolean(onSlipDrag)
  const [slipHeld, setSlipHeld] = useState(false)
  const [moving, setMoving] = useState(false)
  const [scrubbing, setScrubbing] = useState(false)
  const scrubbingRef = useRef(false)
  const onScrubChangeRef = useRef(onScrubChange)
  onScrubChangeRef.current = onScrubChange
  function updateScrubbing(active: boolean) {
    if (scrubbingRef.current === active) return
    scrubbingRef.current = active
    setScrubbing(active)
    onScrubChangeRef.current?.(active)
  }
  useEffect(() => () => {
    if (scrubbingRef.current) {
      scrubbingRef.current = false
      onScrubChangeRef.current?.(false)
    }
  }, [])
  const [customNames, setCustomNames] = useState<Record<string, string>>(() => loadCustomTrackNames(timeline.timeline_id))
  const [editingTrack, setEditingTrack] = useState<string | null>(null)
  const [editingValue, setEditingValue] = useState('')
  const [hoverTip, setHoverTip] = useState<HoverTip | null>(null)
  // A shot's right-click menu, and the shot shown once to someone new where to grab it.
  const [menu, setMenu] = useState<{ id: string; x: number; y: number; at: number } | null>(null)
  const [intro, setIntro] = useState<string | null>(null)
  const root = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    setCustomNames(loadCustomTrackNames(timeline.timeline_id))
    setEditingTrack(null)
  }, [timeline.timeline_id])

  useEffect(() => {
    const element = scroller.current
    if (!element) return
    const sync = () => {
      const head = corner.current?.offsetWidth || HEAD
      setHeadWidth(head)
      setViewport(element.clientWidth - head)
    }
    sync()
    const observer = new ResizeObserver(sync)
    observer.observe(element)
    if (corner.current) observer.observe(corner.current)
    return () => observer.disconnect()
  }, [])
  const perSecond = (Math.max(200, viewport) / seconds) * 2 ** zoom
  const width = seconds * perSecond
  const x = (frame: number) => (frame / fps) * perSecond

  const shots: Span[] = clips(timeline).map((item, index) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, label: t(`鏡頭 ${index + 1}`, `Shot ${index + 1}`), watchable: slipping }))
  const label = (text?: string) => (text ?? '').replace(/\s+/g, ' ').trim()
  const look = (id: string) => looks[id] ? { kind: looks[id].name } : {}
  const captions: Span[] = timeline.tracks.filter((track) => (track.kind === 'title' || track.kind === 'graphic') && track.track_id === 'agent-subtitles')
    .flatMap((track) => track.items.map((item) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, label: label(item.text), unchecked: unchecked.has(item.item_id),
      watchable: Boolean(onSelectCaption) && liveCaptions.includes(item.item_id) })))

  // Backend lanes preserved for onPlace collision checks & drag lane mapping.
  const rawLanes = lanes(timeline)
  const graphics: PackableSpan[][] = rawLanes.map((track, laneIndex) =>
    track.items
      .filter((item) => item.item_id !== draft?.id && !hidden.includes(item.item_id))
      .map((item) => ({
        id: item.item_id,
        start: item.start_frame,
        end: item.start_frame + item.duration_frames,
        label: label(item.text) || looks[item.item_id]?.name || t('畫面效果', 'Graphic'),
        selectable: Boolean(onSelect),
        unchecked: unchecked.has(item.item_id),
        sourceLane: laneIndex,
        ...look(item.item_id),
      })),
  )
  if (draft) {
    const item = rawLanes.flatMap((track) => track.items).find((entry) => entry.item_id === draft.id)
    while (graphics.length <= draft.lane) graphics.push([])
    graphics[draft.lane].push({
      id: draft.id,
      start: draft.start,
      end: draft.end,
      label: label(item?.text) || looks[draft.id]?.name || t('畫面效果', 'Graphic'),
      selectable: true,
      sourceLane: draft.lane,
      ...look(draft.id),
    })
  }
  const used = rawLanes.length
  const free = (lane: number, place: Place) => !(graphics[lane] ?? []).some((span) => span.id !== place.id && overlaps(span, place))

  // Flatten all component items from legacy lanes and regroup semantically with interval packing.
  const allComponents: PackableSpan[] = graphics.flat()
  const groupedComponents = groupComponentTracks(allComponents, t)

  const music: Span[] = clips(timeline).flatMap((clip) => (clip.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers')
    .flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
    .map((layer, index) => {
      const start = clip.start_frame + Number(layer.start_frame ?? 0)
      return { id: `${clip.item_id}-${index}`, start, end: start + Number(layer.duration_frames ?? 0), label: t('配樂', 'Music') }
    }))

  const tracks: Array<{ id: string; defaultName: string; spans: Span[]; kind: string; category: TrackCategory }> = [
    ...groupedComponents.map((group) => ({
      id: group.id,
      defaultName: group.defaultName,
      spans: group.spans,
      kind: 'component',
      category: group.category,
    })),
    ...(captions.length || gone.length ? [{ id: 'v2', defaultName: categoryBaseName('caption', t), spans: captions, kind: 'caption', category: 'caption' as const }] : []),
    { id: 'v1', defaultName: categoryBaseName('shot', t), spans: shots, kind: 'shot', category: 'shot' as const },
    ...(music.length ? [{ id: 'a1', defaultName: categoryBaseName('music', t), spans: music, kind: 'music', category: 'music' as const }] : []),
  ]
  // Tracks carry the numbers an editing app gives them: picture tracks V1 upwards from the main picture, sound tracks A1 down.
  const pictureCount = tracks.filter((track) => track.kind !== 'music').length
  const codes: Record<string, string> = {}
  let pictureIndex = 0, soundIndex = 0
  for (const track of tracks) codes[track.id] = track.kind === 'music' ? `A${++soundIndex}` : `V${pictureCount - pictureIndex++}`

  function beginRename(trackId: string, currentName: string) {
    setEditingTrack(trackId)
    setEditingValue(currentName)
  }

  function commitRename(trackId: string, defaultName: string) {
    const trimmed = editingValue.trim()
    setCustomNames((prev) => {
      const next = { ...prev }
      if (!trimmed || trimmed === defaultName) delete next[trackId]
      else next[trackId] = trimmed
      saveCustomTrackNames(timeline.timeline_id, next)
      return next
    })
    setEditingTrack(null)
  }

  // Where the AI never looked, in film order, so a person can step through them.
  const unseen = [...allComponents, ...captions].filter((span) => span.unchecked).sort((a, b) => a.start - b.start)
  function nextUnseen() {
    const after = unseen.find((span) => span.start > Math.round(now * fps)) ?? unseen[0]
    if (after) onSeek(after.start / fps)
  }
  const thumbs = useThumbnails(video, shots.map((shot) => (shot.start + Math.min(fps, (shot.end - shot.start) / 2)) / fps), timeline.canvas.width / timeline.canvas.height)
  // The whole footage of the shot being changed, as a strip of stills cut at fixed places in it: dragging slides the strip
  // under the shot like a window over the footage, so the strip itself never has to be cut again while dragging.
  const slipShot = slip ? shots.find((shot) => shot.id === slip.id) : undefined
  const footage = slip && slipShot ? { seconds: (slip.earlier + (slipShot.end - slipShot.start) + slip.later) / fps, start: slip.sourceStart - slip.earlier / fps } : null
  // The stills are cut to the film's shape, as the export cuts the footage.
  const filmShape = timeline.canvas.width / timeline.canvas.height
  const tiles = footage ? Math.max(2, Math.min(48, Math.ceil((footage.seconds * perSecond) / (54 * filmShape)))) : 0
  const strip = useSourceStills(footage && slip?.src ? slip.src : null,
    footage ? Array.from({ length: tiles }, (_, index) => footage.start + ((index + .5) * footage.seconds) / tiles) : [], 63, 200,
    { aspect: filmShape, x: slip?.focus?.x ?? .5, y: slip?.focus?.y ?? .5 })
  // The one readout while a shot is being changed: which part of its footage it now uses, or that it has reached an end.
  const slipReadout = slip && slipShot ? (() => {
    const edge = slipEdge(slip.frames, slip.earlier, slip.later)
    const used = slip.sourceStart + slip.frames / fps, until = used + (slipShot.end - slipShot.start) / fps
    const text = edge === 'both' ? t('這個鏡頭已用到素材的頭尾', 'This shot already uses all its footage')
      : edge === 'start' && slip.frames < 0 ? t('已到素材開頭', 'Start of the footage')
      : edge === 'end' && slip.frames > 0 ? t('已到素材結尾', 'End of the footage')
      : t(`用素材 ${clock(used, true)}–${clock(until, true)}`, `Footage ${clock(used, true)}–${clock(until, true)}`)
    return { text, edge: Boolean(edge && (edge === 'both' || (edge === 'start' ? slip.frames < 0 : slip.frames > 0))), pending: slip.frames !== 0 && !slipHeld }
  })() : null
  const stripRow = footage && strip.stills.length ? <div className="nle-slip-strip" aria-hidden="true">
    {strip.stills.map((still, index) => still ? <img key={index} src={still} alt="" /> : <i key={index} />)}</div> : null

  // Ruler ticks: the smallest step that leaves room for a label.
  const step = STEPS.find((value) => value * perSecond >= 64) ?? 600
  const ticks = Array.from({ length: Math.floor(seconds / step) + 1 }, (_, index) => index * step)

  // A film with many graphic tracks still opens with its shots in view: they are what the rest sits on.
  useEffect(() => {
    const element = scroller.current
    const shot = element?.querySelector<HTMLElement>('.nle-track.is-shot')
    if (!element || !shot) return
    const bottom = shot.offsetTop + shot.offsetHeight
    if (bottom > element.scrollTop + element.clientHeight) element.scrollTop = bottom - element.clientHeight
  }, [timeline.timeline_id])

  const zoomNow = useRef(zoom)
  useEffect(() => { zoomNow.current = zoom }, [zoom])

  // Cmd/Ctrl with the wheel, or a trackpad pinch, zooms the timeline instead of the page. Chrome and Firefox report a
  // pinch as a wheel with Ctrl held; Safari reports it as a gesture with a scale. Both need a listener that may cancel.
  useEffect(() => {
    const element = scroller.current
    if (!element) return
    let pinchFrom = 0
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return
      event.preventDefault()
      setZoom((current) => wheelZoom(current, event.deltaY, event.deltaMode))
    }
    const gestureStart = (event: Event) => {
      event.preventDefault()
      pinchFrom = zoomNow.current
    }
    const gestureChange = (event: Event) => {
      event.preventDefault()
      const scale = (event as Event & { scale?: number }).scale ?? 1
      setZoom(pinchZoom(pinchFrom, scale))
    }
    element.addEventListener('wheel', wheel, { passive: false })
    element.addEventListener('gesturestart', gestureStart)
    element.addEventListener('gesturechange', gestureChange)
    return () => {
      element.removeEventListener('wheel', wheel)
      element.removeEventListener('gesturestart', gestureStart)
      element.removeEventListener('gesturechange', gestureChange)
    }
  }, [])

  // When the scale changes, keep the playhead where it was on screen, so zooming happens around it.
  const lastScale = useRef(perSecond)
  useLayoutEffect(() => {
    const element = scroller.current
    const before = lastScale.current
    lastScale.current = perSecond
    if (!element || before === perSecond) return
    const onScreen = now * before - element.scrollLeft
    if (onScreen < 0 || onScreen > element.clientWidth - headWidth) return
    element.scrollLeft = anchoredScroll(now, before, perSecond, element.scrollLeft, element.scrollWidth - element.clientWidth)
  }, [perSecond, now, headWidth])

  // Keep the playhead in view when the film plays or jumps past the visible part of a zoomed timeline.
  useEffect(() => {
    const element = scroller.current
    if (!element || dragging.current) return
    const head = now * perSecond
    if (head < element.scrollLeft || head > element.scrollLeft + element.clientWidth - headWidth - 40) element.scrollLeft = Math.max(0, head - 80)
  }, [now, perSecond, headWidth])

  function scrub(event: PointerEvent<HTMLDivElement>) {
    const element = scroller.current
    if (!element) return
    const left = element.getBoundingClientRect().left + headWidth - element.scrollLeft
    const value = Math.min(seconds - 1 / fps, Math.max(0, (event.clientX - left) / perSecond))
    onSeek(Math.round(value * fps) / fps)
  }
  /** Pressing a graphic: a click opens it; dragging moves it in time or to another lane, or stretches an end. */
  function hold(event: PointerEvent<HTMLDivElement>, pick: HTMLElement) {
    const id = pick.dataset.pick ?? ''
    const lane = graphics.findIndex((spans) => spans.some((span) => span.id === id))
    const span = graphics[lane]?.find((entry) => entry.id === id)
    if (!span) return
    setHoverTip(null)
    const box = pick.getBoundingClientRect(), offset = event.clientX - box.left
    const mode = !onPlace || box.width < EDGE * 3 ? 'move' : offset < EDGE ? 'left' : offset > box.width - EDGE ? 'right' : 'move'
    grab.current = { id, mode, x: event.clientX, y: event.clientY, row: pick.closest<HTMLElement>('.nle-track')?.offsetHeight ?? 30, from: { id, start: span.start, end: span.end, lane }, moved: false }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  /** Cuts, the playhead and the film's ends pull a dragged edge to them. */
  function snap(frame: number) {
    const marks = [0, total, Math.round(now * fps), ...shots.flatMap((shot) => [shot.start, shot.end])]
    const near = marks.reduce((best, mark) => Math.abs(mark - frame) < Math.abs(best - frame) ? mark : best, frame)
    return Math.abs(x(near) - x(frame)) <= SNAP ? near : frame
  }
  function drag(event: PointerEvent<HTMLDivElement>) {
    const held = grab.current
    if (!held || !onPlace) return
    const dx = event.clientX - held.x, dy = event.clientY - held.y
    if (!held.moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return
    if (!held.moved) { held.moved = true; setMoving(true); setHoverTip(null) }
    const frames = Math.round((dx / perSecond) * fps), { from } = held
    let start = from.start, end = from.end, lane = from.lane
    if (held.mode === 'left') start = Math.max(0, Math.min(end - 6, snap(from.start + frames)))
    else if (held.mode === 'right') end = Math.min(total, Math.max(start + 6, snap(from.end + frames)))
    else {
      const length = from.end - from.start
      // Whichever end is nearer a cut or the playhead pulls the graphic to it.
      const raw = from.start + frames, head = snap(raw) - raw, tail = snap(raw + length) - raw - length
      start = raw + (head && (!tail || Math.abs(head) <= Math.abs(tail)) ? head : tail)
      start = Math.max(0, Math.min(total - length, start)); end = start + length
      // Upward is a higher lane; one that is busy at that time is passed over for the next free one.
      const wanted = Math.max(0, Math.min(Math.max(0, graphics.length - 1), from.lane - Math.round(dy / held.row)))
      const place = { id: held.id, start, end, lane: wanted }
      lane = free(wanted, place) ? wanted : [...graphics.keys()].find((n) => n >= wanted && free(n, place)) ?? graphics.length
      // Empty lanes above the used ones are all the same new lane: the graphic lands on the first of them.
      lane = Math.min(lane, used)
    }
    onPlace(held.id, start, end - start, lane)
  }
  function release() {
    const held = grab.current, pressed = press.current, slid = slipGrab.current
    grab.current = null; press.current = null; slipGrab.current = null; dragging.current = false; updateScrubbing(false)
    if (pressed && !pressed.moved) onSelectCaption?.(pressed.id)
    if (slid) setSlipHeld(false)
    if (!held) return
    if (held.moved) setMoving(false)
    else onSelect?.(held.id)
  }

  function showClipTip(target: HTMLElement, span: Span, categoryLabel: string) {
    if (moving || dragging.current) return
    const rect = target.getBoundingClientRect()
    setHoverTip({
      label: span.label,
      range: `${clock(span.start / fps, true)} – ${clock(span.end / fps, true)}`,
      category: categoryLabel,
      stale: stale.includes(span.id),
      x: Math.max(16, Math.min(window.innerWidth - 16, rect.left + rect.width / 2)),
      y: Math.max(12, rect.top - 8),
    })
  }

  // Without the slip tool, a shot still offers its handle: grabbing it picks the tool up and slips at once.
  const offerSlip = !slipping && Boolean(onSlipDrag && onSlipTool)
  function startSlip(id: string, event: PointerEvent<HTMLDivElement>) {
    const base = slip?.id === id ? slip.frames : 0
    slipGrab.current = { id, x: event.clientX, base }
    const scroll = scroller.current
    const left = scroll ? scroll.getBoundingClientRect().left + headWidth - scroll.scrollLeft : 0
    setHoverTip(null); setIntro(null); setSlipHeld(true); onSlipDrag?.(id, base, Math.max(0, (event.clientX - left) / perSecond))
    if (!slipping) onSlipTool?.(true)
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function openSlip(id: string, at: number) {
    setMenu(null); setIntro(null)
    onSlipDrag?.(id, slip?.id === id ? slip.frames : 0, at)
    if (!slipping) onSlipTool?.(true)
  }
  const firstShot = shots[0]
  const shotTrack = tracks.find((track) => track.kind === 'shot')
  const shotTrackName = shotTrack ? (customNames[shotTrack.id] || shotTrack.defaultName) : ''
  const introId = offerSlip && firstShot ? firstShot.id : null
  const introLabel = firstShot?.label ?? ''
  const introRange = firstShot ? `${clock(firstShot.start / fps, true)} – ${clock(firstShot.end / fps, true)}` : ''
  useEffect(() => {
    if (!introId || slipIntroSeen()) return
    // Shown once, the first time the timeline is on screen: the first shot shows its handle and what it does.
    let shown: number | undefined
    const look = window.setInterval(() => {
      const element = root.current?.querySelector<HTMLElement>(`.nle-track.is-shot [data-id="${CSS.escape(introId)}"]`)
      if (!element || element.getClientRects().length === 0) return
      window.clearInterval(look)
      markSlipIntroSeen()
      setIntro(introId)
      const rect = element.getBoundingClientRect()
      setHoverTip({ label: introLabel, range: introRange, category: shotTrackName,
        x: Math.max(16, Math.min(window.innerWidth - 16, rect.left + rect.width / 2)), y: Math.max(12, rect.top - 8), handle: true })
      shown = window.setTimeout(() => { setIntro(null); setHoverTip((tip) => tip?.handle ? null : tip) }, 6000)
    }, 1000)
    return () => { window.clearInterval(look); if (shown !== undefined) { window.clearTimeout(shown); setIntro(null) } }
  }, [introId, introLabel, introRange, shotTrackName])
  useEffect(() => {
    if (!menu) return
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== 'Escape') return
      if (event.target instanceof Node && root.current?.ownerDocument.querySelector('.nle-menu')?.contains(event.target)) return
      if (event instanceof KeyboardEvent) event.preventDefault()
      setMenu(null)
    }
    window.addEventListener('pointerdown', close, true)
    window.addEventListener('keydown', close, true)
    window.addEventListener('scroll', close, true)
    return () => { window.removeEventListener('pointerdown', close, true); window.removeEventListener('keydown', close, true); window.removeEventListener('scroll', close, true) }
  }, [menu])

  return <div ref={root} className={`nle${slipping ? ' is-slip-tool' : ''}${slip ? ' has-slip' : ''}`}>
    <div className="nle-toolbar">
      <span className="nle-clock">{clock(now, true)}</span>
      <span className="nle-duration">/ {clock(seconds)}</span>
      {onMark && <button type="button" className="button secondary nle-mark-btn" disabled={markDisabled} onClick={onMark}>{t('＋ 記一筆', '+ Add note')}<kbd>M</kbd></button>}
      {onSlipTool && <IconButton tone="ghost" icon="slip" className={slipTool ? 'is-on' : ''} aria-pressed={slipTool}
        label={t('換用片段（Y）：長度和位置不變，換成素材裡的另一段', 'Use another part (Y): same length and place, another part of the footage')} onClick={() => onSlipTool(!slipTool)} />}
      {unseen.length > 0 && <span className="nle-unseen" data-tip={t('AI 這一版只看過部分畫面；虛線框的字幕與畫面效果它沒有看過，建議先檢查。', 'The AI looked at only part of this version; it never saw the dashed captions and graphics. Check them first.')}>
        <StudioIcon name="warning" size={16} /><span className="nle-unseen-key" aria-hidden="true" />{t(`AI 沒看過 ${unseen.length} 處`, `${unseen.length} the AI did not see`)}
        <IconButton tone="ghost" icon="next" label={t('跳到下一處', 'Next one')} onClick={nextUnseen} /></span>}
      {slipReadout ? <span className="nle-slip-bar">
        <span className={`nle-slip-readout${slipReadout.edge ? ' is-at-edge' : ''}`} role="status">{slipReadout.text}</span>
        {slipReadout.pending && onSlipSave && onSlipCancel && <>
        <span className="nle-slip-unsaved">{t('未儲存', 'Unsaved')}</span>
        <button type="button" className="button ghost" disabled={slipBusy} onClick={onSlipCancel}>{t('取消', 'Cancel')}<kbd>Esc</kbd></button>
        <button type="button" className="button primary" disabled={slipBusy} onClick={onSlipSave}>{slipBusy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}<kbd>↵</kbd></button></>}
      </span> : slipTool && slipNote ? <span className="nle-slip-bar is-note" role="status">{slipNote}</span>
        : redo ? <span className="nle-redo">
          <i className="nle-stale-dot" aria-hidden="true" />
          <span>{redo.items ? t(`${redo.items} 處可能要更新`, `${redo.items} may need updating`) : redo.shots > 1 ? t(`${redo.shots} 個鏡頭換過片段`, `${redo.shots} shots slipped`) : t('鏡頭換過片段', 'Shot slipped')}</span>
          <span className="tip-wrap" data-tip={t('只重做換過片段的鏡頭時間內的字幕、字卡和畫面效果，其他地方不動。按了會先確認。', 'Redoes only the captions, title cards and graphics during the slipped shots; nothing else changes. You confirm first.')}>
            <button type="button" className="button secondary" disabled={redo.disabled} onClick={redo.onRedo}>{redo.shots > 1 ? t(`請 AI 重做這 ${redo.shots} 段`, `Ask AI to redo these ${redo.shots}`) : t('請 AI 重做這段', 'Ask AI to redo this part')}</button></span>
        </span> : null}
      <span className="nle-zoom">
        <IconButton tone="ghost" icon="minus" label={zoom <= 0 ? t('已顯示整支影片，無法再縮小', 'Already showing the whole film') : t(`縮小（${WINDOWS ? 'Ctrl' : '⌘'}＋滾輪，或觸控板捏合）`, `Zoom out (${WINDOWS ? 'Ctrl' : '⌘'} + scroll, or pinch)`)} onClick={() => setZoom(stepZoom(zoom, -1))} disabled={zoom <= 0} />
        <input type="range" min={0} max={ZOOM_MAX} step={0.25} value={zoom} onChange={(event) => setZoom(Number(event.target.value))} aria-label={t('時間軸縮放', 'Timeline zoom')} aria-valuetext={zoom <= 0 ? t('顯示整支', 'Whole film') : `${zoomFactor(zoom)}×`} />
        <IconButton tone="ghost" icon="plus" label={zoom >= ZOOM_MAX ? t('已達最大縮放倍率', 'Maximum zoom reached') : t(`放大（${WINDOWS ? 'Ctrl' : '⌘'}＋滾輪，或觸控板捏合）`, `Zoom in (${WINDOWS ? 'Ctrl' : '⌘'} + scroll, or pinch)`)} onClick={() => setZoom(stepZoom(zoom, 1))} disabled={zoom >= ZOOM_MAX} />
        <span className="nle-zoom-hint">{zoom <= 0 ? t('顯示整支', 'Whole film') : zoom >= ZOOM_MAX ? t(`最大 ${zoomFactor(zoom)}×`, `Max ${zoomFactor(zoom)}×`) : t(`放大 ${zoomFactor(zoom)}×`, `${zoomFactor(zoom)}× zoom`)}</span>
        {/* Always pressable: at the whole-film scale it still brings the view back to the start. */}
        <IconButton tone="ghost" icon="fit" label={t('時間軸縮回整支影片', 'Fit the whole film in the timeline')} onClick={() => { setZoom(0); if (scroller.current) scroller.current.scrollLeft = 0 }} />
      </span>
    </div>
    <div className="nle-scroll" ref={scroller} onScroll={() => setHoverTip(null)}>
      <div className="nle-canvas" style={{ width: width + headWidth }}
        onPointerDown={(event) => {
          if ((event.target as HTMLElement).closest('.nle-heads, .nle-marker')) return
          if (intro) setIntro(null)
          const handle = (event.target as HTMLElement).closest<HTMLElement>('[data-slip-handle]')
          if (handle && onSlipDrag) { startSlip(handle.dataset.slipHandle!, event); return }
          // A graphic is picked for editing, or dragged, rather than scrubbed through.
          const pick = (event.target as HTMLElement).closest<HTMLElement>('[data-pick]')
          if (pick && onSelect) { hold(event, pick); return }
          // With the slip tool on, a shot is held and slipped in its footage as the pointer moves.
          const watch = (event.target as HTMLElement).closest<HTMLElement>('[data-watch]')
          if (watch?.dataset.shot && slipping) { startSlip(watch.dataset.watch!, event); return }
          // Captions are never dragged themselves: a press is a click that opens one, or the start of a scrub.
          if (watch && !watch.dataset.shot && onSelectCaption) press.current = { id: watch.dataset.watch!, x: event.clientX, moved: false }
          dragging.current = true; event.currentTarget.setPointerCapture(event.pointerId)
          if (!press.current) { updateScrubbing(true); scrub(event) } }}
        onPointerMove={(event) => {
          if (grab.current) { drag(event); return }
          const held = slipGrab.current
          if (held) { onSlipDrag?.(held.id, slipFromDrag(held.base, event.clientX - held.x, perSecond, fps)); return }
          const pressed = press.current
          if (pressed && !pressed.moved) { if (Math.abs(event.clientX - pressed.x) < 4) return; pressed.moved = true; updateScrubbing(true) }
          if (dragging.current) scrub(event) }}
        onPointerUp={release} onPointerCancel={release}>
        <div className="nle-ruler">
          <div className="nle-corner" ref={corner} />
          <div className="nle-ruler-track" style={{ width }}>
            {/* The last labels read leftwards from their mark, so the film's end never spills past the timeline. */}
            {ticks.map((tick) => <span key={tick} className={`nle-tick${width - tick * perSecond < 48 ? ' is-end' : ''}`} style={{ left: tick * perSecond }}>{clock(tick)}</span>)}
            {notes.filter((note) => note.at !== null).map((note) => <button type="button" key={note.id} className={`nle-marker is-${note.kind}`} style={{ left: (note.at ?? 0) * perSecond }}
              title={`${clock(note.at ?? 0)} ${note.label}`} aria-label={t(`跳到注記 ${clock(note.at ?? 0)}：${note.label}`, `Go to the note at ${clock(note.at ?? 0)}: ${note.label}`)} onClick={() => onSeek(note.at ?? 0)} />)}
          </div>
        </div>
        {tracks.map((track) => {
          const displayName = customNames[track.id] || track.defaultName
          const isEditing = editingTrack === track.id
          return <div className={`nle-track is-${track.kind}`} data-category={track.category} key={track.id}>
            <div className="nle-heads" data-category={track.category}>
              {isEditing ? (
                <input
                  type="text"
                  className="nle-head-input"
                  value={editingValue}
                  autoFocus
                  aria-label={t(`重新命名軌道：${track.defaultName}`, `Rename track: ${track.defaultName}`)}
                  onChange={(event) => setEditingValue(event.target.value)}
                  onBlur={() => commitRename(track.id, track.defaultName)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') commitRename(track.id, track.defaultName)
                    else if (event.key === 'Escape') setEditingTrack(null)
                  }}
                />
              ) : (
                <button
                  type="button"
                  className="nle-head-btn"
                  title={t(`${codes[track.id]} ${displayName}（點擊重新命名）`, `${codes[track.id]} ${displayName} (click to rename)`)}
                  onClick={() => beginRename(track.id, displayName)}
                >
                  <span className="nle-head-code">{codes[track.id]}</span>
                  <strong>{displayName}</strong>
                </button>
              )}
            </div>
            <div className="nle-lane" style={{ width }}>
              {(() => {
                const sorted = [...track.spans].sort((a, b) => a.start - b.start)
                // When every chip on a track would say the same word, its start time tells them apart.
                const alike = sorted.length > 1 && sorted.every((span) => span.label === sorted[0].label)
                return sorted.map((span, index) => {
                  const leftPx = x(span.start)
                  const rawWidth = Math.max(4, x(span.end) - leftPx)
                  const nextSpan = sorted[index + 1]
                  const room = nextSpan ? Math.max(rawWidth, x(nextSpan.start) - leftPx - 2) : Math.max(rawWidth, width - leftPx)
                  const visualWidth = track.kind === 'component' && !moving
                    ? Math.min(room, Math.max(rawWidth, 88))
                    : rawWidth
                  const slipped = track.kind === 'shot' && slip?.id === span.id ? slip : null
                  // A slipped shot shows its whole footage faintly around it, so the room left each way is plain.
                  const ghostLeft = slipped ? ((slipped.earlier + slipped.frames) / fps) * perSecond : 0
                  const ghostWidth = slipped ? visualWidth + ((slipped.earlier + slipped.later) / fps) * perSecond : 0
                  const ghost = slipped ? <span className="nle-slip-ghost" aria-hidden="true" style={{ left: leftPx - ghostLeft, width: ghostWidth }}>{stripRow}</span> : null
                  const pending = Boolean(slipped && slipped.frames !== 0 && !slipHeld)
                  return <Fragment key={span.id}>{ghost}<div
                    data-id={span.id}
                    data-category={track.category}
                    className={`nle-clip${span.selectable || span.watchable ? ' is-pickable' : ''}${span.selectable && onPlace ? ' is-movable' : ''}${span.id === selected ? ' is-selected' : ''}${span.unchecked ? ' is-unseen' : ''}${fresh.includes(span.id) ? ' is-ai-new' : ''}${slipped ? ' is-slipping' : ''}${pending ? ' is-slip-pending' : ''}${slipped && stripRow ? ' has-strip' : ''}${stale.includes(span.id) ? ' is-stale' : ''}`}
                    data-pick={span.selectable ? span.id : undefined}
                    data-watch={span.watchable ? span.id : undefined}
                    data-shot={track.kind === 'shot' && span.watchable ? '1' : undefined}
                    style={{ left: leftPx, width: visualWidth, ...(track.kind === 'shot' && thumbs[index] && !(slipped && stripRow) ? { backgroundImage: `url(${thumbs[index]})` } : {}) }}
                    onMouseEnter={(event) => showClipTip(event.currentTarget, span, displayName)}
                    onMouseLeave={() => setHoverTip(null)}
                    onContextMenu={track.kind === 'shot' && onSlipDrag && onSlipTool ? (event) => {
                      event.preventDefault(); setHoverTip(null)
                      setMenu({ id: span.id, x: event.clientX, y: event.clientY, at: span.start / fps })
                    } : undefined}
                    title={`${clock(span.start / fps)}–${clock(span.end / fps)} ［${displayName}］${span.label}${span.unchecked ? t('（AI 沒看過）', ' (the AI did not see this)') : ''}${stale.includes(span.id) ? t('（鏡頭換過片段，可能要更新）', ' (its shot was slipped; it may need updating)') : ''}`}>
                    {stale.includes(span.id) && <i className="nle-stale-dot" aria-hidden="true" />}
                    {slipped && stripRow && <div className="nle-slip-window" style={{ left: -ghostLeft, width: ghostWidth }}>{stripRow}</div>}
                    {!slipped && (() => {
                      // A narrow clip says what it can: "14" for 鏡頭 14, or a first letter; hovering shows the whole name.
                      const full = alike && track.kind !== 'shot' ? clock(span.start / fps) : span.label
                      const text = clipLabel(full, visualWidth, track.kind === 'shot', measureLabel)
                      return text ? <span className={text !== full ? 'is-short' : undefined}>{text}</span> : null
                    })()}
                    {track.kind === 'shot' && offerSlip && visualWidth >= 40 && <button type="button" tabIndex={-1} className={`nle-slip-handle${intro === span.id ? ' is-hinted' : ''}`} data-slip-handle={span.id}
                      aria-label={t(`換用片段：${span.label}（Y）`, `Use another part: ${span.label} (Y)`)}
                      onMouseEnter={() => setHoverTip((tip) => tip ? { ...tip, handle: true } : tip)}
                      // Pressed with the pointer, the timeline opens the shot and slips it as it moves; the keyboard has Y.
                      onMouseLeave={() => setHoverTip((tip) => tip ? { ...tip, handle: false } : tip)}>
                      <StudioIcon name="slip" size={16} /></button>}
                  </div>
                  </Fragment>
                })
              })()}
              {track.kind === 'caption' && gone.map((caption) => <span key={caption.id} className="nle-gone" role="img"
                style={{ left: x(caption.start), width: Math.max(4, x(caption.end) - x(caption.start)) }}
                aria-label={t(`原本的字幕「${caption.text}」已隨片段換掉`, `The original caption “${caption.text}” went with the old part`)}
                data-tip={t('原本的字幕已隨片段換掉', 'The original caption went with the old part')} />)}
            </div>
          </div>
        })}
        {/* The time itself is in the toolbar; the playhead only marks the place. */}
        <span className={`nle-playhead${scrubbing ? ' is-scrubbing' : ''}`} style={{ left: 0, transform: `translateX(${headWidth + now * perSecond}px)` }} aria-hidden="true" />
      </div>
    </div>
    {hoverTip && typeof document !== 'undefined' && createPortal(
      <div
        className="nle-clip-tooltip"
        role="tooltip"
        style={{ left: hoverTip.x, top: hoverTip.y }}
      >
        <div className="nle-clip-tooltip-meta">
          <span>{hoverTip.category}</span>
          <span>{hoverTip.range}</span>
        </div>
        <div className="nle-clip-tooltip-label">{hoverTip.label}</div>
        {hoverTip.stale && <div className="nle-clip-tooltip-stale">{t('鏡頭換過片段，可能要更新', 'Its shot was slipped; it may need updating')}</div>}
        {hoverTip.handle && <div className="nle-clip-tooltip-hint">{t('拖動換用片段', 'Drag to use another part')}<kbd>Y</kbd></div>}
      </div>,
      document.body,
    )}
    {menu && typeof document !== 'undefined' && createPortal(
      <div className="nle-menu" role="menu" style={{ left: Math.min(menu.x, window.innerWidth - 240), top: Math.min(menu.y, window.innerHeight - 56) }}>
        <button type="button" role="menuitem" autoFocus onClick={() => openSlip(menu.id, menu.at)}>
          <StudioIcon name="slip" size={16} />{t('換用片段', 'Use another part')}<kbd>Y</kbd></button>
      </div>,
      document.body,
    )}
  </div>
}
