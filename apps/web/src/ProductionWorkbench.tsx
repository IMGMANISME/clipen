import { type Told } from './Silence'
import { Trouble, troubleOf } from './Trouble'
import { plural, t, useLocale } from './i18n'
import { PowerNotice } from './PowerNotice'
import { Fragment, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { CSSProperties, ReactNode } from 'react'
import { ApiError, type FilmRound, type StyleNotes, addCaptions, addStyleSkill, cancelFilmExport, cancelRender, exportToResolve, filmCover, getFilmExport, getProductionMusic, getProductionWorkbench, refineProduction, renderProduction, restoreProduction, editCaption, editJoin, editComponent, editComponentLook, removeCaption, removeComponent, slipShot } from './api'
import type { Doing, EditAgentRun, RevisionScope, FilmPreview, FilmVersion, ProductionSkill, ProductionWorkbenchState, ResolveExport } from './api'
import { EditingSkills, editingChoices, isEditingSkill } from './EditingSkills'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { useAiLive } from './aiLive'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { useEarlierFilm } from './EarlierFilm'
import { ReviewNotes } from './ReviewNotes'
import { MusicCredits } from './MusicCredits'
import { MusicPick } from './MusicPick'
import { swapRequest } from './musicFinds'
import { ComponentLooks } from './ComponentLooks'
import { ChangeReportView, ReportFirst, ReportMissing, ReportYours, yoursIn } from './ChangeReportView'
import type { PutBack } from './ChangeReportView'
import { reportLead } from './reportLead'
import { LikeReference } from './LikeReference'
import { FilmExport } from './FilmExport'
import { Seen, usedFeature } from './features'
import { FilmStyle } from './FilmStyle'
import { previewFileName } from './filmNames'
import { placeName } from './places'
import { StudioIcon } from './StudioIcon'
import { IconButton } from './Tip'
import { StarCard } from './StarAsk'
import { useStarAsk } from './star'
import { askToNotify, doneTitles, notifyDone } from './notice'
import type { StudioIconName } from './StudioIcon'
import { keepLacksRead, lacksReadOf, untold } from './notDrawn'
import { clips, clock, composePrompt, spent, usageText, versionTitle, when } from './reviewModel'
import { hasCustomOrientationLayout, orientationFor, readReviewLayout, resetOrientationLayout, writeReviewLayout } from './reviewLayout'
import type { OrientationLayout, StoredReviewLayout } from './reviewLayout'
import { overallInstruction } from './reviewDraft'
import { captionsIn, redoInstruction, slipFollowUp, waitingSlips } from './slipFollowUp'
import type { SlippedShot } from './slipFollowUp'
import { aiCanFix, deliveryFixRequest } from './productionMessages'
import type { DeliveryIssue } from './productionMessages'
import { AIMark } from './AIMark'
import { providerName, useProvider } from './providerContext'
import { useAI } from './useAI'
import { AIText, EffortButton, getAIText, ModelButton, SignInWindow, usedUpText } from './AI'
import { firstToRunOut, windowName, mainWindow, markRunStart, filmShare, roundSpent, spentShare } from './useQuota'
import type { Share } from './useQuota'
import { effortName, longText } from './effort'
import { thinksLong, expected, expectedText, scopedEstimate } from './productionEstimate'
import { changesFilm, previewProblem, type ProductionProgress } from './productionStages'
import { spotsOf } from './doing'
import { useFootageBack } from './footageBack'

type Props = { visible: boolean; projectName: string; sourceFolderName?: string | null; /** What is said while the disk of the footage is not connected: an AI cannot begin then. */ footageAway?: string | null; toolSlot?: Element | null; onAddFootage?: () => void; runProvider?: string; runState?: EditAgentRun['state']; runCompletedAt?: string | null; providerAttemptId?: string | null; projectId: string; csrf: string; runId: string; revisionId: string; active: boolean; onChanged: () => void; musicId: string; previews: Array<FilmPreview | null | undefined>; onMusicChange: (id: string) => void
  aiReview?: { revision_id: string; total: number; unreviewed_item_ids: string[] } | null
  /** A request to start from when the box is empty, such as what the delivery checks need. */
  suggestion?: string | null
  /** A draft the delivery checks held back: a small status in the bar that opens to each check it failed, where
   *  in the film it is, and a way to hand just those fixes to the AI. */
  delivery?: { title: string; issues: DeliveryIssue[] } | null
  /** Start the film again from Settings; offered in the bar's more menu while the checks hold the draft back. */
  onRemake?: () => void
  /** Out of this project, to where a new one is made. */
  onNewProject?: () => void
  /** Jump to a specific second when arriving from the transcript list. */
  jumpTo?: { seconds: number; nonce: number; versionId?: string } | null
  /** The editing Skills on this film, and every Skill the person has, to add or take one off with a revision. */
  editingSkills?: Array<{ skill_id: string; name: string }>; skills?: ProductionSkill[]
  /** The film an earlier production finished, kept downloadable after a new one starts. */
  previous?: { preview_url?: string | null; export_url?: string | null } | null
  /** While the AI edits: its latest moves and the step it is on. */
  aiProgress?: ProductionProgress | null
  /** What the AI is at this moment (doing.ts). */
  doing?: Doing | null
  /** How many shots a change that was stopped had made different; it can be gone on with. */
  halfDone?: number
  /** What the last rounds took here (EditAgentStatus.rounds). */
  rounds?: FilmRound[] }
const MAX_INSTRUCTION = 8000
// Shots saved with another part of their footage, per film, until an AI round has had the film after them.
const slippedKey = (runId: string) => `clipen:slipped:${runId}`
function readSlipped(runId: string): SlippedShot[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(slippedKey(runId)) ?? '[]')
    if (!Array.isArray(value)) return []
    return value.filter((entry): entry is SlippedShot => typeof entry?.id === 'string' && typeof entry?.source_start === 'number' && typeof entry?.at === 'string').slice(-40)
      .map((entry) => ({ ...entry, captions: Array.isArray(entry.captions) ? entry.captions.filter((caption) => typeof caption?.id === 'string'
        && typeof caption.start === 'number' && typeof caption.end === 'number' && typeof caption.text === 'string') : undefined }))
  } catch { return [] }
}
// The DaVinci Resolve export is hidden for now; set this to true to offer it in the 匯出 menu again.
const RESOLVE_EXPORT = false
/** What is asked for where graphics that show nothing are to be drawn, all in one round. */
const redrawText = (names: string[]) => t(`重畫：${names.join('、')}`, `Draw again: ${names.join(', ')}`)
/** Written for the person when they want what the second AI still found wrong put right; theirs to change before it is sent. */
const askAgain = (said: string) => t(`照這個意見再改：${said}`, `Work on what was said here: ${said}`)

/** Review the film: watch, note, reword graphics, and hand the notes to the AI. Everything else waits in menus. */
export function ProductionWorkbench({ visible, projectName, sourceFolderName = null, footageAway = null, toolSlot, onAddFootage, projectId, csrf, runId, revisionId, active, onChanged, musicId, onMusicChange, previews, runProvider, runState, runCompletedAt = null, providerAttemptId = null, aiReview = null, suggestion = null, delivery = null, onRemake, onNewProject, jumpTo = null, editingSkills = [], skills = [], previous = null, aiProgress = null, rounds , doing = null, halfDone = 0 }: Props) {
  const provider = useProvider()
  // A revision may hand the draft to the AI Clipen was started with.
  const switching = Boolean(runProvider && provider.id && runProvider !== provider.id)
  const [data, setData] = useState<ProductionWorkbenchState | null>(null)
  const [busy, setBusy] = useState(false)
  // The AI is through and Clipen makes the last shots: the film is there to be watched meanwhile.
  const making = active && aiProgress?.own_work?.step === 'make'
  // While the AI edits, the page follows its saved steps as if it were driving it.
  const [watching, setWatching] = useState(false)
  useEffect(() => { if (!active) setWatching(false) }, [active])
  // The film that is changed stays there to be played, with what is changed lit on it, until the new one takes its place.
  const changing = active && changesFilm(aiProgress)
  const ai = useAiLive(projectId, runId, active && visible && !making && !watching && !changing)
  const [error, setError] = useState('')
  useFootageBack(setError, '')
  const [message, setMessage] = useState('')
  const [instruction, setInstruction] = usePromptDraft(projectId, 'refinement', '', `${runId}:${revisionId}`)
  // Editing Skills to put on or take off with the next revision; null keeps the film's as they are.
  const [editing, setEditing] = useState<string[] | null>(null)
  const [songBefore, setSongBefore] = useState(musicId)
  const onFilm = editingSkills.map((each) => each.skill_id)
  const skillChoices = editingChoices(skills.filter(isEditingSkill), editingSkills)
  const skillsChanged = editing !== null && editing.join('|') !== onFilm.join('|')
  // Fill an empty box once per suggestion; a cleared box stays cleared.
  // A time picked in the delivery list moves the playhead; a newer jump from elsewhere takes over again.
  const [seek, setSeek] = useState<{ seconds: number; nonce: number } | null>(null)
  const [jumpSeen, setJumpSeen] = useState(jumpTo)
  if (jumpTo !== jumpSeen) { setJumpSeen(jumpTo); setSeek(null) }
  const [putBack, setPutBack] = useState<(PutBack & { nonce: number }) | null>(null)
  const requestBox = useRef<HTMLTextAreaElement>(null)
  // The fixes the checks need go into the request box, after anything already written there, ready to send with
  // the usual estimate; nothing is sent until the person hands it to the AI.
  function askForFixes(issues: DeliveryIssue[]) {
    putRequest(deliveryFixRequest(issues) ?? t('請先處理沒通過交付檢查的地方，其他部分保留。', 'First fix what failed the delivery checks. Keep everything else.'))
  }
  function putRequest(request: string) {
    const current = instruction.trim()
    setInstruction(!current ? request : current.includes(request) ? instruction : `${current}\n${request}`)
    window.requestAnimationFrame(() => {
      const box = requestBox.current
      if (!box) return
      box.focus()
      box.setSelectionRange(box.value.length, box.value.length)
    })
  }
  // A request not sent yet belongs to the film, not to one version: their own edit makes a new version, and must not empty the box.
  const unsent = useRef({ revision: revisionId, text: instruction })
  useEffect(() => {
    const last = unsent.current
    const moved = last.revision !== revisionId
    // Sent with a round, it is that round's.
    unsent.current = { revision: revisionId, text: active ? '' : moved ? last.text : instruction }
    if (moved && !active && last.text.trim()) setInstruction(last.text)
  }, [revisionId, instruction, active]) // eslint-disable-line react-hooks/exhaustive-deps
  // Kept with the draft itself, so a request Clipen wrote is still known as its own when the film is opened again.
  const offeredKey = `clipen-offered-request:${runId}`
  const offered = useRef<string | null | undefined>(undefined)
  useEffect(() => {
    // Once the film passes, or fails for something else, a request nobody touched is no longer what to ask for.
    if (offered.current === undefined) { try { offered.current = localStorage.getItem(offeredKey) } catch { offered.current = null } }
    const last = offered.current ?? null, next = suggestion ?? null
    if (next !== last && (instruction.trim() ? instruction === last : next)) setInstruction(next ?? '')
    offered.current = next
    try { if (next) localStorage.setItem(offeredKey, next); else localStorage.removeItem(offeredKey) } catch { /* Then it stays in the box. */ }
  }, [suggestion]) // eslint-disable-line react-hooks/exhaustive-deps
  // When a revision round fails before changing the draft, put the person's own prompt back once so it is not lost.
  const restoredRound = useRef<string | null>(null)
  useEffect(() => {
    const failed = runState === 'failed' || runState === 'interrupted' || (runState === 'cancelled' && !halfDone)
    const sent = data?.sent_notes
    if (!failed || !data || !sent?.instruction || !sent.created_at) return
    if (sent.base_revision_id && sent.base_revision_id !== data.revision.revision_id) return
    if (restoredRound.current === sent.created_at) return
    restoredRound.current = sent.created_at
    if (instruction.trim()) return
    const own = overallInstruction(sent.instruction)
    const autoDefaults = new Set([
      '請依下面的審片注記修改目前影片，其他部分保留。',
      '請依審片注記修改目前影片，其他部分保留。',
      'Change the current film as the review notes below say; keep everything else.',
      'Change the current film as the review notes say; keep everything else.',
      '依選好的剪輯 Skill 修改目前影片，其他部分保留。',
      'Change the film with the editing Skills chosen; keep everything else.',
    ])
    if (own && !autoDefaults.has(own)) setInstruction(own)
  }, [runState, data?.revision.revision_id, data?.sent_notes?.created_at, data?.sent_notes?.base_revision_id, data?.sent_notes?.instruction]) // eslint-disable-line react-hooks/exhaustive-deps
  const [, setConsent] = useConsent(provider.id)
  const [confirming, setConfirming] = useState(false)
  // What is on the timeline and shows nothing, about to be handed over in one round.
  const [drawing, setDrawing] = useState<string[] | null>(null)
  // Redoing only what plays over the slipped shots, after the person confirms it.
  const [redoing, setRedoing] = useState(false)
  const [slippedState, setSlippedState] = useState(() => ({ run: runId, list: readSlipped(runId) }))
  const slippedList = slippedState.run === runId ? slippedState.list : readSlipped(runId)
  function rememberSlip(entry: SlippedShot) {
    const list = [...slippedList, entry].slice(-40)
    setSlippedState({ run: runId, list })
    try { localStorage.setItem(slippedKey(runId), JSON.stringify(list)) } catch { /* Marked for this visit only. */ }
  }
  const [noteOpen, setNoteOpen] = useState(false)
  const [resolved, setResolved] = useState<ResolveExport | null>(null)
  const [exporting, setExporting] = useState(false)
  const [style, setStyle] = useState<StyleNotes | null>(null)
  const [filmStyleOpen, setFilmStyleOpen] = useState(false)
  const [filmExport, setFilmExport] = useState(false)
  // An export cut short by closing Clipen is said on coming back, not only once the export window is opened.
  const [cutShort, setCutShort] = useState<number | null>(null)
  useEffect(() => {
    let disposed = false
    void getFilmExport(projectId, runId).then(({ job }) => { if (!disposed) setCutShort(job?.state === 'interrupted' ? job.short_side : null) }).catch(() => { /* The export window says what is wrong. */ })
    return () => { disposed = true }
  }, [projectId, runId])
  const [compare, setCompare] = useState<FilmVersion | null>(null)
  const [returning, setReturning] = useState<FilmVersion | null>(null)
  const [reading, setReading] = useState<FilmVersion | null>(null)
  const [starOpen, askForStar, closeStar] = useStarAsk()
  // The side panel with the AI's report and the notes folds away so the film can take the width.
  // It starts open every time: the notes and the AI's report live there, and a folded panel hid them.
  const [side, setSide] = useState(true)
  const showSide = setSide
  // Remember user-dragged panel, composer and timeline sizes per film orientation (landscape vs portrait).
  const [layoutPrefs, setLayoutPrefs] = useState<StoredReviewLayout>(() => readReviewLayout())
  const orientation = data?.revision.timeline.canvas ? orientationFor(data.revision.timeline.canvas.width, data.revision.timeline.canvas.height) : 'landscape'
  const hasCustomLayout = hasCustomOrientationLayout(layoutPrefs, orientation)
  function updateOrientationLayout(patch: Partial<OrientationLayout>, commit: boolean) {
    setLayoutPrefs((prev) => {
      const nextOrientation: OrientationLayout = { ...prev[orientation], ...patch }
      for (const key of Object.keys(nextOrientation) as Array<keyof OrientationLayout>) {
        if (nextOrientation[key] === undefined) delete nextOrientation[key]
      }
      const next: StoredReviewLayout = { ...prev, [orientation]: nextOrientation }
      if (commit) writeReviewLayout(next)
      return next
    })
  }
  function resetLayout() {
    setLayoutPrefs((prev) => {
      const next = resetOrientationLayout(prev, orientation)
      writeReviewLayout(next)
      return next
    })
  }
  // The AI's report on its latest change shows until it has been read, once per version.
  const readKey = `clipen:report-read:${projectId}:${runId}`
  const viewerKey = `clipen:viewer-read:${projectId}:${runId}`
  const [viewerRead, setViewerRead] = useState<string | null>(() => { try { return localStorage.getItem(viewerKey) } catch { return null } })
  const [read, setRead] = useState<string | null>(() => { try { return localStorage.getItem(readKey) } catch { return null } })
  function markRead(id: string) { setRead(id); try { localStorage.setItem(readKey, id) } catch { /* Shown again next time; harmless. */ } }
  const latestRenderedId = previews.find((preview) => preview?.state === 'succeeded')?.render_id ?? null
  useEffect(() => {
    setResolved(null); setCompare(null)
  }, [projectId, runId, revisionId])
  const [unread, setUnread] = useState<Told | null>(null)
  // Reload workbench data when the run finishes, records usage, or finishes rendering — not only when revisionId changes,
  // because the AI saves its last revision before finishing and writing its change report and history entry.
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    let timer = 0
    // The whole page hangs on this one: it is asked for until it is there, and what is on screen stays meanwhile.
    const read = () => void getProductionWorkbench(projectId, runId).then((next) => { if (!disposed) { setData(next); setUnread(null) } })
      .catch((e) => { if (!disposed) { setUnread(troubleOf(e)); timer = window.setTimeout(read, 3000) } })
    read()
    return () => { disposed = true; window.clearTimeout(timer) }
  }, [projectId, runId, revisionId, active, runState, runCompletedAt, providerAttemptId, latestRenderedId, lang])
  // A film made before its music was found: the songs that come after it are said at the button, for as long as a search may take.
  const silent = Boolean(data?.in_the_picture?.length) && !data!.in_the_picture!.some((one) => one.kind === 'music')
  const [unheard, setUnheard] = useState(0)
  useEffect(() => {
    setUnheard(0)
    if (!silent || active || !visible) return
    let over = false, timer = 0
    const recent = Date.now() - Date.parse(runCompletedAt ?? '') < 15 * 60_000, began = Date.now()
    const look = () => void getProductionMusic(projectId).then((songs) => {
      if (over) return
      setUnheard(songs.length)
      if (!songs.length && recent && Date.now() - began < 10 * 60_000) timer = window.setTimeout(look, 10_000)
    }).catch(() => { /* The music menu says it when it is opened. */ })
    look()
    return () => { over = true; window.clearTimeout(timer) }
  }, [silent, active, visible, projectId, runId, runCompletedAt])
  useEffect(() => { if (!message) return; const timer = window.setTimeout(() => setMessage(''), 4000); return () => window.clearTimeout(timer) }, [message])
  // Note times are positions in the current version, so review only a film rendered from it.
  const revision = data?.revision.revision_id
  // A film made whole plays from its own file until its preview is made, and when that fails: never an earlier cut in its place.
  const made = previews.find((preview) => preview?.state === 'succeeded' && preview.revision_id === revision) ?? null
  // What is in a version and its film come one after the other: until both are there, the film that was played goes on, with what is said of it.
  const shownFilm = useRef<FilmPreview | null>(null)
  if (made || !data || revision === revisionId) shownFilm.current = made
  const ready = shownFilm.current
  // Its preview is the same film: what plays goes on playing.
  const playedFilm = useRef<FilmPreview | null>(null)
  if (!ready || ready.whole || playedFilm.current?.revision_id !== ready.revision_id) playedFilm.current = ready?.whole ? ready : null
  const video = ready && playedFilm.current && !ready.sound ? { ...playedFilm.current, whole: false } : ready
  const job = previews.find((preview) => preview && preview.revision_id === revision && ['queued', 'running'].includes(preview.state)) ?? null
  const rendering = Boolean(job)
  const wasRendering = useRef(rendering)
  useEffect(() => {
    // While the AI works it renders drafts to check them; only its own finish is news, and ProductionSection tells that.
    if (wasRendering.current && !rendering && video && !video.whole && !active) notifyDone(doneTitles.rendered(), '')
    wasRendering.current = rendering
  }, [rendering, video, active])
  // A change while a render runs simply replaces that render with one of the newer version.
  const locked = busy || active
  const notes = data?.references?.items ?? []
  // Places handed over in earlier rounds stay with the film as facts; they are not asked for again.
  const newNotes = notes.filter((item) => !item.handed_over)
  // The one gold button on the review screen: handing to the AI once there is a note or a request, Export otherwise.
  const { account, ready: aiReady, state: aiState } = useAI()
  const usedUp = usedUpText(account)
  // Nothing is led to that cannot be done now.
  const handFirst = aiReady && !usedUp && (newNotes.length > 0 || instruction.trim().length > 0)
  const prompt = data ? composePrompt(instruction, newNotes, data.revision.timeline) : ''
  // Slipped shots no AI round has had yet: what plays over them may no longer match their new picture.
  const lastAi = data?.history.find((version) => typeof version.kind === 'string' && version.kind.startsWith('ai_'))?.created_at ?? null
  const waitingShots = data ? waitingSlips(slippedList, data.revision.timeline, data.shots, lastAi) : []
  const followUp = data && waitingShots.length ? slipFollowUp(data.revision.timeline, waitingShots.map((entry) => entry.id), waitingShots.flatMap((entry) => entry.captions ?? [])) : null
  // Why the AI cannot be handed the film yet: shown compactly beside the button so the composer stays one slim row.
  // Another song is a change of its own: picking it is enough to hand the film over.
  const songChanged = Boolean(musicId) && musicId !== songBefore
  const waiting = noteOpen ? t('先存下或取消注記', 'Finish the open note first')
    : !prompt && !skillsChanged && !songChanged ? t('先寫要改什麼', 'Write what to change first')
      : null
  const waitingDetail = noteOpen ? t('先存下或取消這筆', 'Save or cancel this note first')
    : !prompt && !skillsChanged && !songChanged ? t('先寫要改什麼', 'Write what to change first')
      : undefined
  const handOver = t('交給 AI', 'Hand to the AI')
  const current = data?.history.find((version) => version.revision_id === revision)
  // The AI's notes on the version it finished last stay in the side panel; a dot marks them until opened.
  // What a person did by hand since then takes nothing away from what the AI had to say of the film.
  const told = current && current === data?.history[0] ? data.history.find((one) => one.kind !== 'manual') : undefined
  const reported = told?.kind === 'ai_complete' && told.report ? told : null
  const fresh = reported && read !== reported.revision_id ? reported : null
  // A new report opens a folded side panel so it is seen; the folded choice is kept for later.
  const freshId = fresh?.revision_id
  function markViewerRead(id: string) { setViewerRead(id); try { localStorage.setItem(viewerKey, id) } catch { /* Shown again next time; harmless. */ } }
  useEffect(() => { if (freshId) setSide(true) }, [freshId])
  const seconds = data ? data.revision.timeline.duration_frames * data.revision.timeline.frame_rate.den / data.revision.timeline.frame_rate.num : 0
  // Until this version is rendered, play the last film when its length matches, so rewording a
  // graphic never leaves the page without something to watch; note times still line up.
  const earlier = video ? null : previews.find((preview) => preview?.state === 'succeeded' && preview.revision_id !== revision) ?? null
  const earlierVersion = data?.history.find((version) => version.revision_id === earlier?.revision_id)
  const playable = video ?? (earlier && earlierVersion?.duration_seconds != null && Math.abs(earlierVersion.duration_seconds - seconds) < .05 ? earlier : null)
  const shut = (onClick: () => void) => <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClick}>×</button>
  // The AI does not go on with a film of an earlier version: no fault, so it is told as anything else is.
  const [tooEarly, setTooEarly] = useState('')
  const [lacksRead, setLacksRead] = useState(() => lacksReadOf(projectId))
  const lacks = !active && !rendering ? untold(video?.not_drawn, lacksRead) : null
  function markLacksRead(key: string) { setLacksRead(key); keepLacksRead(projectId, key) }
  /** Another cover is no other film: it can be chosen while an AI works, which takes it over. */
  async function pickCover(frame: number | null) {
    if (!data) return
    try {
      const cover = await filmCover(csrf, projectId, runId, data.revision.revision_id, '_set', { frame })
      setData((value) => value ? { ...value, cover } : value)
      setMessage(frame === null ? '' : t('封面換好了', 'This is the cover now'))
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  async function action(work: () => Promise<unknown>, success = ''): Promise<boolean> {
    if (busy || active || !data) return false
    setBusy(true); setError(''); setMessage(''); setTooEarly('')
    let ok = false
    try { await work(); setMessage(success); ok = true }
    catch (e) {
      if (e instanceof ApiError && e.code === 'made_the_earlier_way') setTooEarly(e.message)
      else setError(e instanceof Error ? e.message : t('沒有成功，請再試一次。', 'That did not work. Try again.'))
    }
    finally {
      try { setData(await getProductionWorkbench(projectId, runId)) } catch { /* Keep the last visible state. */ }
      onChanged(); setBusy(false)
    }
    return ok
  }
  // What a change round may cost, from the live quota; the panel then counts this round on its own.
  const quotaWindow = mainWindow(account?.quota ?? null)
  const tight = account?.quota?.source === 'live' ? firstToRunOut(account) : undefined
  const effort = account?.selected_effort ?? account?.model?.effort, longThinking = thinksLong(effort)
  const roundNext = expected(rounds, account, true, quotaWindow)
  const roundCost = roundNext?.percent ? [Math.round(roundNext.percent[0]), Math.max(1, Math.round(roundNext.percent[1]))] as [number, number] : null
  const roundText = expectedText(roundNext)
  const redoScope: RevisionScope | undefined = followUp?.shots.map((shot) => ({ start_frame: shot.start, end_frame: shot.end }))
  const redoCost = roundCost && data && redoScope
    ? scopedEstimate(roundCost, data.revision.timeline.duration_frames, redoScope.reduce((sum, range) => sum + range.end_frame - range.start_frame, 0)) : null
  /**
   * Hand the film to the AI: with the person's own request, or with `overall` in its place and the round limited to
   * `scope` (the slipped-shot redo), where the music and editing Skills stay as they are.
   */
  function send(overall = instruction, scope?: RevisionScope, drawAgain = false) {
    if (!data) return
    askToNotify()
    setConsent(true)
    markRunStart(runId, quotaWindow)
    const full = overall === instruction ? prompt : composePrompt(overall, newNotes, data.revision.timeline)
    // The notes travel as structured data too, so a very long list can fall back to the overall request.
    const text = full.length <= MAX_INSTRUCTION ? full : t(`${overall.trim() || '請依審片注記修改目前影片，其他部分保留。'}\n\n（共 ${newNotes.length} 筆審片注記，詳見附帶的注記資料。）`,
      `${overall.trim() || 'Change the current film as the review notes say; keep everything else.'}\n\n(${newNotes.length} review notes; see the attached note data.)`).slice(0, MAX_INSTRUCTION)
    const request = text || (songChanged ? t('把配樂換成我選的那首，剪點和動作跟著新的拍子，其他部分保留。', 'Change the music to the song I chose; let the cuts and moves follow its beat, and keep everything else.') : t('依選好的剪輯 Skill 修改目前影片，其他部分保留。', 'Change the film with the editing Skills chosen; keep everything else.'))
    setConfirming(false); setRedoing(false); setDrawing(null)
    void action(async () => {
      await (scope ? refineProduction(csrf, projectId, runId, data.revision.revision_id, request, undefined, data.references?.version ?? 0, undefined, scope)
        : refineProduction(csrf, projectId, runId, data.revision.revision_id, request, musicId || undefined, data.references?.version ?? 0, skillsChanged ? editing ?? undefined : undefined, undefined, drawAgain))
      if (!scope) { setEditing(null); setSongBefore(musicId) }
    })
  }
  // Any version without a preview (a hand edit, going back in History, an AI round that stopped early) gets one
  // on its own, once per version: a failed update waits for the 更新預覽 button rather than failing again and again.
  // A film made whole has its own file to play meanwhile, so a preview that failed before is tried again when it is opened.
  // One cut short by closing Clipen did not fail: it is made again, from the shots already drawn.
  const unmade = previews.find((preview) => preview?.revision_id === revision && ['failed', 'cancelled'].includes(preview?.state ?? ''))
  const failed = Boolean(unmade)
  const failure = previewProblem(unmade?.error_code)
  const autoUpdated = useRef<string | null>(null)
  useEffect(() => {
    if (!visible || !revision || (video && !video.whole && video.sound !== 'waits') || rendering || (failed && !video?.whole) || busy || active || autoUpdated.current === revision) return
    autoUpdated.current = revision
    void renderProduction(csrf, projectId, runId, revision).then(onChanged, (e) => {
      // Another version is on its way to this page: that one gets its own preview.
      if (e instanceof ApiError && e.code === 'revision_conflict') { onChanged(); return }
      // Said at once: a film that cannot be played must not look like one that has nothing in it.
      setError(e instanceof Error ? e.message : t('沒更新成功', 'The update failed'))
    })
  }, [visible, revision, video, rendering, failed, busy, active]) // eslint-disable-line react-hooks/exhaustive-deps
  function render() {
    if (data) void action(() => renderProduction(csrf, projectId, runId, data.revision.revision_id))
  }
  function exportResolve() {
    setExporting(true)
    void action(async () => { try { setResolved(await exportToResolve(csrf, projectId, runId)) } finally { setExporting(false) } }, t('已匯出', 'Exported'))
  }

  function returnTo(version: FilmVersion) {
    if (!data) return
    setReturning(null)
    void action(() => restoreProduction(csrf, projectId, runId, data.revision.revision_id, version.revision_id), t('已回到那一版', 'Back to that version')).then((ok) => { if (ok) setCompare(null) })
  }
  // ⌘Z (Ctrl+Z) steps back through the versions, ⇧⌘Z (Ctrl+Shift+Z or Ctrl+Y) forward again; any other change starts a new trail.
  const trail = useRef<{ undone: string[]; landed: string | null }>({ undone: [], landed: null })
  useEffect(() => {
    if (!visible || !data) return
    function key(event: KeyboardEvent) {
      // Ctrl+Y is how Windows says redo; it does what ⇧⌘Z does.
      const redo = event.ctrlKey && !event.metaKey && event.key.toLowerCase() === 'y'
      if (!(event.metaKey || event.ctrlKey) || (event.key.toLowerCase() !== 'z' && !redo) || locked || !data) return
      const target = event.target as HTMLElement | null
      if (target && (target.closest('input, textarea, select, [contenteditable="true"]'))) return
      const current = data.revision.revision_id
      if (trail.current.landed !== current) trail.current = { undone: [], landed: null }
      event.preventDefault()
      // What is on screen is an earlier version; the film there is now is not changed behind it.
      if (compare) return
      if (event.shiftKey || redo) {
        const next = trail.current.undone.pop()
        const version = next ? data.history.find((v) => v.revision_id === next) : undefined
        if (!version) return
        trail.current.landed = version.revision_id
        usedFeature('undo')
        void action(() => restoreProduction(csrf, projectId, runId, current, version.revision_id))
        return
      }
      const seen = new Set([current, ...trail.current.undone])
      const version = data.history.find((v) => !seen.has(v.revision_id))
      if (!version) return
      trail.current.undone.push(current); trail.current.landed = version.revision_id
      usedFeature('undo')
      void action(() => restoreProduction(csrf, projectId, runId, current, version.revision_id))
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  /** What a version actually changed, in a line: the AI's own summary, else the list of edits. */
  function changedText(version: FilmVersion): string | null {
    if (version.kind === 'manual' || version.kind === 'restore') return null
    return version.report?.summary?.trim() || version.changes?.trim() || null
  }
  /** What a version took of its AI's plan: 3%, with the window it is of in the tip. */
  function shareOf(version: FilmVersion, index: number): Share | null {
    const read = Object.values(version.spent?.used ?? {}).some((one) => one !== null)
    // Films of an earlier Clipen: only the browser may know.
    const kept = read || version.spent?.waits ? null : roundSpent(runId, data?.history.slice(index + 1).find((one) => isByAI(one))?.created_at, version.created_at)
    return kept !== null ? { text: `${Math.round(kept)}%`, tip: t('額度', 'Usage') } : spentShare(version.spent)
  }
  // What a round took is all in the plan's figures only a while after it ended.
  const waits = data?.ai_spent?.some((one) => one.waits) ?? false
  useEffect(() => {
    if (!waits) return
    const timer = window.setInterval(() => { getProductionWorkbench(projectId, runId).then(({ history, ai_spent }) => setData((now) => now && now.history[0]?.revision_id === history[0]?.revision_id ? { ...now, history, ai_spent } : now), () => { /* Asked again. */ }) }, 15_000)
    return () => window.clearInterval(timer)
  }, [waits, projectId, runId])
  const watched = useEarlierFilm(csrf, projectId, runId, compare)
  const past = watched && compare ? { film: watched, bar: <div className="rv-compare-bar"><span>{t('舊版本', 'Earlier version')} <strong>{when(compare.created_at)}</strong></span>
      <button type="button" className="button secondary" disabled={locked} onClick={() => setReturning(compare)}>{t('回到這一版', 'Restore this version')}</button>
      <button type="button" className="button ghost" onClick={() => setCompare(null)}>{t('回到現在', 'Back to now')}</button></div> } : null

  // While it is on screen the review fills the window: the film takes what the notes and timeline leave.
  useEffect(() => {
    document.documentElement.classList.toggle('is-reviewing', visible)
    return () => document.documentElement.classList.remove('is-reviewing')
  }, [visible])
  const bar = <header className="rv-bar">
      <div className="rv-tools">
        {delivery && <Menu className="rv-delivery" alert label={t(`${Math.max(1, delivery.issues.length)} 項未通過`, `${Math.max(1, delivery.issues.length)} ${plural(Math.max(1, delivery.issues.length), 'check', 'checks')} failed`)}>{(close) => <div className="rv-delivery-panel" role="group" aria-label={delivery.title}>
          <strong>{delivery.title}</strong>
          {delivery.issues.length > 0
            ? <ul className="rv-delivery-list">{delivery.issues.map((issue) => <li key={issue.key}>
              {issue.seconds !== null && <button type="button" className="rv-delivery-at" data-tip={t('播放頭跳到這裡', 'Move the playhead here')}
                onClick={() => setSeek({ seconds: issue.seconds!, nonce: -Date.now() })}>{clock(issue.seconds)}</button>}
              <span>{issue.what}</span></li>)}</ul>
            : null}
          {delivery.issues.length > 0 && !delivery.issues.some(aiCanFix)
            ? <p>{t('AI 也修不了，先看看', 'The AI cannot fix this; watch it first')}</p>
            : <button type="button" className="button secondary" disabled={active} onClick={() => { close(); askForFixes(delivery.issues.filter(aiCanFix)) }}>
            <StudioIcon name="sparkle" size={16} />{delivery.issues.filter(aiCanFix).length > 1 ? t('全部交給 AI 修', 'Have the AI fix them all') : t('讓 AI 補上', 'Have the AI fix it')}</button>}
        </div>}</Menu>}
        {delivery && <span className="rv-tool-sep" aria-hidden="true" />}
        <IconButton tone="ghost" className="rv-side-toggle" icon="sidebar" aria-pressed={side} onClick={() => showSide(!side)} badge={!side && notes.length ? notes.length : undefined}
          label={side ? t('收起注記欄', 'Hide the notes') : t(`顯示注記欄${notes.length ? `（${notes.length}）` : ''}`, `Show the notes${notes.length ? ` (${notes.length})` : ''}`)} />
        {hasCustomLayout && <IconButton tone="ghost" className="rv-layout-reset" icon="layout" disabled={!data}
          label={t('重設版面', 'Reset the layout')} onClick={resetLayout} />}
        <span className="rv-tool-sep" aria-hidden="true" />
        {/* A film made whole has no shared looks: each of its words is changed where it stands. */}
        {(data?.component_editing?.looks?.length ?? 0) > 0 && <Menu label={t('外觀', 'Looks')} icon="palette" iconOnly keep disabled={!data}>{() => <ComponentLooks looks={data?.component_editing?.looks ?? []} fonts={data?.component_editing?.font_choices ?? []} disabled={locked || Boolean(compare)}
          onSave={(lookId, change) => action(() => editComponentLook(csrf, projectId, runId, data!.revision.revision_id, { look_id: lookId, ...change }))} />}</Menu>}
        <Menu label={unheard ? t(`配樂，找到 ${unheard} 首`, `Music, ${unheard} found`) : t('配樂', 'Music')} icon="music" iconOnly badge={unheard || undefined} disabled={!data || locked}>{() => <div className="rv-music">
          <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={onMusicChange} disabled={locked} defaultLabel={silent ? t('先不放', 'None for now') : t('不換', 'Keep it')} /></div>}</Menu>
        {skillChoices.length > 0 && <Menu label="Skill" icon="sparkle" iconOnly badge={(editing ?? onFilm).length || undefined} disabled={!data || locked}>{() => <div className="rv-editing-skills">
          <EditingSkills skills={skillChoices} value={editing ?? onFilm} disabled={locked} onChange={setEditing} /></div>}</Menu>}
        {onAddFootage && <IconButton tone="ghost" icon="plus" disabled={locked} label={t('加入素材', 'Add footage')} onClick={onAddFootage} />}
        <span className="rv-tool-sep" aria-hidden="true" />
        <Menu label={t('修改紀錄', 'History')} icon="history" iconOnly disabled={!data}>{(close) => <><Seen of="history" />{(data?.ai_usage || data?.ai_seconds != null) && <p className="rv-usage-total">
            <span className="rv-usage-line">{data.ai_seconds != null && <span data-tip={t('AI 總共花的時間', 'Total AI time')}><strong>{spent(data.ai_seconds)}</strong></span>}
              {data.ai_spent?.map((one) => <AIShare key={`${one.provider}${one.pool ?? ''}`} id={one.provider} took={filmShare(one)}
                also={[data.ai_spent!.some((other) => other !== one && other.provider === one.provider) && one.pool, spent(one.seconds)].filter(Boolean).join(' ')} />)}</span>
            {data.ai_usage && <details className="rv-usage-detail"><summary>{t('詳細資訊', 'Details')}</summary>{usageText(data.ai_usage).detail}<br />{t('% 是方案的額度，同帳號別處用的也算在內', '% of the plan, including what else the account did meanwhile')}{data.skills && <><br />{t(`剪輯 Skill ${data.skills.version}`, `Editing Skills ${data.skills.version}`)}{data.skills.update ? `（${data.skills.update}）` : ''}</>}</details>}</p>}
          <ol className="rv-versions" aria-label={t('修改紀錄，最新的在最上面', 'History, newest first')}>{data?.history.map((version, index) => {
          const now = index === 0 && version.revision_id === revision, same = !now && version.revision_id === revision
          const byAI = isByAI(version), took = byAI ? shareOf(version, index) : null, what = changedText(version) ?? versionTitle(version)
          const asked = versionTitle(version)
          return <li key={`${version.revision_id}-${version.created_at}`} className={now ? 'is-current' : ''}>
            <details>
              <summary data-tip={asked !== what ? asked : undefined}><span className="rv-version-time">{when(version.created_at)}</span><strong>{what}</strong>
                <span className="rv-version-by">{byAI ? <>{version.shares && took ? version.shares.map((one) => <AIShare key={`${one.provider}${one.pool ?? ''}`} id={one.provider} took={filmShare(one)} also={spent(one.seconds)} />) : <AIShare id={version.by ?? runProvider} took={took} />}{took && version.work_seconds != null && ' · '}{version.work_seconds != null && spent(version.work_seconds)}</> : t('手動', 'By hand')}</span></summary>
              <div className="rv-version-more">
                {asked !== what && <span className="rv-version-asked">{asked}</span>}
                <span>{[version.duration_seconds != null && `${t('片長', 'Length')} ${clock(version.duration_seconds)}`, took?.tip].filter(Boolean).join(' · ')}</span>
                {byAI && version.usage && <span>{usageText(version.usage).detail}</span>}
                {version.report && <button type="button" className="rv-text-button" onClick={() => { close(); setReading(version) }}>{t('看 AI 說明', 'AI notes')}</button>}
              </div>
            </details>
            <div className="rv-row rv-version-actions">
              {now || same ? now && compare ? <IconButton tone="ghost" icon="play" label={t('看這一版', 'Watch this version')} onClick={() => { setCompare(null); close() }} />
                : now && <span className="rv-version-same">{t('現在', 'Now')}</span> : <>
                <IconButton tone="ghost" icon="play" label={version.preview_url ? t('看這一版', 'Watch this version') : t('重做這一版來看，要等一下', 'Make this version again to watch it; takes a while')}
                  onClick={() => { usedFeature('history'); setCompare(version); close() }} />
                <IconButton tone="ghost" icon="undo" disabled={locked} label={t('回到這一版', 'Restore this version')} onClick={() => { close(); setReturning(version) }} /></>}
            </div>
          </li>
        })}</ol></>}</Menu>
        <span className="rv-tool-sep" aria-hidden="true" />
        {data && !video && !rendering && <IconButton tone="ghost" icon="refresh" disabled={locked} label={t('更新預覽', 'Update the preview')} onClick={render} />}
        {/* The bare cut can be watched as soon as the AI has set one down; it goes on meanwhile. */}
        {active && !making && !changing && video && <button type="button" className="button secondary" onClick={() => setWatching(!watching)}><StudioIcon name={watching ? 'sparkle' : 'play'} />{watching ? t('跟著 AI', 'Follow the AI') : t('先看', 'Watch so far')}</button>}
        {/* One gold button per screen: Export leads until there is something to hand to the AI. While the AI edits it says when it opens. */}
        <span className="tip-wrap" data-tip={active && !making ? t('剪完才能匯出', 'Export opens when the AI finishes') : undefined}>
          <button type="button" className={`button ${handFirst || active ? 'secondary' : 'primary'}`} disabled={!data || busy || active && !making} onClick={() => setFilmExport(true)}><StudioIcon name="download" />{t('匯出', 'Export')}</button></span>
        <Menu label={exporting ? t('匯出中…', 'Exporting…') : t('更多匯出', 'More exports')} icon="more" iconOnly disabled={!data || exporting}>{(close) => <div className="rv-menu-list">
          {data?.style_skill?.whole && <Seen of="style_export" />}
          {data?.style_skill?.whole && <button type="button" disabled={busy || active} onClick={() => { close(); setFilmStyleOpen(true) }}>{t('匯出剪輯風格', 'Export the editing style')}</button>}
          {data?.style_skill?.ready && <button type="button" disabled={busy || active} onClick={() => { close(); setStyle(data.style_skill?.notes ?? { likes: '', avoid: '' }) }}>{data.style_skill.in_library ? t('更新我的樣板', 'Update my template') : t('存成樣板', 'Save as a template')}</button>}
          {RESOLVE_EXPORT && <button type="button" disabled={busy || active} onClick={() => { close(); exportResolve() }}>DaVinci Resolve</button>}
          {video ? <a href={video.media_url} download={previewFileName(projectName)} onClick={() => { close(); askForStar() }}>{t('下載小檔', 'Download a small file')}</a>
            : <span className="tip-wrap" data-tip={t('先更新預覽', 'Update the preview first')}><button type="button" disabled>{t('下載小檔', 'Download a small file')}</button></span>}
          {filmInfo?.export_url && <a href={filmInfo.export_url} download onClick={close}>{t('下載剪輯資料', 'Download the edit data')}</a>}
          {previous?.preview_url && <a href={previous.preview_url} download onClick={close}>{t('下載上一支影片', 'Download the previous film')}</a>}
          {onRemake && <button type="button" disabled={active} onClick={() => { close(); onRemake() }}>{t('重新製作', 'Make it again')}</button>}
        </div>}</Menu>
      </div>
    </header>

  // AI notes: one line on what this version is, with the changes and the music credits folded underneath.
  const filmInfo = video?.film_info
  const lead = reported?.report?.summary || filmInfo?.summary
  const changeCount = reported?.report ? (reported.report.edits ? reported.report.edits.reduce((count, edit) => count + edit.changes.length, 0) : reported.report.changes.length) + reported.report.notes.length + reported.report.not_done.filter((item) => item.reason && item.reason !== 'left').length + (reported.report.notices?.length ?? 0) : 0
  // The choice stays with the song: a later round that kept the music still shows why it was chosen.
  const playing = new Set(filmInfo?.music.map((item) => item.asset_id))
  const pick = data?.history.map((version) => version.report?.music).find((one) => one && playing.has(one.asset_id))
  const swapMusic = (assetId: string, name: string) => {
    const before = pick?.alternates.find((song) => song.asset_id === musicId)
    onMusicChange(assetId)
    // Written for them unless they are writing something of their own; a second change of mind replaces the first.
    setInstruction(!instruction.trim() || (before && instruction === swapRequest(before.name)) ? swapRequest(name) : `${instruction.trim()}\n${swapRequest(name)}`)
  }
  const viewer = !active && reported?.report?.viewer && viewerRead !== reported.revision_id ? reported : null
  const report = lead || changeCount > 0 || filmInfo?.music?.length ? <section className="rv-report" aria-label={t('AI 說明', 'AI notes')}>
    {reported && <div className="rv-report-head"><span>{when(reported.created_at)}</span></div>}
    {reported?.report?.viewer && !reported.report.open && <p className="rv-report-viewer">{reported.report.viewer}</p>}
    {lead && <p className="rv-report-lead">{reportLead(lead)}</p>}
    {reported?.report && <ReportYours report={reported.report} disabled={busy || Boolean(compare)} onPutBack={(back) => setPutBack({ ...back, nonce: Date.now() })} />}
    {reported?.report && <ReportFirst report={reported.report} />}
    {reported?.report && <ReportMissing report={reported.report} />}
    {reported?.report && changeCount > 0 && <details className="rv-report-more"><summary>{t(`明細 ${changeCount}`, `Details ${changeCount}`)}</summary>
      <ChangeReportView report={reported.report} hideSummary wholeSummary={lead && reportLead(lead) !== lead.trim() ? lead : null} /></details>}
    {!active && <LikeReference projectId={projectId} runId={runId} version={video?.media_url ?? null} />}
    {pick && <MusicPick pick={pick} projectId={projectId} musicId={musicId} disabled={locked} onSwap={swapMusic} />}
    {filmInfo?.music && filmInfo.music.length > 0 && <details className="rv-report-more"><summary>{t('配樂與授權', 'Music & licences')}</summary>
      <MusicCredits music={filmInfo.music} /></details>}
  </section> : undefined

  return <section className="rv" aria-label={t('剪輯', 'Edit')}>
    {visible && toolSlot ? createPortal(bar, toolSlot) : bar}
    {cutShort && !filmExport && <div className="rv-note rv-cut-short" role="status"><span>{cutShort === 2160 ? t('4K 沒匯出完，會接著算', 'The 4K export was not finished; it goes on from there')
      : t('上次沒匯出完', 'The last export was not finished')}</span>
      <button type="button" className="button secondary" onClick={() => { setCutShort(null); setFilmExport(true) }}>{t('再匯出一次', 'Export again')}</button>
      <button type="button" className="button ghost" onClick={() => { setCutShort(null); void cancelFilmExport(csrf, projectId, runId).catch(() => { /* Asked again next time. */ }) }}>{t('不用了', 'Not needed')}</button></div>}
    {viewer?.report?.viewer && <div className="rv-stale rv-viewer" role="status"><span>{viewer.report.open?.length ? t(`還有 ${viewer.report.open.length} 處沒解決`, `${viewer.report.open.length} left unsolved`) : viewer.report.viewer}</span>
      <button type="button" className="button secondary" disabled={locked} onClick={() => { setInstruction([instruction.trim(), askAgain(viewer.report!.open?.length ? viewer.report!.open.join(t('；', '; ')) : viewer.report!.viewer!)].filter(Boolean).join('\n')); markViewerRead(viewer.revision_id) }}>{t('交給 AI', 'Hand to the AI')}</button>
      <button type="button" className="button ghost" onClick={() => markViewerRead(viewer.revision_id)}>{t('先這樣', 'Leave it')}</button></div>}
    {video?.sound === 'failed' && !rendering && <div className="rv-stale" role="status"><span>{t('聲音可能比畫面早，重開 Clipen 會再接一次', 'The sound may come early; restart Clipen to try again')}</span></div>}
    {data && !video && !rendering && !active && failed && <div className="rv-stale" role="status"><span>{t(`這一版的預覽${unmade?.state === 'cancelled' ? '停下來了' : '沒有更新成功'}${playable ? `，現在播的是${earlierVersion ? `${when(earlierVersion.created_at)} ` : '上一版'}的影片` : ''}。${failure}`,
      `The preview of this version ${unmade?.state === 'cancelled' ? 'was stopped' : 'did not update'}${playable ? `; this plays the film from ${earlierVersion ? when(earlierVersion.created_at) : 'the previous version'}` : ''}. ${failure}`)}</span>
      <button type="button" className="button secondary" disabled={locked} onClick={render}>{t('更新預覽', 'Update the preview')}</button></div>}
    {lacks && <div className="rv-stale" role="status"><span>{lacks.said}</span>
      {shut(() => markLacksRead(lacks.key))}</div>}
    {tooEarly && <div className="rv-stale" role="status"><span>{tooEarly}</span>
      {onNewProject && <button type="button" className="button secondary" onClick={onNewProject}>{t('開新作品', 'New project')}</button>}
      {shut(() => setTooEarly(''))}</div>}
    {unread && !data && <Trouble told={unread} />}
    {error && <p className="rv-alert" role="alert">{error}{shut(() => setError(''))}</p>}
    {message && <p className="rv-toast" role="status">{message}{message === GONE() && data?.history[1] && !locked && <button type="button" className="rv-text-button"
      onClick={() => { usedFeature('undo'); void action(() => restoreProduction(csrf, projectId, runId, data.revision.revision_id, data.history[1].revision_id)) }}><Seen of="undo" />{t('復原', 'Undo')}</button>}</p>}
    {starOpen && <StarCard onClose={closeStar} />}
    {data && <Seen of="note" />}
    {data && <ReviewNotes onRequest={putRequest} onDrawAgain={setDrawing} doing={active && !making ? doing : null} aiProvider={runProvider} changing={changing} aiProgress={aiProgress} side={side} layout={layoutPrefs} onLayoutChange={updateOrientationLayout} report={report} held={active && !busy} putBack={putBack} reportCalls={fresh && yoursIn(fresh.report).length ? fresh.revision_id : null} reportUnread={Boolean(fresh)} onReportOpen={() => { if (fresh) markRead(fresh.revision_id) }} composer={<footer className="rv-composer" inert={Boolean(past) && !active}>
      {changing && !making ? <ChangeDesk doing={doing} data={data} />
        : making ? <p className="rv-working">{t('還在算，好了才能套用', 'Still being made; you can apply changes after that')}</p> : active ? <p className="rv-working" data-tip={t('可以先調，AI 剪完再套用', 'Adjust things now and apply them once the AI is done')}><span className="rv-pulse" />{t('AI 剪輯中', 'The AI is editing')}</p>
        : <>
        <div className="ask-box">
          <textarea ref={requestBox} aria-label={t('整支片想怎麼改', 'What the whole film needs')} rows={2} value={instruction} maxLength={MAX_INSTRUCTION} onChange={(e) => setInstruction(e.target.value)}
            placeholder={t('整支片想怎麼改', 'What the whole film needs')} />
          <div className="ask-foot"><ModelButton disabled={active} /><EffortButton disabled={active} /><span className="ask-gap" />
            {/* While the preview updates, its line over the picture says so; the button only waits and says why on hover. */}
            <span className="tip-wrap" data-tip={footageAway ?? waitingDetail ?? (rendering ? t('預覽更新好才能交給 AI', 'Wait for the preview to be updated') : !aiReady ? getAIText(aiState) : usedUp ? t(`額度${usedUp}`, usedUp) : t('交給 AI', 'Hand to the AI'))}>
              <button type="button" className={`button rv-send ${handFirst ? 'primary' : 'secondary'}`} aria-label={handOver} disabled={busy || Boolean(waiting) || rendering || Boolean(footageAway)} onClick={() => setConfirming(true)}>
                <StudioIcon name="up" size={16} /></button></span></div>
        </div>
        {footageAway ? <span className="rv-send-cost" role="status">{footageAway}</span> : aiReady && (usedUp ? <span className="rv-send-cost">{t(`額度${usedUp}`, usedUp)}</span> : roundText && <span className="rv-send-cost">{roundText}</span>)}
      </>}
    </footer>} jumpTo={seek ?? jumpTo} unreviewed={aiReview && aiReview.revision_id === revision ? aiReview.unreviewed_item_ids : []} visible={visible} projectId={projectId} csrf={csrf} runId={runId} data={data} onSay={setMessage} onRefresh={async () => { setData(await getProductionWorkbench(projectId, runId)); onChanged() }} video={playable} disabled={busy || active} past={past}
      loading={job && !active ? <RenderStatus job={job} disabled={busy} onStop={() => void action(() => cancelRender(csrf, projectId, runId), t('預覽停了', 'The preview stopped'))} /> : undefined}
      ai={ai}
      onCover={(frame) => void pickCover(frame)} onChanged={(references) => setData((value) => value ? { ...value, references } : value)} onDirty={setNoteOpen}
      onSaveComponent={(draft) => action(() => editComponent(csrf, projectId, runId, data.revision.revision_id, draft))}
      onSaveCaption={(draft) => action(() => editCaption(csrf, projectId, runId, data.revision.revision_id, draft))}
      onAddCaptions={(lines) => action(() => addCaptions(csrf, projectId, runId, data.revision.revision_id, lines))}
      onSaveJoin={(itemId, draft) => action(() => editJoin(csrf, projectId, runId, data.revision.revision_id, itemId, draft))}
      onSaveSlip={(draft) => {
        const before = data.shots?.[draft.item_id]
        const fps = data.revision.timeline.frame_rate.num / data.revision.timeline.frame_rate.den
        // The captions over the shot now: any the slip takes out stay marked where they were.
        const shot = clips(data.revision.timeline).find((item) => item.item_id === draft.item_id)
        const captions = shot ? captionsIn(data.revision.timeline, shot.start_frame, shot.start_frame + shot.duration_frames) : []
        return action(() => slipShot(csrf, projectId, runId, data.revision.revision_id, draft)).then((done) => {
          if (done && before) rememberSlip({ id: draft.item_id, source_start: before.source_start_seconds + draft.frames / fps, at: new Date().toISOString(), captions })
          return done
        })
      }}
      slipFollowUp={followUp} onRedoSlips={followUp ? () => setRedoing(true) : undefined}
      onRemoveCaption={(elementId) => action(() => removeCaption(csrf, projectId, runId, data.revision.revision_id, elementId), GONE())}
      onRemoveComponent={(elementId) => action(() => removeComponent(csrf, projectId, runId, data.revision.revision_id, elementId), GONE())} />}
    <SignInWindow open={(confirming || Boolean(drawing)) && !aiReady} onClose={() => { setConfirming(false); setDrawing(null) }} />
    <Dialog open={(confirming || Boolean(drawing)) && aiReady} label={handOver} onClose={() => { setConfirming(false); setDrawing(null) }}>
      <h3 className="ai-named"><AIMark id={provider.id} />{t(`交給 ${provider.name}？`, `Hand to ${provider.name}?`)}</h3>
      {drawing && <p>{redrawText(drawing)}</p>}
      {switching && <p>{t(`原本是 ${providerName(runProvider)} 剪的`, `${providerName(runProvider)} cut this film`)}</p>}
      {longThinking && <p className="rv-note" role="status">{t(`強度${effortName(effort!)}，${longText()}`, `${effortName(effort!)}: ${longText()}`)}</p>}
      <p>{[<AIText key="ai" />, !usedUp && roundText, !usedUp && tight && t(`${windowName(tight)}剩 ${Math.max(0, Math.round(100 - tight.used_percent))}%`, `${windowName(tight)}: ${Math.max(0, Math.round(100 - tight.used_percent))}% left`)].filter(Boolean).map((part, n) => <Fragment key={n}>{n > 0 && ' · '}{part}</Fragment>)}</p>
      {usedUp && <p className="rv-note" role="status">{t(`額度${usedUp}。現在開始會停住，重置後能接著剪。`, `${usedUp}. Started now, it stops until then and can be carried on after that.`)}</p>}
      <PowerNotice csrf={csrf} />
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => { setConfirming(false); setDrawing(null) }}>{t('取消', 'Cancel')}</button>
        <button type="button" className={`button ${usedUp ? 'secondary' : 'primary'}`} disabled={busy} onClick={() => drawing ? send([instruction.trim(), redrawText(drawing)].filter(Boolean).join('\n'), undefined, true) : send()}>{usedUp ? t('還是開始', 'Start anyway') : t('開始修改', 'Start')}</button></div>
    </Dialog>
    <Dialog open={redoing && Boolean(followUp)} label={t('請 AI 重做', 'Have the AI redo it')} onClose={() => setRedoing(false)}>
      <h3>{t('請 AI 重做？', 'Have the AI redo it?')}</h3>
      {followUp && data && <p>{t(`只改${followUp.shots.map((shot) => `鏡頭 ${shot.number}`).join('、')}這段時間的字和圖形`, `Only the words and graphics during ${followUp.shots.map((shot) => `shot ${shot.number}`).join(', ')} change`)}</p>}
      {newNotes.length > 0 && <p className="rv-note">{t(`還有 ${newNotes.length} 筆注記，先交給 AI 或刪掉`, `${newNotes.length} ${plural(newNotes.length, 'note is', 'notes are')} waiting: hand them over or delete them first`)}</p>}
      <p>{[<AIText key="ai" />, redoCost && t(`額度 ${redoCost[0]}–${redoCost[1]}%`, `usage ${redoCost[0]}–${redoCost[1]}%`), quotaWindow && t(`剩 ${Math.max(0, Math.round(100 - quotaWindow.used_percent))}%`, `${Math.max(0, Math.round(100 - quotaWindow.used_percent))}% left`)].filter(Boolean).map((part, n) => <Fragment key={n}>{n > 0 && ' · '}{part}</Fragment>)}</p>
      <PowerNotice csrf={csrf} />
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setRedoing(false)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={busy || active || !followUp || newNotes.length > 0} onClick={() => { if (followUp && data && redoScope) send(redoInstruction(data.revision.timeline, followUp, data.shots), redoScope) }}>{t('開始重做', 'Start')}</button></div>
    </Dialog>
    <Dialog open={Boolean(reading)} label={t('AI 說明', 'AI notes')} onClose={() => setReading(null)}>
      {reading?.report && <><h4>{versionTitle(reading)}<small> · {when(reading.created_at)}</small></h4>
        <ChangeReportView report={reading.report} request={reading.detail} />
        <div className="rv-row"><button type="button" className="button primary" onClick={() => setReading(null)}>{t('關閉', 'Close')}</button></div></>}
    </Dialog>
    <Dialog open={Boolean(returning)} label={t('回到這一版', 'Restore this version')} onClose={() => setReturning(null)}>
      {returning && <>
        <h3>{t(`回到 ${when(returning.created_at)}？`, `Go back to ${when(returning.created_at)}?`)}</h3>
        <p className="rv-return-what">{versionTitle(returning)}</p>
        <p>{t('現在這版會留在修改紀錄', 'This version stays in History')}</p>
        <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setReturning(null)}>{t('取消', 'Cancel')}</button>
          <button type="button" className="button primary" disabled={locked} onClick={() => returnTo(returning)}>{t('回到這一版', 'Restore this version')}</button></div>
      </>}
    </Dialog>
    <Dialog open={filmStyleOpen} label={t('匯出剪輯風格', 'Export the editing style')} onClose={() => setFilmStyleOpen(false)}>
      {filmStyleOpen && <FilmStyle projectId={projectId} runId={runId} csrf={csrf} onClose={() => setFilmStyleOpen(false)} />}
    </Dialog>
    <Dialog open={Boolean(style)} label={t('存成樣板', 'Save as a template')} onClose={() => setStyle(null)}>
      {style && <form className="rv-note-form" onSubmit={(event) => {
        event.preventDefault()
        void action(() => addStyleSkill(csrf, projectId, runId, style), t('已存成樣板', 'Saved as a template')).then((done) => { if (done) setStyle(null) })
      }}>
        <h3>{t('存成樣板', 'Save as a template')}</h3>
        <label>{t('喜歡的參考（可不填）', 'References you like (optional)')}
          <textarea rows={3} maxLength={1000} value={style.likes} onChange={(event) => setStyle({ ...style, likes: event.target.value })}
            placeholder={t('例如：某部片、某個頻道，或一句話形容喜歡的感覺', 'A film, a channel, or a line about the feeling you like')} /></label>
        <label>{t('不想再看到（可不填）', 'Never again (optional)')}
          <textarea rows={3} maxLength={1000} value={style.avoid} onChange={(event) => setStyle({ ...style, avoid: event.target.value })}
            placeholder={t('例如：畫面中間突然跳出的標題', 'For example: a title popping up in the middle of the picture')} /></label>
        <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setStyle(null)}>{t('取消', 'Cancel')}</button>
          <button type="submit" className="button primary" disabled={busy || active}>{t('存成樣板', 'Save the template')}</button></div>
      </form>}
    </Dialog>
    <Dialog open={filmExport} label={t('匯出影片', 'Export the film')} onClose={() => setFilmExport(false)}>
      {data && <FilmExport projectId={projectId} runId={runId} csrf={csrf} revisionId={data.revision.revision_id} sourceFolderName={sourceFolderName} pendingNotesCount={newNotes.length} music={filmInfo?.music} onLacksRead={setLacksRead} onCover={(cover) => setData((value) => value ? { ...value, cover } : value)} onClose={() => setFilmExport(false)} />}
    </Dialog>
    <Dialog open={Boolean(resolved)} label={t('用 DaVinci Resolve 開', 'Open in DaVinci Resolve')} onClose={() => setResolved(null)}>
      {resolved && <>
        <h3>{t('用 DaVinci Resolve 開', 'Open in DaVinci Resolve')}</h3>
        <p className="rv-path">{placeName(resolved.folder, 3)}</p>
        <details className="rv-steps-fold"><summary>{t('匯入步驟', 'Import steps')}</summary>
        <ol className="rv-steps">
          <li>{t('在 Resolve 選「檔案 › 匯入 › 時間線…」，選資料夾裡的 .fcpxml。', 'In Resolve choose File › Import › Timeline… and pick the .fcpxml in the folder.')}</li>
          <li>{t('如果說找不到素材，按「Locate」，選毛片資料夾。', 'If it cannot find the footage, press Locate and choose the footage folder.')}</li>
          {resolved.captions > 0 && <li>{t('再選「檔案 › 匯入 › 字幕…」，選「字幕.srt」，拖到字幕軌。', 'Then choose File › Import › Subtitle…, pick 字幕.srt and drag it onto the subtitle track.')}</li>}
        </ol></details>
        {resolved.notes.length > 0 && <details><summary>{t(`要留意的地方（${resolved.notes.length}）`, `Things to watch (${resolved.notes.length})`)}</summary><ul>{resolved.notes.map((note) => <li key={note}>{note}</li>)}</ul></details>}
        <div className="rv-row rv-dialog-actions"><button type="button" className="button primary" onClick={() => setResolved(null)}>{t('好', 'OK')}</button></div>
      </>}
    </Dialog>
  </section>
}

/** How far the preview has come: a slim line along the top of the picture with the share done, so nothing
 * covers the film and the editing carries on under it. A newer save simply starts it again. */
function RenderStatus({ job, disabled, onStop }: { job: FilmPreview; disabled: boolean; onStop: () => void }) {
  const progress = job.state === 'running' ? Math.max(0, Math.min(1, job.progress)) : 0
  const percent = Math.round(progress * 100)
  const said = job.state === 'queued' ? t('準備更新預覽', 'Getting ready to update the preview') : t(`預覽更新中 ${percent}%`, `Updating the preview ${percent}%`)
  return <div className="rv-render-ring" data-tip={said}>
    <i className="ai-ring" role="progressbar" aria-label={t('預覽更新進度', 'Preview update')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.state === 'running' ? percent : undefined} style={{ '--left': `${Math.max(4, percent)}%` } as CSSProperties} />
    <button type="button" className="rv-icon" disabled={disabled} aria-label={t('停止更新預覽', 'Stop updating the preview')} data-tip={t('停止', 'Stop')} onClick={onStop}><StudioIcon name="stop" size={12} /></button>
  </div>
}

const GONE = () => t('已刪除', 'Removed')
/** The mark of an AI and what it took of its plan; whose it is and which window are in the tip, and read out. */
function AIShare({ id, took, also }: { id: string | null | undefined; took: Share | null; also?: string }) {
  const name = id ? `${id.charAt(0).toUpperCase()}${id.slice(1)}` : 'AI', tip = [[name, also].filter(Boolean).join(' '), took?.tip].filter(Boolean).join(t('：', ': '))
  return <span className="rv-usage-ai" data-tip={tip}><AIMark id={id} size={14} /><span className="sr-only">{tip}</span>{took && <span aria-hidden="true">{took.text}</span>}</span>
}
const isByAI = (version: FilmVersion) => version.kind === 'ai_complete' || version.kind === 'ai_partial'

/** A button that opens a small panel, closed by clicking outside or pressing Escape. */
function Menu({ label, icon, iconOnly, badge, primary, disabled, up, alert, keep, className, children }: { label: string; icon?: StudioIconName; iconOnly?: boolean; badge?: ReactNode; primary?: boolean; disabled?: boolean; up?: boolean; alert?: boolean; keep?: boolean; className?: string; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false)
  // `keep`: what was changed in it and not saved is still there after it closes.
  const [opened, setOpened] = useState(false)
  if (open && !opened) setOpened(true)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', away); document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', escape) }
  }, [open])
  return <div className={`rv-menu${className ? ` ${className}` : ''}`} ref={root}>
    {iconOnly && icon
      ? <button type="button" className={`button ${primary ? 'primary' : 'ghost'} icon-btn`} aria-expanded={open} aria-label={label} data-tip={open ? undefined : label} disabled={disabled} onClick={() => setOpen(!open)}>
        <StudioIcon name={icon} size={16} />{badge !== undefined && badge !== null && badge !== false && <span className="icon-btn-badge" aria-hidden="true">{badge}</span>}</button>
      : <button type="button" className={`button ${primary ? 'primary' : 'secondary'}`} aria-expanded={open} disabled={disabled} onClick={() => setOpen(!open)}>{alert && <span className="rv-alert-dot" aria-hidden="true" />}{icon && <StudioIcon name={icon} size={16} />}{label}<span className="rv-caret" aria-hidden="true" /></button>}
    {(open || (keep && opened)) && <div className={`rv-menu-panel${up ? ' is-up' : ''}`} style={open ? undefined : { display: 'none' }}>{children(() => setOpen(false))}</div>}
  </div>
}

/** A modal dialog that keeps focus inside and closes on Escape or a click outside it. */
function Dialog({ open, label, onClose, children }: { open: boolean; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  return <dialog ref={ref} className="rv-dialog" aria-label={label} onClose={onClose} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <div className="rv-dialog-body">{open && children}</div>
  </dialog>
}

/** While the AI changes the film: which shots it has changed so far, and what it says to the person itself. */
function ChangeDesk({ doing, data }: { doing: Doing | null; data: ProductionWorkbenchState }) {
  const shots = clips(data.revision.timeline).map((shot) => shot.item_id)
  const changed = new Set(doing ? spotsOf(doing.calls, shots, data.in_the_picture ?? []).changed : [])
  const numbers = shots.flatMap((id, n) => changed.has(id) ? [n + 1] : [])
  const said = doing?.ai?.said
  if (!numbers.length && !said) return null
  return <p className="rv-at-desk" data-tip={said || undefined}>
    {numbers.length > 0 && <b>{t(`改了第 ${numbers.slice(0, 6).join('、')} 顆${numbers.length > 6 ? `等 ${numbers.length} 顆` : ''}`, `Changed ${numbers.length === 1 ? 'shot' : 'shots'} ${numbers.slice(0, 6).join(', ')}${numbers.length > 6 ? ` and ${numbers.length - 6} more` : ''}`)}</b>}
    {said && <span>{said}</span>}
  </p>
}
