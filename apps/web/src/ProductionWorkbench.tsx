import { plural, t, useLocale } from './i18n'
import { PowerNotice } from './PowerNotice'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ReactNode } from 'react'
import { addStyleSkill, exportToResolve, getProductionWorkbench, refineProduction, renderProduction, restoreProduction, editCaption, editComponent, editComponentLook, removeComponent, slipShot } from './api'
import type { EditAgentRun, EditingTechnique, RevisionScope, FilmPreview, FilmVersion, ProductionSkill, ProductionWorkbenchState, ResolveExport } from './api'
import { EditingSkills, editingChoices, isEditingSkill } from './EditingSkills'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { useAiLive } from './aiLive'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { ReviewNotes } from './ReviewNotes'
import { MusicCredits } from './MusicCredits'
import { ComponentLooks } from './ComponentLooks'
import { ChangeReportView } from './ChangeReportView'
import { FilmExport } from './FilmExport'
import { previewFileName } from './filmNames'
import { StudioIcon } from './StudioIcon'
import { IconButton } from './Tip'
import { StarCard } from './StarAsk'
import { useStarAsk } from './star'
import { askToNotify, doneTitles, notifyDone } from './notice'
import type { StudioIconName } from './StudioIcon'
import { clips, clock, composePrompt, handoffText, spent, usageText, versionTitle, when } from './reviewModel'
import { hasCustomOrientationLayout, orientationFor, readReviewLayout, resetOrientationLayout, writeReviewLayout } from './reviewLayout'
import type { OrientationLayout, StoredReviewLayout } from './reviewLayout'
import { overallInstruction } from './reviewDraft'
import { captionsIn, redoInstruction, slipFollowUp, waitingSlips } from './slipFollowUp'
import type { SlippedShot } from './slipFollowUp'
import { aiCanFix, deliveryFixRequest } from './productionMessages'
import type { DeliveryIssue } from './productionMessages'
import { providerName, useProvider } from './providerContext'
import { mainWindow, markRunStart, rememberRound, roundSpent, runSpent, useQuota } from './useQuota'
import { rememberRevision, revisionEstimate, scopedEstimate } from './productionEstimate'
import type { ProductionProgress } from './productionStages'
import { fileBrowser, redoKey } from './system'

type Props = { visible: boolean; projectName: string; sourceFolderName?: string | null; toolSlot?: Element | null; onAddFootage?: () => void; runProvider?: string; runState?: EditAgentRun['state']; runCompletedAt?: string | null; providerAttemptId?: string | null; projectId: string; csrf: string; runId: string; revisionId: string; active: boolean; onChanged: () => void; musicId: string; previews: Array<FilmPreview | null | undefined>; onMusicChange: (id: string) => void
  aiReview?: { revision_id: string; total: number; unreviewed_item_ids: string[] } | null
  /** A request to start from when the box is empty, such as what the delivery checks need. */
  suggestion?: string | null
  /** A draft the delivery checks held back: a small status in the bar that opens to each check it failed, where
   *  in the film it is, and a way to hand just those fixes to the AI. */
  delivery?: { title: string; issues: DeliveryIssue[] } | null
  /** Start the film again from Settings; offered in the bar's more menu while the checks hold the draft back. */
  onRemake?: () => void
  /** Jump to a specific second when arriving from the transcript list. */
  jumpTo?: { seconds: number; nonce: number; versionId?: string } | null
  /** The editing Skills on this film, and every Skill the person has, to add or take one off with a revision. */
  editingSkills?: Array<{ skill_id: string; name: string }>; skills?: ProductionSkill[]; techniques?: EditingTechnique[]
  /** The film an earlier production finished, kept downloadable after a new one starts. */
  previous?: { preview_url?: string | null; export_url?: string | null } | null
  /** While the AI edits: its latest moves and the step it is on. */
  aiProgress?: ProductionProgress | null }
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

/** Review the film: watch, note, reword graphics, and hand the notes to the AI. Everything else waits in menus. */
export function ProductionWorkbench({ visible, projectName, sourceFolderName = null, toolSlot, onAddFootage, projectId, csrf, runId, revisionId, active, onChanged, musicId, onMusicChange, previews, runProvider, runState, runCompletedAt = null, providerAttemptId = null, aiReview = null, suggestion = null, delivery = null, onRemake, jumpTo = null, editingSkills = [], skills = [], techniques = [], previous = null, aiProgress = null }: Props) {
  const provider = useProvider()
  // A revision may hand the draft to the AI Clipen was started with.
  const switching = Boolean(runProvider && provider.id && runProvider !== provider.id)
  const [data, setData] = useState<ProductionWorkbenchState | null>(null)
  const [busy, setBusy] = useState(false)
  // While the AI edits, the page follows its saved steps as if it were driving it.
  const ai = useAiLive(projectId, runId, active && visible)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [instruction, setInstruction] = usePromptDraft(projectId, 'refinement', '', `${runId}:${revisionId}`)
  // Editing Skills to put on or take off with the next revision; null keeps the film's as they are.
  const [editing, setEditing] = useState<string[] | null>(null)
  const onFilm = editingSkills.map((each) => each.skill_id)
  const skillChoices = editingChoices(skills.filter(isEditingSkill), techniques, editingSkills)
  const skillsChanged = editing !== null && editing.join('|') !== onFilm.join('|')
  // Fill an empty box once per suggestion; a cleared box stays cleared.
  // A time picked in the delivery list moves the playhead; a newer jump from elsewhere takes over again.
  const [seek, setSeek] = useState<{ seconds: number; nonce: number } | null>(null)
  const [jumpSeen, setJumpSeen] = useState(jumpTo)
  if (jumpTo !== jumpSeen) { setJumpSeen(jumpTo); setSeek(null) }
  const requestBox = useRef<HTMLTextAreaElement>(null)
  // The fixes the checks need go into the request box, after anything already written there, ready to send with
  // the usual estimate; nothing is sent until the person hands it to the AI.
  function askForFixes(issues: DeliveryIssue[]) {
    const request = deliveryFixRequest(issues) ?? t('請先處理沒通過交付檢查的地方，其他部分保留。', 'First fix what failed the delivery checks. Keep everything else.')
    const current = instruction.trim()
    setInstruction(!current ? request : current.includes(request) ? instruction : `${current}\n${request}`)
    window.requestAnimationFrame(() => {
      const box = requestBox.current
      if (!box) return
      box.focus()
      box.setSelectionRange(box.value.length, box.value.length)
    })
  }
  const offered = useRef<string | null>(null)
  useEffect(() => {
    if (suggestion && suggestion !== offered.current && !instruction.trim()) setInstruction(suggestion)
    offered.current = suggestion
  }, [suggestion]) // eslint-disable-line react-hooks/exhaustive-deps
  // When a revision round fails before changing the draft, put the person's own prompt back once so it is not lost.
  const restoredRound = useRef<string | null>(null)
  useEffect(() => {
    const failed = runState === 'failed' || runState === 'interrupted'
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
  const [filmExport, setFilmExport] = useState(false)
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
    setMessage(t('已回到預設版面。', 'Restored the default layout.'))
  }
  // The AI's report on its latest change shows until it has been read, once per version.
  const readKey = `clipen:report-read:${projectId}:${runId}`
  const [read, setRead] = useState<string | null>(() => { try { return localStorage.getItem(readKey) } catch { return null } })
  function markRead(id: string) { setRead(id); try { localStorage.setItem(readKey, id) } catch { /* Shown again next time; harmless. */ } }
  const latestRenderedId = previews.find((preview) => preview?.state === 'succeeded')?.render_id ?? null
  useEffect(() => {
    setResolved(null); setCompare(null)
  }, [projectId, runId, revisionId])
  // Reload workbench data when the run finishes, records usage, or finishes rendering — not only when revisionId changes,
  // because the AI saves its last revision before finishing and writing its change report and history entry.
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    void getProductionWorkbench(projectId, runId).then((next) => { if (!disposed) setData(next) }).catch((e) => { if (!disposed) setError(String(e)) })
    return () => { disposed = true }
  }, [projectId, runId, revisionId, active, runState, runCompletedAt, providerAttemptId, latestRenderedId, lang])
  useEffect(() => { if (!message) return; const timer = window.setTimeout(() => setMessage(''), 4000); return () => window.clearTimeout(timer) }, [message])
  // Note times are positions in the current version, so review only a film rendered from it.
  const revision = data?.revision.revision_id
  const video = previews.find((preview) => preview?.state === 'succeeded' && preview.revision_id === revision) ?? null
  const job = previews.find((preview) => preview && preview.revision_id === revision && ['queued', 'running'].includes(preview.state)) ?? null
  const rendering = Boolean(job)
  const wasRendering = useRef(rendering)
  useEffect(() => {
    // While the AI works it renders drafts to check them; only its own finish is news, and ProductionSection tells that.
    if (wasRendering.current && !rendering && video && !active) notifyDone(doneTitles.rendered(), t('回到 Clipen 看新的版本。', 'Come back to watch the new version.'))
    wasRendering.current = rendering
  }, [rendering, video, active])
  // A change while a render runs simply replaces that render with one of the newer version.
  const locked = busy || active
  const notes = data?.references?.items ?? []
  // Places handed over in earlier rounds stay with the film as facts; they are not asked for again.
  const newNotes = notes.filter((item) => !item.handed_over)
  // The one gold button on the review screen: handing to the AI once there is a note or a request, Export otherwise.
  const handFirst = newNotes.length > 0 || instruction.trim().length > 0
  const prompt = data ? composePrompt(instruction, newNotes, data.revision.timeline) : ''
  // Slipped shots no AI round has had yet: what plays over them may no longer match their new picture.
  const lastAi = data?.history.find((version) => typeof version.kind === 'string' && version.kind.startsWith('ai_'))?.created_at ?? null
  const waitingShots = data ? waitingSlips(slippedList, data.revision.timeline, data.shots, lastAi) : []
  const followUp = data && waitingShots.length ? slipFollowUp(data.revision.timeline, waitingShots.map((entry) => entry.id), waitingShots.flatMap((entry) => entry.captions ?? [])) : null
  // Why the AI cannot be handed the film yet: shown compactly beside the button so the composer stays one slim row.
  const waiting = noteOpen ? t('先存下或取消注記', 'Finish the open note first')
    : !prompt && !skillsChanged ? t('先記一筆或寫下要求', 'Add a note or request first')
      : null
  const waitingDetail = noteOpen ? t('先記下或取消正在寫的注記。', 'Save or cancel the note you are writing first.')
    : !prompt && !skillsChanged ? t('還沒有要改的地方：先在想改的時間點按「記一筆」，或寫下整支片的總體要求。', 'Nothing to change yet: add a note at the moment you want changed, or write what the whole film needs.')
      : undefined
  const current = data?.history.find((version) => version.revision_id === revision)
  // The AI's notes on the version it finished last stay in the side panel; a dot marks them until opened.
  const reported = current && current === data?.history[0] && current.kind === 'ai_complete' && current.report ? current : null
  const fresh = reported && read !== reported.revision_id ? reported : null
  // A new report opens a folded side panel so it is seen; the folded choice is kept for later.
  const freshId = fresh?.revision_id
  useEffect(() => { if (freshId) setSide(true) }, [freshId])
  const seconds = data ? data.revision.timeline.duration_frames * data.revision.timeline.frame_rate.den / data.revision.timeline.frame_rate.num : 0
  // Until this version is rendered, play the last film when its length matches, so rewording a
  // graphic never leaves the page without something to watch; note times still line up.
  const earlier = video ? null : previews.find((preview) => preview?.state === 'succeeded' && preview.revision_id !== revision) ?? null
  const earlierVersion = data?.history.find((version) => version.revision_id === earlier?.revision_id)
  const playable = video ?? (earlier && earlierVersion?.duration_seconds != null && Math.abs(earlierVersion.duration_seconds - seconds) < .05 ? earlier : null)
  async function action(work: () => Promise<unknown>, success: string): Promise<boolean> {
    if (busy || active || !data) return false
    setBusy(true); setError(''); setMessage('')
    let ok = false
    try { await work(); setMessage(success); ok = true }
    catch (e) { setError(e instanceof Error ? e.message : t('這次操作沒有完成。', 'That did not finish.')) }
    finally {
      try { setData(await getProductionWorkbench(projectId, runId)) } catch { /* Keep the last visible state. */ }
      onChanged(); setBusy(false)
    }
    return ok
  }
  // What a change round may cost, from the live quota; the panel then counts this round on its own.
  const quota = useQuota()
  const quotaWindow = mainWindow(quota)
  const roundCost = revisionEstimate(provider.id ?? '', quotaWindow)
  const redoScope: RevisionScope | undefined = followUp?.shots.map((shot) => ({ start_frame: shot.start, end_frame: shot.end }))
  const redoCost = roundCost && data && redoScope
    ? scopedEstimate(roundCost, data.revision.timeline.duration_frames, redoScope.reduce((sum, range) => sum + range.end_frame - range.start_frame, 0)) : null
  const revisingKey = `clipen:revising:${runId}`
  const wasActive = useRef(active)
  useEffect(() => {
    if (wasActive.current && !active) {
      try {
        const since = localStorage.getItem(revisingKey)
        if (since) {
          const used = runSpent(runId, quotaWindow)
          // A round limited to part of the film is not a measure of a whole round; it still counts for this film.
          const scoped = since.startsWith('scoped:')
          const began = scoped ? since.slice(7) : since
          if (used && !used.late && quotaWindow) {
            if (!scoped) rememberRevision({ provider: provider.id ?? '', kind: quotaWindow.kind, percent: used.percent })
            if (began !== '1') rememberRound(runId, began, used.percent)
          }
          localStorage.removeItem(revisingKey)
        }
      } catch { /* The next estimate keeps its start. */ }
    }
    wasActive.current = active
  }, [active]) // eslint-disable-line react-hooks/exhaustive-deps
  /**
   * Hand the film to the AI: with the person's own request, or with `overall` in its place and the round limited to
   * `scope` (the slipped-shot redo), where the music and editing Skills stay as they are.
   */
  function send(overall = instruction, scope?: RevisionScope) {
    if (!data) return
    askToNotify()
    setConsent(true)
    markRunStart(runId, quotaWindow)
    try { localStorage.setItem(revisingKey, `${scope ? 'scoped:' : ''}${new Date().toISOString()}`) } catch { /* Not learned from this time. */ }
    const full = overall === instruction ? prompt : composePrompt(overall, newNotes, data.revision.timeline)
    // The notes travel as structured data too, so a very long list can fall back to the overall request.
    const text = full.length <= MAX_INSTRUCTION ? full : t(`${overall.trim() || '請依審片注記修改目前影片，其他部分保留。'}\n\n（共 ${newNotes.length} 筆審片注記，詳見附帶的注記資料。）`,
      `${overall.trim() || 'Change the current film as the review notes say; keep everything else.'}\n\n(${newNotes.length} review notes; see the attached note data.)`).slice(0, MAX_INSTRUCTION)
    const request = text || t('依選好的剪輯 Skill 修改目前影片，其他部分保留。', 'Change the film with the editing Skills chosen; keep everything else.')
    setConfirming(false); setRedoing(false)
    void action(async () => {
      await (scope ? refineProduction(csrf, projectId, runId, data.revision.revision_id, request, undefined, data.references?.version ?? 0, undefined, scope)
        : refineProduction(csrf, projectId, runId, data.revision.revision_id, request, musicId || undefined, data.references?.version ?? 0, skillsChanged ? editing ?? undefined : undefined))
      if (!scope) setEditing(null)
    }, t('AI 開始修改了。', 'The AI has started on your changes.'))
  }
  // Any version without a preview (a hand edit, going back in History, an AI round that stopped early) gets one
  // on its own, once per version: a failed update waits for the 更新預覽 button rather than failing again and again.
  const failed = previews.some((preview) => preview?.revision_id === revision && ['failed', 'cancelled', 'interrupted'].includes(preview?.state ?? ''))
  const autoUpdated = useRef<string | null>(null)
  useEffect(() => {
    if (!visible || !revision || video || rendering || failed || busy || active || autoUpdated.current === revision) return
    autoUpdated.current = revision
    void renderProduction(csrf, projectId, runId, revision).then(onChanged, () => { /* The 更新預覽 button stays for another try. */ })
  }, [visible, revision, video, rendering, failed, busy, active]) // eslint-disable-line react-hooks/exhaustive-deps
  function render() {
    if (data) void action(() => renderProduction(csrf, projectId, runId, data.revision.revision_id), t('開始更新預覽，好了就能播放。', 'Updating the preview; it plays once it is ready.'))
  }
  function exportResolve() {
    setExporting(true)
    void action(async () => { try { setResolved(await exportToResolve(csrf, projectId, runId)) } finally { setExporting(false) } }, t(`已匯出，${fileBrowser()}打開了匯出的資料夾。`, `Exported. ${fileBrowser()} opened the export folder.`))
  }

  function returnTo(version: FilmVersion) {
    if (!data) return
    setReturning(null)
    void action(() => restoreProduction(csrf, projectId, runId, data.revision.revision_id, version.revision_id), t(`已回到${when(version.created_at)} 的樣子。`, `Back to ${when(version.created_at)}.`)).then((ok) => { if (ok) setCompare(null) })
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
      if (event.shiftKey || redo) {
        const next = trail.current.undone.pop()
        const version = next ? data.history.find((v) => v.revision_id === next) : undefined
        if (!version) { setMessage(t('沒有可以重做的版本。', 'Nothing to redo.')); return }
        trail.current.landed = version.revision_id
        void action(() => restoreProduction(csrf, projectId, runId, current, version.revision_id), t('已重做。', 'Redone.'))
        return
      }
      const seen = new Set([current, ...trail.current.undone])
      const version = data.history.find((v) => !seen.has(v.revision_id))
      if (!version) { setMessage(t('已經是最早的版本了。', 'This is the earliest version.')); return }
      trail.current.undone.push(current); trail.current.landed = version.revision_id
      void action(() => restoreProduction(csrf, projectId, runId, current, version.revision_id), t(`已復原到${when(version.created_at)} 的樣子（${redoKey()} 重做）。`, `Back to ${when(version.created_at)} (${redoKey()} to redo).`))
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  /** What a version actually changed, in a line: the AI's own summary, else the list of edits. */
  function changedText(version: FilmVersion): string | null {
    if (version.kind === 'manual' || version.kind === 'restore') return null
    return version.report?.summary?.trim() || version.changes?.trim() || null
  }
  /** 「花了 X 分鐘，額度約用掉 Y%」; the share only when this Mac watched that round. */
  function costText(version: FilmVersion): string {
    const share = roundSpent(runId, version.created_at)
    const time = version.work_seconds != null ? spent(version.work_seconds) : null
    if (time && share !== null) return `${time} · ${Math.round(share)}%`
    if (time) return time
    return share !== null ? `${Math.round(share)}%` : ''
  }
  const comparing = compare?.preview_url ? <div className="rv-compare">
    <video key={compare.preview_url} controls autoPlay preload="metadata" src={compare.preview_url} aria-label={t(`${when(compare.created_at)} 的影片`, `The film from ${when(compare.created_at)}`)} />
    <div className="rv-compare-bar"><span>{t('正在看', 'Watching the film from ')}<strong>{when(compare.created_at)}</strong>{t(`的影片：${versionTitle(compare)}。現在的影片不受影響。`, `: ${versionTitle(compare)}. The current film is not affected.`)}</span>
      <button type="button" className="button secondary" disabled={locked} onClick={() => setReturning(compare)}>{t('回到這一版', 'Restore this version')}</button>
      <button type="button" className="button ghost" onClick={() => setCompare(null)}>{t('回到現在', 'Back to now')}</button></div>
  </div> : undefined

  // While it is on screen the review fills the window: the film takes what the notes and timeline leave.
  useEffect(() => {
    document.documentElement.classList.toggle('is-reviewing', visible)
    return () => document.documentElement.classList.remove('is-reviewing')
  }, [visible])
  const bar = <header className="rv-bar">
      <div className="rv-title"><h3>{t('審片', 'Review')}</h3>{data && <span>{current ? t(`已儲存 · ${when(current.created_at)}`, `Saved · ${when(current.created_at)}`) : t('目前的影片', 'Current film')} · {clock(seconds)}</span>}</div>
      <div className="rv-tools">
        {delivery && <Menu className="rv-delivery" alert label={t(`${Math.max(1, delivery.issues.length)} 項未通過`, `${Math.max(1, delivery.issues.length)} ${plural(Math.max(1, delivery.issues.length), 'check', 'checks')} failed`)}>{(close) => <div className="rv-delivery-panel" role="group" aria-label={delivery.title}>
          <strong>{delivery.title}</strong>
          {delivery.issues.length > 0
            ? <ul className="rv-delivery-list">{delivery.issues.map((issue) => <li key={issue.key}>
              {issue.seconds !== null && <button type="button" className="rv-delivery-at" data-tip={t('播放頭跳到這裡', 'Move the playhead here')}
                onClick={() => setSeek({ seconds: issue.seconds!, nonce: -Date.now() })}>{clock(issue.seconds)}</button>}
              <span>{issue.what}</span></li>)}</ul>
            : <p>{t('草稿已保留。交給 AI 時說明要怎麼處理沒通過的地方，其他部分會保留。', 'The draft is kept. Tell the AI how to handle what failed when you hand it over; everything else stays.')}</p>}
          {delivery.issues.length > 0 && !delivery.issues.some(aiCanFix)
            ? <p>{t('這一項 AI 再修改也無法通過，所以不提供交給 AI；草稿已保留，可以先看。', 'An AI edit cannot pass this, so it is not offered; the draft is kept to watch.')}</p>
            : <button type="button" className="button secondary" disabled={active} onClick={() => { close(); askForFixes(delivery.issues.filter(aiCanFix)) }}>
            <StudioIcon name="sparkle" size={16} />{delivery.issues.filter(aiCanFix).length > 1 ? t('全部交給 AI 修', 'Have the AI fix them all') : t('讓 AI 補上', 'Have the AI fix it')}</button>}
        </div>}</Menu>}
        {delivery && <span className="rv-tool-sep" aria-hidden="true" />}
        <IconButton className="rv-side-toggle" icon="sidebar" aria-pressed={side} onClick={() => showSide(!side)} badge={!side && notes.length ? notes.length : undefined}
          label={side ? t('收起注記欄', 'Hide the notes') : t(`顯示注記欄${notes.length ? `（${notes.length}）` : ''}`, `Show the notes${notes.length ? ` (${notes.length})` : ''}`)} />
        {hasCustomLayout && <IconButton tone="ghost" className="rv-layout-reset" icon="layout" disabled={!data}
          label={t('重設版面：回到預設的剪輯區域大小', 'Reset layout: restore default panel sizes')} onClick={resetLayout} />}
        <span className="rv-tool-sep" aria-hidden="true" />
        <Menu label={t('外觀：字型和畫面效果的樣式', 'Looks: fonts and graphic styles')} icon="palette" iconOnly disabled={!data}>{() => <ComponentLooks looks={data?.component_editing?.looks ?? []} fonts={data?.component_editing?.font_choices ?? []} disabled={locked}
          onSave={(lookId, change) => action(() => editComponentLook(csrf, projectId, runId, data!.revision.revision_id, { look_id: lookId, ...change }), t('已儲存 · 更新預覽中', 'Saved · updating the preview'))} />}</Menu>
        <Menu label={t('配樂', 'Music')} icon="music" iconOnly disabled={!data || locked}>{() => <div className="rv-music">
          <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={onMusicChange} disabled={locked} defaultLabel={t('沿用目前配樂', 'Keep the current music')} /></div>}</Menu>
        {skillChoices.length > 0 && <Menu label={(editing ?? onFilm).length ? t(`技巧（${(editing ?? onFilm).length}）`, `Skills (${(editing ?? onFilm).length})`) : t('技巧', 'Skills')} icon="sparkle" iconOnly badge={(editing ?? onFilm).length || undefined} disabled={!data || locked}>{() => <div className="rv-editing-skills">
          <EditingSkills skills={skillChoices} value={editing ?? onFilm} disabled={locked} onChange={setEditing} /></div>}</Menu>}
        {onAddFootage && <IconButton icon="plus" disabled={locked} label={t('加入素材：新的影片或聲音，交給 AI 時它會看到', 'Add footage: new video or sound the AI sees when you hand the film over')} onClick={onAddFootage} />}
        <span className="rv-tool-sep" aria-hidden="true" />
        <Menu label={t('修改紀錄', 'History')} icon="history" iconOnly disabled={!data}>{(close) => <>{(data?.ai_usage || data?.ai_seconds != null) && <p className="rv-usage-total">
            {data.ai_seconds != null && <span className="rv-usage-line" data-tip={t('這部片 AI 總共花的時間', 'Total AI time on this film')}>AI <strong>{spent(data.ai_seconds)}</strong></span>}
            {data.ai_usage && <details className="rv-usage-detail"><summary>{t('詳細資訊', 'Details')}</summary>{usageText(data.ai_usage).detail}</details>}</p>}
          <ol className="rv-versions" aria-label={t('修改紀錄，最新的在最上面', 'History, newest first')}>{data?.history.map((version, index) => {
          const now = index === 0 && version.revision_id === revision
          const same = !now && version.revision_id === revision
          return <li key={`${version.revision_id}-${version.created_at}`} className={now ? 'is-current' : ''}>
            <div><span className="rv-version-time">{now && <em>{t('現在', 'Now')}</em>}{when(version.created_at)}{version.duration_seconds != null ? ` · ${clock(version.duration_seconds)}` : ''}</span>
              {/* What changed comes first; what was asked for follows it. */}
              {changedText(version) ? <><strong title={changedText(version)!}>{changedText(version)}</strong><small title={versionTitle(version)}>{versionTitle(version)}</small></>
                : <strong title={versionTitle(version)}>{versionTitle(version)}</strong>}
              {version.report && <button type="button" className="rv-text-button rv-report-open" onClick={() => { close(); setReading(version) }}>{t('看 AI 的修改說明', "Read the AI's report")}</button>}
              <small className="rv-usage" data-tip={(version.kind === 'ai_complete' || version.kind === 'ai_partial') ? t('AI 用時 · 額度', 'AI time · usage') : t('手動修改，沒用 AI 額度', 'Edited by hand; no AI usage')}>{(version.kind === 'ai_complete' || version.kind === 'ai_partial') ? costText(version) : '—'}</small>
              {(version.kind === 'ai_complete' || version.kind === 'ai_partial') && version.usage && <details className="rv-usage-detail"><summary>{t('詳細資訊', 'Details')}</summary>{usageText(version.usage).detail}</details>}</div>
            <div className="rv-row rv-version-actions">
              {now ? (
                compare ? <IconButton tone="ghost" icon="play" label={t('看這一版', 'Watch this version')} onClick={() => { setCompare(null); close() }} />
                  : <span className="rv-version-same">{t('目前版本', 'Current')}</span>
              ) : same ? <span className="rv-version-same">{t('和現在一樣', 'Same as now')}</span> : <>
                <IconButton tone="ghost" icon="play" disabled={!version.preview_url} label={t('看這一版', 'Watch this version')}
                  onClick={() => { setCompare(version); close() }} />
                <IconButton icon="history" disabled={locked} label={t('回到這一版', 'Restore this version')} onClick={() => { close(); setReturning(version) }} /></>}
            </div>
          </li>
        })}</ol></>}</Menu>
        <span className="rv-tool-sep" aria-hidden="true" />
        {data && !video && !rendering && <IconButton tone="secondary" icon="refresh" disabled={locked} label={t('更新預覽', 'Update the preview')} onClick={render} />}
        {/* One gold button per screen: Export leads until there is something to hand to the AI. While the AI edits it says when it opens. */}
        <span className="tip-wrap" data-tip={active ? t('AI 剪完這一輪就能匯出', 'Export opens once the AI finishes this round') : undefined}>
          <button type="button" className={`button ${handFirst || active ? 'secondary' : 'primary'}`} disabled={!data || busy || active} onClick={() => setFilmExport(true)}><StudioIcon name="download" />{active ? t('剪完後可匯出', 'Export when done') : t('匯出影片', 'Export the film')}</button></span>
        <Menu label={exporting ? t('匯出中…', 'Exporting…') : t('其他下載', 'More downloads')} icon="more" iconOnly disabled={!data || exporting}>{(close) => <div className="rv-menu-list">
          {data?.style_skill?.ready && <button type="button" disabled={busy || active} onClick={() => { close(); void action(() => addStyleSkill(csrf, projectId, runId), t('這支片的剪輯風格已加入「我的剪輯樣板」，下一支片就能選用。', "This film's editing style is in My templates; choose it for your next film.")) }}>
            <strong>{data.style_skill.in_library ? t('更新我的剪輯樣板', 'Update My templates') : t('把剪輯風格存成樣板', 'Save the editing style as a template')}</strong>
            <span>{t('節奏、調色、字幕、畫面效果和你的修改要求，跟著每一版更新', 'Pacing, colour, captions, graphics and your requests; kept up to date with each version')}</span></button>}
          {RESOLVE_EXPORT && <button type="button" disabled={busy || active} onClick={() => { close(); exportResolve() }}><strong>DaVinci Resolve</strong><span>{t('自己動手細剪，素材、畫面效果和配樂一起帶過去', 'Fine-cut it yourself; footage, graphics and music come along')}</span></button>}
          {video ? <a href={video.media_url} download={previewFileName(projectName)} onClick={() => { close(); askForStar() }}><strong>{t('下載預覽版（畫質較低）', 'Download the preview (lower quality)')}</strong><span>{t('審片用的小檔，馬上就能下載', 'The small review file; downloads right away')}</span></a>
            : <button type="button" disabled><strong>{t('下載預覽版（畫質較低）', 'Download the preview (lower quality)')}</strong><span>{rendering ? t('預覽更新好就能下載', 'Ready to download once the preview is updated') : t('先按「更新預覽」，好了就能下載', 'Press “Update the preview” first, then download it')}</span></button>}
          {filmInfo?.export_url && <a href={filmInfo.export_url} download onClick={close}><strong>{t('下載剪輯資料', 'Download the edit data')}</strong><span>{t('時間軸、字幕和畫面效果的檔案', 'The timeline, captions and graphics as files')}</span></a>}
          {previous?.preview_url && <a href={previous.preview_url} download onClick={close}><strong>{t('下載上一支影片', 'Download the previous film')}</strong><span>{t('上一次製作完成的版本', 'The film the last production finished')}</span></a>}
          {onRemake && <button type="button" disabled={active} onClick={() => { close(); onRemake() }}><strong>{t('重新製作', 'Make it again')}</strong><span>{t('回到設定，用同一批素材從頭再剪一支', 'Back to Settings to cut the film again from the same footage')}</span></button>}
        </div>}</Menu>
      </div>
    </header>

  // AI notes: one line on what this version is, with the changes and the music credits folded underneath.
  const filmInfo = video?.film_info
  const lead = reported?.report?.summary || filmInfo?.summary
  const changeCount = reported?.report ? reported.report.changes.length + reported.report.notes.length + reported.report.not_done.length + (reported.report.notices?.length ?? 0) : 0
  const report = lead || changeCount > 0 || filmInfo?.music?.length ? <section className="rv-report" aria-label={t('AI 說明', 'AI notes')}>
    {reported && <div className="rv-report-head"><span>{when(reported.created_at)}</span></div>}
    {lead && <p className="rv-report-lead">{lead}</p>}
    {reported?.report && changeCount > 0 && <details className="rv-report-more"><summary>{t(`看修改明細（${changeCount} 項）`, `See the details (${changeCount})`)}</summary>
      <ChangeReportView report={reported.report} hideSummary /></details>}
    {filmInfo?.music && filmInfo.music.length > 0 && <details className="rv-report-more"><summary>{t('配樂與授權', 'Music & licences')}</summary>
      <MusicCredits music={filmInfo.music} /></details>}
  </section> : undefined

  return <section className="rv" aria-label={t('剪輯', 'Edit')}>
    {visible && toolSlot ? createPortal(bar, toolSlot) : bar}
    {data && !video && !rendering && !active && failed && <div className="rv-stale" role="status"><span>{t(`這一版的預覽沒有更新成功${playable ? `，現在播的是${earlierVersion ? `${when(earlierVersion.created_at)} ` : '上一版'}的影片` : ''}。按「更新預覽」再試一次。`,
      `The preview of this version did not update${playable ? `; this plays the film from ${earlierVersion ? when(earlierVersion.created_at) : 'the previous version'}` : ''}. Press “Update the preview” to try again.`)}</span>
      <button type="button" className="button secondary" disabled={locked} onClick={render}>{t('更新預覽', 'Update the preview')}</button></div>}
    {error && <p className="rv-alert" role="alert">{error}<button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setError('')}>×</button></p>}
    {message && <p className="rv-toast" role="status">{message}</p>}
    {starOpen && <StarCard onClose={closeStar} />}
    {data && <ReviewNotes aiProgress={aiProgress} side={side} layout={layoutPrefs} onLayoutChange={updateOrientationLayout} report={report} reportUnread={Boolean(fresh)} onReportOpen={() => { if (fresh) markRead(fresh.revision_id) }} composer={<footer className="rv-composer">
      {active ? <p className="rv-working" data-tip={t('AI 正在剪輯，畫面和時間軸會跟著它動；這段時間不能手動修改，想自己改就按上方的「停止製作」。', 'The AI is editing; the film and timeline follow it. Manual edits wait until it is done; press “Stop production” above to take over.')}><span className="rv-pulse" />{t('AI 剪輯中 · 暫不能手動修改', 'AI is editing · manual edits wait')}</p>
        : <>
        <textarea ref={requestBox} aria-label={t('整支片的總體要求（選填）', 'Overall request for the film (optional)')} rows={1} value={instruction} maxLength={MAX_INSTRUCTION} onChange={(e) => setInstruction(e.target.value)}
          placeholder={t('整支片的總體要求（選填）', 'Overall request for the film (optional)')} />
        <div className="rv-composer-end">
          {waiting && <span className="rv-send-why" title={waitingDetail}>{waiting}</span>}
          {roundCost && <span className="rv-send-cost" data-tip={t('這一輪修改預估用掉的 AI 額度', 'The AI usage this round is expected to take')}>{t(`預估額度 ${roundCost[0]}–${roundCost[1]}%`, `Usage ${roundCost[0]}–${roundCost[1]}%`)}</span>}
          {/* While the preview updates, its line over the picture says so; the button only waits and says why on hover. */}
          <span className="tip-wrap" data-tip={waitingDetail ?? (rendering ? t('預覽更新好就能交給 AI。', 'You can hand it to the AI once the preview is updated.') : undefined)}>
            <button type="button" className={`button ${handFirst ? 'primary' : 'secondary'}`} disabled={busy || Boolean(waiting) || rendering} onClick={() => setConfirming(true)}>
              {newNotes.length ? t(`交給 AI 修改 · ${newNotes.length}`, `Hand to the AI · ${newNotes.length}`) : t('交給 AI 修改', 'Hand to the AI')}</button></span>
        </div>
      </>}
    </footer>} jumpTo={seek ?? jumpTo} unreviewed={aiReview && aiReview.revision_id === revision ? aiReview.unreviewed_item_ids : []} visible={visible} projectId={projectId} csrf={csrf} runId={runId} data={data} video={playable} disabled={busy || active} stage={comparing}
      loading={job && !active ? <RenderStatus job={job} /> : undefined}
      ai={ai}
      onChanged={(references) => setData((value) => value ? { ...value, references } : value)} onDirty={setNoteOpen}
      onSaveComponent={(draft) => action(() => editComponent(csrf, projectId, runId, data.revision.revision_id, draft), t('已儲存 · 更新預覽中', 'Saved · updating the preview'))}
      onSaveCaption={(draft) => action(() => editCaption(csrf, projectId, runId, data.revision.revision_id, draft), t('已儲存 · 更新預覽中', 'Saved · updating the preview'))}
      onSaveSlip={(draft) => {
        const before = data.shots?.[draft.item_id]
        const fps = data.revision.timeline.frame_rate.num / data.revision.timeline.frame_rate.den
        // The captions over the shot now: any the slip takes out stay marked where they were.
        const shot = clips(data.revision.timeline).find((item) => item.item_id === draft.item_id)
        const captions = shot ? captionsIn(data.revision.timeline, shot.start_frame, shot.start_frame + shot.duration_frames) : []
        return action(() => slipShot(csrf, projectId, runId, data.revision.revision_id, draft), t('已儲存 · 更新預覽中', 'Saved · updating the preview')).then((done) => {
          if (done && before) rememberSlip({ id: draft.item_id, source_start: before.source_start_seconds + draft.frames / fps, at: new Date().toISOString(), captions })
          return done
        })
      }}
      slipFollowUp={followUp} onRedoSlips={followUp ? () => setRedoing(true) : undefined}
      onRemoveComponent={(elementId) => action(() => removeComponent(csrf, projectId, runId, data.revision.revision_id, elementId), t('已刪除 · 更新預覽中，可從修改紀錄還原', 'Removed · updating the preview; restore it from History'))} />}
    <Dialog open={confirming} label={t('交給 AI 修改', 'Hand to the AI')} onClose={() => setConfirming(false)}>
      <h3>{t(`交給 ${provider.name} 修改`, `Hand to ${provider.name}`)}</h3>
      <p>{handoffText(notes.length, Boolean(instruction.trim()), provider.name)}</p>
      {switching && <p className="rv-note">{t(`這支片原本由 ${providerName(runProvider)} 製作，這次改由 ${provider.name} 接手。`, `${providerName(runProvider)} made this film; ${provider.name} takes over this time.`)}</p>}
      {roundCost && <p className="rv-note">{t(`預估額度 ${roundCost[0]}–${roundCost[1]}%${quotaWindow ? `（目前剩 ${Math.max(0, Math.round(100 - quotaWindow.used_percent))}%）` : ''}`,
        `Usage ${roundCost[0]}–${roundCost[1]}%${quotaWindow ? ` (${Math.max(0, Math.round(100 - quotaWindow.used_percent))}% left now)` : ''}`)}</p>}
      <PowerNotice csrf={csrf} />
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setConfirming(false)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={busy} onClick={() => send()}>{t('開始修改', 'Start revision')}</button></div>
    </Dialog>
    <Dialog open={redoing && Boolean(followUp)} label={t('請 AI 重做換過片段的地方', 'Ask the AI to redo the slipped shots')} onClose={() => setRedoing(false)}>
      <h3>{t('請 AI 重做換過片段的地方', 'Ask the AI to redo the slipped shots')}</h3>
      {followUp && data && <p>{t(`只改${followUp.shots.map((shot) => `鏡頭 ${shot.number}（${clock(shot.start / (data.revision.timeline.frame_rate.num / data.revision.timeline.frame_rate.den))}）`).join('、')}這段時間裡的字幕、字卡和畫面效果；AI 改到其他地方會被擋下，其他地方保持原樣。現在這版會留在修改紀錄裡。`,
        `Only the captions, title cards and graphics during ${followUp.shots.map((shot) => `shot ${shot.number} (${clock(shot.start / (data.revision.timeline.frame_rate.num / data.revision.timeline.frame_rate.den))})`).join(', ')} change; any change the AI makes elsewhere is refused, so the rest stays. This version stays in History.`)}</p>}
      {newNotes.length > 0 && <p className="rv-note">{t(`還有 ${newNotes.length} 筆注記沒交給 AI。這次只能改換過片段的地方，注記可能落在範圍外，請先把注記交給 AI 或刪掉，再重做這段。`,
        `${newNotes.length} ${plural(newNotes.length, 'note has', 'notes have')} not gone to the AI yet. This round may change only the slipped shots, and the notes may fall outside them: hand the notes to the AI or delete them first, then redo this part.`)}</p>}
      {redoCost && <p className="rv-note">{t(`預估額度 ${redoCost[0]}–${redoCost[1]}%${quotaWindow ? `（目前剩 ${Math.max(0, Math.round(100 - quotaWindow.used_percent))}%）` : ''}`,
        `Usage ${redoCost[0]}–${redoCost[1]}%${quotaWindow ? ` (${Math.max(0, Math.round(100 - quotaWindow.used_percent))}% left now)` : ''}`)}</p>}
      <PowerNotice csrf={csrf} />
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setRedoing(false)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={busy || active || !followUp || newNotes.length > 0} onClick={() => { if (followUp && data && redoScope) send(redoInstruction(data.revision.timeline, followUp, data.shots), redoScope) }}>{t('開始重做', 'Start the redo')}</button></div>
    </Dialog>
    <Dialog open={Boolean(reading)} label={t('AI 的修改說明', "The AI's report")} onClose={() => setReading(null)}>
      {reading?.report && <><h4>{versionTitle(reading)}<small> · {when(reading.created_at)}</small></h4>
        <ChangeReportView report={reading.report} request={reading.detail} />
        <div className="rv-row"><button type="button" className="button primary" onClick={() => setReading(null)}>{t('關閉', 'Close')}</button></div></>}
    </Dialog>
    <Dialog open={Boolean(returning)} label={t('回到較早的樣子', 'Go back to an earlier version')} onClose={() => setReturning(null)}>
      {returning && <>
        <h3>{t(`回到${when(returning.created_at)} 的樣子？`, `Go back to ${when(returning.created_at)}?`)}</h3>
        <p className="rv-return-what">{versionTitle(returning)}</p>
        <p>{t('影片會變回那時候的樣子。現在這版不會消失，會留在修改紀錄裡，隨時可以再回來。', 'The film goes back to how it was then. This version is not lost; it stays in History and you can return to it any time.')}</p>
        <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setReturning(null)}>{t('取消', 'Cancel')}</button>
          <button type="button" className="button primary" disabled={locked} onClick={() => returnTo(returning)}>{t('回到這一版', 'Restore this version')}</button></div>
      </>}
    </Dialog>
    <Dialog open={filmExport} label={t('匯出影片', 'Export the film')} onClose={() => setFilmExport(false)}>
      {data && <FilmExport projectId={projectId} runId={runId} csrf={csrf} revisionId={data.revision.revision_id} sourceFolderName={sourceFolderName} pendingNotesCount={newNotes.length} onClose={() => setFilmExport(false)} />}
    </Dialog>
    <Dialog open={Boolean(resolved)} label={t('到 DaVinci Resolve 繼續剪', 'Continue in DaVinci Resolve')} onClose={() => setResolved(null)}>
      {resolved && <>
        <h3>{t('到 DaVinci Resolve 繼續剪', 'Continue in DaVinci Resolve')}</h3>
        <p className="rv-path">{resolved.folder}</p>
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
function RenderStatus({ job }: { job: FilmPreview }) {
  const progress = job.state === 'running' ? Math.max(0, Math.min(1, job.progress)) : 0
  const percent = Math.round(progress * 100)
  return <div className="rv-render-line">
    <div className="rv-render-bar" role="progressbar" aria-label={t('預覽更新進度', 'Preview update')} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={job.state === 'running' ? percent : undefined}><i style={{ width: `${Math.max(3, progress * 100)}%` }} /></div>
    <span>{job.state === 'queued' ? t('準備更新', 'Getting ready') : t(`更新中 ${percent}%`, `Updating ${percent}%`)}</span>
  </div>
}

/** A button that opens a small panel, closed by clicking outside or pressing Escape. */
function Menu({ label, icon, iconOnly, badge, primary, disabled, up, alert, className, children }: { label: string; icon?: StudioIconName; iconOnly?: boolean; badge?: ReactNode; primary?: boolean; disabled?: boolean; up?: boolean; alert?: boolean; className?: string; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false)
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
      ? <button type="button" className={`button ${primary ? 'primary' : 'secondary'} icon-btn`} aria-expanded={open} aria-label={label} data-tip={open ? undefined : label} disabled={disabled} onClick={() => setOpen(!open)}>
        <StudioIcon name={icon} size={16} />{badge !== undefined && badge !== null && badge !== false && <span className="icon-btn-badge" aria-hidden="true">{badge}</span>}</button>
      : <button type="button" className={`button ${primary ? 'primary' : 'secondary'}`} aria-expanded={open} disabled={disabled} onClick={() => setOpen(!open)}>{alert && <span className="rv-alert-dot" aria-hidden="true" />}{icon && <StudioIcon name={icon} size={16} />}{label}<span className="rv-caret" aria-hidden="true" /></button>}
    {open && <div className={`rv-menu-panel${up ? ' is-up' : ''}`}>{children(() => setOpen(false))}</div>}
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
