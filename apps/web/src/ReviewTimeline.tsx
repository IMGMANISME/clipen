import { px, unit } from './size'
import { t } from './i18n'
import { IconButton } from './Tip'
import { StudioIcon } from './StudioIcon'
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { PointerEvent } from 'react'
import type { EditAgentTimeline, FilmEdit, FilmElement, SoundChange, Unsaid } from './api'
import { lanes } from './componentEdit'
import { clips, clock } from './reviewModel'
import { markSlipIntroSeen, slipEdge, slipFromDrag, slipIntroSeen } from './slipMath'
import { rulerTicks } from './reviewLayout'
import { missingFirst, withStills } from './aiMotion'
import { dragged, reordered } from './handEdit'
import type { Held } from './handEdit'
import { useSourceStills } from './sourceStills'
import { ZOOM_MAX, anchoredScroll, pinchZoom, stepZoom, wheelZoom, zoomFactor } from './timelineZoom'
import {
  categoryBaseName,
  clipLabel,
  elementSpans,
  groupComponentTracks,
  inLanes,
  labelBehind,
  loadCustomTrackNames,
  saveCustomTrackNames,
  type PackableSpan,
  type TrackCategory,
} from './timelineTracks'
import { WINDOWS } from './system'
import { EASE, arrive, calm } from './motion'
import type { AiAt } from './AiAt'

/** A clip label's real width at the page's plain size, measured in the page's own font, so a label is shown wherever it truly fits. */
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
  movable?: boolean
  sourceLane?: number
  painted?: boolean
  /** Why it cannot be changed by hand; clicking it says so. */
  fixed?: string
  /** Not in the picture yet: its shot is still being made. */
  waiting?: boolean
  /** What is drawn there could not be made. */
  lacking?: boolean
  about?: 'music' | 'picture'
  /** Heard, and changed by hand: how loud it is, in dB. */
  gain?: number
  /** What it does, with how much, and what of it the AI's last change made different. */
  facts?: string[]; changed?: string[]
  /** What a person may do to it themselves (handEdit.ts). */
  can?: readonly string[]; within?: [number, number]; room?: number[]; factKeys?: string[]
}
type Place = { id: string; start: number; end: number; lane: number }
type Note = { id: string; at: number | null; label: string; kind: string }
/** What a note to the AI is about: what it is called, when it is there (seconds), and the number of its shot. */
export type About = { kind: 'music' | 'picture'; label: string; start: number; end: number; shot: number | null }
type HoverTip = { label: string; range: string; stale?: boolean; handle?: boolean; changed?: boolean }
type Props = {
  /** Another timeline stands in its place for now; it keeps its zoom and where it was. */
  away?: boolean
  /** An earlier version: it is looked at and moved through, and is not changed from here. */
  asWas?: boolean
  /** What is drawn into a film made whole, listed beside its shots. */
  elements?: FilmElement[]; onSelectElement?: (id: string) => void; /** The pointer rests on a component: what it takes to open it can be had ready. */ onReachElement?: (id: string) => void; timeline: EditAgentTimeline; now: number; notes: Note[]; video: string | null; onSeek: (seconds: number) => void; selected?: string | null; onSelect?: (id: string) => void
  /** The graphic being edited, where it would sit now. */
  draft?: Place | null
  /** Dragging a graphic, stretching its ends or moving it to another lane; absent when graphics cannot be moved. */
  onPlace?: (id: string, start: number, duration: number, lane: number) => void
  /** Each graphic's look, so graphics of one kind share a colour on the timeline. */
  looks?: Record<string, { name: string; index: number }>
  /** Texts and graphics the AI never looked at in a rendered still of this version. */
  unreviewed?: string[]
  /** Passages painted into the picture itself: shown for what they are, never dragged or opened. */
  paintings?: string[]
  /** Leaves a note for the AI about something that cannot be changed by hand, at a moment in it (seconds). */
  onAskAi?: (id: string, at: number, about: About) => void
  /** What a person does to something that is heard; absent while nothing can be changed. Answers whether it is done. */
  onSound?: (id: string, said: SoundChange) => Promise<boolean>
  /** Something put at another time or made longer by hand. Answers once it stands there. */
  onWhen?: (id: string, start: number, duration: number) => Promise<unknown>
  /** Something taken out by hand; what: one thing a shot does with its footage. */
  onGone?: (id: string, what?: string) => void
  /** The shots in another order, and one of them pressed, at this second. */
  onOrder?: (order: string[]) => Promise<unknown>; onPickShot?: (id: string, at: number) => void
  /** What was done by hand is being made. */
  making?: boolean
  /** The timeline of the film that can be watched, where what was done by hand is not in it yet: its stills are of that. */
  watched?: EditAgentTimeline
  /** What the AI's last change made different in the film. */
  edits?: FilmEdit[]
  /** Makes the shots whose drawing did not come out once more, without the AI. */
  onMakeAgain?: () => void
  /** Cuts with something made of them, each opened by a press on its mark: the shot after it, and its frame. */
  joins?: { id: string; at: number }[]; onJoin?: (id: string) => void; joinOpen?: string | null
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
  /** Where something is said and stands in no caption, each opened by a press to be written. */
  unsaid?: Unsaid[]; onUnsaid?: (id: string) => void; unsaidOpen?: string | null
  /** The captions of what is said, as spoken or translated: which is shown, how far a change to the other is (0 to 1), and the press for it. */
  language?: { shown: 'spoken' | 'said'; both: boolean; turning: number | null; onTurn?: () => void } | null
  /** Asking the AI to redo only what plays over the slipped shots. */
  redo?: { shots: number; items: number; disabled: boolean; onRedo: () => void }
  /** Graphics left from the retired built-in templates: kept in the film's data, never drawn, so not shown. */
  hidden?: string[]
  /** Where the AI is while it changes the film. */
  aiAt?: AiAt
  /** The second the page went to by itself, following the AI. */
  heldAt?: number | null
  /** What the AI just added, drawn in from its start while it is added. */
  fresh?: string[]
  /** While the AI cuts there is no film of this cut to take stills from: a still of each shot's footage, by shot. */
  stills?: Record<string, string>
  /** The same of a version whose film is there, for a shot no still was cut of yet. */
  spare?: Record<string, string>
  /** What each shot shows, by its id, said the same in every version of the film (aiMotion.ts, shownBy). */
  known?: Record<string, string>
  /** Quick button to drop a review note at the current playhead time. */
  onMark?: () => void
  /** The player's own bar already says the time. */
  timed?: boolean
  markDisabled?: boolean
  /** Fires when the user starts or finishes scrubbing the timeline. */
  onScrubChange?: (scrubbing: boolean) => void }

const HEAD = 172
const EDGE = 7  // pixels at each end of a graphic that stretch it rather than move it
const SNAP = 8  // pixels within which an edge snaps to a cut or the playhead
const overlaps = (a: { start: number; end: number }, b: { start: number; end: number }) => a.start < b.end && b.start < a.end

/** Small stills of each shot, cut from the review film itself so nothing extra is rendered. What was cut stays: in the film's next
 * version a shot shows the still it had until there is one of that version, and a shot that has none yet is cut first. */
function useThumbnails(source: string | null, shots: { id: string; key?: string; at: number }[], ratio: number) {
  const [cut, setCut] = useState<Record<string, string>>({})
  const there = useRef(cut)
  useEffect(() => { there.current = cut }, [cut])
  const all = JSON.stringify(shots)
  useEffect(() => {
    if (!source || !shots.length) return
    let cancelled = false
    const video = document.createElement('video')
    video.muted = true; video.preload = 'auto'; video.crossOrigin = 'anonymous'; video.src = source
    // A vertical film gets narrow stills rather than squashed wide ones; on a tall screen a shot stands high on the timeline.
    const canvas = document.createElement('canvas'); canvas.height = 240; canvas.width = Math.round(240 * ratio)
    const pen = canvas.getContext('2d')
    const order = missingFirst(shots, there.current)
    let index = 0, told = 0
    const found: Record<string, string> = {}
    function next() {
      if (cancelled || index >= order.length) return
      video.currentTime = Math.min(order[index].at, Math.max(0, (video.duration || order[index].at) - .05))
    }
    video.addEventListener('loadeddata', next)
    video.addEventListener('seeked', () => {
      if (cancelled || !pen) return
      try {
        pen.drawImage(video, 0, 0, canvas.width, canvas.height)
        const { id, key } = order[index], still = canvas.toDataURL('image/jpeg', .7)
        found[id] = still
        if (key) found[key] = still
      } catch { /* A frame that cannot be read stays as it was. */ }
      index += 1
      // Published now and then, so the strip fills in without being drawn again for every still and a slow computer's does not wait.
      if (performance.now() - told > 250 || index >= order.length) { told = performance.now(); setCut((last) => withStills(last, { ...found }, index >= order.length)) }
      next()
    })
    return () => { cancelled = true; video.removeAttribute('src'); video.load() }
  }, [source, all, ratio]) // eslint-disable-line react-hooks/exhaustive-deps
  return (shot: { id: string; key?: string }) => cut[shot.id] ?? (shot.key ? cut[shot.key] : undefined)
}

/** An editing-app timeline under the review player: ruler, tracks, clips, note markers and a playhead. */
export function ReviewTimeline({ timeline, now, notes, video, onSeek, selected = null, onSelect, draft = null, onPlace, looks = {}, unreviewed = [], paintings = [], onAskAi, joins = [], onJoin, joinOpen = null, liveCaptions = [], onSelectCaption, slipTool = false, onSlipTool, slip = null, onSlipDrag, onSlipSave, onSlipCancel, slipBusy = false, slipNote = '', stale = [], unsaid = [], onUnsaid, unsaidOpen = null, language = null, gone = [], redo, hidden = [], fresh = [], aiAt, heldAt = null, stills, spare, known, onMark, markDisabled = false, onScrubChange, elements = [], edits, onSound, onMakeAgain, onSelectElement, onReachElement, timed = false, away = false, asWas = false, onWhen, onGone, onOrder, onPickShot, watched, making = false }: Props) {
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
  const press = useRef<{ id: string; x: number; moved: boolean; fixed?: HTMLElement } | null>(null)
  // A shot held with the slip tool: where the press began and how far it had already slipped.
  const slipGrab = useRef<{ id: string; x: number; base: number } | null>(null)
  const [tune, setTune] = useState<{ id: string; label: string; gain: number; was: number; at: number; about: About; element: HTMLElement } | null>(null)
  const tuning = useRef<HTMLDivElement>(null)
  const slipping = slipTool && Boolean(onSlipDrag)
  const [slipHeld, setSlipHeld] = useState(false)
  const [moving, setMoving] = useState(false)
  // Something of a film made whole held: what it does when it is only pressed, and where it lies while it is dragged and until it is so.
  const timeGrab = useRef<{ id: string; held: Held; x: number; moved: boolean; press: () => void } | null>(null)
  const [carried, setCarried] = useState<{ id: string; start: number; end: number } | null>(null)
  // A shot held: the order it would make, the cut it would stand at, and how far it is taken.
  const shotGrab = useRef<{ id: string; x: number; moved: boolean } | null>(null)
  const [taken, setTaken] = useState<{ id: string; by: number; at: number; order: string[] } | null>(null)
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
  // Something clicked that cannot be changed by hand: why, and how to have it changed.
  const [why, setWhy] = useState<{ id: string; label: string; reason: string; at: number; about: About; facts: string[]; changed: string[]; lacking?: boolean; /** It can be taken out, and what each of its facts is. */ gone: boolean; keys: string[]; x: number; y: number } | null>(null)
  const root = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    setCustomNames(loadCustomTrackNames(timeline.timeline_id))
    setEditingTrack(null)
  }, [timeline.timeline_id])

  useEffect(() => {
    const element = scroller.current
    if (!element) return
    const sync = () => {
      const head = corner.current?.offsetWidth || px(HEAD)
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

  const paintedWhy = t('要請 AI 改', 'Ask the AI to change it')
  const musicWhy = t('要請 AI 改', 'Ask the AI to change it')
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
        ...(paintings.includes(item.item_id) ? { painted: true, fixed: paintedWhy } : { selectable: Boolean(onSelect) }),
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
  const inPicture = elementSpans(elements, t, edits)
  const allComponents: PackableSpan[] = [...graphics.flat(), ...inPicture.spans]
  captions.push(...inPicture.captions)
  const groupedComponents = groupComponentTracks(allComponents, t)

  const music: Span[] = clips(timeline).flatMap((clip) => (clip.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers')
    .flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
    .map((layer, index) => {
      const start = clip.start_frame + Number(layer.start_frame ?? 0)
      return { id: `${clip.item_id}-${index}`, start, end: start + Number(layer.duration_frames ?? 0), label: t('配樂', 'Music'), fixed: musicWhy }
    }))
  music.push(...inPicture.music)
  const soundTracks = (['voice', 'effect'] as const).flatMap((category) => inLanes([...inPicture[category]].sort((a, b) => a.start - b.start)).map((spans, index) => ({
    id: `${category}-${index + 1}`, defaultName: `${categoryBaseName(category, t)}${index ? ` ${index + 1}` : ''}`, spans, kind: 'music', category })))
  const isHeard = (id: string) => elements.some((one) => one.id === id && one.tag !== undefined)

  const tracks: Array<{ id: string; defaultName: string; spans: Span[]; kind: string; category: TrackCategory }> = [
    ...groupedComponents.map((group) => ({ id: group.id, defaultName: group.defaultName, spans: group.spans, kind: 'component', category: group.category })),
    ...(captions.length || gone.length || unsaid.length ? [{ id: 'v2', defaultName: categoryBaseName('caption', t), spans: captions, kind: 'caption', category: 'caption' as const }] : []),
    { id: 'v1', defaultName: categoryBaseName('shot', t), spans: shots, kind: 'shot', category: 'shot' as const },
    ...(music.length ? [{ id: 'a1', defaultName: categoryBaseName('music', t), spans: music, kind: 'music', category: 'music' as const }] : []),
    ...soundTracks,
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
  const filmed = watched ? clips(watched).map((item) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames })) : shots
  const cutOf = useThumbnails(stills ? null : video, filmed.map((shot) => ({ id: shot.id, key: known?.[shot.id], at: (shot.start + Math.min(fps, (shot.end - shot.start) / 2)) / fps })), timeline.canvas.width / timeline.canvas.height)
  // Once the film is made its own stills take over, one by one as they are cut.
  const [held, setHeld] = useState(stills)
  if (stills && JSON.stringify(stills) !== JSON.stringify(held)) setHeld(stills)
  /** What a shot shows, the best of it first; the one under it is seen until that is read. */
  const pictures = (id: string) => {
    const some = [stills?.[id], cutOf({ id, key: known?.[id] }), held?.[id]].filter((one): one is string => Boolean(one)).slice(0, 2)
    return some.length || !spare?.[id] ? some : [spare[id]]
  }
  // Shots the AI lays down drop into their lane, one after another; the ones already there slide to their new place (motion.css).
  const laid = useRef(new Set<string>())
  const cut = stills ? shots.map((shot) => shot.id).join(' ') : ''
  useEffect(() => {
    if (!cut) { laid.current = new Set(); return }
    const added = cut.split(' ').filter((id) => !laid.current.has(id))
    const many = laid.current.size === 0
    laid.current = new Set(cut.split(' '))
    added.forEach((id, index) => arrive(root.current?.querySelector(`.is-shot .nle-clip:not(.is-ai-new)[data-id="${CSS.escape(id)}"]`), { opacity: 0, transform: 'translateY(-22px)' }, 480, many ? 120 + Math.min(index, 14) * 70 : 0))
  }, [cut])
  // What the AI is at: what it looks at has a thin line, what it changed is lit, and what one call changed rises once in the film's order.
  const lit = (id: string) => !aiAt ? '' : `${aiAt.changed.includes(id) ? ` is-at-edit${aiAt.gone.includes(id) ? ' is-at-gone' : ''}${aiAt.ready.includes(id) ? ' is-at-ready' : ''}` : ''}${aiAt.looking.includes(id) ? ' is-at-look' : ''}`
  const sweep = aiAt?.swept.key ?? 0
  useEffect(() => {
    if (!sweep || !aiAt || calm()) return
    const ids = aiAt.swept.ids, each = Math.min(120, 1100 / Math.max(1, ids.length))
    ids.forEach((id, index) => root.current?.querySelector(`.nle-clip[data-id="${CSS.escape(id)}"]`)?.animate(
      [{ transform: 'none' }, { transform: 'translateY(-6px)', offset: .4 }, { transform: 'none' }], { duration: 620, delay: index * each, easing: EASE }))
  }, [sweep]) // eslint-disable-line react-hooks/exhaustive-deps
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
    const text = edge === 'both' ? t('頭尾都到底了', 'All of its footage is used')
      : edge === 'start' && slip.frames < 0 ? t('已到素材開頭', 'Start of the footage')
      : edge === 'end' && slip.frames > 0 ? t('已到素材結尾', 'End of the footage')
      : t(`用素材 ${clock(used, true)}–${clock(until, true)}`, `Footage ${clock(used, true)}–${clock(until, true)}`)
    return { text, edge: Boolean(edge && (edge === 'both' || (edge === 'start' ? slip.frames < 0 : slip.frames > 0))), pending: slip.frames !== 0 && !slipHeld }
  })() : null
  const stripRow = footage && strip.stills.length ? <div className="nle-slip-strip" aria-hidden="true">
    {strip.stills.map((still, index) => still ? <img key={index} src={still} alt="" /> : <i key={index} />)}</div> : null

  const larger = unit()
  const ticks = rulerTicks(seconds, perSecond / larger, width / larger)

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
    // Where the page went by itself after the AI does not scroll away what the person has before them; its cursor says which way it is.
    if (heldAt !== null && Math.abs(now - heldAt) < .05) return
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
  /** Which end of a clip the pointer is at: there it is pulled longer or shorter, elsewhere it is moved. */
  const endAt = (box: DOMRect, clientX: number) => box.width < EDGE * 3 ? 'move' as const : clientX - box.left < EDGE ? 'left' as const : clientX > box.right - EDGE ? 'right' as const : 'move' as const
  /** Something of a film made whole is taken hold of: dragged it goes to another time, or gets longer or shorter; pressed it opens. */
  function holdInTime(event: PointerEvent<HTMLDivElement>, element: HTMLElement, span: Span, press: () => void) {
    timeGrab.current = { id: span.id, x: event.clientX, moved: false, press, held: { mode: endAt(element.getBoundingClientRect(), event.clientX), start: span.start, end: span.end, within: span.within, room: span.room } }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function dragInTime(event: PointerEvent<HTMLDivElement>) {
    const grabbed = timeGrab.current, dx = event.clientX - (grabbed?.x ?? 0)
    if (!grabbed || !grabbed.moved && Math.abs(dx) < 4) return
    if (!grabbed.moved) { grabbed.moved = true; setMoving(true); setHoverTip(null); setTune(null); setWhy(null) }
    setCarried({ id: grabbed.id, ...dragged(grabbed.held, Math.round((dx / perSecond) * fps), total, pulls(event)) })
  }
  function dropInTime() {
    const grabbed = timeGrab.current
    timeGrab.current = null; setMoving(false)
    if (!grabbed) return
    if (!grabbed.moved) { grabbed.press(); return }
    if (!carried || !onWhen || carried.start === grabbed.held.start && carried.end === grabbed.held.end) { setCarried(null); return }
    // It is as long as it was unless an end was pulled: what is cut off by the end of the film is told by its whole length.
    void onWhen(grabbed.id, carried.start, grabbed.held.mode === 'move' ? grabbed.held.end - grabbed.held.start : carried.end - carried.start).finally(() => setCarried(null))
  }
  function dragShot(event: PointerEvent<HTMLDivElement>) {
    const grabbed = shotGrab.current, dx = event.clientX - (grabbed?.x ?? 0), own = shots.find((shot) => shot.id === grabbed?.id)
    if (!grabbed || !own || !grabbed.moved && Math.abs(dx) < 4) return
    if (!grabbed.moved) { grabbed.moved = true; setMoving(true); setHoverTip(null) }
    const left = scroller.current ? scroller.current.getBoundingClientRect().left + headWidth - scroller.current.scrollLeft : 0
    setTaken({ id: grabbed.id, by: dx, ...reordered(shots, grabbed.id, ((event.clientX - left) / perSecond) * fps) })
  }
  function dropShot() {
    const grabbed = shotGrab.current
    shotGrab.current = null; setMoving(false)
    if (!grabbed) return
    if (!grabbed.moved) { const left = scroller.current ? scroller.current.getBoundingClientRect().left + headWidth - scroller.current.scrollLeft : 0; onPickShot?.(grabbed.id, Math.max(0, (grabbed.x - left) / perSecond)); return }
    if (!taken || !onOrder || taken.order.join() === shots.map((shot) => shot.id).join()) { setTaken(null); return }
    void onOrder(taken.order).finally(() => setTaken(null))
  }
  // Esc puts back what is held.
  useEffect(() => {
    if (!moving) return
    const back = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault(); event.stopPropagation()
      const own = grab.current
      if (own) onPlace?.(own.id, own.from.start, own.from.end - own.from.start, own.from.lane)
      grab.current = timeGrab.current = shotGrab.current = null
      setCarried(null); setTaken(null); setMoving(false)
    }
    window.addEventListener('keydown', back, true)
    return () => window.removeEventListener('keydown', back, true)
  }, [moving]) // eslint-disable-line react-hooks/exhaustive-deps
  /** Cuts, the playhead and the film's ends pull a dragged edge to them; with ⌘ or Ctrl nothing does. */
  const pulls = (event: PointerEvent<HTMLDivElement>) => event.metaKey || event.ctrlKey ? (frame: number) => frame : snap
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
    const { from } = held
    const { start, end } = dragged({ mode: held.mode, start: from.start, end: from.end }, Math.round((dx / perSecond) * fps), total, pulls(event))
    let lane = from.lane
    if (held.mode === 'move') {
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
    if (pressed && !pressed.moved) { if (pressed.fixed) explain(pressed.id, pressed.fixed, pressed.x); else if (elements.some((one) => one.id === pressed.id)) onSelectElement?.(pressed.id); else onSelectCaption?.(pressed.id) }
    if (slid) setSlipHeld(false)
    if (!held) return
    if (held.moved) setMoving(false)
    else onSelect?.(held.id)
  }

  /** Says why a clip cannot be changed by hand, beside it, with the way to have it changed. */
  function explain(id: string, element: HTMLElement, clientX: number) {
    const span = [...allComponents, ...captions, ...music, ...inPicture.voice, ...inPicture.effect].find((entry) => entry.id === id)
    if (!span?.fixed) return
    const rect = element.getBoundingClientRect()
    setHoverTip(null)
    setWhy({ id, label: span.label, reason: span.fixed, at: (span.start + span.end) / 2 / fps, facts: span.facts ?? [], changed: span.changed ?? [], lacking: span.lacking, gone: Boolean(onGone && span.can?.includes('gone')), keys: span.factKeys ?? [],
      about: { kind: span.about ?? (music.some((entry) => entry.id === id) ? 'music' : 'picture'), label: span.label, start: span.start / fps, end: span.end / fps, shot: shotAt(span) },
      x: Math.max(px(176), Math.min(window.innerWidth - px(176), clientX)), y: Math.max(12, rect.top - 8) })
  }
  /** Beside something that is heard: how loud it is, taking it out, and a note about it. */
  function openTune(id: string, element: HTMLElement) {
    const span = [...music, ...inPicture.voice, ...inPicture.effect].find((entry) => entry.id === id)
    if (!span) return
    const gain = span.gain ?? 0
    setHoverTip(null); setWhy(null)
    setTune({ id, label: span.label, gain, was: gain, at: (span.start + span.end) / 2 / fps, about: { kind: 'music', label: span.label, start: span.start / fps, end: span.end / fps, shot: null }, element })
  }
  // Over the tracks that are heard and beside the names: what is changed, what plays with it and which track it is on stay in sight.
  useLayoutEffect(() => {
    const panel = tuning.current, tracks = scroller.current
    if (!tune || !panel || !tracks) return
    const box = tracks.getBoundingClientRect(), clip = tune.element.getBoundingClientRect(), names = (corner.current?.getBoundingClientRect().right ?? box.left) + 8
    const first = tracks.querySelector('.nle-track.is-music')?.getBoundingClientRect().top ?? clip.top
    const right = Math.min(window.innerWidth - 12, box.right) - panel.offsetWidth
    panel.style.left = `${Math.max(12, Math.min(right, Math.max(names, clip.left)))}px`
    panel.style.top = `${Math.max(12, Math.max(box.top, first) - panel.offsetHeight - 8)}px`
  }, [tune?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // Delete or Backspace takes out what is open or picked, unless somebody is writing.
  const chosen = why ? why.gone ? why.id : null : tune ? tune.id : selected ?? joinOpen
  useEffect(() => {
    if (!onGone || !chosen || away) return
    const key = (event: KeyboardEvent) => {
      if (event.key !== 'Delete' && event.key !== 'Backspace' || event.metaKey || event.ctrlKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (target?.closest('input:not([type=range]):not([type=color]):not([type=checkbox]), textarea, select, [contenteditable="true"]') || document.querySelector('dialog[open], [aria-modal="true"]')) return
      event.preventDefault()
      setWhy(null); setTune(null); onGone(chosen)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [chosen, onGone, away])
  /** The number of the shot a thing begins in, or of none when it lies over several. */
  function shotAt(span: { start: number; end: number }) {
    const of = shots.findIndex((shot) => shot.start <= span.start + 1 && shot.end >= Math.min(span.end - 1, span.start + 2))
    return of >= 0 && shots[of].end >= span.end - 1 ? of + 1 : null
  }
  const resting = useRef<number | undefined>(undefined)
  function showClipTip(span: Span) {
    if (moving || dragging.current) return
    window.clearTimeout(resting.current)
    if (span.movable && onReachElement) resting.current = window.setTimeout(() => onReachElement(span.id), 150)
    setHoverTip({ label: span.label, range: `${clock(span.start / fps, true)} – ${clock(span.end / fps, true)}`, stale: stale.includes(span.id), changed: Boolean(span.changed?.length) })
  }

  function leaveClip() { window.clearTimeout(resting.current); setHoverTip(null) }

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
      setHoverTip({ label: introLabel, range: introRange, handle: true })
      shown = window.setTimeout(() => { setIntro(null); setHoverTip((tip) => tip?.handle ? null : tip) }, 6000)
    }, 1000)
    return () => { window.clearInterval(look); if (shown !== undefined) { window.clearTimeout(shown); setIntro(null) } }
  }, [introId, introLabel, introRange])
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

  useEffect(() => {
    if (!why) return
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== 'Escape') return
      if (event.target instanceof Node && root.current?.ownerDocument.querySelector('.nle-why')?.contains(event.target)) return
      if (event instanceof KeyboardEvent) { event.preventDefault(); event.stopPropagation() }
      setWhy(null)
    }
    window.addEventListener('pointerdown', close, true)
    window.addEventListener('keydown', close, true)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => { window.removeEventListener('pointerdown', close, true); window.removeEventListener('keydown', close, true); window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close) }
  }, [why])

  useEffect(() => {
    if (!tune) return
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== 'Escape') return
      if (event.target instanceof Node && root.current?.ownerDocument.querySelector('.nle-why')?.contains(event.target) && !(event instanceof KeyboardEvent)) return
      if (event instanceof KeyboardEvent) { event.preventDefault(); event.stopPropagation() }
      setTune(null)
    }
    window.addEventListener('pointerdown', close, true)
    window.addEventListener('keydown', close, true)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => { window.removeEventListener('pointerdown', close, true); window.removeEventListener('keydown', close, true); window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close) }
  }, [tune !== null]) // eslint-disable-line react-hooks/exhaustive-deps

  // While something is dragged, when it would be there is what counts.
  const ownSpan = carried && tracks.flatMap((track) => track.spans).find((span) => span.id === carried.id)
  const tip: HoverTip | null = carried && ownSpan ? { label: ownSpan.label, range: `${clock(carried.start / fps, true)} – ${clock(carried.end / fps, true)}` } : hoverTip
  return <div ref={root} inert={away} className={`nle${away ? ' is-away' : ''}${slipping ? ' is-slip-tool' : ''}${slip ? ' has-slip' : ''}`}>
    <div className="nle-toolbar">
      {!timed && <><span className="nle-clock">{clock(now, true)}</span>
      <span className="nle-duration">/ {clock(seconds)}</span></>}
      {onMark && <span className="tip-wrap" data-tip={t('記一筆（M）', 'Leave a note (M)')}><button type="button" className="button secondary nle-mark-btn" disabled={markDisabled} onClick={onMark}><StudioIcon name="edit" size={16} />{t('記一筆', 'Add note')}</button></span>}
      {onSlipTool && <IconButton tone="ghost" icon="slip" className={slipTool ? 'is-on' : ''} aria-pressed={slipTool}
        label={t('換片段（Y）', 'Use another part (Y)')} onClick={() => onSlipTool(!slipTool)} />}
      {unseen.length > 0 && <span className="nle-unseen" data-tip={t('虛線框是 AI 沒看過的', 'Dashed: the AI has not looked at these')}>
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
          <button type="button" className="button secondary" disabled={redo.disabled} onClick={redo.onRedo}>{t('請 AI 重做', 'Ask the AI to redo')}</button>
        </span> : null}
      {/* What the pointer is on is said here, in the free room of this row, so nothing is laid over the ruler or the tools. */}
      {tip && !why && !slipReadout ? <span className="nle-hover" aria-hidden="true">
        <strong>{tip.label}</strong><span>{tip.range}</span>
        {tip.stale && <em>{t('可能要更新', 'May need updating')}</em>}
        {tip.changed && <em>{t('這次改過', 'Changed this time')}</em>}</span>
        : <span className="nle-hover" />}
      {making && <span className="nle-making" role="status">{t('畫面更新中…', 'Updating the picture…')}</span>}
      <span className="nle-zoom">
        <IconButton tone="ghost" icon="minus" label={t(`縮小（${WINDOWS ? 'Ctrl' : '⌘'} 滾輪）`, `Zoom out (${WINDOWS ? 'Ctrl' : '⌘'} scroll)`)} onClick={() => setZoom(stepZoom(zoom, -1))} disabled={zoom <= 0} />
        <input type="range" min={0} max={ZOOM_MAX} step={0.25} value={zoom} onChange={(event) => setZoom(Number(event.target.value))} aria-label={t('時間軸縮放', 'Timeline zoom')} aria-valuetext={zoom <= 0 ? t('顯示整支', 'Whole film') : `${zoomFactor(zoom)}×`} />
        <IconButton tone="ghost" icon="plus" label={t(`放大（${WINDOWS ? 'Ctrl' : '⌘'} 滾輪）`, `Zoom in (${WINDOWS ? 'Ctrl' : '⌘'} scroll)`)} onClick={() => setZoom(stepZoom(zoom, 1))} disabled={zoom >= ZOOM_MAX} />
        {/* Always pressable: at the whole-film scale it still brings the view back to the start. */}
        <IconButton tone="ghost" icon="fit" label={t('看整支', 'See the whole film')} onClick={() => { setZoom(0); if (scroller.current) scroller.current.scrollLeft = 0 }} />
      </span>
    </div>
    {/* The whole film fits: there is nothing to scroll to sideways. Where scrollbars take room, one that came anyway made the other come,
        and the two went on and off by turns. */}
    <div className="nle-scroll" ref={scroller} style={zoom === 0 ? { overflowX: 'hidden' } : undefined} onScroll={() => setHoverTip(null)}>
      <div className="nle-canvas" style={{ width: width + headWidth }}
        onPointerDown={(event) => {
          if ((event.target as HTMLElement).closest('.nle-heads, .nle-marker, .nle-join, .nle-unsaid')) return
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
          if (watch && !watch.dataset.shot && (onSelectCaption || onSelectElement)) press.current = { id: watch.dataset.watch!, x: event.clientX, moved: false }
          // Something that is heard is dragged in time; a press opens how loud it is.
          const sound = (event.target as HTMLElement).closest<HTMLElement>('[data-sound]')
          if (sound) {
            const span = [...music, ...soundTracks.flatMap((track) => track.spans)].find((entry) => entry.id === sound.dataset.sound)
            if (span) { holdInTime(event, sound, span, () => openTune(span.id, sound)); return }
          }
          // So is what is drawn and what is said; a press opens it.
          const own = (event.target as HTMLElement).closest<HTMLElement>('[data-when]'), when = own && [...allComponents, ...captions].find((entry) => entry.id === own.dataset.when)
          if (own && when) { press.current = null; holdInTime(event, own, when, () => onSelectElement?.(when.id)); return }
          // A shot is taken to another place among the shots; a press picks it.
          const shot = (event.target as HTMLElement).closest<HTMLElement>('[data-order]')
          if (shot && onOrder) { shotGrab.current = { id: shot.dataset.order!, x: event.clientX, moved: false }; event.currentTarget.setPointerCapture(event.pointerId); return }
          const fixed = (event.target as HTMLElement).closest<HTMLElement>('[data-fixed]')
          if (fixed) press.current = { id: fixed.dataset.fixed!, x: event.clientX, moved: false, fixed }
          dragging.current = true; event.currentTarget.setPointerCapture(event.pointerId)
          if (!press.current) { updateScrubbing(true); scrub(event) } }}
        onPointerMove={(event) => {
          if (grab.current) { drag(event); return }
          if (timeGrab.current) { dragInTime(event); return }
          if (shotGrab.current) { dragShot(event); return }
          const held = slipGrab.current
          if (held) { onSlipDrag?.(held.id, slipFromDrag(held.base, event.clientX - held.x, perSecond, fps)); return }
          const pressed = press.current
          if (pressed && !pressed.moved) { if (Math.abs(event.clientX - pressed.x) < 4) return; pressed.moved = true; updateScrubbing(true) }
          if (dragging.current) scrub(event) }}
        onPointerUp={() => { if (timeGrab.current) dropInTime(); else if (shotGrab.current) dropShot(); else release() }} onPointerCancel={() => { timeGrab.current = shotGrab.current = null; setCarried(null); setTaken(null); setMoving(false); release() }}>
        <div className="nle-ruler">
          <div className="nle-corner" ref={corner} />
          <div className="nle-ruler-track" style={{ width }}>
            {ticks.map(({ at, end, labelled }) => <span key={at} className={`nle-tick${end ? ' is-end' : ''}`} style={{ left: at * perSecond }}>{labelled ? clock(at) : null}</span>)}
            {notes.filter((note) => note.at !== null).map((note) => <button type="button" key={note.id} className={`nle-marker is-${note.kind}`} style={{ left: (note.at ?? 0) * perSecond }}
              data-tip={`${clock(note.at ?? 0)} ${note.label}`} aria-label={t(`跳到注記 ${clock(note.at ?? 0)}：${note.label}`, `Go to the note at ${clock(note.at ?? 0)}: ${note.label}`)} onClick={() => onSeek(note.at ?? 0)} />)}
          </div>
        </div>
        {tracks.map((track) => {
          const displayName = customNames[track.id] || track.defaultName
          const isEditing = editingTrack === track.id
          const locked = track.category === 'painted' || (track.kind === 'music' && !(onSound && track.spans.some((span) => isHeard(span.id)))) || (track.kind !== 'shot' && track.kind !== 'music' && track.spans.length > 0 && track.spans.every((span) => span.fixed))
          return <div className={`nle-track is-${track.kind}${locked ? ' is-fixed' : ''}`} data-category={track.category} key={track.id}>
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
                  data-tip={t('改名', 'Rename')} aria-label={`${codes[track.id]} ${displayName}`}
                  onClick={() => beginRename(track.id, displayName)}
                >
                  <span className="nle-head-code">{codes[track.id]}</span>
                  <strong>{displayName}</strong>
                  {locked && <span className="nle-head-lock" role="img" aria-label={t('要請 AI 改', 'Ask the AI to change it')}><StudioIcon name="lock" size={16} /></span>}
                </button>
              )}
              {track.id === 'v2' && language && !isEditing && <button type="button" className="nle-language" disabled={!language.onTurn || language.turning !== null} onClick={language.onTurn}
                data-tip={language.turning !== null ? t('正在換字幕', 'Changing the captions') : language.shown === 'said' ? t('換成原文，不用 AI', 'Show as spoken, no AI needed') : language.both ? t('換成翻譯，不用 AI', 'Show the translation, no AI needed') : t('請 AI 翻譯，會用一點額度', 'Ask the AI to translate; uses some of your plan')}
                aria-label={language.shown === 'said' ? t('換成原文', 'Show as spoken') : t('換成翻譯', 'Translate')}>
                {language.turning !== null ? `${Math.round(language.turning * 100)}%` : language.shown === 'said' ? t('翻譯', 'Translated') : t('原文', 'As spoken')}</button>}
            </div>
            <div className="nle-lane" style={{ width }}>
              {(() => {
                const sorted = [...track.spans].sort((a, b) => a.start - b.start)
                // When every chip on a track would say the same word, its start time tells them apart; what a shot does is said even so.
                const alike = track.category !== 'shot_fx' && sorted.length > 1 && sorted.every((span) => span.label === sorted[0].label)
                return sorted.map((resting, index) => {
                  // While it is dragged it lies where the pointer has it, on the track it was on.
                  const span = carried?.id === resting.id ? { ...resting, ...carried } : resting
                  const leftPx = x(span.start)
                  const rawWidth = Math.max(4, x(span.end) - leftPx)
                  const nextSpan = sorted[index + 1]
                  // A clip is as long as it is on screen, never longer, so where it starts and ends can be trusted.
                  const visualWidth = rawWidth
                  const room = (nextSpan ? x(nextSpan.start) : width) - leftPx - rawWidth
                  // Where every clip of a track would say the same, its start time tells them apart.
                  const full = alike && track.kind !== 'shot' ? clock(span.start / fps) : span.label
                  const behind = track.kind === 'component' && !moving ? labelBehind(full, rawWidth / larger, room / larger, measureLabel) * larger : 0
                  const slipped = track.kind === 'shot' && slip?.id === span.id ? slip : null
                  // A slipped shot shows its whole footage faintly around it, so the room left each way is plain.
                  const ghostLeft = slipped ? ((slipped.earlier + slipped.frames) / fps) * perSecond : 0
                  const ghostWidth = slipped ? visualWidth + ((slipped.earlier + slipped.later) / fps) * perSecond : 0
                  const ghost = slipped ? <span className="nle-slip-ghost" aria-hidden="true" style={{ left: leftPx - ghostLeft, width: ghostWidth }}>{stripRow}</span> : null
                  const sound = track.kind === 'music' && Boolean(onSound) && isHeard(span.id)
                  const inTime = !sound && Boolean(onWhen) && Boolean(span.can?.includes('when')), ordered = track.kind === 'shot' && Boolean(onOrder) && !slipping && !span.watchable
                  const pending = Boolean(slipped && slipped.frames !== 0 && !slipHeld)
                  return <Fragment key={span.id}>{ghost}<div
                    data-id={span.id}
                    data-category={track.category}
                    className={`nle-clip${span.selectable || span.watchable || (span.movable && onSelectElement) || sound || ordered ? ' is-pickable' : ''}${span.selectable && onPlace || sound || inTime ? ' is-movable' : ''}${ordered ? ' is-ordered' : ''}${taken?.id === span.id ? ' is-taken' : ''}${carried?.id === span.id ? ' is-carried' : ''}${span.id === selected ? ' is-selected' : ''}${span.id === tune?.id ? ' is-tuned' : ''}${span.unchecked ? ' is-unseen' : ''}${fresh.includes(span.id) ? ' is-ai-new' : ''}${lit(span.id)}${slipped ? ' is-slipping' : ''}${pending ? ' is-slip-pending' : ''}${slipped && stripRow ? ' has-strip' : ''}${stale.includes(span.id) ? ' is-stale' : ''}${span.fixed && !sound ? ' is-fixed' : ''}${span.waiting ? ' is-waiting' : ''}${span.lacking ? ' is-lacking' : ''}${span.changed?.length ? ' is-changed' : ''}${track.kind === 'component' && rawWidth < EDGE * 3 ? ' is-thin' : ''}`}
                    data-fixed={span.fixed && !ghost && !sound ? span.id : undefined}
                    data-sound={sound ? span.id : undefined}
                    data-pick={span.selectable ? span.id : undefined}
                    data-when={inTime ? span.id : undefined}
                    data-order={ordered ? span.id : undefined}
                    data-watch={span.watchable || (span.movable && onSelectElement) ? span.id : undefined}
                    data-shot={track.kind === 'shot' && span.watchable ? '1' : undefined}
                    style={{ left: leftPx, width: visualWidth, ...(taken?.id === span.id ? { transform: `translateX(${taken.by}px)` } : {}), ...(track.kind === 'shot' && pictures(span.id).length > 0 && !(slipped && stripRow) ? { backgroundImage: pictures(span.id).map((one) => `url("${one}")`).join(', ') } : {}) }}
                    onMouseEnter={() => showClipTip(span)}
                    onMouseLeave={leaveClip}
                    onContextMenu={track.kind === 'shot' && onSlipDrag && onSlipTool ? (event) => {
                      event.preventDefault(); setHoverTip(null)
                      setMenu({ id: span.id, x: event.clientX, y: event.clientY, at: span.start / fps })
                    } : undefined}
                    aria-label={`${clock(span.start / fps)}–${clock(span.end / fps)} ［${displayName}］${span.label}${span.fixed && !sound ? t('（不能直接改）', ' (not editable here)') : ''}${span.unchecked ? t('（AI 沒看過）', ' (the AI did not see this)') : ''}${stale.includes(span.id) ? t('（要更新）', ' (needs updating)') : ''}`}>
                    {stale.includes(span.id) && <i className="nle-stale-dot" aria-hidden="true" />}
                    {slipped && stripRow && <div className="nle-slip-window" style={{ left: -ghostLeft, width: ghostWidth }}>{stripRow}</div>}
                    {!slipped && !behind && (() => {
                      // A narrow clip says what it can: "14" for 鏡頭 14, or a first letter; hovering shows the whole name.
                      const text = clipLabel(full, visualWidth / larger, track.kind === 'shot', measureLabel)
                      return text ? <span className={text !== full ? 'is-short' : undefined}>{text}</span> : null
                    })()}
                    {track.kind === 'shot' && offerSlip && visualWidth >= 40 && <button type="button" tabIndex={-1} className={`nle-slip-handle${intro === span.id ? ' is-hinted' : ''}`} data-slip-handle={span.id}
                      aria-label={t(`換用片段：${span.label}（Y）`, `Use another part: ${span.label} (Y)`)}
                      onMouseEnter={() => setHoverTip((tip) => tip ? { ...tip, handle: true } : tip)}
                      // Pressed with the pointer, the timeline opens the shot and slips it as it moves; the keyboard has Y.
                      onMouseLeave={() => setHoverTip((tip) => tip ? { ...tip, handle: false } : tip)}>
                      <StudioIcon name="slip" size={16} /></button>}
                  </div>
                  {/* Its name is the clip's own: pressed, it opens the same thing. */}
                  {behind > 0 && <span className={`nle-clip-name${span.id === selected ? ' is-selected' : ''}`} aria-hidden="true" style={{ left: leftPx + rawWidth, width: behind + 4 }}
                    data-pick={span.selectable ? span.id : undefined} data-watch={span.watchable || (span.movable && onSelectElement) ? span.id : undefined} data-fixed={span.fixed ? span.id : undefined}
                    onMouseEnter={() => showClipTip(span)} onMouseLeave={leaveClip}>{full}</span>}
                  </Fragment>
                })
              })()}
              {track.kind === 'shot' && taken && <i className="nle-drop" aria-hidden="true" style={{ left: x(taken.at) }} />}
              {track.kind === 'shot' && joins.map(({ id, at }) => <button key={id} type="button" className={`nle-join${joinOpen === id ? ' is-open' : ''}`} style={{ left: x(at) }} disabled={!onJoin}
                aria-pressed={joinOpen === id} aria-label={t(`${clock(at / fps)} 的接法，點一下調整`, `How the shots join at ${clock(at / fps)}; press to change it`)}
                onClick={() => onJoin?.(id)} />)}
              {track.kind === 'caption' && gone.map((caption) => <span key={caption.id} className="nle-gone" role="img"
                style={{ left: x(caption.start), width: Math.max(4, x(caption.end) - x(caption.start)) }}
                aria-label={t(`原本的字幕「${caption.text}」已隨片段換掉`, `The original caption “${caption.text}” went with the old part`)} />)}
              {track.kind === 'caption' && unsaid.map((one) => {
                const long = Math.max(8, x(one.start_frame + one.duration_frames) - x(one.start_frame)), said = t('沒上字幕', 'No caption')
                return <button key={one.id} type="button" className={`nle-unsaid${unsaidOpen === one.id ? ' is-open' : ''}`} style={{ left: x(one.start_frame), width: long }} disabled={!onUnsaid}
                  aria-label={t(`${clock(one.start_frame / fps)} 有講話，沒上字幕`, `Something is said at ${clock(one.start_frame / fps)} without a caption`)}
                  data-tip={t('沒上字幕，點一下補', 'No caption; press to add')} onClick={() => onUnsaid?.(one.id)}>{long > (measureLabel(said) + 10) * larger ? said : long > 16 * larger ? '+' : ''}</button>
              })}
            </div>
          </div>
        })}
        {/* The time itself is in the toolbar; the playhead only marks the place. */}
        <span className={`nle-playhead${scrubbing ? ' is-scrubbing' : ''}`} style={{ left: 0, transform: `translateX(${headWidth + now * perSecond}px)` }} aria-hidden="true" />
      </div>
    </div>
    {why && typeof document !== 'undefined' && createPortal(
      <div className="nle-why" role="dialog" aria-label={t('為什麼不能直接改', 'Why it cannot be edited here')} style={{ left: why.x, top: why.y }}>
        <strong><StudioIcon name="lock" size={16} />{why.label}</strong>
        {why.facts.length > 0 && <ul className="nle-why-facts">{why.facts.map((fact, n) => <li key={fact}><span>{fact}</span>
          {why.gone && why.facts.length > 1 && <IconButton tone="ghost" icon="trash" label={t(`刪除「${fact}」`, `Delete “${fact}”`)} onClick={() => { setWhy(null); onGone?.(why.id, why.keys[n]) }} />}</li>)}</ul>}
        {why.changed.length > 0 && <div className="nle-why-changed"><b>{t('這次改的', 'Changed this time')}</b><ul>{why.changed.map((line) => <li key={line}>{line}</li>)}</ul></div>}
        <p>{why.lacking ? t('沒做出來，先放原本的畫面', 'Not made; the bare footage stands here') : asWas ? t('舊版本，只能看', 'Earlier version, only to watch') : why.reason}</p>
        {why.lacking && onMakeAgain && <button type="button" className="button secondary" onClick={() => { setWhy(null); onMakeAgain() }}>{t('再做一次', 'Make it again')}</button>}
        <div className="nle-gain-do">{onAskAi && <button type="button" className="button secondary" autoFocus onClick={() => { setWhy(null); onAskAi(why.id, why.at, why.about) }}>{t('寫一筆給 AI', 'Note for the AI')}</button>}
        {why.gone && <button type="button" className="button ghost" onClick={() => { setWhy(null); onGone?.(why.id) }}>{why.facts.length > 1 ? t('全部刪除', 'Delete all') : t('刪除', 'Delete')}</button>}</div>
      </div>,
      document.body,
    )}
    {tune && onSound && typeof document !== 'undefined' && createPortal(
      <div ref={tuning} className="nle-why is-tuning" role="dialog" aria-label={t('調整聲音', 'Change the sound')}>
        <strong><StudioIcon name="speaker" size={16} />{tune.label}</strong>
        <label className="nle-gain"><span>{t('音量', 'Volume')}</span>
          <input type="range" min={-30} max={12} step={1} value={tune.gain} autoFocus onChange={(event) => setTune({ ...tune, gain: Number(event.target.value) })} aria-valuetext={`${tune.gain} dB`} />
          <output>{tune.gain > 0 ? '+' : ''}{Math.round(tune.gain)} dB</output></label>
        <div className="nle-gain-do">
          <button type="button" className="button primary" disabled={tune.gain === tune.was} onClick={() => { setTune(null); void onSound(tune.id, { gain: tune.gain }) }}>{t('套用', 'Apply')}</button>
          <button type="button" className="button secondary" onClick={() => { setTune(null); void onSound(tune.id, { gone: true }) }}>{t('刪除', 'Delete')}</button>
          {onAskAi && <button type="button" className="button ghost" onClick={() => { setTune(null); onAskAi(tune.id, tune.at, tune.about) }}>{t('寫一筆給 AI', 'Note for the AI')}</button>}
        </div>
      </div>,
      document.body,
    )}
    {menu && typeof document !== 'undefined' && createPortal(
      <div className="nle-menu" role="menu" style={{ left: Math.min(menu.x, window.innerWidth - px(240)), top: Math.min(menu.y, window.innerHeight - px(56)) }}>
        <button type="button" role="menuitem" autoFocus onClick={() => openSlip(menu.id, menu.at)}>
          <StudioIcon name="slip" size={16} />{t('換用片段', 'Use another part')}<kbd>Y</kbd></button>
      </div>,
      document.body,
    )}
  </div>
}
