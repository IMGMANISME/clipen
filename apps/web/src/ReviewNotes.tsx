import { px } from './size'
import { AIMark } from './AIMark'
import { IconButton } from './Tip'
import { useProvider } from './providerContext'
import { t } from './i18n'
import { AnimatedNumber } from './AnimatedNumber'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent as ReactKeyboardEvent, MouseEvent, PointerEvent, ReactNode } from 'react'
import type { Doing } from './api'
import { backByHand, editByHand, elementsMoving, getProductionWorkbench, leaveCaptionOut, lookAtElement, whereItStands, turnCaptions, makeShotsAgain, updateProductionReference, writeCaption } from './api'
import type { CaptionDraft, ComponentDraft, ElementLook, ElementMove, HandAhead, HandChange, LetterStyle, ElementsMoving, FilmElement, FilmPreview, ProductionWorkbenchState, RefinementReference, ReferenceState, SlipDraft, SoundChange, Unsaid } from './api'
import { keepAsking } from './keepAsking'
import { ComponentInspector, StillFrame } from './ComponentEditor'
import { SHIFT, componentChanged, componentDraft, lanes, openComponent, retime } from './componentEdit'
import type { ComponentEdit } from './componentEdit'
import { readNoteDraft } from './reviewDraft'
import { useUnsaved } from './unsaved'
import { ReviewTimeline } from './ReviewTimeline'
import type { About } from './ReviewTimeline'
import { noteSeed, onlySeed } from './filmFacts'
import { useAiDrafting } from './aiLive'
import type { AiLive } from './aiLive'
import { AiDrawing } from './AiDrawing'
import { AiSketch, useAiSketches } from './AiSketches'
import { AiStage } from './AiStage'
import { AiWorking } from './AiWorking'
import type { ProductionProgress } from './productionStages'
import { SlipStage } from './SlipStage'
import { JoinInspector } from './JoinInspector'
import { EarlierControls, EarlierPicture, EarlierTimeline } from './EarlierFilm'
import type { EarlierFilm } from './EarlierFilm'
import { joinChanged, joinDraft, joinFrame, joinsOf, openJoin, seen } from './joinEdit'
import type { JoinEdit } from './joinEdit'
import type { SlipFollowUp } from './slipFollowUp'
import { LinesToCheck } from './LinesToCheck'
import { LiveFrame, PickLayer } from './LiveFrame'
import { PlayerBar } from './PlayerBar'
import { StudioIcon } from './StudioIcon'
import { elementLabels } from './timelineTracks'
import { ElementPanel, ElementStage } from './ElementEditor'
import { CaptionGap } from './CaptionGap'
import { WHOLE, carried, coloursOf, firstPart, laidOut, placeOf, putPart, placedAt, putAt, rebased, recoloured, resized, shownAs, stoodAs, styled as styleOf, tidy, toDraw } from './elementParts'
import { clipsAhead } from './handEdit'
import { handFacts, handNote, handNoteId, tunable } from './handNote'
import { ShotPanel, ThingPanel } from './HandPanel'
import type { Stood } from './elementParts'
import type { PutBack } from './ChangeReportView'
import { dropMoves, keepMoves, keptMoves } from './keptMoves'
import { clips, clock, describeNote, kindLabel, noteKinds, parseClock, placeholders, selfExplained, targetsAt } from './reviewModel'
import { clampSlip } from './slipMath'
import { fullscreenElement, lockEscape, unlockEscape } from './fullscreenEscape'
import { heldTimelineHeight, timelineFor, aspectKey, besideTimeline, clampBesideTimelineHeight, clampComposerHeight, clampSplitWidth, clampTimelineHeight, emptyReviewLayout, orientationFor, resolveReviewLayout, uprightStageWidth } from './reviewLayout'
import type { OrientationLayout, StoredReviewLayout } from './reviewLayout'
import { AiFloat } from './AiFloat'
import { Pieces, useAiAt } from './AiAt'
import { atWork, AiCursors, besideDoes, stateOf } from './AiCursors'
import type { Cursor } from './AiCursors'
import { CutPass } from './CutPass'
import { shotStills, shownBy, standIn } from './aiMotion'
import { EASE, calm } from './motion'
import type { NoteDraft, NoteForm as Form } from './reviewDraft'
import { useFootageBack } from './footageBack'

type Props = {
  visible: boolean; projectId: string; csrf: string; runId: string; data: ProductionWorkbenchState; video: FilmPreview | null; disabled: boolean
  /** An AI is at the film: what is in it can be tried out by hand all the same, and goes into it once the AI is done. */
  held?: boolean
  /** A text of the person's an AI wrote anew, to be put back: it waits like anything they change. */
  putBack?: (PutBack & { nonce: number }) | null
  /** Why the film cannot be changed right now (for example, a new version is being rendered). */
  locked?: string
  onChanged: (state: ReferenceState) => void; onDirty: (dirty: boolean) => void
  /** Save or remove a graphic, or correct a caption; each resolves true once done. */
  onSaveComponent: (draft: ComponentDraft) => Promise<boolean>
  onSaveCaption: (draft: CaptionDraft) => Promise<boolean>
  /** Captions for lines Clipen was not sure of, in the person's words. */
  onAddCaptions?: (lines: Array<{ cue_id: string; text: string }>) => Promise<boolean>
  onRemoveComponent: (elementId: string) => Promise<boolean>
  onRemoveCaption?: (elementId: string) => Promise<boolean>
  /** Show a shot from another stretch of its footage, keeping its place in the film. */
  onSaveSlip: (draft: SlipDraft) => Promise<boolean>
  /** How a shot becomes the next: its settings, or null for a plain cut. */
  onSaveJoin: (itemId: string, draft: Record<string, unknown> | null) => Promise<boolean>
  /** Slipped shots no AI round has had yet, and what plays over them; with the button that asks the AI to redo only that. */
  slipFollowUp?: SlipFollowUp | null
  onRedoSlips?: () => void
  /** Shown in place of the player, e.g. an older version being compared. */
  /** An earlier version being watched: its picture and timeline stand in place of the film there is now, which waits as it was left. */
  past?: { film: EarlierFilm; bar: ReactNode } | null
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
  /** The version whose report tells of something the person had changed by hand, until it is read. */
  reportCalls?: string | null
  /** Where the next change is asked of the AI: under the side panel, or under the film when it is folded away. */
  composer?: ReactNode
  /** Puts a request into that box, for the person to send. */
  onRequest?: (text: string) => void
  /** Everything on the timeline that was to be drawn and shows nothing, handed to the AI in one round. */
  onDrawAgain?: (names: string[]) => void
  /** While the AI edits: the cut it is working on, what its latest step changed, and how to stop it. */
  ai?: AiLive | null
  /** What the AI is at while it changes the film that is on the page: shown where it is, and the film stays the person's to play. */
  doing?: Doing | null; /** The AI that works on it, and whether it changes a film that is there. */ aiProvider?: string; changing?: boolean
  /** While the AI edits: its latest moves and the step it is on, for the time before it saves a change. */
  aiProgress?: ProductionProgress | null
  /** User-adjusted panel, composer and timeline sizes per film orientation. */
  layout?: StoredReviewLayout
  onLayoutChange?: (patch: Partial<OrientationLayout>, commit: boolean) => void
  /** Read the film anew, after something was changed beside the page. */
  onRefresh?: () => Promise<void>
  /** Something to know that is no error, said for a moment. */
  onSay?: (text: string) => void
  /** The picture at this frame is the cover from now on; null: the one that is chosen for them. */
  onCover?: (frame: number | null) => void
  /** Jump the playhead to a specific second when arriving from transcripts. */
  jumpTo?: { seconds: number; nonce: number; versionId?: string } | null
}

/** The player's two rows under an upright picture (index.css). */
const notChanged = () => t('沒換成，片子沒變', 'Not changed; the film is as it was')
const PLAYER_HIGH = 76
/** So wide a column beside an upright film has room for two things side by side. */
const DESK_WIDTH = 900  // at the page's plain size

/** Watch the film, note what to change, and edit its graphics: player, side panel and timeline. */
// Set once the hint for changing which part of a shot is used has been followed.
const SLIP_HINT_SEEN = 'clipen.slip-hint-seen'
function slipHintSeen() { try { return localStorage.getItem(SLIP_HINT_SEEN) === '1' } catch { return true } }
function markSlipHintSeen() { try { localStorage.setItem(SLIP_HINT_SEEN, '1') } catch { /* The hint only shows again next time. */ } }

type Listed = { of: string; now: FilmElement[]; before: { of: string; now: FilmElement[] } | null }

/** The picture a player shows, small, or null where it has none. */
function pictureOf(player: HTMLVideoElement | null): string | null {
  if (!player || player.readyState < 2 || !player.videoWidth) return null
  try {
    const canvas = document.createElement('canvas'), scale = Math.min(1, 720 / Math.max(player.videoWidth, player.videoHeight))
    canvas.width = Math.round(player.videoWidth * scale); canvas.height = Math.round(player.videoHeight * scale)
    canvas.getContext('2d')?.drawImage(player, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/jpeg', .8)
  } catch { return null }
}

export function ReviewNotes({ visible, projectId, csrf, runId, data, video, disabled, held: byAI = false, putBack = null, reportCalls = null, locked, onChanged, onDirty, onSaveComponent, onSaveCaption, onAddCaptions, onRemoveComponent, onRemoveCaption, onSaveSlip, onSaveJoin, slipFollowUp = null, onRedoSlips, past: watchedPast = null, loading, unreviewed = [], side = true, report, reportUnread = false, onReportOpen, composer, onRequest, onDrawAgain, ai = null, doing = null, aiProvider, changing = false, aiProgress = null, layout, onLayoutChange, jumpTo = null, onRefresh, onSay, onCover }: Props) {
  const timeline = data.revision.timeline
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const past = ai?.revisionId ? null : watchedPast
  const stage = past ? <EarlierPicture film={past.film} /> : null
  const state = data.references ?? { version: 0, items: [] }
  const player = useRef<HTMLVideoElement | null>(null)
  // What the player showed last stands behind the next one until that has a picture of its own, so a new version never blinks.
  const lastSeen = useRef<string | null>(null), wasPlayed = useRef(false)
  const holdPlayer = useCallback((element: HTMLVideoElement | null) => {
    if (!element) lastSeen.current = pictureOf(player.current) ?? lastSeen.current
    else if (lastSeen.current) element.style.background = `var(--beside-film) url(${lastSeen.current}) center / contain no-repeat`
    if (element) wasPlayed.current = true
    player.current = element
  }, [])
  // Whether the film was playing when a newer one took its place: that one plays on from there.
  const playing = useRef(false)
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
  // The cover only stands in until the film has its own picture: then what is seen is where the playhead is.
  const [filled, setFilled] = useState('')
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
  const [join, setJoin] = useState<JoinEdit | null>(null)
  const slipped = slip ? clips(timeline).find((item) => item.item_id === slip.id) : undefined
  const slipRoom = slip ? data.shots?.[slip.id] : undefined
  // A film the AI made as one piece: which part of the footage a shot shows and how it joins the next are in the picture itself.
  const madeWhole = Object.values(data.shots ?? {}).some((shot) => shot.made)
  // The slip tool (Y), as in an editing app: with it on, dragging a shot on V1 slips it in its footage.
  const [slipTool, setSlipTool] = useState(false)
  // Playing the shot's new part in a loop (Space), and a one-line note in the timeline's toolbar.
  const [slipPlaying, setSlipPlaying] = useState(false)
  const [slipNote, setSlipNote] = useState('')
  const slipPending = Boolean(slip && slip.frames !== 0)
  // The shot's own file, which the browser plays to show any part of it without asking the server.
  const slipSource = slipRoom?.version_id ? `/api/projects/${encodeURIComponent(projectId)}/media/${encodeURIComponent(slipRoom.version_id)}` : undefined
  // A component of a film made whole, taken up to be moved; what was moved and is not in the film yet.
  const inFilm = data.in_the_picture ?? []
  // What was done by hand on the timeline stands there at once, while the film it is in is still being made.
  const [ahead, setAhead] = useState<HandAhead | null>(null)
  const elements = ahead?.elements ?? inFilm
  const names = Object.fromEntries(Object.entries(data.shots ?? {}).map(([id, shot]) => [id, shot.name]))
  /** The shot that is picked, by the name every version has it under. */
  const [picked, setPicked] = useState<string | null>(null)
  const [element, setElement] = useState<string | null>(null)
  const [looks, setLooks] = useState<Record<string, ElementLook>>({})
  // What was changed and not put into the film stays on this computer until it is, or until the person lets go of it.
  const [before] = useState(() => keptMoves(projectId, runId))
  const [moves, setMoves] = useState<Record<string, ElementMove>>(before?.moves ?? {})
  /** The version that what waits was changed in. */
  const standsOn = useRef(before?.revisionId ?? data.revision.revision_id)
  /** What each of them said when it was changed: an AI may have written it anew since. */
  const stood = useRef<Record<string, Stood>>(before?.stood ?? {})
  /** The one thing of a component that is taken up, where it holds more than one (elementParts.ts). */
  const [parts, setParts] = useState<Record<string, number>>({})
  const opening = useRef<string | null>(null)
  const asked = useRef<Record<string, Promise<ElementLook>>>({})
  /** How a component would look with what was changed of its words, drawn by the engine itself. */
  const [styled, setStyled] = useState<Record<string, { key: string; look: ElementLook }>>({})
  const [styling, setStyling] = useState(false)
  const styledAt = useRef(-Infinity)
  const movedBefore = useRef<{ at: number; of: string; moves: Record<string, ElementMove> }[]>([])
  const [moving, setMoving] = useState<ElementsMoving | null>(null)
  /** The version that what was moved here went into: 'now' while it is made. Known by its name, since the page may hear of the version in the same breath as that it is made. */
  const [putInto, setPutInto] = useState<string | null>(null)
  const [elementError, setElementError] = useState('')
  useFootageBack(setElementError, '')
  const [elementsOf, setElementsOf] = useState(before?.revisionId ?? data.revision.revision_id)
  useEffect(() => { movedBefore.current = [] }, [data.revision.revision_id])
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
  // Something the person had changed by hand is another now: that is what they see first of the new version.
  const [called, setCalled] = useState<string | null>(null)
  if (reportCalls && called !== reportCalls) { setCalled(reportCalls); setTab('report') }
  const [error, setError] = useState('')
  useFootageBack(setError, '')
  const listed = useRef<Listed>({ of: '', now: [], before: null })
  // The shot the page looks at by itself while the AI works: the playhead stands there.
  const [passing, setPassing] = useState<number | null>(null)
  const [gapOpen, setGapOpen] = useState<string | null>(null)
  const [written, setWritten] = useState<Record<string, string>>(before?.written ?? {})
  const [leftOut, setLeftOut] = useState<string[]>([])
  /** What an AI did to a component the person had changes for that are not in the film yet: said until they are done with them. */
  const [aiMade, setAiMade] = useState('')
  /** The version what is kept has still to be laid over, one component after the other. */
  const [followed, setFollowed] = useState<string | null>(null)
  const [lasted, setLasted] = useState(timeline.duration_frames)
  const latest = useRef({ elements: inFilm, revision: data.revision.revision_id })
  useEffect(() => { latest.current = { elements: inFilm, revision: data.revision.revision_id } })
  const sayLost = (lost: string[]) => setAiMade(t(`這個元件已經不在片子裡，沒套用的修改放不回去${lost.some(Boolean) ? `。你打的字：「${lost.filter(Boolean).join('」「')}」` : '。'}`,
      `A component is no longer in the film, so its unapplied change has nowhere to go${lost.some(Boolean) ? `. What you had written: “${lost.filter(Boolean).join('” “')}”` : '.'}`))
  if (elementsOf !== data.revision.revision_id) {
    // The film went on to its next version. What was put into it is done with; what is not in it yet stays with the component it is
    // of, which is still open where it was, and only what has no component any more is told of, words and all.
    const done = putInto === 'now' || putInto === data.revision.revision_id, { kept, lost } = done ? { kept: {}, lost: [] } : carried(moves, inFilm)
    setElementsOf(data.revision.revision_id); setLooks({}); setStyled({}); setElementError(''); asked.current = {}
    setMoves(kept)
    if (!done) setFollowed(data.revision.revision_id)
    if (done || !element || !inFilm.some((one) => one.id === element)) { setElement(null); setParts({}) }
    if (done) setAiMade('')
    if (lost.length) sayLost(lost)
    if (draft?.revisionId === elementsOf && lasted === timeline.duration_frames) setDraft({ ...draft, revisionId: data.revision.revision_id })
    setLasted(timeline.duration_frames)
  }
  useEffect(() => {
    // Where each stands in the picture, as long as it is known: an AI may put the component elsewhere, and it is this place they chose.
    if (!followed) standsOn.current = data.revision.revision_id
    if (!followed) for (const [id, move] of Object.entries(moves)) {
      const look = looks[id], need = look && toDraw(look, move)
      if (look && stood.current[id] && (!need || styled[id]?.key === JSON.stringify(need))) stood.current[id] = { ...stood.current[id], at: placedAt(lookOf(id)!, move) }
    }
    keepMoves(projectId, runId, { revisionId: standsOn.current, moves, written, stood: stood.current })
  }, [projectId, runId, data.revision.revision_id, moves, written, looks, styled, followed]) // eslint-disable-line react-hooks/exhaustive-deps
  // Opened again with something left from last time: it is there as it was left.
  useEffect(() => { const one = Object.keys(moves).find((id) => elements.some((some) => some.id === id)); if (before && one) void openElement(one) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // An AI may have changed the same component: what the person had changed of it stands on what it is now, and they are told.
  useEffect(() => {
    if (!followed || !visible) return
    let over = false
    void (async () => {
      const told: string[] = [], gone: string[] = []
      for (const id of Object.keys(moves)) {
        const was = stood.current[id], look = await readElement(id).catch(() => null)
        if (over) return
        if (!look || !was) continue
        const is = stoodAs(look), next = rebased(moves[id], was, is), shown = next.move && await drawnAs(id, look, next.move)
        if (over) return
        stood.current[id] = { ...is, at: was.at }
        gone.push(...next.lost)
        const theirs = handMade.current !== followed && (next.now.length > 0 || (was.drawn !== undefined && was.drawn !== is.drawn))
        if (theirs) told.push(next.now[0] ?? (elementLabels(elements, t)[id] || t('元件', 'Component')))
        setMoves((last) => { if (!last[id]) return last; const now = { ...last }, move = shown && next.move && putAt(shown, next.move, was.at); if (move) now[id] = move; else delete now[id]; return now })
      }
      // What was changed before that was changed on a component that stood elsewhere.
      movedBefore.current = []
      setFollowed(null)
      if (gone.length) setAiMade(t(`AI 改了這裡，你打的是「${gone.join('」「')}」`, `The AI wrote this component anew, so what you had written has no place: “${gone.join('” “')}”`))
      else if (told.length) setAiMade(t(`AI 也改了「${told.join('」「')}」，看過再套用`, `The AI also changed “${told.join('” “')}”. Your change is not applied yet; look before you apply it`))
    })()
    return () => { over = true }
  }, [followed, visible]) // eslint-disable-line react-hooks/exhaustive-deps
  // The component that stayed open is read again as it stands in this version.
  useEffect(() => { if (element && !looks[element] && visible && standsAlone(element)) void readElement(element).catch((e) => setElementError(e instanceof Error ? e.message : String(e))) }, [elementsOf]) // eslint-disable-line react-hooks/exhaustive-deps
  const frame = Math.max(0, Math.min(timeline.duration_frames - 1, Math.round(now * fps)))
  const formFrame = form ? Math.round(form.at * fps) : frame
  const targets = targetsAt(timeline, formFrame)
  const shot = targets[0]
  const layers = (clips(timeline).find((clip) => clip.item_id === shot?.id)?.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers').flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
  // A film without music has none to fill a quiet passage with.
  const withMusic = data.in_the_picture?.some((one) => one.kind === 'music') || clips(timeline).some((clip) => clip.effects?.some((effect) => effect.effect_id === 'audio.layers'))
  useEffect(() => { onDirty(Boolean(busy || draft)) }, [busy, draft, onDirty])
  useEffect(() => { if (!visible) player.current?.pause() }, [visible])
  const lastJump = useRef<number | null>(null)
  useEffect(() => {
    if (!visible || !jumpTo || lastJump.current === jumpTo.nonce) return
    lastJump.current = jumpTo.nonce
    const maxSec = Math.max(0, (timeline.duration_frames - 1) / fps)
    const target = jumpTo.versionId ? filmTimeOf(jumpTo.versionId, jumpTo.seconds) : { seconds: jumpTo.seconds, exact: true }
    if (!target) {
      setError(t('這一版沒用到', 'Not used in this version'))
      return
    }
    const clamped = Math.max(0, Math.min(maxSec, target.seconds))
    setError(target.exact ? '' : t('沒剪進去，跳到最近的地方', 'Not in the film; went to the nearest shot'))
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
  // The AI is done: the picture it held up lands in the page, and the timeline is shown once from its start to its end.
  const wasAi = useRef(false)
  useEffect(() => {
    const was = wasAi.current
    wasAi.current = Boolean(ai)
    if (was && !ai && visible && player.current) landFilm(studio.current)
  }, [Boolean(ai), visible]) // eslint-disable-line react-hooks/exhaustive-deps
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
  // What the AI paints is shown from its first draft: until the film has moved on to something else, and every draft had its turn.
  const sketches = useAiSketches(projectId, runId, Boolean(ai), fps)
  const sketch = ai && !live && sketches.now
    && (sketches.waiting > 0 || ai.step <= sketches.now.ordinal || ai.changed.includes(sketches.now.painting_id)) ? sketches.now : null
  // The timeline points at what is drawn: its own piece once it is in the film, the shot it is for until then.
  const aiAt = !ai ? null : !sketch ? ai.changed[0] ?? null
    : ai.changed.includes(sketch.painting_id) ? sketch.painting_id
    : clips(ai.timeline ?? timeline).find((item) => item.start_frame <= sketch.start_frame && sketch.start_frame < item.start_frame + item.duration_frames)?.item_id ?? null
  // Nothing drawn over the film yet: the shots come first, and that is said rather than left to look forgotten.
  const cutFirst = Boolean(ai?.timeline) && stageStep >= 0 && !sketch && !live && sketches.count === 0 && !(editing?.paintings?.length)
    && !ai!.timeline!.tracks.some((track) => track.track_id.startsWith('program-components') && track.items.length > 0)
  // While the AI changes the film, the page goes where it is, unless the person is at something: playing, dragging, writing, or
  // somewhere they have just gone themselves.
  const touched = useRef(0), wentTo = useRef<number | null>(null)
  const handsOn = () => { touched.current = Date.now() }
  const aiWhere = useAiAt(doing, ai?.timeline ?? timeline, elements, projectId, runId)
  // While a first film is cut the stage shows the AI's own steps instead.
  const aiIs = ai ? null : aiWhere
  const goTo = aiIs?.stop && aiIs.jump && aiIs.second !== null ? aiIs.stop.key : null
  useEffect(() => {
    const film = player.current, second = aiIs?.second
    if (!goTo || second == null || !film || !visible || !film.paused || scrubbing || form || element || gapOpen || Date.now() - touched.current < 8000) return
    if (document.activeElement?.matches('input:not([type=range]), textarea, select, [contenteditable="true"]')) return
    wentTo.current = second
    setNow(second); film.currentTime = second
  }, [goTo]) // eslint-disable-line react-hooks/exhaustive-deps
  function seek(seconds: number) {
    touched.current = Date.now()
    setNow(seconds)
    if (player.current) player.current.currentTime = seconds
  }
  function mark() {
    player.current?.pause()
    const at = player.current ? player.current.currentTime : now
    setSelection(null); setPicked(null); setTab('notes'); setNow(at); setError('')
    setForm({ referenceId: '', at, end: '', kind: outdated?.kind ?? 'change', target: '', note: outdated?.note ?? '', gain: outdated?.gain ?? -12, fill: outdated?.fill ?? true, layer: '' })
  }
  /** A note for the AI about something the timeline cannot change by hand: painted into the picture, or the music. */
  function askAbout(id: string, at: number, about: About, wish = '') {
    if (form || holdForSlip()) return
    player.current?.pause()
    seek(at)
    setSelection(null); setWatching(null); setSlip(null); setPicked(null); setElement(null); setTab('notes'); setNow(at); setError('')
    const named = targetsAt(timeline, Math.round(at * fps)).some((entry) => entry.id === id)
    setForm({ referenceId: '', at, end: '', kind: about.kind === 'music' ? 'audio' : 'change', target: named ? id : '', note: about.kind === 'music' ? '' : noteSeed(about, (seconds) => clock(seconds, true), t) + wish, gain: -12, fill: true, layer: '' })
  }
  /** A component of which nothing is to be seen: a note that asks for it, ready to be sent. */
  function askForElement(id: string, wish: string) {
    const one = elements.find((some) => some.id === id)
    if (!one) return
    const start = one.start_frame, end = start + one.duration_frames, of = clips(timeline).findIndex((shot) => shot.start_frame <= start + 1 && shot.start_frame + shot.duration_frames >= end - 1)
    setElement(null)
    askAbout(id, (start + end) / 2 / fps, { kind: 'picture', label: elementLabels(elements, t)[id] ?? one.name, start: start / fps, end: end / fps, shot: of < 0 ? null : of + 1 }, wish)
  }
  /** Something else opened while a shot has an unsaved change: it waits until the change is saved or dropped. */
  function holdForSlip() {
    if (!slipPending) return false
    setError(t('先存下或取消', 'Save or cancel first'))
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
  /** A component pressed on the timeline or the picture: it opens over the film, where it is seen best. */
  /** What a component looks like, asked for once: the pointer resting on it is enough to have it ready when it is pressed. */
  function readElement(id: string): Promise<ElementLook> {
    const revision = data.revision.revision_id
    const own = asked.current[id] ??= lookAtElement(csrf, projectId, runId, revision, id).then((look) => { if (asked.current[id] === own) { setLooks((last) => ({ ...last, [id]: look })); if (!moves[id]) stood.current[id] = stoodAs(look) } return look }, (error) => { if (asked.current[id] === own) delete asked.current[id]; throw error })
    return own
  }
  /** Whether it stands in the picture by itself, so there is something of it to take hold of there. */
  const standsAlone = (id: string) => inFilm.find((one) => one.id === id)?.at !== undefined
  function openedElement(look: ElementLook) { setParts((last) => ({ ...last, [look.element]: last[look.element] ?? firstPart(look) })); seek(look.frame / fps) }
  async function openElement(id: string, frameWanted?: number) {
    if (form || moving || holdForSlip()) return
    player.current?.pause()
    setError(''); setSelection(null); setSlip(null); setWatching(null); setJoin(null); setPicked(null); setElementError(''); setGapOpen(null); setElement(id)
    opening.current = id
    if (looks[id] && frameWanted === undefined) { openedElement(looks[id]); return }
    // Meanwhile the film shows where it is to be seen.
    const one = elements.find((some) => some.id === id)
    if (one && frameWanted === undefined) seek((one.start_frame + Math.floor(one.duration_frames / 2)) / fps)
    // What lies on a wall or goes along with somebody has no box of its own; what the film does not have yet is read once it has.
    if (!standsAlone(id)) return
    try {
      const look = frameWanted === undefined ? await readElement(id) : await lookAtElement(csrf, projectId, runId, data.revision.revision_id, id, frameWanted)
      if (frameWanted !== undefined) setLooks((last) => ({ ...last, [id]: look }))
      if (opening.current === id) openedElement(look)
    } catch (e) { if (opening.current === id) setElementError(e instanceof Error ? e.message : t('讀不到位置', 'Its place could not be read')) }
  }
  // A text of theirs that an AI wrote anew, put back: it is there to be looked at, and goes into the film like anything they change.
  useEffect(() => {
    if (!putBack) return
    const one = elements.find((some) => some.name === putBack.name && (some.shot ?? null) === putBack.shot)
    if (!one) { setError(t('元件不在了', 'This component is no longer in the film')); return }
    void openElement(one.id)
    void readElement(one.id).then((look) => {
      const { words = {}, type, place } = putBack.back
      const style = styleOf(look, type ?? look.type ?? {}, words), move: ElementMove = { by: [0, 0], from: [0, 0], ...(style ? { style } : {}) }
      return drawnAs(one.id, look, move).then((shown) => {
        const back = putAt(shown, move, place && { whole: place })
        remember('', true)
        if (back) setMoves((last) => ({ ...last, [one.id]: back }))
      })
    }).catch(() => { /* The stage says why it cannot be read. */ })
  }, [putBack?.nonce]) // eslint-disable-line react-hooks/exhaustive-deps
  /** One drag, or one run of the arrow keys, is one step back. */
  function remember(of: string, own = false) {
    const now = Date.now(), last = movedBefore.current.at(-1)
    if (own || !last || last.of !== of || now - last.at > 600) movedBefore.current.push({ at: now, of, moves })
    else last.at = now
  }
  // While places wait to be put into the film, undo takes back the last of them, and not the film before it.
  useEffect(() => {
    if (!visible || !Object.keys(moves).length && !movedBefore.current.length && !ahead) return
    const back = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.shiftKey || event.key.toLowerCase() !== 'z' || (event.target as HTMLElement | null)?.closest('textarea')) return
      const last = movedBefore.current.pop() ?? (Object.keys(moves).length ? { moves: {} } : undefined)
      if (moving || !last && !ahead) return
      event.preventDefault(); event.stopImmediatePropagation(); (document.activeElement as HTMLElement | null)?.blur?.()
      if (last) setMoves(last.moves); else void undoHand()
    }
    window.addEventListener('keydown', back, true)
    return () => window.removeEventListener('keydown', back, true)
  }, [visible, moves, moving, ahead]) // eslint-disable-line react-hooks/exhaustive-deps
  /** A component as it would be with its unsaved style, over the picture without it. */
  const lookOf = (id: string): ElementLook | null => {
    const look = looks[id] ?? null
    return look && shownAs(look, toDraw(look, moves[id]) ? styled[id]?.look : null)
  }
  /** The same with a style that nothing was drawn of yet. */
  async function drawnAs(id: string, look: ElementLook, move: ElementMove): Promise<ElementLook> {
    const need = toDraw(look, move)
    if (!need) return look
    const own = await lookAtElement(csrf, projectId, runId, data.revision.revision_id, id, look.frame, need).catch(() => null)
    if (own) setStyled((last) => ({ ...last, [id]: { key: JSON.stringify(need), look: own } }))
    return shownAs(look, own)
  }
  const drawing = element && looks[element] ? toDraw(looks[element], moves[element]) : null, styleKey = drawing ? JSON.stringify(drawing) : ''
  const part = element ? parts[element] ?? firstPart(looks[element] ?? null) : WHOLE
  useEffect(() => {
    if (!element || !styleKey || styled[element]?.key === styleKey || moving) { setStyling(false); return }
    const id = element, frame = looks[id]?.frame
    let over = false
    setStyling(true)
    // One change is drawn at once; while more come, as in typing, only what it comes to.
    const since = performance.now() - styledAt.current
    styledAt.current = performance.now()
    const wait = window.setTimeout(() => {
      lookAtElement(csrf, projectId, runId, data.revision.revision_id, id, frame, JSON.parse(styleKey) as LetterStyle)
        .then((look) => { if (!over) { setStyled((last) => ({ ...last, [id]: { key: styleKey, look } })); setError('') } })
        .catch((e) => { if (!over) setError(e instanceof Error ? e.message : t('沒畫成功', 'Could not be drawn')) })
        .finally(() => { if (!over) setStyling(false) })
    }, since > 250 ? 0 : 250)
    return () => { over = true; window.clearTimeout(wait) }
  }, [element, styleKey, moving]) // eslint-disable-line react-hooks/exhaustive-deps
  /** Something of a component changed, of what is not in the film yet; back as it was, nothing is left of it. */
  function change(id: string, own: (had: ElementMove) => ElementMove) {
    setMoves((last) => {
      const [x, y] = looks[id]?.box ?? [0, 0], move = tidy(own(last[id] ?? { by: [0, 0], from: [x, y] })), next = { ...last }
      if (move) next[id] = move; else delete next[id]
      return next
    })
  }
  const withStyle = ({ style: _, ...rest }: ElementMove, style: LetterStyle | null): ElementMove => ({ ...rest, ...(style ? { style } : {}) })
  function styleElement(style: LetterStyle | null) {
    const look = element ? looks[element] : null
    if (!element || !look?.box) return
    // Its panel knows of its letters; how large it is and its colours stay as they are.
    const { scale, colours } = moves[element]?.style ?? {}, whole = scale || colours ? styleOf(look, style?.type ?? look.type ?? {}, style?.words ?? {}, { type: {}, scale, colours }) : style
    remember(`${element}/style`); change(element, (had) => withStyle(had, whole))
  }
  function moveElement(x: number, y: number) {
    const look = element ? lookOf(element) : null, here = look && placeOf(look, element ? moves[element] : undefined)
    if (!element || !look || !here) return
    if (part !== WHOLE && look.parts) {
      const style = putPart(look, moves[element], part, x, y)
      remember(`${element}/${part}`); change(element, (had) => withStyle(had, style))
      return
    }
    remember(element); change(element, (had) => ({ ...had, by: [had.by[0] + x - here[0], had.by[1] + y - here[1]] }))
  }
  /** So many times as large as it was designed; a corner that is given stays where it is. */
  function sizeElement(times: number, corner?: readonly [number, number], at?: [number, number]) {
    const look = element ? lookOf(element) : null
    if (!element || !look?.box) return
    const move = moves[element], style = resized(look, move, times)
    remember(`${element}/size`)
    change(element, (had) => {
      const next = withStyle(had, style)
      if (!corner || !at) return next
      const box = laidOut(look, next, look.box!)
      return { ...next, by: [Math.round(next.by[0] + at[0] - box[0] - corner[0] * box[2]), Math.round(next.by[1] + at[1] - box[1] - corner[1] * box[3])] }
    })
  }
  function colourElement(own: string, to: string) {
    const look = element ? looks[element] : null
    if (!element || !look || coloursOf(look, moves[element])[own] === to) return
    remember(`${element}/${own}`); change(element, (had) => withStyle(had, recoloured(look, had, own, to)))
  }
  /** When a component is there, as it waits to go into the film. */
  function timeElement(id: string, start: number, long: number) {
    const one = inFilm.find((some) => some.id === id)
    if (!one) return
    remember(`${id}/when`); change(id, ({ when: _, ...had }) => start === one.start_frame && long === one.duration_frames ? had : { ...had, when: [start, long] })
  }
  // What is done by hand on the timeline: each its own step, and the next is taken while the last is still being made.
  const handed = useRef({ said: 0, watching: false, line: Promise.resolve(true) }), handMade = useRef('')
  const canHand = madeWhole && !form && !ai && !byAI && !disabled && !locked && !busy && !(moving && !ahead)
  function byHand(changes: HandChange[]): Promise<boolean> {
    const revision = data.revision.revision_id
    setError('')
    handed.current.said += 1
    const own = handed.current.said
    return handed.current.line = handed.current.line.then(async () => {
      try {
        const now = await editByHand(csrf, projectId, runId, revision, changes)
        if (now.ahead && own === handed.current.said) setAhead(now.ahead)
        if (now.along) onSay?.(now.along)
        void watchHand()
        return true
      } catch (e) { setError(e instanceof Error ? e.message : notChanged()); return false }
    })
  }
  async function watchHand() {
    if (handed.current.watching) return
    handed.current.watching = true
    try {
      for (let said = -1; said !== handed.current.said;) {
        said = handed.current.said
        await new Promise((done) => setTimeout(done, 400))
        const now = await keepAsking(() => elementsMoving(csrf, projectId, runId))
        if (now.state === 'running') { said = -1; continue }
        if (said !== handed.current.said) continue
        if (now.state === 'failed') setError(now.error ?? notChanged())
        if (now.revision_id) handMade.current = now.revision_id
        await onRefresh?.()
      }
    } catch (e) { setError(e instanceof Error ? e.message : notChanged()) }
    finally { handed.current.watching = false; setAhead(null) }
  }
  /** The last of it that is not in the film yet, taken back. */
  async function undoHand() {
    try { const now = await backByHand(csrf, projectId, runId); if (now.ahead) setAhead(now.ahead); else if (now.state === 'cancelled') setAhead(null) } catch { /* It is in the film already: the next press takes back that. */ }
  }
  const later = () => setError(t('AI 剪完才能刪', 'You can delete once the AI finishes'))
  /** Something taken out of the film, whatever it is; what: one thing a shot does with its footage. */
  function takeOut(id: string, what?: string) {
    if (!madeWhole) {
      if (selection) void finish(() => onRemoveComponent(selection.id))
      else if (joining) void saveJoin(null)
      else if (watched && captionFacts) void removeCaption(watched.item_id)
      return
    }
    if (byAI || ai) { later(); return }
    if (!canHand) return
    if (names[id]) {
      if ((ahead?.shots.length ?? clips(timeline).length) < 2) { setError(t('至少要留一個片段', 'A film needs at least one shot')); return }
      setPicked(null); void byHand([{ shot: names[id], gone: true }]); return
    }
    if (element === id) setElement(null)
    const had = moves[id]
    setMoves((last) => { if (!last[id]) return last; const next = { ...last }; delete next[id]; return next })
    // Still there: so is what the person had changed of it.
    void byHand([{ id, gone: what ?? true }]).then((gone) => { if (!gone && had) setMoves((last) => ({ [id]: had, ...last })) })
  }
  /** Something put into the film by hand: it is made again beside the page, and shown when it is there. */
  async function putIn(begin: () => Promise<ElementsMoving>, unchanged: string, made?: (revision: string | null) => void): Promise<boolean> {
    setError(''); setMoving({ state: 'running', done: 0, of: 0, error: null, revision_id: null })
    try {
      let now = await begin()
      while (now.state === 'running') { setMoving(now); await new Promise((done) => setTimeout(done, 500)); now = await keepAsking(() => elementsMoving(csrf, projectId, runId)) }
      if (now.state === 'failed') setError(now.error ?? unchanged)
      if (now.state === 'done') { made?.(now.revision_id); await keepAsking(async () => { await onRefresh?.() }).catch(() => { /* It is in the film; the page reads it again by itself. */ }); setTab('notes') }
      return now.state === 'done'
    } catch (e) { setError(e instanceof Error ? e.message : unchanged); return false }
    finally { setMoving(null) }
  }
  // The captions of what is said, from the one language to the other: both are in the film, so it is only drawn again. Where the
  // other was never written, the request for it is put where the person sends requests, with what it takes said beside it.
  const [turning, setTurning] = useState(false)
  async function turnLanguage() {
    const language = data.caption_language
    if (!language || moving || disabled || locked) return
    if (!language.both) { onRequest?.(t('把講話字幕翻譯成我用的語言，其他都不要動。', 'Translate the speech captions into my language. Leave everything else as it is.')); return }
    setTurning(true)
    try { await putIn(() => turnCaptions(csrf, projectId, runId, data.revision.revision_id, language.shown === 'said' ? 'spoken' : 'said'), notChanged()) } finally { setTurning(false) }
  }
  async function makeAgain() {
    if (moving || disabled || locked) return
    await putIn(() => makeShotsAgain(csrf, projectId, runId, data.revision.revision_id), t('還是不行，片子沒變', 'Still not working; the film is as it was'))
  }
  const putSound = (id: string, said: SoundChange): Promise<boolean> => byHand([
    'gone' in said && said.gone ? { id, gone: true } : 'gain' in said && said.gain !== undefined ? { id, gain: said.gain } : { id, start_frame: (said as { start_frame: number }).start_frame, duration_frames: elements.find((one) => one.id === id)?.duration_frames ?? 1 }])
  async function applyMoves(): Promise<boolean> {
    if (moving || disabled || locked || followed || !Object.keys(moves).length) return false
    const mine = moves, stoodThen = { ...stood.current }
    setPutInto('now')
    const there = await putIn(async () => {
      const now = await editByHand(csrf, projectId, runId, data.revision.revision_id, Object.entries(mine).flatMap(([id, { by, from, style, when }]): HandChange[] => [
        ...(style || by[0] || by[1] ? [{ id, by, from, ...(style ? { style } : {}) }] : []), ...(when ? [{ id, start_frame: when[0], duration_frames: when[1] }] : [])]))
      if (now.ahead) setAhead(now.ahead)
      return now
    }, t('沒套用成功，片子沒變', 'Not applied; the film is as it was'), setPutInto)
    if (!handed.current.watching) setAhead(null)
    if (!there) {
      setPutInto(null)
      // A version of the AI's came in between, and was taken for this one: what was not put in is there again, on that version.
      const { kept, lost } = carried(mine, latest.current.elements)
      if (latest.current.revision !== data.revision.revision_id) {
        stood.current = { ...stood.current, ...stoodThen }
        setMoves((last) => ({ ...kept, ...last })); setFollowed(latest.current.revision)
        if (lost.length) sayLost(lost)
      }
    }
    return there
  }
  /** Where something is said without a caption: the one that is open, and what was written for each, which stays while the film goes on. */
  const unsaid = (data.unsaid ?? []).filter((one) => !leftOut.includes(one.id)), gap = unsaid.find((one) => one.id === gapOpen) ?? null
  function openGap(id: string) {
    const one = unsaid.find((some) => some.id === id)
    if (!one || form || moving || holdForSlip()) return
    player.current?.pause()
    setError(''); setSelection(null); setSlip(null); setWatching(null); setJoin(null); setElement(null); setPicked(null); setGapOpen(id); seek(one.start_frame / fps)
  }
  function playGap(one: Unsaid) {
    const element = player.current
    if (!element) return
    const until = (one.start_frame + one.duration_frames) / fps, stop = () => { if (element.currentTime >= until) { element.pause(); element.removeEventListener('timeupdate', stop) } }
    element.currentTime = one.start_frame / fps; element.addEventListener('timeupdate', stop); void element.play().catch(() => undefined)
  }
  async function applyGap(one: Unsaid) {
    const words = (written[one.id] ?? one.text).trim()
    if (moving || disabled || locked || !words) return
    if (await putIn(() => writeCaption(csrf, projectId, runId, data.revision.revision_id, one.id, words), t('沒放上去，片子沒變', 'Not added; the film is as it was'))) setGapOpen(null)
  }
  function leaveGapOut(one: Unsaid) {
    setLeftOut((last) => [...last, one.id]); setGapOpen(null)
    leaveCaptionOut(csrf, projectId, runId, one.id).catch((e) => { setLeftOut((last) => last.filter((id) => id !== one.id)); setError(e instanceof Error ? e.message : String(e)) })
  }
  // Found out beside the page the first time a film is opened.
  useEffect(() => {
    if (data.unsaid !== null || !visible || ai) return
    const again = window.setTimeout(() => void onRefresh?.(), 3000)
    return () => window.clearTimeout(again)
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps
  /** What an AI can take from where the person has it, as the note about it says it: its name, and what they changed. */
  const adjusted = (data.moved_by_hand ?? []).filter(tunable)
  /** What the page calls it, with the name only the AI knows it by, so both sides know what is meant. */
  function nameOf(one: { name: string; text?: string }): string {
    const known = Object.entries(elementLabels(inFilm, t)).find(([id]) => inFilm.some((entry) => entry.id === id && entry.name === one.name))?.[1]
    return (one.text || (known && known !== one.name ? `${known}（${one.name}）` : one.name)).replace(/\s+/g, ' ').slice(0, 60)
  }
  /** One note for each of these that asks the AI to take it from there; one that is there already is told anew what was changed. */
  async function noteHand(some: readonly { name: string; shot?: string | null; text?: string; start_frame: number; duration_frames: number }[]) {
    setBusy(true); setError('')
    let version = state.version
    try {
      for (const one of some) {
        const at = clips(timeline).find((shot) => shot.start_frame <= one.start_frame && one.start_frame < shot.start_frame + shot.duration_frames), reference_id = handNoteId(one)
        if (!at) continue
        const start = one.start_frame - at.start_frame, own = adjusted.find((row) => row.name === one.name && (row.shot ?? null) === (one.shot ?? null))
        const next = await updateProductionReference(csrf, projectId, runId, data.revision.revision_id, version, { reference: {
          reference_id, kind: 'change', item_id: at.item_id, start_offset_frames: start, duration_frames: Math.max(1, Math.min(at.duration_frames - start, one.duration_frames)),
          note: handNote(nameOf(one), own ? handFacts(own, fps, t) : [], state.items.find((item) => item.reference_id === reference_id)?.note, t), at_offset_frames: start, explicit_range: false } })
        version = next.version; onChanged(next)
      }
      setTab('notes')
    } catch (e) { setError(e instanceof Error ? e.message : t('沒存到', 'Not saved')) } finally { setBusy(false) }
  }
  /** What is open goes into the film as it was changed, and a note asks the AI to take it from there. */
  const [tuneNext, setTuneNext] = useState<{ name: string; shot?: string } | null>(null)
  async function tuneElement(id: string) {
    const one = inFilm.find((some) => some.id === id)
    if (!one || busy || disabled || locked || byAI) return
    if (Object.keys(moves).length && !await applyMoves()) return
    setElement(null); setTuneNext({ name: one.name, shot: one.shot })
  }
  useEffect(() => {
    if (!tuneNext || busy || moving || ahead) return
    // It may have been put past the end of its shot, and lies over the film since.
    const one = inFilm.find((some) => some.name === tuneNext.name && some.shot === tuneNext.shot) ?? inFilm.find((some) => some.name === tuneNext.name)
    setTuneNext(null)
    if (one) void noteHand([{ name: one.name, shot: one.shot, text: one.text, start_frame: one.start_frame, duration_frames: one.duration_frames }])
  }) // eslint-disable-line react-hooks/exhaustive-deps
  /** The mark on a cut: how these two shots join opens beside the film, and the film shows it as it is changed. */
  function pickJoin(id: string) {
    if (form || holdForSlip()) return
    const opened = openJoin(timeline, id)
    if (!opened) return
    player.current?.pause()
    setError(''); setSelection(null); setSlip(null); setWatching(null); setJoin(opened); seek(opened.cut / fps)
  }
  async function saveJoin(draft: Record<string, unknown> | null): Promise<boolean> {
    if (!join || busy || disabled || locked) return false
    setBusy(true)
    try {
      const done = await onSaveJoin(join.from, draft)
      if (done) setJoin(null)
      return done
    } finally { setBusy(false) }
  }
  /** A shot dragged with the slip tool: the first touch opens it, every move after keeps it inside its footage. */
  function dragSlip(id: string, frames: number, at?: number) {
    if (form) return
    const room = data.shots?.[id]
    if (!room) { setSlipNote(t('這顆不能換', 'This shot cannot use another part')); return }
    if (slip?.id !== id) {
      // Another shot is not opened over an unsaved change; it is saved or dropped first.
      if (slipPending) { setSlipNote(t('先存下或取消', 'Save or cancel first')); return }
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
  async function saveSlip(): Promise<boolean> {
    if (!slip || slip.frames === 0 || busy || disabled || locked) return false
    const draft = { item_id: slip.id, frames: slip.frames }
    setSlipPlaying(false)
    setBusy(true)
    try {
      const done = await onSaveSlip(draft)
      if (done) setSlip(null)
      return done
    } finally { setBusy(false) }
  }
  function pickSlipTool(on: boolean) {
    setSlipTool(on)
    setSlipNote(on && !slipHintSeen() ? t('左右拖，換同一段的別的畫面', 'Drag to use another part of this clip') : '')
    // Putting the tool down closes a shot that was opened but not moved; an unsaved change stays.
    if (!on && slip && slip.frames === 0) cancelSlip()
  }
  const nudgeSlip = (frames: number) => slipTo((slip?.frames ?? 0) + frames)
  function select(id: string) {
    if (form || holdForSlip()) return
    const edit = openComponent(timeline, editing, id)
    if (!edit) { setError(t('要請 AI 改', 'Ask the AI to change it')); return }
    player.current?.pause()
    setError(''); setWatching(null); setSlip(null); setSelection(edit); setHeld(null)
    seek((edit.at + edit.duration / 2) / fps)
  }
  /** Double-clicking the picture, playing or not, stops the film there and opens the graphic under the pointer to drag. */
  function aimAt(event: MouseEvent<HTMLDivElement>) {
    const film = player.current
    if (!film || form || ai || disabled || locked) return
    const rect = event.currentTarget.getBoundingClientRect()
    film.pause(); setNow(film.currentTime)
    const there = Math.round(film.currentTime * fps), some = elements.filter((one) => one.at !== undefined && one.start_frame <= there && there < one.start_frame + one.duration_frames)
    if (madeWhole) { if (some.length) void aimAtElement(some, there, [(event.clientX - rect.left) / rect.width * timeline.canvas.width, (event.clientY - rect.top) / rect.height * timeline.canvas.height]); return }
    setAim({ x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height })
  }
  /** The component under the pointer at this frame: the smallest where several lie over each other. */
  async function aimAtElement(some: readonly FilmElement[], there: number, [x, y]: [number, number]) {
    if (holdForSlip()) return
    setError(''); setElementError(''); setElement(some[some.length - 1].id)
    try {
      const look = await lookAtElement(csrf, projectId, runId, data.revision.revision_id, some[some.length - 1].id, there)
      const boxes = [...(look.box ? [{ id: look.element, box: look.box }] : []), ...look.others].filter(({ box }) => x >= box[0] && x <= box[0] + box[2] && y >= box[1] && y <= box[1] + box[3]).sort((a, b) => a.box[2] * a.box[3] - b.box[2] * b.box[3])
      if (!boxes.length) { setElement(null); return }
      if (boxes[0].id === look.element) {
        setLooks((last) => ({ ...last, [look.element]: look })); openedElement(look)
        const hit = look.parts?.filter(({ box: [a, b, w, h] }) => x >= a && x <= a + w && y >= b && y <= b + h).sort((a, b) => a.box[2] * a.box[3] - b.box[2] * b.box[3])[0]
        if (hit) setParts((last) => ({ ...last, [look.element]: hit.n }))
      }
      else void openElement(boxes[0].id, there)
    } catch (e) { setElementError(e instanceof Error ? e.message : t('讀不到位置', 'Its place could not be read')) }
  }
  function aimed(id: string | null) {
    setAim(null)
    if (holdForSlip()) return
    const edit = id ? openComponent(timeline, editing, id) : null
    if (!edit) return
    setError(''); setWatching(null); setSlip(null); setSelection(edit); setHeld(frame)
  }
  /** A graphic dragged, stretched or moved to another lane on the timeline: an unsaved change, like a drag on the picture. */
  function place(id: string, at: number, duration: number, lane: number) {
    if (form) return
    const base = selection?.id === id ? selection : openComponent(timeline, editing, id)
    if (!base) { setError(t('要請 AI 改', 'Ask the AI to change it')); return }
    if (selection?.id !== id) { player.current?.pause(); setError('') }
    setSelection({ ...base, ...retime(base, at, duration), lane })
  }
  /** The picture that is seen, held still so that it is also the one that was meant. */
  function pickCover() {
    const element = player.current
    if (!element) return
    element.pause()
    const at = Math.max(0, Math.min(timeline.duration_frames - 1, Math.floor(element.currentTime * fps + 0.01)))
    onCover?.(data.cover?.chosen && data.cover.frame === at ? null : at)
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
      if (past) {
        // Only the playing keys, and they play the version that is on screen.
        const on = event.target as HTMLElement | null
        if (on?.closest('input, textarea, select, dialog, [contenteditable="true"]') || event.metaKey || event.ctrlKey || event.altKey) return
        if (event.code === 'Space' && !event.repeat && !on?.closest('button, a, summary')) { event.preventDefault(); past.film.toggle() }
        else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); past.film.step((event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 1 / past.film.fps : 1)) }
        return
      }
      // Escape cancels one thing at a time, so each press undoes only the latest thing in progress.
      if (event.key === 'Escape' && selection) { event.preventDefault(); setSelection(null); return }
      if (event.key === 'Escape' && element && !moving) { event.preventDefault(); setElement(null); return }
      if (event.key === 'Escape' && picked) { event.preventDefault(); setPicked(null); return }
      if (event.key === 'Escape' && gapOpen && !moving) { event.preventDefault(); setGapOpen(null); return }
      if (event.key === 'Escape' && watching) { event.preventDefault(); setWatching(null); return }
      if (event.key === 'Escape' && slip) { event.preventDefault(); cancelSlip(); return }
      if (event.key === 'Escape' && slipTool) { event.preventDefault(); pickSlipTool(false); return }
      if (event.key === 'Escape' && aim) { event.preventDefault(); setAim(null); return }
      const field = (event.target as HTMLElement | null)?.closest('input, textarea, select, [contenteditable="true"]')
      const otherPlayer = (event.target as HTMLElement | null)?.closest('video')
      if (field || (otherPlayer && otherPlayer !== player.current) || disabled || busy || selection || element || event.metaKey || event.ctrlKey || event.altKey) return
      // Y picks up or puts down the slip tool; with a shot open, , and . slip it a frame at a time, a second with Shift.
      if (event.code === 'KeyY' && !form && !ai && !locked) { event.preventDefault(); pickSlipTool(!slipTool); return }
      if (slip && (event.code === 'Comma' || event.code === 'Period')) {
        event.preventDefault()
        nudgeSlip((event.code === 'Comma' ? -1 : 1) * (event.shiftKey ? Math.round(fps) : 1))
        return
      }
      if (slip && event.key === 'Enter' && !(event.target as HTMLElement | null)?.closest('button, a, summary')) { event.preventDefault(); void saveSlip(); return }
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
      setSelection(null); setWatching(null); setJoin(null); setSlip(null); setSlipPlaying(false); setSlipTool(false); setSlipNote(''); setAim(null)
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
    if (!range) { setError(t('畫面變了，請刪掉重記', 'The picture changed; delete it and note it again')); return }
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
      setError(e instanceof Error ? e.message : t('沒存到', 'Not saved'))
      try { const latest = await getProductionWorkbench(projectId, runId); if (latest.references) onChanged(latest.references) } catch { /* Keep the draft on failure. */ }
    } finally { setBusy(false) }
  }
  async function finish(work: () => Promise<boolean>, keepOpen = false): Promise<boolean> {
    if (!selection || busy) return false
    const id = selection.id
    setBusy(true); setError('')
    try {
      if (!await work()) return false
      // A saved graphic stays open, so the person can keep tuning it; it reopens on the version just saved.
      if (keepOpen) setReopen(id)
      else setSelection(null)
      return true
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
    if (!shot) problem = t('這裡沒有畫面', 'No picture here')
    else if (endSeconds !== null && !(endSeconds > form.at)) problem = t('結束要比開始晚', 'The end must be after the start')
    else if (!selfExplained.includes(form.kind) && (!form.note.trim() || onlySeed(form.note))) problem = ' '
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
        setError(t('這裡記過了', 'Already noted here'))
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
      ...(form.kind === 'audio' ? { source_gain_db: form.gain, ...(withMusic ? { fill_music: form.fill } : {}), ...(form.layer ? { audio_layer_id: form.layer } : {}) } : {}),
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

  const saveSelection = () => finish(() => onSaveComponent(componentDraft(selection!)), true)
  const captionFacts = watched ? captions[watched.item_id] : undefined
  const captionDraft = watched && captionFacts && caption
    ? { element_id: watched.item_id, text: caption.text.trim(), delivery: caption.delivery, emphasis: caption.emphasis.split(/[、,，\s]+/).filter(Boolean) } : null
  const captionChanged = Boolean(captionDraft && watched && captionFacts
    && (captionDraft.text !== watched.text || captionDraft.delivery !== captionFacts.delivery || captionDraft.emphasis.join('、') !== captionFacts.emphasis.join('、')))
  const captionValid = Boolean(captionDraft && captionDraft.text.length > 0 && captionDraft.text.length <= 80)
  async function removeCaption(id: string) {
    if (!onRemoveCaption || busy || disabled) return
    setBusy(true)
    try { if (await onRemoveCaption(id)) setWatching(null) } finally { setBusy(false) }
  }
  async function saveCaption(): Promise<boolean> {
    if (!captionDraft || busy || disabled) return false
    setBusy(true)
    try { return await onSaveCaption(captionDraft) } finally { setBusy(false) }
  }
  // Whatever else is opened puts the join away.
  const joining = join && !selection && !watched && !slip && !form && !ai ? join : null
  // Only one of these is open at a time. A note being written is not among them: it is kept and comes back.
  const cannot = (why: string) => { setError(why); return Promise.resolve(false) }
  const wait = () => cannot(t('等這一步做完再存', 'Save once this step is done'))
  // While an AI is at the film nothing can be put into it: what was changed is kept and is there when the film is opened again.
  useUnsaved('review', Object.keys(moves).length
    ? byAI ? null : { drop: () => { setMoves({}); setWritten({}); dropMoves(projectId, runId) }, label: t(`移過 ${Object.keys(moves).length} 個`, `${Object.keys(moves).length} moved`), pending: Boolean(moving), save: () => disabled || locked ? wait() : applyMoves() }
    : slip && slipPending
    ? { label: t('換用的片段', 'The new part of a shot'), pending: busy, save: () => disabled || locked ? wait() : saveSlip() }
    : selection && componentChanged(selection)
      ? { label: t(`畫面效果「${settings?.name ?? ''}」`, `The graphic “${settings?.name ?? ''}”`), pending: busy,
        save: () => disabled || locked ? wait() : Object.values(selection.words).every((word) => word.trim()) ? saveSelection()
          : cannot(t('文字不能空白', 'Words cannot be empty')) }
      : joining && joinChanged(joining)
        ? { label: t('接法', 'How two shots join'), pending: busy, save: () => disabled || locked ? wait() : seen(joining.settings) ? saveJoin(joinDraft(joining)) : cannot(t('加一點移動再存', 'Add some movement, then save')) }
      : captionChanged
        ? { label: t('字幕', 'A caption'), pending: busy, save: () => disabled ? wait() : captionValid ? saveCaption() : cannot(t('字幕不能空白', 'The caption cannot be empty')) }
        : null)

  // While the AI works the timeline lists what is in the version it shows: all of the film a change began from, until there is a new one.
  const aiShows = ai?.revisionId ?? data.revision.revision_id, onBase = !ai || aiShows === data.revision.revision_id
  if (listed.current.of !== data.revision.revision_id || listed.current.now !== data.in_the_picture) listed.current = { of: data.revision.revision_id, now: data.in_the_picture ?? [], before: listed.current.of === data.revision.revision_id ? listed.current.before : listed.current }
  // Whether the picture on the page is of what the AI is at: else its light would stand around something else.
  const aiHere = Boolean(aiIs?.stop && !aiIs.stop.away && (aiIs.stop.here === null || (() => { const one = clips(timeline)[aiIs.stop.here - 1]; return one && frame >= one.start_frame && frame < one.start_frame + one.duration_frames })()))
  // A component that was changed is pointed at where it stands in the picture, once that is known.
  const moved = aiIs?.pointed?.drawn
  const [stands, setStands] = useState<{ id: string; x: number; y: number } | null>(null)
  useEffect(() => {
    if (!moved || !visible) return
    let over = false
    void whereItStands(projectId, runId, moved).then((look) => {
      if (!over && look.box) setStands({ id: moved, x: Math.min(.98, (look.box[0] + look.box[2]) / timeline.canvas.width), y: Math.min(.96, (look.box[1] + look.box[3]) / timeline.canvas.height) })
    }).catch(() => { /* Then the timeline is where it is pointed at. */ })
    return () => { over = true }
  }, [moved]) // eslint-disable-line react-hooks/exhaustive-deps
  const clockNow = doing ? Date.now() : 0
  const cursors: Cursor[] = !doing ? [] : [
    ...(doing.ai && atWork(doing.ai) ? [{ who: 'main' as const, provider: aiProvider, does: changing ? t('改片', 'on the change') : t('剪片', 'on the cut'), state: stateOf(doing.ai, clockNow),
      at: { clips: aiWhere?.pointed?.clips.length ? aiWhere.pointed.clips : ai && aiAt ? [aiAt] : [], ...(stands && stands.id === moved && paused && aiHere ? { picture: { x: stands.x, y: stands.y } } : {}) } }] : []),
    ...(doing.beside ?? []).filter(atWork).map((one): Cursor => ({ who: one.who, provider: aiProvider, does: besideDoes(one.who), state: stateOf(one, clockNow), at: { track: one.who === 'songs' ? 'music' : 'shot' } }))]
  const inIt = onBase ? data.in_the_picture : listed.current.before?.of === aiShows ? listed.current.before.now : []
  /** On the timeline everything lies where it was put, also what waits to go into the film. While an AI is at it, that is all that can be put anywhere. */
  const onHand = !onBase || ai ? inIt : elements.map((one) => {
    const when = moves[one.id]?.when, can = byAI && one.at === undefined ? one.can?.filter((what) => what === 'gone') : one.can
    return when || can !== one.can ? { ...one, can, ...(when ? { start_frame: when[0], duration_frames: when[1] } : {}) } : one
  })
  const putWhen = (id: string, start: number, long: number): Promise<unknown> => {
    if (canHand && !moves[id]) return byHand([{ id, start_frame: start, duration_frames: long }])
    timeElement(id, start, long)
    if (element !== id) void openElement(id)
    return Promise.resolve()
  }
  // What is open to be changed, the note being written, and the notes: beside each other where there is room for it, else one of them.
  let editor: ReactNode = null, noteForm: ReactNode = null
  const undrawn = [...new Set(elements.filter((one) => one.undrawn).map((one) => elementLabels(elements, t)[one.id] ?? one.name))]
  const open = element && !ai && !form ? element : null, lone = open ? elements.find((one) => one.id === open && one.at === undefined) : undefined, taken = lone ? null : open, still = disabled && !byAI || busy || Boolean(locked)
  // Laid over an AI's new version it is shown once it stands where the person put it, not on its way there.
  const standing = taken && !(followed && moves[taken]) ? lookOf(taken) : null
  const elementStage = taken && <ElementStage look={standing} part={part} onPart={(n) => setParts((last) => ({ ...last, [taken]: n }))} error={elementError} canvas={timeline.canvas} moves={moves} onMove={moveElement} onSize={sizeElement} disabled={still || Boolean(moving)} />
  // The shot that is picked, what it does with its footage, and how it comes in.
  const film = ahead ? clipsAhead(clips(timeline), names, ahead) : clips(timeline), shotOpen = picked && !open && !ai && !form && !gap ? film.find((one) => names[one.item_id] === picked) : undefined
  const comesIn = shotOpen && elements.find((one) => one.kind === 'join' && one.can?.includes('gone') && one.start_frame <= shotOpen.start_frame && shotOpen.start_frame <= one.start_frame + one.duration_frames)
  const askOf = (one: { start_frame: number; duration_frames: number }, id: string, label: string) => form || ai || disabled || locked || busy ? undefined : () => askAbout(id, (one.start_frame + one.duration_frames / 2) / fps, { kind: 'picture', label, start: one.start_frame / fps, end: (one.start_frame + one.duration_frames) / fps, shot: film.findIndex((shot) => shot.start_frame <= one.start_frame && one.start_frame < shot.start_frame + shot.duration_frames) + 1 || null })
  if (lone) editor = <ThingPanel key={`${lone.id}/${lone.start_frame}/${lone.duration_frames}/${lone.text}`} one={lone} name={elementLabels(elements, t)[lone.id] ?? lone.name} fps={fps} total={ahead?.duration_frames ?? timeline.duration_frames} disabled={still || !canHand && !byAI} held={byAI}
    onApply={({ words, when }) => void byHand([...(words ? [{ id: lone.id, words }] : []), ...(when ? [{ id: lone.id, start_frame: when[0], duration_frames: when[1] }] : [])])}
    onGone={() => takeOut(lone.id)} onAsk={askOf(lone, lone.id, elementLabels(elements, t)[lone.id] ?? lone.name)} onClose={() => setElement(null)} />
  else if (shotOpen) editor = <ShotPanel name={t(`鏡頭 ${film.indexOf(shotOpen) + 1}`, `Shot ${film.indexOf(shotOpen) + 1}`)} start={shotOpen.start_frame / fps} end={(shotOpen.start_frame + shotOpen.duration_frames) / fps} disabled={!canHand} only={film.length < 2} join={comesIn?.id ?? null}
    facts={elements.filter((one) => one.kind === 'shot' && one.shot === picked).flatMap((one) => (one.facts ?? []).map((fact) => ({ id: one.id, fact })))}
    onFact={takeOut} onJoin={takeOut} onGone={() => takeOut(shotOpen.item_id)} onAsk={askOf(shotOpen, shotOpen.item_id, t(`鏡頭 ${film.indexOf(shotOpen) + 1}`, `Shot ${film.indexOf(shotOpen) + 1}`))} onClose={() => setPicked(null)} />
  else if (taken) editor = <ElementPanel elements={elements} open={taken} look={standing} part={part} onPart={(n) => setParts((last) => ({ ...last, [taken]: n }))} canvas={timeline.canvas} moves={moves} moving={moving} drawing={styling} onStyle={styleElement} disabled={still} held={byAI || Boolean(followed)} unread={Boolean(elementError)} onAsk={(wish) => askForElement(taken, wish)} onAskAll={undrawn.length > 1 && onDrawAgain ? () => onDrawAgain(undrawn) : undefined} lost={undrawn.length}
    fps={fps} total={timeline.duration_frames} onSize={sizeElement} onColour={colourElement} onWhen={elements.find((one) => one.id === taken)?.can?.includes('when') ? (start, long) => timeElement(taken, start, long) : undefined}
    onTune={() => void tuneElement(taken)} onGone={() => takeOut(taken)}
    onMove={moveElement} onPick={(id) => void openElement(id)} onDrop={(id) => { remember('', true); setMoves((last) => { const next = { ...last }; delete next[id]; return next }) }}
    onApply={() => void applyMoves()} onCancel={() => { remember('', true); setMoves({}); setAiMade('') }} onClose={() => setElement(null)} onStop={() => void elementsMoving(csrf, projectId, runId, true)} />
  else if (gap && !ai && !form) editor = <CaptionGap key={gap.id} gap={gap} words={written[gap.id] ?? gap.text} fps={fps} moving={moving} disabled={still} held={byAI}
    onWords={(words) => setWritten((last) => ({ ...last, [gap.id]: words }))} onPlay={() => playGap(gap)} onApply={() => void applyGap(gap)} onLeaveOut={() => leaveGapOut(gap)}
    onClose={() => setGapOpen(null)} onStop={() => void elementsMoving(csrf, projectId, runId, true)} />
  else if (selection && settings && editing) editor = <ComponentInspector edit={selection} settings={settings} editing={editing} fps={fps} busy={busy} disabled={disabled || Boolean(locked)} locked={locked}
    onChange={setSelection} onCancel={() => setSelection(null)} onSave={() => void saveSelection()}
    onRemove={() => void finish(() => onRemoveComponent(selection.id))} />
  else if (watched && captionFacts && caption) {
    editor = <div className="rv-inspector">
      <div className="rv-panel-head"><h4>{t('字幕', 'Caption')}</h4><span className="rv-time">{clock(watched.start_frame / fps)}</span>
        <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setWatching(null)}>×</button></div>
      <label>{t('文字', 'Words')}<textarea className="rv-caption-input" rows={2} maxLength={80} value={caption.text} disabled={disabled || busy}
        onChange={(e) => setCaption({ ...caption, text: e.target.value.replace(/\n/g, '') })} /></label>
      <label>{t('語氣', 'Delivery')}<select value={caption.delivery} disabled={disabled || busy} onChange={(e) => setCaption({ ...caption, delivery: e.target.value })}>
        <option value="dialogue">{t('一般對話', 'Dialogue')}</option><option value="punchline">{t('重點句', 'Punchline')}</option><option value="quiet">{t('小聲帶過', 'Quiet')}</option></select></label>
      <label>{t('強調的字', 'Emphasised words')}<input value={caption.emphasis} placeholder={t('用頓號分開，例如：雷門、最熱門', 'Separate with commas')} disabled={disabled || busy}
        onChange={(e) => setCaption({ ...caption, emphasis: e.target.value })} /></label>
      <div className="rv-row">
        <button type="button" className="button primary" disabled={disabled || busy || !captionChanged || !captionValid}
          onClick={() => void saveCaption()}>{busy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}</button>
        <button type="button" className="button ghost" onClick={() => setWatching(null)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="rv-text-button" onClick={() => { const at = watched.start_frame / fps; setWatching(null); seek(at); mark() }}>{t('記一筆', 'Leave a note')}</button>
        {onRemoveCaption && <button type="button" className="rv-icon" disabled={disabled || busy} aria-label={t('刪除', 'Delete')} data-tip={t('刪除（Delete）', 'Delete (Delete key)')} onClick={() => void removeCaption(watched.item_id)}><StudioIcon name="trash" size={16} /></button>}
      </div>
    </div>
  }
  else if (joining) editor = <JoinInspector edit={joining} fps={fps} busy={busy} disabled={disabled || Boolean(locked)}
    onChange={setJoin} onCancel={() => setJoin(null)} onSave={() => void saveJoin(joinDraft(joining))} onRemove={() => void saveJoin(null)} />
  else if (form) noteForm = <fieldset className="rv-note-form" disabled={disabled || busy}>
    <div className="rv-panel-head"><h4>{form.referenceId ? t('修改注記', 'Edit note') : t('記一筆', 'New note')}</h4><span className="rv-time">{clock(form.at, true)}</span>
      <button type="button" className="rv-icon" aria-label={t('取消', 'Cancel')} onClick={() => setForm(null)}>×</button></div>
    <div className="review-chips" role="radiogroup" aria-label={t('要怎麼處理', 'What to do')}>{noteKinds.map(([value, label]) => <button type="button" role="radio" aria-checked={form.kind === value} key={value} className={`review-chip is-${value}`} onClick={() => setForm({ ...form, kind: value })}>{label}</button>)}</div>
    {targets.length > 1 && <div className="review-chips" role="radiogroup" aria-label={t('指的是', 'About')}>{targets.map((entry, index) => <button type="button" role="radio" key={entry.id} aria-checked={index === 0 ? !target?.text : form.target === entry.id} className="review-chip" onClick={() => setForm({ ...form, target: index === 0 ? '' : entry.id })}>{entry.label}</button>)}</div>}
    <textarea aria-label={t('注記說明', 'Note')} rows={3} maxLength={2000} value={form.note} placeholder={placeholders[form.kind]} onChange={(e) => setForm({ ...form, note: e.target.value })} autoFocus
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !problem) save() }} />
    {form.kind === 'audio' && <>
      {layers.length > 0 && <label>{t('哪個聲音', 'Which sound')}<select value={form.layer} onChange={(e) => setForm({ ...form, layer: e.target.value })}><option value="">{t('原音', 'Clip sound')}</option>{layers.map((layer) => <option key={String(layer.layer_id)} value={String(layer.layer_id)}>{data.audio_assets.find((asset) => asset.asset_id === layer.asset_id)?.name ?? t('配樂／音效', 'Music or effect')}</option>)}</select></label>}
      <label>{t(`降低音量 ${form.gain} dB`, `Lower to ${form.gain} dB`)}<input aria-label={t('降低音量', 'Quieter by')} type="range" min={-60} max={0} step={1} value={form.gain} onChange={(e) => setForm({ ...form, gain: Number(e.target.value) })} /></label>
      {withMusic && <label className="consent-check"><input type="checkbox" checked={form.fill} onChange={(e) => setForm({ ...form, fill: e.target.checked })} />{t('讓配樂補滿這段', 'Let the music fill in')}</label>}
    </>}
    <details className="rv-range" open={Boolean(form.end)}><summary>{t('只改其中一段', 'Only part of it')}</summary>
      <div className="rv-row"><input aria-label={t('結束時間', 'End time')} value={form.end} placeholder={t('到 2:55', 'to 2:55')} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        {video && <button type="button" className="button ghost" onClick={() => setForm({ ...form, end: clock(player.current?.currentTime ?? now, true) })}>{t('到目前時間', 'To now')}</button>}</div>
    </details>
    {/* A blank one says no more than the empty box does. */}
    {problem.trim() && <p className="rv-hint">{problem}</p>}
    <div className="rv-row"><button type="button" className="button primary" disabled={Boolean(problem)} onClick={save}>{busy ? t('儲存中…', 'Saving…') : t('記下', 'Save note')}</button>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('取消', 'Cancel')}</button></div>
  </fieldset>
  const aiNotes = t('AI 說明', 'AI notes')
  const notesList = <>
    {onAddCaptions && !ai && <LinesToCheck key={projectId} projectId={projectId} lines={data.lines_to_check ?? []} fps={fps} player={player} disabled={disabled || busy || Boolean(locked)} onSeek={seek} onSave={onAddCaptions} />}
    {/* Adding a note lives on the timeline, beside the moment it marks. */}
    <div className="rv-panel-head is-notes"><h4>{t('注記', 'Notes')}</h4>{notes.length > 0 && <span className="rv-count"><AnimatedNumber value={notes.length} /></span>}</div>
    {Object.keys(moves).length > 0 && !ai && !(taken && moves[taken]) && <div className="rv-outdated" role="status"><p>{t(`${Object.keys(moves).length} 個還沒套用`, `${Object.keys(moves).length} not applied yet`)}</p>
      <button type="button" className="button secondary" onClick={() => void openElement(Object.keys(moves)[0])}>{t('回去套用', 'Go back')}</button></div>}
    {outdated && <div className="rv-outdated" role="status"><p>{t(`上一版沒記下：「${outdated.note}」`, `Not saved last time: “${outdated.note}”`)}</p>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('不要了', 'Discard')}</button></div>}
    {notes.length ? <ol className="rv-notes">{notes.map(({ item, at, time, target: label }) => <li key={item.reference_id} className={`is-${item.kind}`}>
      <button type="button" className="rv-note-jump" disabled={at === null} onClick={() => { if (at !== null) seek(at) }} aria-label={t(`跳到 ${time}`, `Go to ${time}`)}>
        <span className="rv-time">{time}</span><span className={`review-kind is-${item.kind}`}>{kindLabel[item.kind]}</span>
        <span className="rv-note-target">{label}</span>
        {item.note && <span className="rv-note-text">{item.note}</span>}
      </button>
      <div className="rv-note-actions"><IconButton tone="ghost" icon="edit" label={t('修改', 'Edit')} disabled={disabled || busy || Boolean(draft)} onClick={() => edit(item)} />
        <IconButton tone="ghost" icon="trash" label={t('刪除', 'Delete')} disabled={disabled || busy} onClick={() => void mutate({ delete_id: item.reference_id })} /></div>
    </li>)}</ol>
      : <p className="rv-empty">{t('按', 'Press')} <kbd>M</kbd> {t('記一筆', 'to leave a note')}</p>}
  </>

  // A note being written or a graphic being edited needs the panel, even when it is folded away.
  // When the browser cannot play the shot's file, the server draws its first and last frames instead.
  const slipStills = slip && slipped ? <div className="rv-slip-stage">
    {([[t('開頭', 'Start'), slipped.start_frame], [t('結尾', 'End'), slipped.start_frame + slipped.duration_frames - 1]] as const).map(([label, at]) => <figure key={label}>
      <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={at} slip={slip.frames ? { item_id: slip.id, frames: slip.frames } : undefined} />
      <figcaption>{label}</figcaption></figure>)}
  </div> : null
  const panel = editor ?? noteForm ?? notesList
  const panelShown = side || Boolean(form) || Boolean(selection) || Boolean(watched) || Boolean(joining) || Boolean(open) || Boolean(shotOpen)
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
  // The picture keeps its size from the AI's first cut to the finished film, and through a revision: when the AI starts
  // or hands the film back, the timeline takes up what the status line above gives or takes, and its lanes scroll or
  // spread in that. Another window size, or a pane dragged by hand, lays the page out afresh.
  const [panes, setPanes] = useState({ studio: 0, timeline: 0 })
  const [hold, setHold] = useState<{ studio: number; timeline: number } | null>(null)
  const [wasEditing, setWasEditing] = useState(Boolean(ai))
  if (wasEditing !== Boolean(ai)) { setWasEditing(Boolean(ai)); setHold(panes.timeline > 0 ? panes : null) }
  // The status line above comes and goes in the same step, so the studio's new height is read before anything is painted.
  useLayoutEffect(() => {
    const element = studio.current
    if (element && element.clientHeight > 0) setStudioBounds((last) => last.height === element.clientHeight ? last : { width: element.clientWidth, height: element.clientHeight })
  }, [wasEditing])
  useEffect(() => {
    const afresh = () => setHold(null)
    window.addEventListener('resize', afresh)
    return () => window.removeEventListener('resize', afresh)
  }, [])
  const canvas = timeline.canvas
  const shape = canvas && canvas.height > 0 ? aspectKey(canvas.width, canvas.height) : ''
  // A width dragged for this film shape wins; one dragged for another shape (a square film, say) does not carry over.
  const saved = orientation === 'portrait' && !ai && layout?.portrait.stageAspect === shape ? resolvedLayout.stageWidth : undefined
  // A film taller than wide stands in a full-height column as wide as its picture, with the notes and the
  // timeline in the column beside it; a square film keeps the stage above the full-width timeline.
  const beside = canvas ? besideTimeline(canvas.width, canvas.height) : false
  const fitStage = orientation === 'portrait' && canvas && canvas.height > 0
    ? beside ? Math.min(saved ?? Infinity, uprightStageWidth(studioBounds.width, studioBounds.height - (ai ? 0 : px(PLAYER_HIGH)), canvas.width, canvas.height))
      : saved ?? Math.round(Math.max(240, Math.min((studioBounds.width - 8) / 2, studioBounds.width - 8 - 360)))
    : undefined
  // On a large screen that column is wide enough for two: what is read or changed, and beside it the notes with the request under them.
  const desk = beside && !ai && panelShown && Boolean(report) && studioBounds.width - (fitStage ?? 0) - 8 >= px(DESK_WIDTH)
  // The AI's report and the notes share the panel as two tabs where they do not stand beside each other; editing takes the whole panel.
  const tabs = Boolean(report) && !desk && !editor && !form
  const showing = tabs ? tab : 'notes'
  // Beside the notes the report is there to be read all the while.
  useEffect(() => { if (desk && !editor && visible && reportUnread) onReportOpen?.() }, [desk, !editor, visible, reportUnread]) // eslint-disable-line react-hooks/exhaustive-deps
  // Every track shows without scrolling: a timeline height saved smaller than the tracks need grows to fit them,
  // up to the share of the screen the timeline gets by default.
  const [timelineNeed, setTimelineNeed] = useState(0), [timelineBest, setTimelineBest] = useState(0)
  // What the lower lanes take while the AI works (motion.css; beside an upright film they stay as they are), kept apart: neither state is
  // ever laid out by what the other one needed.
  const [liveNeed, setLiveNeed] = useState(0)
  useEffect(() => {
    const nle = studio.current?.querySelector<HTMLElement>(':scope > .nle')
    const scroll = nle?.querySelector<HTMLElement>('.nle-scroll')
    const content = nle?.querySelector<HTMLElement>('.nle-canvas')
    if (!nle || !scroll || !content || typeof ResizeObserver === 'undefined') return
    // Tracks that stretch to fill a taller timeline count at their least height, so the need is what they take unstretched;
    // the playhead runs the timeline's whole height over the tracks and takes no room of its own.
    // What they take at most is as tall as the timeline is of any use.
    const natural = (of: 'minHeight' | 'maxHeight') => [...content.children].reduce((sum, child) => {
      const style = getComputedStyle(child)
      if (style.position === 'absolute' || style.position === 'fixed') return sum
      const set = Number.parseFloat(style[of])
      return sum + (child.classList.contains('nle-track') && set > 0 ? set : child.getBoundingClientRect().height)
    }, Number.parseFloat(getComputedStyle(content).paddingBottom) || 0)
    const update = () => {
      const need = Math.ceil(nle.offsetHeight - scroll.clientHeight + natural('minHeight'))
      if (studio.current?.matches('.is-ai-live:not([data-side-timeline])')) setLiveNeed(need)
      else setTimelineNeed(need)
      setTimelineBest(Math.ceil(nle.offsetHeight - scroll.clientHeight + natural('maxHeight')))
      const now = { studio: studio.current?.clientHeight ?? 0, timeline: nle.offsetHeight }
      if (now.studio > 0) setPanes((last) => last.studio === now.studio && last.timeline === now.timeline ? last : now)
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(nle)
    observer.observe(content)
    return () => observer.disconnect()
  }, [visible])
  // Beside an upright film the timeline is as tall as its tracks can use, up to a little more than half of the column, and never less
  // than they need, unless the notes would lose their share: there is no empty ground under the tracks, and what is above stays where it
  // is whatever is opened in it. A height dragged by hand stands. With the panel folded, the timeline fills the column.
  const besideSaved = layout?.portrait.timelineByHand ? layout.portrait.timelineHeight : undefined
  const besideHeight = beside && panelShown && (besideSaved !== undefined || timelineNeed > 0)
    ? clampBesideTimelineHeight(besideSaved ?? Math.max(timelineNeed, Math.min(timelineBest, Math.round(studioBounds.height * 0.56))), studioBounds.height, 0)
    : undefined
  // The main picture is the lowest of the tracks, so it is what a timeline that is too low cuts off. A height dragged by hand stands;
  // only one saved before that rule is raised to show every track.
  const everyTrack = timelineFor(ai ? liveNeed : timelineNeed, studioBounds.height)
  const timelineHeight = beside ? besideHeight
    // Every track is there to be seen while the AI works, and to be worked on once it hands the film back.
    : hold ? Math.max(heldTimelineHeight(hold, studioBounds.height), everyTrack)
    : resolvedLayout.timelineHeight === undefined ? undefined
    : layout?.[orientation].timelineByHand ? resolvedLayout.timelineHeight
    : Math.max(resolvedLayout.timelineHeight, everyTrack)
  type ResizeAxis = 'split' | 'composer' | 'timeline'
  const [dragAxis, setDragAxis] = useState<ResizeAxis | null>(null)
  const dragState = useRef<{ axis: ResizeAxis; startX: number; startY: number; startSize: number; composerH: number; timelineH: number; latest: Partial<OrientationLayout> } | null>(null)

  // Beside its timeline an upright picture's column is never wider than the picture, which would only add bars and
  // squeeze the timeline's tools.
  function stageWithin(width: number): number {
    const bounds = studio.current
    return beside && canvas && bounds
      ? Math.min(width, uprightStageWidth(bounds.clientWidth, bounds.clientHeight - px(PLAYER_HIGH), canvas.width, canvas.height))
      : width
  }

  /** The height the request takes from the timeline: none beside an upright film, where it has what the notes leave it, nor where
      it stands beside what is above the timeline and not under it. */
  function requestAbove(fallback: number): number {
    if (beside && !ai) return 0
    const box = (selector: string) => studio.current?.querySelector<HTMLElement>(selector)?.getBoundingClientRect()
    const request = box(':scope > .rv-composer'), panel = box(':scope > .rv-panel'), nle = box(':scope > .nle')
    if (!request?.height || !nle || request.top >= nle.top) return request?.height ? 0 : fallback
    return panel?.height && request.top < panel.bottom - 2 ? 0 : request.height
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
    const composerH = requestAbove(resolvedLayout.composerHeight ?? 76)
    const timelineH = measurePane('.nle', resolvedLayout.timelineHeight ?? 200, 'height')
    const startSize = axis === 'split'
      ? orientation === 'portrait' ? measurePane('.rv-stage', fitStage ?? 320, 'width') : measurePane('.rv-panel', resolvedLayout.panelWidth ?? 320, 'width')
      : axis === 'composer' ? composerH : timelineH
    dragState.current = { axis, startX: event.clientX, startY: event.clientY, startSize, composerH, timelineH, latest: {} }
    setDragAxis(axis)
    if (axis !== 'split') setHold(null)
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
    if (axis !== 'split') setHold(null)
    if (axis === 'split') onLayoutChange({ panelWidth: undefined, stageWidth: undefined, stageAspect: undefined }, true)
    else if (axis === 'composer') onLayoutChange({ composerHeight: undefined }, true)
    else onLayoutChange({ timelineHeight: undefined, timelineByHand: undefined }, true)
  }

  function keyResize(axis: ResizeAxis, event: ReactKeyboardEvent<HTMLDivElement>) {
    if (!onLayoutChange) return
    if (event.key === 'Home' || event.key === 'Enter') { event.preventDefault(); resetAxis(axis); return }
    const step = event.shiftKey ? 40 : 16
    if (axis !== 'split' && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) setHold(null)
    const boundsW = studio.current?.clientWidth || studioBounds.width
    const boundsH = studio.current?.clientHeight || studioBounds.height
    const composerH = requestAbove(resolvedLayout.composerHeight ?? 76)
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
    // A first cut has no height to keep: it starts at its own (motion.css) and gets as tall as its tracks need.
    ...(ai && !beside && everyTrack > 0 ? { ['--rv-every-track' as string]: `${everyTrack}px` } : {}),
    ...(fitStage !== undefined ? { ['--rv-fit-stage-w' as string]: `${fitStage}px` } : {}),
  }

  const resizable = Boolean(onLayoutChange) && !ai
  const showVerticalSplitter = resizable && panelShown
  const showTimelineSplitter = resizable

  return <section ref={studio} onPointerDownCapture={handsOn} onWheelCapture={handsOn} onKeyDownCapture={handsOn} style={studioStyle} data-orientation={orientation} data-fit-stage={fitStage !== undefined ? '1' : undefined} data-side-timeline={beside ? '1' : undefined} data-desk={desk ? '1' : undefined} data-pins={panes.timeline >= 260 ? '1' : undefined} data-held={hold && !beside ? '1' : undefined} data-custom-composer={resolvedLayout.composerHeight !== undefined ? '1' : undefined}
    className={`rv-studio${panelShown ? '' : ' is-wide'}${ai ? ' is-ai-live' : ''}${dragAxis ? ` is-dragging is-dragging-${dragAxis === 'split' ? 'col' : 'row'}` : ''}`}
    aria-label={t('審片', 'Review')}>
    {error && !panelShown && <p role="alert" className="rv-toast">{error}</p>}
    {cursors.length > 0 && !past && <AiCursors studio={studio} cursors={cursors} />}
    <div ref={stageBox} className={`rv-stage${past || (video && !ai) ? ' has-player' : ''}`} data-at={aiIs?.stop && !stage && aiHere ? aiIs.stop.kind : undefined}>
      {ai && (ai.revisionId || live || sketch) && <AiFloat beat={live?.call_id ?? (sketch ? `sketch-${sketch.id}` : ai.step)}>
        {ai.revisionId && <AiStage projectId={projectId} csrf={csrf} runId={runId} ai={ai} drawn={drawn.current} onShown={setStageStep} idle={<AiWorking progress={aiProgress} />} />}
        <CutPass projectId={projectId} runId={runId} ai={ai} progress={aiProgress} staged={stageStep} busy={Boolean(live || sketch)} onShot={setPassing} />
        {live && <AiDrawing key={live.call_id} over projectId={projectId} csrf={csrf} runId={runId} timeline={ai.timeline ?? timeline} drafting={live} upto={live.length ?? 0} />}
        {sketch && <AiSketch projectId={projectId} runId={runId} sketch={sketch} waiting={sketches.waiting} />}
      </AiFloat>}
      {/* The light behind the film while an AI is at work on it (motion.css): there all the while, lit by the page (useTempo). */}
      {!ai && !stage && <span className="ai-glow" aria-hidden="true" />}
      {cutFirst && <p className="rv-ai-first">{t('正在剪鏡頭', 'Cutting the shots')}</p>}
      {ai && ai.revisionId ? null
        : stage ?? (taken && !video
        ? elementStage
        : slip && slipped && slipSource && slipRoom
        ? <SlipStage key={slip.id} src={slipSource} from={slipRoom.source_start_seconds + slip.frames / fps} length={slipped.duration_frames / fps} fps={fps}
          at={Math.max(0, now - slipped.start_frame / fps)} playing={slipPlaying} onStop={() => setSlipPlaying(false)}
          aspect={timeline.canvas.width / timeline.canvas.height} focus={reframeOf(slipped)}
          fallback={slipStills} />
        : slip && slipped
        ? slipStills
        : joining
        ? <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={joinFrame(joining, fps, timeline.duration_frames - 1)}
          join={seen(joining.settings) ? { item_id: joining.from, settings: joining.settings } : undefined} />
        : selection?.inPicture
        // It lies in the picture, behind people or on a wall: only a drawn frame of the film shows it as it will be.
        ? <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline}
          frame={[held ?? -1, frame].find((n) => n >= selection.at && n < selection.at + selection.duration) ?? editFrame}
          component={componentDraft(selection)} limits={SHIFT} onMove={(x, y) => setSelection({ ...selection, x, y })} />
        : selection
        ? <LiveFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame}
          component={componentDraft(selection)} drawn={selection.drawn} at={selection.at} duration={selection.duration} limits={SHIFT} onMove={(x, y) => setSelection({ ...selection, x, y })}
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
          <video ref={holdPlayer} key={video.render_id} preload="auto"
            poster={wasPlayed.current || filled === video.render_id ? undefined : (madeWhole && standIn(projectId, timeline, frame)) || `/api/projects/${encodeURIComponent(projectId)}/cover?v=${encodeURIComponent(video.render_id)}`}
            src={video.media_url} aria-label={t('審片用影片', 'Film under review')}
            onLoadedData={() => setFilled(video.render_id)}
            onLoadedMetadata={(e) => { if (now > 0 && now < e.currentTarget.duration) e.currentTarget.currentTime = now; if (playing.current) void e.currentTarget.play().catch(() => { playing.current = false }) }}
            onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)}
            onSeeked={(e) => setNow(e.currentTarget.currentTime)}
            onPlay={() => { playing.current = true; setPaused(false) }} onPause={(e) => { if (e.currentTarget.isConnected) playing.current = false; setPaused(true) }} onEnded={() => { playing.current = false; setPaused(true) }} />
          {/* The picture itself: a click plays or pauses as the player would, a double-click grabs the graphic there
              instead of going full screen. The player's own controls stay below it, full-screen button included;
              while the film is full screen a single Escape is kept for the edit where the browser allows it. */}
          {aiIs && !stage && <Pieces player={player} pieces={aiIs.pieces} now={now} />}
          {aiIs?.stop && !stage && <p key={aiIs.stop.key} className="rv-at-say" data-kind={aiIs.stop.kind}>{aiHere || aiIs.stop.away ? '' : t('AI 在', 'AI at ')}{aiIs.stop.text}{aiIs.of > 1 && aiIs.stop.kind === 'edit' && <em>{t(`這次一起改了 ${aiIs.of} 處`, `${aiIs.of} places at once`)}</em>}</p>}
          {!ai && <div className="rv-hit" style={{ aspectRatio: `${timeline.canvas.width}/${timeline.canvas.height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${timeline.canvas.width / timeline.canvas.height}))` }}
            onClick={() => { const element = player.current; if (element) void (element.paused ? element.play().catch(() => undefined) : element.pause()) }} onDoubleClick={aimAt} />}
          {(paused || aim) && !scrubbing && !form && !ai && !disabled && !locked && pickable.length > 0 && <PickLayer projectId={projectId} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={frame} items={pickable} aim={aim} onAim={aimed} />}
        </>)}
      {/* Over the film and not in its place: while it is read, and when another is taken up, the film's own picture stays there. */}
      {taken && video && !stage && (looks[taken] ? <div className="rv-element-over">{elementStage}</div> : elementError ? <p className="rv-element-reading" role="alert">{elementError}</p> : <p className="rv-element-reading" role="status">{t('讀取中…', 'Reading…')}</p>)}
      {video && !ai && !stage && <PlayerBar player={player} film={video.render_id} stage={stageBox} now={now} seconds={timeline.duration_frames / fps} fps={fps} paused={paused} onSeek={seek} onStep={(frames) => step(frames / fps)}
        cover={onBase && onCover ? { here: data.cover?.chosen === true && data.cover.frame === frame, pick: pickCover } : null}
        disabled={Boolean(taken || slip || selection || watched || joining)} />}
      {past?.bar}
      {past && <EarlierControls film={past.film} stage={stageBox} />}
      {loading && !ai && !stage && !slip && !selection && !watched && <div className="rv-stage-loading">{loading}</div>}
    </div>
    {showVerticalSplitter && <div role="separator" tabIndex={0} aria-orientation="vertical"
      aria-label={t('調整影片區與右欄寬度', 'Resize video and side panel width')}
      data-resize="split" className={`rv-splitter is-vertical${dragAxis === 'split' ? ' is-active' : ''}`}
      onPointerDown={(e) => startResize('split', e)} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}
      onDoubleClick={() => resetAxis('split')} onKeyDown={(e) => keyResize('split', e)}><span aria-hidden="true" /></div>}
    {panelShown && <aside inert={Boolean(past)} className={`rv-panel${tabs ? ' has-tabs' : ''}`}>
      {tabs && <div className="rv-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={showing === 'report'} onClick={() => { setTab('report'); onReportOpen?.() }}>{aiNotes}{reportUnread && <i aria-hidden="true" />}</button>
        <button type="button" role="tab" aria-selected={showing === 'notes'} onClick={() => setTab('notes')}>{t('注記', 'Notes')}{notes.length > 0 && <span className="rv-count"><AnimatedNumber value={notes.length} /></span>}</button>
      </div>}
      {error && <p role="alert" className="rv-error">{error}</p>}
      {aiMade && <p role="status" className="rv-hint is-warning">{aiMade}</p>}
      {desk ? editor ?? <><div className="rv-panel-head"><h4>{aiNotes}</h4></div>{report}</> : showing === 'report' ? report : panel}
    </aside>}
    {desk && <aside inert={Boolean(past)} className="rv-panel is-side">{noteForm ?? notesList}</aside>}
    {/* The request sits under the notes at its own size; only the picture, the panel and the timeline are dragged. */}
    {/* What the AI is at stands above the film; here only what is drawn right now. */}
    {!ai ? composer : live || sketch ? <footer className="rv-composer rv-ai-desk">
      {live ? <Typing key={live.call_id} text={live.name ? t(`正在畫「${live.name}」`, `Drawing “${live.name}”`) : t('正在畫', 'Drawing')} />
        : sketch && <Typing key={`${sketch.id}${sketch.placed}`} text={sketch.placed ? t(`「${sketch.name}」放進片子了`, `“${sketch.name}” is in the film`) : t(`正在畫「${sketch.name}」`, `Drawing “${sketch.name}”`)} />}
    </footer> : null}
    {showTimelineSplitter && <div role="separator" tabIndex={0} aria-orientation="horizontal"
      aria-label={t('調整時間線高度', 'Resize timeline height')}
      data-resize="timeline" className={`rv-splitter is-horizontal is-timeline-split${dragAxis === 'timeline' ? ' is-active' : ''}`}
      onPointerDown={(e) => startResize('timeline', e)} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}
      onDoubleClick={() => resetAxis('timeline')} onKeyDown={(e) => keyResize('timeline', e)}><span aria-hidden="true" /></div>}
    {past && <EarlierTimeline film={past.film} />}
    <ReviewTimeline away={Boolean(past)} timed={Boolean(video && !ai && !stage)} elements={onHand} watched={ahead && !ai ? timeline : undefined} aiAt={aiIs?.at} heldAt={wentTo.current} language={onBase && !ai && data.caption_language ? { ...data.caption_language, turning: turning ? moving && moving.of ? moving.done / moving.of : 0 : null, onTurn: form || moving || disabled || locked || busy ? undefined : () => void turnLanguage() } : null} unsaid={onBase ? unsaid : []} unsaidOpen={gap?.id ?? null} onUnsaid={form || ai || moving ? undefined : openGap} onSelectElement={form || ai ? undefined : (id) => void openElement(id)} onReachElement={form || ai || moving ? undefined : (id) => { if (!looks[id]) void readElement(id).catch(() => undefined) }} fresh={ai?.fresh ?? []} unreviewed={ai ? [] : unreviewed} timeline={ai?.timeline ?? (ahead ? { ...timeline, duration_frames: ahead.duration_frames, tracks: timeline.tracks.map((track) => track.kind === 'video' ? { ...track, items: film } : track) } : timeline)} now={sketch ? sketch.start_frame / fps : ai && passing !== null ? passing / fps : ai && follow !== null ? follow : now} video={video?.media_url ?? null} stills={ai && !(onBase && video) ? shotStills(projectId, ai.timeline ?? timeline) : undefined} spare={ai ? shotStills(projectId, ai.timeline ?? timeline) : undefined} known={shownBy(runId, ai?.timeline ?? timeline, ai?.timeline ? ai.same : Object.fromEntries(Object.entries(data.shots ?? {}).flatMap(([id, shot]) => (shot.is ? [[id, shot.is]] : []))))} selected={ai ? aiAt : open ?? selection?.id ?? watching ?? slip?.id ?? shotOpen?.item_id ?? null} onSelect={form || ai ? undefined : select} liveCaptions={ai ? [] : Object.keys(captions)} onSelectCaption={form || ai ? undefined : watchCaption}
      joins={ai || madeWhole ? [] : joinsOf(timeline)} onJoin={form || ai || madeWhole || disabled || locked || busy ? undefined : pickJoin} joinOpen={joining?.to ?? null}
      paintings={editing?.paintings} edits={onBase && !ai ? data.film_changed : undefined} onSound={onBase && canHand ? putSound : undefined} onWhen={onBase && madeWhole && !form && !ai && (canHand || byAI) ? putWhen : undefined} onGone={onBase && !form && !ai && !disabled || byAI && madeWhole ? takeOut : undefined}
      onOrder={onBase && canHand ? (order) => byHand([{ order: order.map((id) => names[id] ?? id) }]) : undefined} onPickShot={(id, at) => { if (holdForSlip()) return; setElement(null); setGapOpen(null); setError(''); setPicked(names[id] ?? null); seek(at) }} onMakeAgain={form || ai || moving || disabled || locked || busy ? undefined : () => void makeAgain()} onAskAi={form || ai || disabled || locked || busy ? undefined : askAbout}
      slipTool={slipTool} onSlipTool={ai || madeWhole ? undefined : pickSlipTool}
      slip={slip && slipRoom ? { id: slip.id, frames: slip.frames, earlier: slipRoom.earlier, later: slipRoom.later, sourceStart: slipRoom.source_start_seconds, src: slipSource, focus: slipped ? reframeOf(slipped) : undefined } : null}
      onSlipDrag={form || disabled || locked || ai || madeWhole || busy ? undefined : dragSlip}
      stale={slipFollowUp?.items} gone={slipFollowUp?.gone} redo={slipFollowUp && onRedoSlips ? { shots: slipFollowUp.shots.length, items: slipFollowUp.items.length + slipFollowUp.gone.length, disabled: Boolean(disabled || locked) || slipPending, onRedo: onRedoSlips } : undefined}
      onSlipSave={() => void saveSlip()} onSlipCancel={cancelSlip} slipBusy={busy} slipNote={slipNote} making={Boolean(ahead)}
      hidden={ai ? [] : lanes(timeline).flatMap((track) => track.items).filter((item) => !editing?.components[item.item_id] && !editing?.paintings?.includes(item.item_id)).map((item) => item.item_id)}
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
        setPicked(null)
        seek(seconds); if (form) setForm({ ...form, at: seconds }) }}
      onMark={ai ? undefined : mark}
      markDisabled={disabled || busy || Boolean(form)}
      onScrubChange={setScrubbing}
      notes={notes.map(({ item, at, target: label }) => ({ id: item.reference_id, at, label: `${kindLabel[item.kind]} ${label}`, kind: item.kind }))} />
  </section>
}

function landFilm(studio: HTMLElement | null) {
  if (!studio || calm()) return
  studio.querySelector('.rv-stage > video')?.animate([{ transform: 'translateY(-10px)' }, { transform: 'none' }], { duration: 900, easing: EASE })
  const shots = [...studio.querySelectorAll('.is-shot .nle-clip')], each = Math.min(110, 1200 / Math.max(1, shots.length))
  shots.forEach((shot, index) => shot.animate([{ opacity: .25, transform: 'none' }, { opacity: 1, transform: 'translateY(-7px)', offset: .5 }, { opacity: 1, transform: 'none' }], { duration: 520, delay: index * each, easing: EASE, fill: 'backwards' }))
}

/** The AI's latest step, written out a few letters at a time like someone typing. */
function Typing({ text }: { text: string }) {
  const { id } = useProvider()
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (shown >= text.length) return
    const timer = window.setTimeout(() => setShown((value) => value + 1), 28)
    return () => window.clearTimeout(timer)
  }, [shown, text])
  return <p className="rv-ai-say" aria-live="polite" data-tip={text}><AIMark id={id} />{text.slice(0, shown)}<span className="rv-ai-caret" aria-hidden="true" /></p>
}

// How long a finished design stays drawn while the view catches up to the step that saved it, or
// when that step never comes (Clipen turned the call down).
const DRAWN_HOLD_MS = 30000

/** Where in its footage a shot's picture is kept when the footage is another shape than the film: the middle unless the AI chose. */
function reframeOf(item: { effects?: Array<{ effect_id: string; parameters: Record<string, unknown> }> }) {
  const frame = item.effects?.find((effect) => effect.effect_id === 'video.reframe')?.parameters ?? {}
  const part = (value: unknown) => Math.min(1, Math.max(0, typeof value === 'number' ? value : .5))
  return { x: part(frame.x), y: part(frame.y) }
}
