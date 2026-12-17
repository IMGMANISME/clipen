import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import type { EditAgentTimeline } from './api'
import { lanes } from './componentEdit'
import { clips, clock } from './reviewModel'

type Span = { id: string; start: number; end: number; label: string; selectable?: boolean; watchable?: boolean; tone?: string; kind?: string; unchecked?: boolean }
type Place = { id: string; start: number; end: number; lane: number }
type Note = { id: string; at: number | null; label: string; kind: string }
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
  /** Picking a shot to slip it in its footage. */
  onSelectShot?: (id: string) => void
  /** Graphics left from the retired built-in templates: kept in the film's data, never drawn, so not shown. */
  hidden?: string[]
  /** What the AI just added, drawn in from its start while it is added. */
  fresh?: string[]
  /** Quick button to drop a review note at the current playhead time. */
  onMark?: () => void
  markDisabled?: boolean }

const HEAD = 116
const EDGE = 7  // pixels at each end of a graphic that stretch it rather than move it
const SNAP = 8  // pixels within which an edge snaps to a cut or the playhead
// Keep graphics compact in 1–2 rows by default; an extra empty drop lane opens while dragging.
const LANES = 1
const pillClass = (kind?: string) => {
  if (!kind) return 'is-pill-text'
  if (/反應|貼圖|重點|爆點|印章|reaction|punch|stamp/i.test(kind)) return 'is-pill-reaction'
  if (/手繪|插畫|箭頭|線條|特效|畫|sketch|draw|arrow|vfx/i.test(kind)) return 'is-pill-sketch'
  return 'is-pill-text'
}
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
export function ReviewTimeline({ timeline, now, notes, video, onSeek, selected = null, onSelect, draft = null, onPlace, looks = {}, unreviewed = [], liveCaptions = [], onSelectCaption, onSelectShot, hidden = [], fresh = [], onMark, markDisabled = false }: Props) {
  const unchecked = new Set(unreviewed)
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const total = Math.max(1, timeline.duration_frames)
  const seconds = total / fps
  const scroller = useRef<HTMLDivElement>(null)
  const corner = useRef<HTMLDivElement>(null)
  const [headWidth, setHeadWidth] = useState(HEAD)
  const [viewport, setViewport] = useState(800)
  const [zoom, setZoom] = useState(0)  // 0 fits the whole film; each step doubles the scale
  const dragging = useRef(false)
  const grab = useRef<{ id: string; mode: 'move' | 'left' | 'right'; x: number; y: number; row: number; from: Place; moved: boolean } | null>(null)
  // A shot or caption pressed: a click opens it, a drag scrubs through it like the empty timeline.
  const press = useRef<{ id: string; shot: boolean; x: number; moved: boolean } | null>(null)
  const [moving, setMoving] = useState(false)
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

  const shots: Span[] = clips(timeline).map((item, index) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, label: t(`鏡頭 ${index + 1}`, `Shot ${index + 1}`), watchable: Boolean(onSelectShot) }))
  const label = (text?: string) => (text ?? '').replace(/\s+/g, ' ')
  const look = (id: string) => looks[id] ? { kind: looks[id].name } : {}
  const captions: Span[] = timeline.tracks.filter((track) => (track.kind === 'title' || track.kind === 'graphic') && track.track_id === 'agent-subtitles')
    .flatMap((track) => track.items.map((item) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, label: label(item.text), unchecked: unchecked.has(item.item_id),
      watchable: Boolean(onSelectCaption) && liveCaptions.includes(item.item_id) })))
  // Graphics sit on lanes; a higher lane is drawn on top. The one being edited shows where it would go.
  const graphics: Span[][] = lanes(timeline).map((track) => track.items.filter((item) => item.item_id !== draft?.id && !hidden.includes(item.item_id))
    .map((item) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, label: label(item.text) || looks[item.item_id]?.name || t('畫面效果', 'Graphic'), selectable: Boolean(onSelect), unchecked: unchecked.has(item.item_id), ...look(item.item_id) })))
  if (draft) {
    const item = lanes(timeline).flatMap((track) => track.items).find((entry) => entry.item_id === draft.id)
    while (graphics.length <= draft.lane) graphics.push([])
    graphics[draft.lane].push({ id: draft.id, start: draft.start, end: draft.end, label: label(item?.text) || looks[draft.id]?.name || t('畫面效果', 'Graphic'), selectable: true, ...look(draft.id) })
  }
  // Keep graphic tracks tidy: only show graphic rows when graphics exist or while dragging one.
  const used = lanes(timeline).length
  if (used > 0) while (onPlace && graphics.length < LANES) graphics.push([])
  if (moving && graphics.length <= used) graphics.push([])
  const free = (lane: number, place: Place) => !(graphics[lane] ?? []).some((span) => span.id !== place.id && overlaps(span, place))
  const music: Span[] = clips(timeline).flatMap((clip) => (clip.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers')
    .flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
    .map((layer, index) => {
      const start = clip.start_frame + Number(layer.start_frame ?? 0)
      return { id: `${clip.item_id}-${index}`, start, end: start + Number(layer.duration_frames ?? 0), label: t('配樂', 'Music') }
    }))
  // Each track is named for what is on it, as a person would say it, never an editing app's V1–V7.
  // A graphics lane takes the name of the look most of its graphics share, such as 標題字 or 手繪效果.
  const laneName = (spans: Span[]) => {
    const counts = new Map<string, number>()
    for (const span of spans) if (span.kind) counts.set(span.kind, (counts.get(span.kind) ?? 0) + 1)
    const [top] = [...counts.entries()].sort((a, b) => b[1] - a[1])
    if (!spans.length) return t('空的（可拖進來）', 'Empty (drop here)')
    return top ? (counts.size > 1 ? t(`${top[0]}等`, `${top[0]} and more`) : top[0]) : t('畫面效果', 'Graphics')
  }
  const tracks: Array<{ id: string; name: string; label: string; spans: Span[]; kind: string; lane?: number }> = [
    ...graphics.map((spans, lane) => ({ id: `g${lane}`, name: laneName(spans), label: lane ? t('疊在上面', 'On top') : '', spans, kind: 'component', lane })).reverse(),
    ...(captions.length ? [{ id: 'v2', name: t('字幕', 'Captions'), label: '', spans: captions, kind: 'caption' }] : []),
    { id: 'v1', name: t('主畫面', 'Picture'), label: '', spans: shots, kind: 'shot' },
    ...(music.length ? [{ id: 'a1', name: t('配樂', 'Music'), label: '', spans: music, kind: 'music' }] : []),
  ]
  // Where the AI never looked, in film order, so a person can step through them.
  const unseen = [...graphics.flat(), ...captions].filter((span) => span.unchecked).sort((a, b) => a.start - b.start)
  function nextUnseen() {
    const after = unseen.find((span) => span.start > Math.round(now * fps)) ?? unseen[0]
    if (after) onSeek(after.start / fps)
  }
  const thumbs = useThumbnails(video, shots.map((shot) => (shot.start + Math.min(fps, (shot.end - shot.start) / 2)) / fps), timeline.canvas.width / timeline.canvas.height)

  // Ruler ticks: the smallest step that leaves room for a label.
  const step = STEPS.find((value) => value * perSecond >= 64) ?? 600
  const ticks = Array.from({ length: Math.floor(seconds / step) + 1 }, (_, index) => index * step)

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
    if (!held.moved) { held.moved = true; setMoving(true) }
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
      const wanted = Math.max(0, Math.min(graphics.length - 1, from.lane - Math.round(dy / held.row)))
      const place = { id: held.id, start, end, lane: wanted }
      lane = free(wanted, place) ? wanted : [...graphics.keys()].find((n) => n >= wanted && free(n, place)) ?? graphics.length
      // Empty lanes above the used ones are all the same new lane: the graphic lands on the first of them.
      lane = Math.min(lane, used)
    }
    onPlace(held.id, start, end - start, lane)
  }
  function release() {
    const held = grab.current, pressed = press.current
    grab.current = null; press.current = null; dragging.current = false
    if (pressed && !pressed.moved) (pressed.shot ? onSelectShot : onSelectCaption)?.(pressed.id)
    if (!held) return
    if (held.moved) setMoving(false)
    else onSelect?.(held.id)
  }
  return <div className="nle">
    <div className="nle-toolbar">
      <span className="nle-clock">{clock(now, true)}</span>
      <span className="nle-duration">/ {clock(seconds)}</span>
      {onMark && <button type="button" className="button secondary nle-mark-btn" disabled={markDisabled} onClick={onMark}>{t('＋ 記一筆', '+ Add note')}<kbd>M</kbd></button>}
      {unseen.length > 0 && <span className="nle-unseen" title={t('AI 這一版只看過部分畫面；虛線框的字幕與畫面效果它沒有看過，建議先檢查。', 'The AI looked at only part of this version; it never saw the dashed captions and graphics. Check them first.')}>
        <span className="nle-unseen-key" aria-hidden="true" />{t(`AI 沒看過 ${unseen.length} 處`, `${unseen.length} the AI did not see`)}
        <button type="button" className="button ghost" onClick={nextUnseen}>{t('跳到下一處', 'Next one')}</button></span>}
      <button type="button" className="button ghost" onClick={() => setZoom(Math.max(0, zoom - 1))} disabled={zoom === 0} title={zoom === 0 ? t('已顯示整支影片，無法再縮小', 'Already showing the whole film') : undefined}>{t('縮小', 'Zoom out')}</button>
      <label className="nle-zoom"><input type="range" min={0} max={6} step={1} value={zoom} onChange={(event) => setZoom(Number(event.target.value))} aria-label={t('時間軸縮放', 'Timeline zoom')} /></label>
      <button type="button" className="button ghost" onClick={() => setZoom(Math.min(6, zoom + 1))} disabled={zoom === 6} title={zoom === 6 ? t('已達最大縮放倍率', 'Maximum zoom reached') : undefined}>{t('放大', 'Zoom in')}</button>
      <span className="nle-zoom-hint">{zoom === 0 ? t('已為整支', 'Full view') : zoom === 6 ? t('已達最大', 'Max zoom') : `${zoom + 1}×`}</span>
      {/* Always pressable: at the whole-film scale it still brings the view back to the start. */}
      <button type="button" className="button ghost" onClick={() => { setZoom(0); if (scroller.current) scroller.current.scrollLeft = 0 }}>{t('看整支', 'Whole film')}</button>
    </div>
    <div className="nle-scroll" ref={scroller}>
      <div className="nle-canvas" style={{ width: width + headWidth }}
        onPointerDown={(event) => {
          if ((event.target as HTMLElement).closest('.nle-heads, .nle-marker')) return
          // A graphic is picked for editing, or dragged, rather than scrubbed through.
          const pick = (event.target as HTMLElement).closest<HTMLElement>('[data-pick]')
          if (pick && onSelect) { hold(event, pick); return }
          // Shots and captions are never dragged themselves: a press is a click that opens one, or the start of a scrub.
          const watch = (event.target as HTMLElement).closest<HTMLElement>('[data-watch]')
          const shot = Boolean(watch?.dataset.shot)
          if (watch && (shot ? onSelectShot : onSelectCaption)) press.current = { id: watch.dataset.watch!, shot, x: event.clientX, moved: false }
          dragging.current = true; event.currentTarget.setPointerCapture(event.pointerId)
          if (!press.current) scrub(event) }}
        onPointerMove={(event) => {
          if (grab.current) { drag(event); return }
          const pressed = press.current
          if (pressed && !pressed.moved) { if (Math.abs(event.clientX - pressed.x) < 4) return; pressed.moved = true }
          if (dragging.current) scrub(event) }}
        onPointerUp={release} onPointerCancel={release}>
        <div className="nle-ruler">
          <div className="nle-corner" ref={corner} />
          <div className="nle-ruler-track" style={{ width }}>
            {ticks.map((tick) => <span key={tick} className="nle-tick" style={{ left: tick * perSecond }}>{clock(tick)}</span>)}
            {notes.filter((note) => note.at !== null).map((note) => <button type="button" key={note.id} className={`nle-marker is-${note.kind}`} style={{ left: (note.at ?? 0) * perSecond }}
              title={`${clock(note.at ?? 0)} ${note.label}`} aria-label={t(`跳到注記 ${clock(note.at ?? 0)}：${note.label}`, `Go to the note at ${clock(note.at ?? 0)}: ${note.label}`)} onClick={() => onSeek(note.at ?? 0)} />)}
          </div>
        </div>
        {tracks.map((track) => <div className={`nle-track is-${track.kind}`} key={track.id}>
          <div className="nle-heads" title={track.label ? `${track.name}（${track.label}）` : track.name}><strong>{track.name}</strong>{track.label && <span>{track.label}</span>}</div>
          <div className={`nle-lane${track.lane === used && moving && !track.spans.length ? ' is-new' : ''}`} style={{ width }}>
            {(() => {
              const sorted = [...track.spans].sort((a, b) => a.start - b.start)
              return sorted.map((span, index) => {
                const leftPx = x(span.start)
                const rawWidth = Math.max(4, x(span.end) - leftPx)
                const nextSpan = sorted[index + 1]
                const room = nextSpan ? Math.max(rawWidth, x(nextSpan.start) - leftPx - 2) : Math.max(rawWidth, width - leftPx)
                const visualWidth = track.kind === 'component' && !moving
                  ? Math.min(room, Math.max(rawWidth, 56))
                  : rawWidth
                return <div key={span.id} data-id={span.id} className={`nle-clip${track.kind === 'component' ? ` ${pillClass(span.kind)}` : ''}${span.selectable || span.watchable ? ' is-pickable' : ''}${span.selectable && onPlace ? ' is-movable' : ''}${span.id === selected ? ' is-selected' : ''}${span.unchecked ? ' is-unseen' : ''}${fresh.includes(span.id) ? ' is-ai-new' : ''}`} data-pick={span.selectable ? span.id : undefined} data-watch={span.watchable ? span.id : undefined} data-shot={track.kind === 'shot' && span.watchable ? '1' : undefined} style={{ left: leftPx, width: visualWidth, ...(track.kind === 'shot' && thumbs[index] ? { backgroundImage: `url(${thumbs[index]})` } : {}) }}
                  title={`${clock(span.start / fps)}–${clock(span.end / fps)} ${span.kind ? `［${span.kind}］` : ''}${span.label}${span.unchecked ? t('（AI 沒看過）', ' (the AI did not see this)') : ''}${span.selectable ? (onPlace ? t('（點一下編輯，拖曳改時間或換軌，拉兩端改長度）', ' (click to edit, drag to move it or change lanes, pull an end to change its length)') : t('（點一下編輯）', ' (click to edit)')) : span.watchable ? (track.kind === 'shot' ? t('（點一下微調取用片段，拖曳可拉動播放位置）', ' (click to slip it in its footage; drag to scrub)') : t('（點一下即時預覽）', ' (click to watch it live)')) : ''}`}>
                  {visualWidth >= 22 && <span>{span.label}</span>}
                </div>
              })
            })()}
          </div>
        </div>)}
        <span className="nle-playhead" style={{ left: headWidth + now * perSecond }} aria-hidden="true">
          <span className="nle-playhead-flag">{clock(now, true)}</span>
        </span>
      </div>
    </div>
  </div>
}
