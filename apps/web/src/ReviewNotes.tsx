import { t } from './i18n'
import { HelpPopover } from './HelpPopover'
import { AnimatedNumber } from './AnimatedNumber'
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent as ReactKeyboardEvent, MouseEvent, PointerEvent, ReactNode, RefObject } from 'react'
import { getProductionWorkbench, updateProductionReference } from './api'
import type { CaptionDraft, ComponentDraft, FilmPreview, ProductionWorkbenchState, RefinementReference, ReferenceState, SlipDraft } from './api'
import { ComponentInspector, StillFrame } from './ComponentEditor'
import { SHIFT, componentDraft, lanes, openComponent, retime } from './componentEdit'
import type { ComponentEdit } from './componentEdit'
import { readNoteDraft } from './reviewDraft'
import { ReviewTimeline } from './ReviewTimeline'
import { useAiDrafting } from './aiLive'
import type { AiLive } from './aiLive'
import { AiDrawing } from './AiDrawing'
import { AiStage } from './AiStage'
import { AiWorking } from './AiWorking'
import { latestMove } from './productionStages'
import type { ProductionProgress } from './productionStages'
import { SlipStage } from './SlipStage'
import type { SlipFollowUp } from './slipFollowUp'
import { LiveFrame, PickLayer } from './LiveFrame'
import { clips, clock, describeNote, kindLabel, noteKinds, parseClock, placeholders, selfExplained, targetsAt } from './reviewModel'
import { clampSlip } from './slipMath'
import { fullscreenElement, lockEscape, unlockEscape } from './fullscreenEscape'
import { aspectKey, besideTimeline, clampBesideTimelineHeight, clampComposerHeight, clampSplitWidth, clampTimelineHeight, emptyReviewLayout, orientationFor, resolveReviewLayout, uprightStageWidth } from './reviewLayout'
import type { OrientationLayout, StoredReviewLayout } from './reviewLayout'
import type { NoteDraft, NoteForm as Form } from './reviewDraft'

type Props = {
  visible: boolean; projectId: string; csrf: string; runId: string; data: ProductionWorkbenchState; video: FilmPreview | null; disabled: boolean
  /** Why the film cannot be changed right now (for example, a new version is being rendered). */
  locked?: string
  onChanged: (state: ReferenceState) => void; onDirty: (dirty: boolean) => void
  /** Save or remove a graphic, or correct a caption; each resolves true once done. */
  onSaveComponent: (draft: ComponentDraft) => Promise<boolean>
  onSaveCaption: (draft: CaptionDraft) => Promise<boolean>
  onRemoveComponent: (elementId: string) => Promise<boolean>
  /** Show a shot from another stretch of its footage, keeping its place in the film. */
  onSaveSlip: (draft: SlipDraft) => Promise<boolean>
  /** Slipped shots no AI round has had yet, and what plays over them; with the button that asks the AI to redo only that. */
  slipFollowUp?: SlipFollowUp | null
  onRedoSlips?: () => void
  /** Shown in place of the player, e.g. an older version being compared. */
  stage?: ReactNode
  /** Laid over the film while its preview updates; editing a graphic or caption keeps its own view. */
  loading?: ReactNode
  /** Texts and graphics the AI never looked at in this version, marked on the timeline. */
  unreviewed?: string[]
  /** Whether the side panel shows; folded away, the film takes the full width. */
  side?: boolean
  /** The AI's report on its latest change, at the top of the side panel. */
  report?: ReactNode
  /** The report is new since the person last opened it; the tab carries a dot until then. */
  reportUnread?: boolean
  onReportOpen?: () => void
  /** Where the next change is asked of the AI: under the side panel, or under the film when it is folded away. */
  composer?: ReactNode
  /** While the AI edits: the cut it is working on, what its latest step changed, and how to stop it. */
  ai?: AiLive | null
  /** While the AI edits: its latest moves and the step it is on, for the time before it saves a change. */
  aiProgress?: ProductionProgress | null
  /** User-adjusted panel, composer and timeline sizes per film orientation. */
  layout?: StoredReviewLayout
  onLayoutChange?: (patch: Partial<OrientationLayout>, commit: boolean) => void
  /** Jump the playhead to a specific second when arriving from transcripts. */
  jumpTo?: { seconds: number; nonce: number; versionId?: string } | null
}

/** Watch the film, note what to change, and edit its graphics: player, side panel and timeline. */
// Set once the hint for changing which part of a shot is used has been followed.
const SLIP_HINT_SEEN = 'clipen.slip-hint-seen'
function slipHintSeen() { try { return localStorage.getItem(SLIP_HINT_SEEN) === '1' } catch { return true } }
function markSlipHintSeen() { try { localStorage.setItem(SLIP_HINT_SEEN, '1') } catch { /* The hint only shows again next time. */ } }

export function ReviewNotes({ visible, projectId, csrf, runId, data, video, disabled, locked, onChanged, onDirty, onSaveComponent, onSaveCaption, onRemoveComponent, onSaveSlip, slipFollowUp = null, onRedoSlips, stage, loading, unreviewed = [], side = true, report, reportUnread = false, onReportOpen, composer, ai = null, aiProgress = null, layout, onLayoutChange, jumpTo = null }: Props) {
  const timeline = data.revision.timeline
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const state = data.references ?? { version: 0, items: [] }
  const player = useRef<HTMLVideoElement>(null)
  const studio = useRef<HTMLElement>(null)
  const stageBox = useRef<HTMLDivElement>(null)
  const draftKey = `clipen:review-note-draft:${projectId}:${runId}`
  const [draft, setDraft] = useState<NoteDraft | null>(() => {
    try { return readNoteDraft(localStorage.getItem(draftKey)) } catch { return null }
  })
  const form = draft?.revisionId === data.revision.revision_id ? draft.form : null
  const outdated = draft && !form ? draft.form : null
  const [now, setNow] = useState(form?.at ?? 0)
  const [selection, setSelection] = useState<ComponentEdit | null>(null)
  // The review player is paused: graphics on screen can then be grabbed on the picture.
  const [paused, setPaused] = useState(true)
  // Hide PickLayer while scrubbing the timeline so the frame stays clean.
  const [scrubbing, setScrubbing] = useState(false)
  // A double-click on the picture, waiting to learn which graphic is there; and the frame a grabbed graphic holds on.
  const [aim, setAim] = useState<{ x: number; y: number } | null>(null)
  const [held, setHeld] = useState<number | null>(null)
  // A caption being watched live; captions change only through notes and the AI.
  const [watching, setWatching] = useState<string | null>(null)
  // The caption being corrected: its words, delivery and emphasised words, before it is saved.
  const [caption, setCaption] = useState<{ text: string; delivery: string; emphasis: string } | null>(null)
  const captions = data.captions ?? {}
  // A shot being slipped: how many frames later (or earlier, below zero) in its footage it would play.
  const [slip, setSlip] = useState<{ id: string; frames: number } | null>(null)
  const slipped = slip ? clips(timeline).find((item) => item.item_id === slip.id) : undefined
  const slipRoom = slip ? data.shots?.[slip.id] : undefined
  // The slip tool (Y), as in an editing app: with it on, dragging a shot on V1 slips it in its footage.
  const [slipTool, setSlipTool] = useState(false)
  // Playing the shot's new part in a loop (Space), and a one-line note in the timeline's toolbar.
  const [slipPlaying, setSlipPlaying] = useState(false)
  const [slipNote, setSlipNote] = useState('')
  const slipPending = Boolean(slip && slip.frames !== 0)
  // The shot's own file, which the browser plays to show any part of it without asking the server.
  const slipSource = slipRoom?.version_id ? `/api/projects/${encodeURIComponent(projectId)}/media/${encodeURIComponent(slipRoom.version_id)}` : undefined
  const watched = watching ? timeline.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.find((item) => item.item_id === watching) : undefined
  const editing = data.component_editing
  const settings = selection ? editing?.components[selection.id] : undefined
  function setForm(value: Form | null) {
    const next = value ? { revisionId: data.revision.revision_id, form: value } : null
    setDraft(next)
    try {
      if (next) localStorage.setItem(draftKey, JSON.stringify(next))
      else localStorage.removeItem(draftKey)
    } catch { /* The mounted form remains usable when storage is unavailable. */ }
  }
  const [busy, setBusy] = useState(false)
  // Default to Notes so first-time reviewers immediately see how to leave timestamped notes; AI report stays one click away with an indicator dot.
  const hasReport = Boolean(report)
  const [tab, setTab] = useState<'report' | 'notes'>('notes')
  const [reportSeen, setReportSeen] = useState(hasReport)
  if (reportSeen !== hasReport) { setReportSeen(hasReport); if (!hasReport) setTab('notes') }
  const [error, setError] = useState('')
  const frame = Math.max(0, Math.min(timeline.duration_frames - 1, Math.round(now * fps)))
  const formFrame = form ? Math.round(form.at * fps) : frame
  const targets = targetsAt(timeline, formFrame)
  const shot = targets[0]
  const layers = (clips(timeline).find((clip) => clip.item_id === shot?.id)?.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers').flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
  useEffect(() => { onDirty(Boolean(busy || draft)) }, [busy, draft, onDirty])
  useEffect(() => { if (!visible) player.current?.pause() }, [visible])
  const lastJump = useRef<number | null>(null)
  useEffect(() => {
    if (!visible || !jumpTo || lastJump.current === jumpTo.nonce) return
    lastJump.current = jumpTo.nonce
    const maxSec = Math.max(0, (timeline.duration_frames - 1) / fps)
    const target = jumpTo.versionId ? filmTimeOf(jumpTo.versionId, jumpTo.seconds) : { seconds: jumpTo.seconds, exact: true }
    if (!target) {
      setError(t('這支素材沒有用在目前這一版影片。', 'This clip is not used in the current version of the film.'))
      return
    }
    const clamped = Math.max(0, Math.min(maxSec, target.seconds))
    setError(target.exact ? '' : t('這句話沒有剪進影片，已跳到同一支素材最接近的畫面。', 'This line was not cut into the film; jumped to the nearest shot from the same clip.'))
    setNow(clamped)
    if (player.current) player.current.currentTime = clamped
  }, [visible, jumpTo, timeline.duration_frames, fps]) // eslint-disable-line react-hooks/exhaustive-deps
  /** Where a moment of one piece of footage plays in the film: the shot that holds it, or the nearest shot from that footage. */
  function filmTimeOf(versionId: string, sourceSeconds: number): { seconds: number; exact: boolean } | null {
    let best: { seconds: number; exact: boolean; distance: number } | null = null
    for (const clip of clips(timeline)) {
      const shot = data.shots?.[clip.item_id]
      if (!shot || shot.version_id !== versionId) continue
      const start = shot.source_start_seconds
      const length = clip.duration_frames / fps
      const end = shot.source_end_seconds ?? start + length
      const at = clip.start_frame / fps
      if (sourceSeconds >= start && sourceSeconds < end) return { seconds: at + Math.min(length, sourceSeconds - start), exact: true }
      const distance = sourceSeconds < start ? start - sourceSeconds : sourceSeconds - end
      if (!best || distance < best.distance) best = { seconds: sourceSeconds < start ? at : at + Math.max(0, length - 1 / fps), exact: false, distance }
    }
    return best && { seconds: best.seconds, exact: false }
  }
  // While the AI edits, the picture shows what it just changed, from the version it just saved, like an editor at work.
  const follow = ai?.focus ?? null
  useEffect(() => { if (ai) player.current?.pause() }, [Boolean(ai)]) // eslint-disable-line react-hooks/exhaustive-deps
  // The graphic the AI is writing right now, drawn as it writes, until the step that saved it is on screen.
  const drafting = useAiDrafting(projectId, runId, Boolean(ai))
  const drawn = useRef(new Set<string>())
  const settled = useRef(new Map<string, number>())
  if (drafting?.done && drafting.call_id && !settled.current.has(drafting.call_id)) settled.current.set(drafting.call_id, Date.now())
  const savedAt = drafting?.call_id ? settled.current.get(drafting.call_id) : undefined
  // The step whose picture the stage shows; the drawing stays over it until the step that saved the graphic is on screen.
  const [stageStep, setStageStep] = useState(-1)
  const live = ai && drafting?.call_id && drafting.start_frame != null && (drafting.length ?? 0) > 0
    && !(drafting.element_id && ai.changed.includes(drafting.element_id) && savedAt !== undefined && stageStep === ai.step)
    // A call that never saved (Clipen turned it down) gives way after a while.
    && !(savedAt !== undefined && Date.now() - savedAt > DRAWN_HOLD_MS) ? drafting : null
  if (live?.element_id) drawn.current.add(live.element_id)
  function seek(seconds: number) {
    setNow(seconds)
    if (player.current) player.current.currentTime = seconds
  }
  function mark() {
    player.current?.pause()
    const at = player.current ? player.current.currentTime : now
    setSelection(null); setTab('notes'); setNow(at); setError('')
    setForm({ referenceId: '', at, end: '', kind: outdated?.kind ?? 'change', target: '', note: outdated?.note ?? '', gain: outdated?.gain ?? -12, fill: outdated?.fill ?? true, layer: '' })
  }
  /** Something else opened while a shot has an unsaved change: it waits until the change is saved or dropped. */
  function holdForSlip() {
    if (!slipPending) return false
    setError(t('換用的片段還沒儲存，請先儲存或取消。', 'The new part of the shot is not saved; save or cancel it first.'))
    return true
  }
  function watchCaption(id: string) {
    if (form || holdForSlip()) return
    const item = timeline.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.find((entry) => entry.item_id === id)
    if (!item) return
    player.current?.pause()
    setError(''); setSelection(null); setSlip(null); setWatching(id)
    const facts = (data.captions ?? {})[id]
    setCaption({ text: item.text ?? '', delivery: facts?.delivery ?? 'dialogue', emphasis: (facts?.emphasis ?? []).join('、') })
    seek((item.start_frame + item.duration_frames / 2) / fps)
  }
  /** A shot dragged with the slip tool: the first touch opens it, every move after keeps it inside its footage. */
  function dragSlip(id: string, frames: number, at?: number) {
    if (form) return
    const room = data.shots?.[id]
    if (!room) { setSlipNote(t('這個鏡頭不能換用片段。', 'This shot cannot use another part.')); return }
    if (slip?.id !== id) {
      // Another shot is not opened over an unsaved change; it is saved or dropped first.
      if (slipPending) { setSlipNote(t('先儲存或取消目前這段，再換下一個鏡頭。', 'Save or cancel this shot first, then move on to the next.')); return }
      const item = clips(timeline).find((entry) => entry.item_id === id)
      if (!item) return
      player.current?.pause()
      setError(''); setSelection(null); setWatching(null); setSlipPlaying(false)
      // The picture shows the frame under the playhead; one outside the shot moves to where it was pressed.
      const inside = now * fps >= item.start_frame && now * fps < item.start_frame + item.duration_frames
      if (!inside) seek(Math.min(item.start_frame + item.duration_frames - 1, Math.max(item.start_frame, Math.round((at ?? item.start_frame / fps) * fps))) / fps)
    }
    if (slipNote) setSlipNote('')
    markSlipHintSeen()
    setSlip({ id, frames: clampSlip(frames, room.earlier, room.later) })
  }
  function cancelSlip() { setSlip(null); setSlipPlaying(false) }
  function slipTo(frames: number) {
    if (!slip || !slipRoom) return
    setSlip({ ...slip, frames: clampSlip(frames, slipRoom.earlier, slipRoom.later) })
  }
  function saveSlip() {
    if (!slip || slip.frames === 0 || busy || disabled || locked) return
    const draft = { item_id: slip.id, frames: slip.frames }
    setSlipPlaying(false)
    setBusy(true); void onSaveSlip(draft).then((done) => { if (done) setSlip(null) }).finally(() => setBusy(false))
  }
  function pickSlipTool(on: boolean) {
    setSlipTool(on)
    setSlipNote(on && !slipHintSeen() ? t('左右拖動 V1 的鏡頭，換成同一段素材裡的其他畫面', 'Drag a V1 shot left or right to use another part of its footage') : '')
    // Putting the tool down closes a shot that was opened but not moved; an unsaved change stays.
    if (!on && slip && slip.frames === 0) cancelSlip()
  }
  const nudgeSlip = (frames: number) => slipTo((slip?.frames ?? 0) + frames)
  function select(id: string) {
    if (form || holdForSlip()) return
    const edit = openComponent(timeline, editing, id)
    if (!edit) { setError(t('這個畫面效果不能直接編輯，請記一筆注記交給 AI。', 'This graphic cannot be edited directly. Leave a note for the AI instead.')); return }
    player.current?.pause()
    setError(''); setWatching(null); setSlip(null); setSelection(edit); setHeld(null)
    seek((edit.at + edit.duration / 2) / fps)
  }
  /** Double-clicking the picture, playing or not, stops the film there and opens the graphic under the pointer to drag. */
  function aimAt(event: MouseEvent<HTMLDivElement>) {
    const element = player.current
    if (!element || form || ai || disabled || locked) return
    const rect = event.currentTarget.getBoundingClientRect()
    element.pause(); setNow(element.currentTime)
    setAim({ x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height })
  }
  function aimed(id: string | null) {
    setAim(null)
    if (holdForSlip()) return
    const edit = id ? openComponent(timeline, editing, id) : null
    if (!edit) { setError(t('雙擊的地方沒有可以直接拖曳的畫面效果。', 'There is no graphic to drag where you double-clicked.')); return }
    setError(''); setWatching(null); setSlip(null); setSelection(edit); setHeld(frame)
  }
  /** A graphic dragged, stretched or moved to another lane on the timeline: an unsaved change, like a drag on the picture. */
  function place(id: string, at: number, duration: number, lane: number) {
    if (form) return
    const base = selection?.id === id ? selection : openComponent(timeline, editing, id)
    if (!base) { setError(t('這個畫面效果不能直接編輯，請記一筆注記交給 AI。', 'This graphic cannot be edited directly. Leave a note for the AI instead.')); return }
    if (selection?.id !== id) { player.current?.pause(); setError('') }
    setSelection({ ...base, ...retime(base, at, duration), lane })
  }
  function step(seconds: number) {
    // Stepping pauses so the mark lands where the user stopped; an open note follows the playhead.
    player.current?.pause()
    const last = (timeline.duration_frames - 1) / fps
    const base = player.current ? player.current.currentTime : now
    const next = Math.max(0, Math.min(last, Math.round((base + seconds) * fps) / fps))
    seek(next)
    if (form) setForm({ ...form, at: next })
  }
  useEffect(() => {
    if (!visible) return
    // "M" marks the current moment and the arrows nudge the playhead, like an editing app.
    function key(event: KeyboardEvent) {
      // Escape cancels one thing at a time, so each press undoes only the latest thing in progress.
      if (event.key === 'Escape' && selection) { event.preventDefault(); setSelection(null); return }
      if (event.key === 'Escape' && watching) { event.preventDefault(); setWatching(null); return }
      if (event.key === 'Escape' && slip) { event.preventDefault(); cancelSlip(); return }
      if (event.key === 'Escape' && slipTool) { event.preventDefault(); pickSlipTool(false); return }
      if (event.key === 'Escape' && aim) { event.preventDefault(); setAim(null); return }
      const field = (event.target as HTMLElement | null)?.closest('input, textarea, select, [contenteditable="true"]')
      const otherPlayer = (event.target as HTMLElement | null)?.closest('video')
      if (field || (otherPlayer && otherPlayer !== player.current) || disabled || busy || selection || event.metaKey || event.ctrlKey || event.altKey) return
      // Y picks up or puts down the slip tool; with a shot open, , and . slip it a frame at a time, a second with Shift.
      if (event.code === 'KeyY' && !form && !ai && !locked) { event.preventDefault(); pickSlipTool(!slipTool); return }
      if (slip && (event.code === 'Comma' || event.code === 'Period')) {
        event.preventDefault()
        nudgeSlip((event.code === 'Comma' ? -1 : 1) * (event.shiftKey ? Math.round(fps) : 1))
        return
      }
      if (slip && event.key === 'Enter' && !(event.target as HTMLElement | null)?.closest('button, a, summary')) { event.preventDefault(); saveSlip(); return }
      // Space plays the shot's new part over and over while one is open, rather than the film.
      if (slip && event.code === 'Space' && !event.repeat && !(event.target as HTMLElement | null)?.closest('button, a, summary, dialog')) {
        event.preventDefault(); player.current?.pause(); setSlipPlaying(!slipPlaying); return
      }
      if (event.code === 'Space' && !event.repeat && !(event.target as HTMLElement | null)?.closest('button, a, summary, dialog')) {
        const element = player.current
        if (element && event.target !== element) {
          event.preventDefault()
          void (element.paused ? element.play().catch(() => undefined) : element.pause())
        }
        return
      }
      if (event.key.toLowerCase() === 'm' && !form) { event.preventDefault(); mark() }
      else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault()
        step((event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 1 / fps : 1))
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  // Should the browser go full screen anyway (Safari's player button), Chromium keeps a single Escape for the
  // edit and a held one for the browser. However full screen ends, nothing is left half done: an open graphic,
  // caption or shot is put back as it was saved and the slip tool is put down.
  useEffect(() => {
    function settle() {
      setSelection(null); setWatching(null); setSlip(null); setSlipPlaying(false); setSlipTool(false); setSlipNote(''); setAim(null)
    }
    let full = Boolean(fullscreenElement(document))
    if (full) lockEscape(navigator)
    function change() {
      const now = Boolean(fullscreenElement(document))
      if (now === full) return
      full = now
      if (now) { lockEscape(navigator); return }
      unlockEscape(navigator)
      settle()
    }
    // iPhone and iPad play full screen without the Fullscreen API and only say when it ends, on the film
    // itself and without bubbling, so the document listens on the way down.
    document.addEventListener('fullscreenchange', change)
    document.addEventListener('webkitfullscreenchange', change)
    document.addEventListener('webkitendfullscreen', settle, true)
    return () => {
      document.removeEventListener('fullscreenchange', change)
      document.removeEventListener('webkitfullscreenchange', change)
      document.removeEventListener('webkitendfullscreen', settle, true)
      if (full) unlockEscape(navigator)
    }
  }, [])
  function edit(item: RefinementReference) {
    if (draft) return
    const range = item.current_range
    if (!range) { setError(t('這筆注記的畫面已被改動，請刪除後在新的位置重新記一筆。', 'The picture under this note has changed. Delete it and add a new one where it belongs.')); return }
    const at = (range.at_frame ?? range.start_frame) / fps
    setSelection(null); seek(at); setError('')
    setForm({ referenceId: item.reference_id, at, end: item.explicit_range ? clock((range.start_frame + range.duration_frames) / fps, true) : '', kind: item.kind, target: item.element_id ?? '', note: item.note, gain: item.source_gain_db ?? -12, fill: item.fill_music ?? true, layer: item.audio_layer_id ?? '' })
  }
  async function mutate(change: { reference: RefinementReference } | { delete_id: string }) {
    if (busy || disabled) return
    setBusy(true); setError('')
    try {
      onChanged(await updateProductionReference(csrf, projectId, runId, data.revision.revision_id, state.version, change))
      if ('reference' in change) setForm(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('無法儲存注記。', 'Could not save the note.'))
      try { const latest = await getProductionWorkbench(projectId, runId); if (latest.references) onChanged(latest.references) } catch { /* Keep the draft on failure. */ }
    } finally { setBusy(false) }
  }
  async function finish(work: () => Promise<boolean>, keepOpen = false) {
    if (!selection || busy) return
    const id = selection.id
    setBusy(true); setError('')
    try {
      if (!await work()) return
      // A saved graphic stays open, so the person can keep tuning it; it reopens on the version just saved.
      if (keepOpen) setReopen(id)
      else setSelection(null)
    } finally { setBusy(false) }
  }
  const [reopen, setReopen] = useState<string | null>(null)
  const [seenRevision, setSeenRevision] = useState(data.revision.revision_id)
  if (seenRevision !== data.revision.revision_id) {
    setSeenRevision(data.revision.revision_id)
    if (reopen) { setReopen(null); setSelection(openComponent(timeline, editing, reopen)) }
  }
  const endSeconds = form?.end.trim() ? parseClock(form.end) : null
  const target = targets.find((entry) => entry.id === form?.target)
  let problem = ''
  if (form) {
    if (!shot) problem = t('這個時間點沒有畫面，請換個位置。', 'There is no picture at this moment; pick another.')
    else if (endSeconds !== null && !(endSeconds > form.at)) problem = t('結束時間要晚於標記的時間，例如 2:55。', 'The end must come after the marked moment, for example 2:55.')
    else if (!selfExplained.includes(form.kind) && !form.note.trim()) problem = t('寫下要怎麼改。', 'Say what to change.')
  }
  function save() {
    if (!form || !shot || problem) return
    const trimmed = form.note.trim()
    // Guard against accidentally saving an identical duplicate note at the same moment.
    if (!form.referenceId) {
      const duplicate = state.items.some((existing) =>
        existing.item_id === shot.id
        && existing.kind === form.kind
        && existing.note.trim() === trimmed
        && Math.abs(((existing.at_offset_frames ?? 0) - (formFrame - shot.start)) / fps) <= 0.25,
      )
      if (duplicate) {
        setError(t('這個時間點已經有一筆相同的注記了。', 'The same note is already saved at this moment.'))
        return
      }
    }
    // A plain mark covers the shot or element pointed at; an end time narrows it.
    let start: number, end: number
    if (endSeconds !== null) { start = formFrame; end = Math.min(shot.end, Math.round(endSeconds * fps)) }
    else if (target?.text) { start = Math.max(shot.start, target.start); end = Math.min(shot.end, target.end) }
    else { start = shot.start; end = shot.end }
    void mutate({ reference: {
      reference_id: form.referenceId || crypto.randomUUID(), kind: form.kind, item_id: shot.id,
      start_offset_frames: start - shot.start, duration_frames: Math.max(1, end - start), note: trimmed,
      at_offset_frames: formFrame - shot.start, explicit_range: endSeconds !== null, ...(target?.text ? { element_id: target.id } : {}),
      ...(form.kind === 'audio' ? { source_gain_db: form.gain, fill_music: form.fill, ...(form.layer ? { audio_layer_id: form.layer } : {}) } : {}),
    } })
  }
  const notes = state.items.map((item) => ({ item, ...describeNote(item, timeline) })).sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity))
  // Graphics on screen at the paused frame that can be edited directly, as their saved settings draw them.
  const pickable = lanes(timeline).flatMap((track) => track.items).filter((item) => item.start_frame <= frame && frame < item.start_frame + item.duration_frames)
    .flatMap((item) => {
      const edit = openComponent(timeline, editing, item.item_id)
      return edit ? [{ id: edit.id, label: (item.text ?? '').replace(/\s+/g, ' ') || t('畫面效果', 'Graphic'), draft: componentDraft(edit), at: item.start_frame, x: edit.x, y: edit.y }] : []
    })
  // While a graphic is open, show the frame in the middle of where it would appear.
  const editFrame = selection && settings ? Math.min(timeline.duration_frames - 1, selection.at + Math.floor(selection.duration / 2)) : frame

  let panel: ReactNode
  if (selection && settings && editing) panel = <ComponentInspector edit={selection} settings={settings} editing={editing} fps={fps} busy={busy} disabled={disabled || Boolean(locked)} locked={locked}
    onChange={setSelection} onCancel={() => setSelection(null)} onSave={() => void finish(() => onSaveComponent(componentDraft(selection)), true)}
    onRemove={() => void finish(() => onRemoveComponent(selection.id))} />
  else if (watched && captions[watched.item_id] && caption) {
    const facts = captions[watched.item_id]
    const draft = { element_id: watched.item_id, text: caption.text.trim(), delivery: caption.delivery, emphasis: caption.emphasis.split(/[、,，\s]+/).filter(Boolean) }
    const changed = draft.text !== watched.text || draft.delivery !== facts.delivery || draft.emphasis.join('、') !== facts.emphasis.join('、')
    const valid = draft.text.length > 0 && draft.text.length <= 80
    panel = <div className="rv-inspector">
      <div className="rv-panel-head"><h4>{t('字幕', 'Caption')}</h4><span className="rv-time">{clock(watched.start_frame / fps)}</span>
        {facts.live && <HelpPopover label={t('字幕說明', 'About captions')}><p>{t('改字、語氣或強調，畫面會即時更新；字幕的樣子由 AI 設計，想改樣子就寫給 AI。', 'Change the words, delivery or emphasis and the picture follows at once; to change how captions look, tell the AI.')}</p></HelpPopover>}
        <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setWatching(null)}>×</button></div>
      <label>{t('文字', 'Words')}<textarea className="rv-caption-input" rows={2} maxLength={80} value={caption.text} disabled={disabled || busy}
        onChange={(e) => setCaption({ ...caption, text: e.target.value.replace(/\n/g, '') })} /></label>
      <label>{t('語氣', 'Delivery')}<select value={caption.delivery} disabled={disabled || busy} onChange={(e) => setCaption({ ...caption, delivery: e.target.value })}>
        <option value="dialogue">{t('一般對話', 'Dialogue')}</option><option value="punchline">{t('重點句', 'Punchline')}</option><option value="quiet">{t('小聲帶過', 'Quiet')}</option></select></label>
      <label>{t('強調的字', 'Emphasised words')}<input value={caption.emphasis} placeholder={t('用頓號分開，例如：雷門、最熱門', 'Separate with commas')} disabled={disabled || busy}
        onChange={(e) => setCaption({ ...caption, emphasis: e.target.value })} /></label>
      {!facts.live && <p className="rv-hint">{t('這句是較早的字幕樣式，存檔後會在新影片裡看到。', 'This caption uses the earlier style; you will see the change in the new film.')}</p>}
      <div className="rv-row">
        <button type="button" className="button primary" disabled={disabled || busy || !changed || !valid}
          onClick={() => { setBusy(true); void onSaveCaption(draft).finally(() => setBusy(false)) }}>{busy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}</button>
        <button type="button" className="button ghost" onClick={() => setWatching(null)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="rv-text-button" onClick={() => { const at = watched.start_frame / fps; setWatching(null); seek(at); mark() }}>{t('記一筆給 AI', 'Note it for the AI')}</button>
      </div>
    </div>
  }
  else if (form) panel = <fieldset className="rv-note-form" disabled={disabled || busy}>
    <div className="rv-panel-head"><h4>{form.referenceId ? t('修改注記', 'Edit note') : t('記一筆', 'New note')}</h4><span className="rv-time">{clock(form.at, true)}</span>
      <button type="button" className="rv-icon" aria-label={t('取消', 'Cancel')} onClick={() => setForm(null)}>×</button></div>
    <div className="review-chips" role="radiogroup" aria-label={t('要怎麼處理', 'What to do')}>{noteKinds.map(([value, label]) => <button type="button" role="radio" aria-checked={form.kind === value} key={value} className={`review-chip is-${value}`} onClick={() => setForm({ ...form, kind: value })}>{label}</button>)}</div>
    {targets.length > 1 && <div className="review-chips" role="radiogroup" aria-label={t('指的是', 'About')}>{targets.map((entry, index) => <button type="button" role="radio" key={entry.id} aria-checked={index === 0 ? !target?.text : form.target === entry.id} className="review-chip" onClick={() => setForm({ ...form, target: index === 0 ? '' : entry.id })}>{entry.label}</button>)}</div>}
    <textarea aria-label={t('注記說明', 'Note')} rows={3} maxLength={2000} value={form.note} placeholder={placeholders[form.kind]} onChange={(e) => setForm({ ...form, note: e.target.value })} autoFocus
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !problem) save() }} />
    {form.kind === 'audio' && <>
      {layers.length > 0 && <label>{t('哪個聲音', 'Which sound')}<select value={form.layer} onChange={(e) => setForm({ ...form, layer: e.target.value })}><option value="">{t('這段素材的原音', "This clip's own sound")}</option>{layers.map((layer) => <option key={String(layer.layer_id)} value={String(layer.layer_id)}>{data.audio_assets.find((asset) => asset.asset_id === layer.asset_id)?.name ?? t('配樂／音效', 'Music or effect')}</option>)}</select></label>}
      <label>{t(`降低音量 ${form.gain} dB`, `Lower to ${form.gain} dB`)}<input aria-label={t('希望降低音量', 'How much quieter')} type="range" min={-60} max={0} step={1} value={form.gain} onChange={(e) => setForm({ ...form, gain: Number(e.target.value) })} /></label>
      <label className="consent-check"><input type="checkbox" checked={form.fill} onChange={(e) => setForm({ ...form, fill: e.target.checked })} />{t('讓配樂補滿這段', 'Let the music fill in')}</label>
    </>}
    <details className="rv-range" open={Boolean(form.end)}><summary>{t('只改其中一段', 'Only part of it')}</summary>
      <div className="rv-row"><input aria-label={t('結束時間', 'End time')} value={form.end} placeholder={t('到 2:55', 'to 2:55')} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        {video && <button type="button" className="button ghost" onClick={() => setForm({ ...form, end: clock(player.current?.currentTime ?? now, true) })}>{t('到目前時間', 'To now')}</button>}</div>
    </details>
    {problem && <p className="rv-hint">{problem}</p>}
    <div className="rv-row"><button type="button" className="button primary" disabled={Boolean(problem)} onClick={save}>{busy ? t('儲存中…', 'Saving…') : t('記下', 'Save note')}</button>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('取消', 'Cancel')}</button></div>
  </fieldset>
  else panel = <>
    {/* Adding a note lives on the timeline, beside the moment it marks. */}
    <div className="rv-panel-head"><h4>{t('注記', 'Notes')}</h4>{notes.length > 0 && <span className="rv-count"><AnimatedNumber value={notes.length} /></span>}</div>
    {outdated && <div className="rv-outdated" role="status"><p>{t(`上一版有一筆沒記下的注記：「${outdated.note}」`, `An unsaved note from the previous version: “${outdated.note}”`)}</p>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('不要了', 'Discard')}</button></div>}
    {notes.length ? <ol className="rv-notes">{notes.map(({ item, at, time, target: label }) => <li key={item.reference_id} className={`is-${item.kind}`}>
      <button type="button" className="rv-note-jump" disabled={at === null} onClick={() => { if (at !== null) seek(at) }} aria-label={t(`跳到 ${time}`, `Go to ${time}`)}>
        <span className="rv-time">{time}</span><span className={`review-kind is-${item.kind}`}>{kindLabel[item.kind]}</span>
        <span className="rv-note-target">{label}</span>
        {item.note && <span className="rv-note-text">{item.note}</span>}
        {item.handed_over && <small>{t('AI 已處理過；之後每次修改都會把這個地點記著。', 'The AI has handled this; it keeps the place in mind for every later change.')}</small>}
        {(item.current_range?.element_present === false || !item.current_range) && <small>{t('畫面已經改過，AI 會依原始素材找回位置。', 'The picture has changed; the AI finds the spot again from the original footage.')}</small>}
      </button>
      <div className="rv-note-actions"><button type="button" className="rv-text-button" disabled={disabled || busy || Boolean(draft)} onClick={() => edit(item)}>{t('修改', 'Edit')}</button>
        <button type="button" className="rv-text-button" disabled={disabled || busy} onClick={() => void mutate({ delete_id: item.reference_id })}>{t('刪除', 'Delete')}</button></div>
    </li>)}</ol>
      : <div className="rv-empty">
        <p className="rv-empty-line">{t('還沒有注記。', 'No notes yet.')}</p>
        <div className="rv-empty-help">
          <HelpPopover label={t('怎麼用', 'How it works')}>
            <ol className="rv-help-steps">
              <li>{t('播放影片，看到想改的地方按 M 記一筆。', 'Play the film and press M to mark a moment.')}</li>
              <li>{t('選擇要修改、拿掉或保留，寫下說明。', 'Pick what to change, remove, or keep, and add a short note.')}</li>
              <li>{t('在下方送出「交給 AI 修改」，舊版都會保留。', 'Send to the AI below; every earlier version stays in History.')}</li>
            </ol>
          </HelpPopover>
          <HelpPopover label={t('剪輯桌快捷鍵', 'Editing shortcuts')} icon="keyboard">
            <ul className="rv-shortcuts-list">
              <li><span>{t('在目前時間記一筆', 'Add note at playhead')}</span><span className="rv-shortcuts-keys"><kbd>M</kbd></span></li>
              <li><span>{t('前後移動 1 秒', 'Step ±1 second')}</span><span className="rv-shortcuts-keys"><kbd>←</kbd><kbd>→</kbd></span></li>
              <li><span>{t('逐格微調', 'Step ±1 frame')}</span><span className="rv-shortcuts-keys"><kbd>⇧</kbd><kbd>←</kbd><kbd>→</kbd></span></li>
            </ul>
          </HelpPopover>
        </div>
      </div>}
  </>

  // A note being written or a graphic being edited needs the panel, even when it is folded away.
  // When the browser cannot play the shot's file, the server draws its first and last frames instead.
  const slipStills = slip && slipped ? <div className="rv-slip-stage">
    {([[t('開頭', 'Start'), slipped.start_frame], [t('結尾', 'End'), slipped.start_frame + slipped.duration_frames - 1]] as const).map(([label, at]) => <figure key={label}>
      <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={at} slip={slip.frames ? { item_id: slip.id, frames: slip.frames } : undefined} />
      <figcaption>{label}</figcaption></figure>)}
  </div> : null
  const panelShown = side || Boolean(form) || Boolean(selection) || Boolean(watched)
  // The AI's report and the notes share the panel as two tabs; editing takes the whole panel.
  const tabs = Boolean(report) && !form && !selection && !watched
  const showing = tabs ? tab : 'notes'

  // Resizable studio panes: adapt automatically to landscape vs portrait films, clamp live on window resize.
  const orientation = timeline.canvas ? orientationFor(timeline.canvas.width, timeline.canvas.height) : 'landscape'
  const [studioBounds, setStudioBounds] = useState({ width: 1440, height: 840 })
  useEffect(() => {
    const element = studio.current
    if (!element || typeof ResizeObserver === 'undefined') return
    const update = () => {
      if (element.clientWidth > 0 && element.clientHeight > 0) {
        setStudioBounds({ width: element.clientWidth, height: element.clientHeight })
      }
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [visible])
  // While the AI is editing, the saved sizes stay stored but are not applied: the default split keeps the
  // picture at its full share, and the panes can't be dragged until the AI hands the film back.
  const resolvedLayout = resolveReviewLayout(ai ? emptyReviewLayout() : layout ?? emptyReviewLayout(), orientation, studioBounds)
  // An upright or square film's stage starts at half the width beside the notes column; the picture sits in its
  // middle at the full height the timeline leaves. A width the person dragged wins.
  const canvas = timeline.canvas
  const shape = canvas && canvas.height > 0 ? aspectKey(canvas.width, canvas.height) : ''
  // A width dragged for this film shape wins; one dragged for another shape (a square film, say) does not carry over.
  const saved = orientation === 'portrait' && !ai && layout?.portrait.stageAspect === shape ? resolvedLayout.stageWidth : undefined
  // A film taller than wide stands in a full-height column as wide as its picture, with the notes and the
  // timeline in the column beside it; a square film keeps the stage above the full-width timeline.
  const beside = canvas ? besideTimeline(canvas.width, canvas.height) : false
  const fitStage = orientation === 'portrait' && canvas && canvas.height > 0
    ? beside ? Math.min(saved ?? Infinity, uprightStageWidth(studioBounds.width, studioBounds.height, canvas.width, canvas.height))
      : saved ?? Math.round(Math.max(240, Math.min((studioBounds.width - 8) / 2, studioBounds.width - 8 - 360)))
    : undefined
  // Every track shows without scrolling: a timeline height saved smaller than the tracks need grows to fit them,
  // up to the share of the screen the timeline gets by default.
  const [timelineNeed, setTimelineNeed] = useState(0)
  useEffect(() => {
    const nle = studio.current?.querySelector<HTMLElement>(':scope > .nle')
    const scroll = nle?.querySelector<HTMLElement>('.nle-scroll')
    const content = nle?.querySelector<HTMLElement>('.nle-canvas')
    if (!nle || !scroll || !content || typeof ResizeObserver === 'undefined') return
    // Tracks that stretch to fill a taller timeline count at their least height, so the need is what they take unstretched;
    // the playhead runs the timeline's whole height over the tracks and takes no room of its own.
    const natural = () => [...content.children].reduce((sum, child) => {
      const style = getComputedStyle(child)
      if (style.position === 'absolute' || style.position === 'fixed') return sum
      const least = Number.parseFloat(style.minHeight)
      return sum + (child.classList.contains('nle-track') && least > 0 ? least : (child as HTMLElement).offsetHeight)
    }, Number.parseFloat(getComputedStyle(content).paddingBottom) || 0)
    const update = () => setTimelineNeed(Math.ceil(nle.offsetHeight - scroll.clientHeight + natural()))
    update()
    const observer = new ResizeObserver(update)
    observer.observe(nle)
    observer.observe(content)
    return () => observer.disconnect()
  }, [visible])
  // The request's own height, so the timeline beside an upright film leaves the notes their share.
  const [composerSize, setComposerSize] = useState(96)
  const aiDesk = Boolean(ai)
  useEffect(() => {
    const element = studio.current?.querySelector<HTMLElement>(':scope > .rv-composer')
    if (!element || typeof ResizeObserver === 'undefined') return
    const update = () => { if (element.offsetHeight > 0) setComposerSize(element.offsetHeight) }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [visible, aiDesk])
  // Beside an upright film the timeline is as tall as its tracks need, so every track shows without scrolling, unless
  // the notes would lose their share; a height dragged by hand stands. With the panel folded, the timeline fills the column.
  const besideSaved = !ai && layout?.portrait.timelineByHand ? layout.portrait.timelineHeight : undefined
  const besideHeight = beside && panelShown && (besideSaved !== undefined || timelineNeed > 0)
    ? clampBesideTimelineHeight(besideSaved ?? timelineNeed, studioBounds.height, composerSize)
    : undefined
  // A height dragged by hand stands; only one saved before that rule is raised to show every track.
  const timelineHeight = beside ? besideHeight
    : resolvedLayout.timelineHeight === undefined ? undefined
    : !ai && layout?.[orientation].timelineByHand ? resolvedLayout.timelineHeight
    : Math.max(resolvedLayout.timelineHeight, Math.min(timelineNeed, Math.round(studioBounds.height * 0.58)))
  type ResizeAxis = 'split' | 'composer' | 'timeline'
  const [dragAxis, setDragAxis] = useState<ResizeAxis | null>(null)
  const dragState = useRef<{ axis: ResizeAxis; startX: number; startY: number; startSize: number; composerH: number; timelineH: number; latest: Partial<OrientationLayout> } | null>(null)

  // Beside its timeline an upright picture's column is never wider than the picture, which would only add bars and
  // squeeze the timeline's tools.
  function stageWithin(width: number): number {
    const bounds = studio.current
    return beside && canvas && bounds
      ? Math.min(width, uprightStageWidth(bounds.clientWidth, bounds.clientHeight, canvas.width, canvas.height))
      : width
  }

  function measurePane(selector: string, fallback: number, dim: 'width' | 'height'): number {
    const el = studio.current?.querySelector<HTMLElement>(selector)
    if (!el) return fallback
    const rect = el.getBoundingClientRect()
    const val = dim === 'width' ? rect.width : rect.height
    return val > 0 ? val : fallback
  }

  function startResize(axis: ResizeAxis, event: PointerEvent<HTMLDivElement>) {
    if (!onLayoutChange) return
    event.preventDefault()
    try { event.currentTarget.setPointerCapture(event.pointerId) } catch { /* Synthetic or unsupported pointer capture. */ }
    const composerH = measurePane('.rv-composer', resolvedLayout.composerHeight ?? 76, 'height')
    const timelineH = measurePane('.nle', resolvedLayout.timelineHeight ?? 200, 'height')
    const startSize = axis === 'split'
      ? orientation === 'portrait' ? measurePane('.rv-stage', fitStage ?? 320, 'width') : measurePane('.rv-panel', resolvedLayout.panelWidth ?? 320, 'width')
      : axis === 'composer' ? composerH : timelineH
    dragState.current = { axis, startX: event.clientX, startY: event.clientY, startSize, composerH, timelineH, latest: {} }
    setDragAxis(axis)
  }

  function moveResize(event: PointerEvent<HTMLDivElement>) {
    const activeDrag = dragState.current
    if (!activeDrag || !onLayoutChange) return
    const boundsW = studio.current?.clientWidth || studioBounds.width
    const boundsH = studio.current?.clientHeight || studioBounds.height
    let patch: Partial<OrientationLayout>
    if (activeDrag.axis === 'split') {
      // The notes panel is on the right for every shape: dragging left widens it.
      const dx = event.clientX - activeDrag.startX
      patch = orientation === 'portrait'
        ? { stageWidth: stageWithin(clampSplitWidth('portrait', activeDrag.startSize + dx, boundsW)), stageAspect: shape }
        : { panelWidth: clampSplitWidth('landscape', activeDrag.startSize - dx, boundsW) }
    } else if (activeDrag.axis === 'composer') {
      const dy = event.clientY - activeDrag.startY
      // Dragging the handle above the composer up makes the composer taller; dragging down shrinks it.
      const nextH = clampComposerHeight(activeDrag.startSize - dy, boundsH, activeDrag.timelineH)
      patch = { composerHeight: nextH }
    } else {
      const dy = event.clientY - activeDrag.startY
      const nextH = beside ? clampBesideTimelineHeight(activeDrag.startSize - dy, boundsH, activeDrag.composerH)
        : clampTimelineHeight(activeDrag.startSize - dy, boundsH, activeDrag.composerH)
      patch = { timelineHeight: nextH, timelineByHand: true }
    }
    activeDrag.latest = patch
    onLayoutChange(patch, false)
  }

  function endResize(event: PointerEvent<HTMLDivElement>) {
    const activeDrag = dragState.current
    if (!activeDrag) return
    dragState.current = null
    setDragAxis(null)
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId)
      }
    } catch { /* Pointer capture already released. */ }
    if (onLayoutChange && Object.keys(activeDrag.latest).length > 0) {
      onLayoutChange(activeDrag.latest, true)
    }
  }

  function resetAxis(axis: ResizeAxis) {
    if (!onLayoutChange) return
    if (axis === 'split') onLayoutChange({ panelWidth: undefined, stageWidth: undefined, stageAspect: undefined }, true)
    else if (axis === 'composer') onLayoutChange({ composerHeight: undefined }, true)
    else onLayoutChange({ timelineHeight: undefined, timelineByHand: undefined }, true)
  }

  function keyResize(axis: ResizeAxis, event: ReactKeyboardEvent<HTMLDivElement>) {
    if (!onLayoutChange) return
    if (event.key === 'Home' || event.key === 'Enter') { event.preventDefault(); resetAxis(axis); return }
    const step = event.shiftKey ? 40 : 16
    const boundsW = studio.current?.clientWidth || studioBounds.width
    const boundsH = studio.current?.clientHeight || studioBounds.height
    const composerH = measurePane('.rv-composer', resolvedLayout.composerHeight ?? 76, 'height')
    const timelineH = measurePane('.nle', resolvedLayout.timelineHeight ?? 200, 'height')
    if (axis === 'split' && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
      event.preventDefault()
      const dir = event.key === 'ArrowRight' ? 1 : -1
      if (orientation === 'portrait') {
        const cur = measurePane('.rv-stage', fitStage ?? 320, 'width')
        onLayoutChange({ stageWidth: stageWithin(clampSplitWidth('portrait', cur + dir * step, boundsW)), stageAspect: shape }, true)
      } else {
        const cur = measurePane('.rv-panel', resolvedLayout.panelWidth ?? 320, 'width')
        onLayoutChange({ panelWidth: clampSplitWidth('landscape', cur - dir * step, boundsW) }, true)
      }
    } else if (axis !== 'split' && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
      event.preventDefault()
      const dir = event.key === 'ArrowUp' ? 1 : -1
      if (axis === 'composer') {
        onLayoutChange({ composerHeight: clampComposerHeight(composerH + dir * step, boundsH, timelineH) }, true)
      } else {
        const nextH = beside ? clampBesideTimelineHeight(timelineH + dir * step, boundsH, composerH) : clampTimelineHeight(timelineH + dir * step, boundsH, composerH)
        onLayoutChange({ timelineHeight: nextH, timelineByHand: true }, true)
      }
    }
  }

  const studioStyle: CSSProperties = {
    ...(resolvedLayout.panelWidth !== undefined ? { ['--rv-panel-w' as string]: `${resolvedLayout.panelWidth}px` } : {}),
    ...(resolvedLayout.composerHeight !== undefined ? { ['--rv-composer-h' as string]: `${resolvedLayout.composerHeight}px` } : {}),
    ...(timelineHeight !== undefined ? { ['--rv-timeline-h' as string]: `${timelineHeight}px` } : {}),
    ...(fitStage !== undefined ? { ['--rv-fit-stage-w' as string]: `${fitStage}px` } : {}),
  }

  const resizable = Boolean(onLayoutChange) && !ai
  const showVerticalSplitter = resizable && panelShown
  const showTimelineSplitter = resizable

  return <section ref={studio} style={studioStyle} data-orientation={orientation} data-fit-stage={fitStage !== undefined ? '1' : undefined} data-side-timeline={beside ? '1' : undefined} data-custom-composer={resolvedLayout.composerHeight !== undefined ? '1' : undefined}
    className={`rv-studio${panelShown ? '' : ' is-wide'}${ai ? ' is-ai-live' : ''}${dragAxis ? ` is-dragging is-dragging-${dragAxis === 'split' ? 'col' : 'row'}` : ''}`}
    aria-label={t('審片', 'Review')}>
    {ai && <AiCursor studio={studio} target={ai.changed[0] ?? null} step={ai.step} drawing={ai.fresh.includes(ai.changed[0] ?? '')} />}
    <div ref={stageBox} className="rv-stage">
      {ai && live && <AiDrawing key={live.call_id} over projectId={projectId} csrf={csrf} runId={runId} timeline={ai.timeline ?? timeline} drafting={live} upto={live.length ?? 0} />}
      {ai && ai.revisionId ? <AiStage projectId={projectId} csrf={csrf} runId={runId} ai={ai} drawn={drawn.current} onShown={setStageStep} idle={<AiWorking progress={aiProgress} />} />
        : stage ?? (slip && slipped && slipSource && slipRoom
        ? <SlipStage key={slip.id} src={slipSource} from={slipRoom.source_start_seconds + slip.frames / fps} length={slipped.duration_frames / fps} fps={fps}
          at={Math.max(0, now - slipped.start_frame / fps)} playing={slipPlaying} onStop={() => setSlipPlaying(false)}
          aspect={timeline.canvas.width / timeline.canvas.height} focus={reframeOf(slipped)}
          fallback={slipStills} />
        : slip && slipped
        ? slipStills
        : selection
        ? <LiveFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame}
          component={componentDraft(selection)} at={selection.at} duration={selection.duration} limits={SHIFT} onMove={(x, y) => setSelection({ ...selection, x, y })}
          hold={held !== null && held >= selection.at && held < selection.at + selection.duration ? held : undefined} />
        : watched && captions[watched.item_id]?.live
        ? <LiveFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame}
          caption={watched.item_id} at={watched.start_frame} duration={watched.duration_frames}
          captionDraft={caption ? { text: caption.text.trim() || (watched.text ?? ''), delivery: caption.delivery, emphasis: caption.emphasis.split(/[、,，\s]+/).filter(Boolean) } : undefined} />
        : watched
        ? <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={Math.max(watched.start_frame, Math.min(watched.start_frame + watched.duration_frames - 1, frame))} />
        : !video
        ? <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame} />
        : <>
          <video ref={player} key={video.render_id} controls={!ai} preload="metadata"
            poster={`/api/projects/${encodeURIComponent(projectId)}/cover?v=${encodeURIComponent(video.render_id)}`}
            src={video.media_url} aria-label={t('審片用影片', 'Film under review')}
            onLoadedMetadata={(e) => { if (now > 0) e.currentTarget.currentTime = now }}
            onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)}
            onSeeked={(e) => setNow(e.currentTarget.currentTime)}
            onPlay={() => setPaused(false)} onPause={() => setPaused(true)} onEnded={() => setPaused(true)} />
          {/* The picture itself: a click plays or pauses as the player would, a double-click grabs the graphic there
              instead of going full screen. The player's own controls stay below it, full-screen button included;
              while the film is full screen a single Escape is kept for the edit where the browser allows it. */}
          {!ai && <div className="rv-hit" style={{ aspectRatio: `${timeline.canvas.width}/${timeline.canvas.height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${timeline.canvas.width / timeline.canvas.height}))` }}
            onClick={() => { const element = player.current; if (element) void (element.paused ? element.play().catch(() => undefined) : element.pause()) }} onDoubleClick={aimAt} />}
          {(paused || aim) && !scrubbing && !form && !ai && !disabled && !locked && pickable.length > 0 && <PickLayer projectId={projectId} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={frame} items={pickable} aim={aim} onAim={aimed} />}
        </>)}
      {loading && !ai && !stage && !slip && !selection && !watched && <div className="rv-stage-loading">{loading}</div>}
    </div>
    {showVerticalSplitter && <div role="separator" tabIndex={0} aria-orientation="vertical"
      aria-label={t('調整影片區與右欄寬度', 'Resize video and side panel width')}
      title={t('拖拉調整影片區與右欄寬度（雙擊回到預設）', 'Drag to resize video and side panel (double-click to reset)')}
      data-resize="split" className={`rv-splitter is-vertical${dragAxis === 'split' ? ' is-active' : ''}`}
      onPointerDown={(e) => startResize('split', e)} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}
      onDoubleClick={() => resetAxis('split')} onKeyDown={(e) => keyResize('split', e)}><span aria-hidden="true" /></div>}
    {panelShown && <aside className={`rv-panel${tabs ? ' has-tabs' : ''}`}>
      {tabs && <div className="rv-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={showing === 'report'} onClick={() => { setTab('report'); onReportOpen?.() }}>{t('AI 說明', 'AI notes')}{reportUnread && <i aria-hidden="true" />}</button>
        <button type="button" role="tab" aria-selected={showing === 'notes'} onClick={() => setTab('notes')}>{t('注記', 'Notes')}{notes.length > 0 && <span className="rv-count"><AnimatedNumber value={notes.length} /></span>}</button>
      </div>}
      {error && <p role="alert" className="rv-error">{error}</p>}
      {showing === 'report' ? report : panel}
    </aside>}
    {/* The request sits under the notes at its own size; only the picture, the panel and the timeline are dragged. */}
    {ai ? <footer className="rv-composer rv-ai-desk">
      <span className="rv-ai-badge"><span className="rv-pulse" aria-hidden="true" />{t('AI 正在剪輯', 'AI is editing')}</span>
      {live ? <Typing key={live.call_id} text={live.name ? t(`正在畫「${live.name}」`, `Drawing “${live.name}”`) : t('正在製作畫面效果', 'Drawing a graphic')} />
        : ai.summary ? <Typing key={ai.step} text={ai.summary} />
        : latestMove(aiProgress) ? <Typing key={latestMove(aiProgress)} text={latestMove(aiProgress)!} />
        : <p className="rv-ai-say">{t('暫不能手動修改', 'Manual edits wait until the AI is done')}</p>}
    </footer> : composer}
    {showTimelineSplitter && <div role="separator" tabIndex={0} aria-orientation="horizontal"
      aria-label={t('調整時間線高度', 'Resize timeline height')}
      title={t('拖拉調整時間線高度（雙擊回到預設）', 'Drag to resize timeline height (double-click to reset)')}
      data-resize="timeline" className={`rv-splitter is-horizontal is-timeline-split${dragAxis === 'timeline' ? ' is-active' : ''}`}
      onPointerDown={(e) => startResize('timeline', e)} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}
      onDoubleClick={() => resetAxis('timeline')} onKeyDown={(e) => keyResize('timeline', e)}><span aria-hidden="true" /></div>}
    <ReviewTimeline fresh={ai?.fresh ?? []} unreviewed={ai ? [] : unreviewed} timeline={ai?.timeline ?? timeline} now={ai && follow !== null ? follow : now} video={video?.media_url ?? null} selected={ai ? ai.changed[0] ?? null : selection?.id ?? watching ?? slip?.id ?? null} onSelect={form || ai ? undefined : select} liveCaptions={ai ? [] : Object.keys(captions)} onSelectCaption={form || ai ? undefined : watchCaption}
      slipTool={slipTool} onSlipTool={ai ? undefined : pickSlipTool}
      slip={slip && slipRoom ? { id: slip.id, frames: slip.frames, earlier: slipRoom.earlier, later: slipRoom.later, sourceStart: slipRoom.source_start_seconds, src: slipSource, focus: slipped ? reframeOf(slipped) : undefined } : null}
      onSlipDrag={form || disabled || locked || ai || busy ? undefined : dragSlip}
      stale={slipFollowUp?.items} gone={slipFollowUp?.gone} redo={slipFollowUp && onRedoSlips ? { shots: slipFollowUp.shots.length, items: slipFollowUp.items.length + slipFollowUp.gone.length, disabled: Boolean(disabled || locked) || slipPending, onRedo: onRedoSlips } : undefined}
      onSlipSave={saveSlip} onSlipCancel={cancelSlip} slipBusy={busy} slipNote={slipNote}
      hidden={ai ? [] : lanes(timeline).flatMap((track) => track.items).filter((item) => !editing?.components[item.item_id]).map((item) => item.item_id)}
      draft={selection ? { id: selection.id, start: selection.at, end: selection.at + selection.duration, lane: selection.lane } : null}
      onPlace={form || disabled || locked || busy ? undefined : place}
      looks={Object.fromEntries(Object.entries(editing?.components ?? {}).flatMap(([id, settings]) => {
        const index = editing?.looks?.findIndex((look) => look.look_id === (id === selection?.id ? selection.look : settings.look_id)) ?? -1
        return index >= 0 ? [[id, { name: editing!.looks![index].name, index }]] : []
      }))}
      onSeek={(seconds) => {
        if (ai) return
        // Scrubbing goes back to the film unless a slip is waiting to be saved.
        if (slip && slip.frames === 0) cancelSlip()
        seek(seconds); if (form) setForm({ ...form, at: seconds }) }}
      onMark={ai ? undefined : mark}
      markDisabled={disabled || busy || Boolean(form)}
      onScrubChange={setScrubbing}
      notes={notes.map(({ item, at, target: label }) => ({ id: item.reference_id, at, label: `${kindLabel[item.kind]} ${label}`, kind: item.kind }))} />
  </section>
}

/** The AI's latest step, written out a few letters at a time like someone typing. */
function Typing({ text }: { text: string }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (shown >= text.length) return
    const timer = window.setTimeout(() => setShown((value) => value + 1), 28)
    return () => window.clearTimeout(timer)
  }, [shown, text])
  return <p className="rv-ai-say" aria-live="polite" data-tip={text}><strong>AI</strong>{text.slice(0, shown)}<span className="rv-ai-caret" aria-hidden="true" /></p>
}

/** A pointer the AI moves: it glides to what the latest step changed on the timeline and clicks it,
 *  or, for something it just added, drags it out from its start to its end as the clip draws in. */
// How long a finished design stays drawn while the view catches up to the step that saved it, or
// when that step never comes (Clipen turned the call down).
const DRAWN_HOLD_MS = 30000

function AiCursor({ studio, target, step, drawing }: { studio: RefObject<HTMLElement | null>; target: string | null; step: number; drawing: boolean }) {
  const [at, setAt] = useState<{ x: number; y: number; drag: boolean } | null>(null)
  useEffect(() => {
    const root = studio.current
    if (!root || !target) return
    const box = () => {
      const element = root.querySelector<HTMLElement>(`.nle-clip[data-id="${CSS.escape(target)}"]`)
      if (!element) return null
      const clip = element.getBoundingClientRect(), frame = root.getBoundingClientRect()
      return { left: clip.left - frame.left, right: clip.right - frame.left, y: clip.top - frame.top + clip.height / 2, width: clip.width }
    }
    const point = () => { const place = box(); if (place) setAt({ x: place.left + Math.min(place.width / 2, 40), y: place.y, drag: false }) }
    // Bring the clip into view the way a person would scroll to it, then point at it.
    root.querySelector<HTMLElement>(`.nle-clip[data-id="${CSS.escape(target)}"]`)?.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' })
    const timers = drawing
      ? [window.setTimeout(() => { const place = box(); if (place) setAt({ x: place.left, y: place.y, drag: false }) }, 220),
        window.setTimeout(() => { const place = box(); if (place) setAt({ x: place.right, y: place.y, drag: true }) }, 950)]
      : [window.setTimeout(point, 220)]
    // The page can be resized or the timeline scrolled while the AI points; keep the pointer on the clip.
    const resized = new ResizeObserver(point)
    resized.observe(root)
    return () => { timers.forEach((timer) => window.clearTimeout(timer)); resized.disconnect() }
  }, [studio, target, step, drawing])
  if (!at) return null
  return <span className={`rv-ai-cursor${at.drag ? ' is-dragging' : ''}`} style={{ transform: `translate(${at.x}px, ${at.y}px)` }} aria-hidden="true">
    <svg viewBox="0 0 24 24" width="22" height="22"><path d="M3 2l7 19 2.5-7.5L20 11z" /></svg>
    <span key={step} className="rv-ai-click" /><span className="rv-ai-tag">AI</span>
  </span>
}

/** Where in its footage a shot's picture is kept when the footage is another shape than the film: the middle unless the AI chose. */
function reframeOf(item: { effects?: Array<{ effect_id: string; parameters: Record<string, unknown> }> }) {
  const frame = item.effects?.find((effect) => effect.effect_id === 'video.reframe')?.parameters ?? {}
  const part = (value: unknown) => Math.min(1, Math.max(0, typeof value === 'number' ? value : .5))
  return { x: part(frame.x), y: part(frame.y) }
}
