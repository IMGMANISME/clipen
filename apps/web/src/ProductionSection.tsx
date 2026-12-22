import { locale, t, useLocale } from './i18n'
import { HelpPopover } from './HelpPopover'
import { PowerNotice } from './PowerNotice'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { ApiError, cancelEditAgent, getEditAgent, getEditingTechniques, getProductionSkills, resumeProduction, setAutoResume, startProduction } from './api'
import type { AspectRatio, EditAgentStatus, EditingTechnique, ProductionSkill } from './api'
import { EditingSkills, editingChoices, isEditingSkill } from './EditingSkills'
import { AspectPicker } from './AspectPicker'
import { shapeAfterTemplateChange } from './templateShape'
import { ProductionStatusPanel } from './ProductionStatusPanel'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { ProductionWorkbench } from './ProductionWorkbench'
import { deliveryIssues, deliveryRequest, productionProblem } from './productionMessages'
import { PromptHistory } from './PromptHistory'
import { SkillPicker } from './SkillPicker'
import { forgetTemplateChoice, storedTemplateChoice } from './templateChoice'
import { briefAfterTemplateChange } from './templateBrief'
import { StudioIcon } from './StudioIcon'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { askToNotify, doneTitles, notifyDone } from './notice'
import { useProvider } from './providerContext'
import { LENGTH_CHOICES, autoLength, lengthText, rangeText } from './filmLength'
import { estimate, minutesText, rememberSpent } from './productionEstimate'
import { mainWindow, markRunStart, rememberRound, runSpent, useQuota } from './useQuota'

/** onShown tells the project bar which view shows and whether a film has been begun, so its tabs stay the same. */
type Props = { projectId: string; projectName: string; requestedView?: { view: 'edit' | 'new'; nonce: number; seekSeconds?: number; seekVersionId?: string }; csrf: string; brief: string; sourceReady: boolean; sourceFolderName?: string | null; usableClips?: number | null; onShown?: (view: 'edit' | 'new', begun: boolean) => void; toolSlot?: Element | null; onAddFootage?: () => void }

const SHAPE_NAMES: Record<AspectRatio, () => string> = {
  '16:9': () => t('橫式', 'landscape'), '9:16': () => t('直式', 'vertical'), '1:1': () => t('方形', 'square'), '4:5': () => t('直式貼文', 'portrait'),
}
const SHAPE_SIZES: Record<AspectRatio, [number, number]> = { '16:9': [16, 9], '9:16': [9, 16], '1:1': [1, 1], '4:5': [4, 5] }

// The last reading of each project's production, so coming back to the edit tab shows it at once
// and refreshes it in place, instead of an empty loading panel each time.
const lastStatus = new Map<string, { locale: string; value: EditAgentStatus }>()
let lastSkills: { locale: string; value: ProductionSkill[] } | null = null
let lastTechniques: { locale: string; value: EditingTechnique[] } | null = null

export function ProductionSection({ projectId, projectName, requestedView, csrf, brief, sourceReady, sourceFolderName = null, usableClips = null, onShown, toolSlot, onAddFootage }: Props) {
  const provider = useProvider()
  const [skills, setSkills] = useState<ProductionSkill[]>(() => lastSkills?.locale === locale ? lastSkills.value : [])
  const [techniques, setTechniques] = useState<EditingTechnique[]>(() => lastTechniques?.locale === locale ? lastTechniques.value : [])
  // Editing techniques for the new film, on top of its template; none leaves them to the AI.
  const [chosenTechniques, setChosenTechniques] = useState<string[]>([])
  const [musicId, setMusicId] = useState('')
  const [homeChoice] = useState(() => storedTemplateChoice(projectId))
  const [skillId, setSkillId] = useState(homeChoice?.skillId ?? 'clipen-basic')
  const [visualStyleId, setVisualStyleId] = useState(homeChoice?.visualStyleId ?? 'open')
  const [templateId, setTemplateId] = useState(homeChoice?.templateId ?? '')
  const [fontStyleId, setFontStyleId] = useState(homeChoice?.fontStyleId ?? 'default')
  // Empty leaves the length to the template's default for this shape; a number of seconds is the person's own target.
  const [targetSeconds, setTargetSeconds] = useState('')
  const [customLength, setCustomLength] = useState(false)
  // The film's shape: the template suggests it, the person decides, and it stays for every revision.
  const [aspect, setAspect] = useState<AspectRatio>(homeChoice?.aspectRatio ?? '16:9')
  // A shape the person picks for this film outranks the one each template brings; the home page's start and
  // a reopened film set the shape without it.
  const [shapeByHand, setShapeByHand] = useState(false)
  const techniqueChoices = editingChoices(skills.filter(isEditingSkill), techniques)
  const targetDuration = Math.round(Number(targetSeconds))
  const autoDuration = targetSeconds.trim() === ''
  const durationValid = autoDuration || (Number.isFinite(targetDuration) && targetDuration >= 30 && targetDuration <= 1200)
  const [musicLabel, setMusicLabel] = useState('')
  const quota = useQuota()
  const genericBrief = t('用素材剪出一支有清楚故事的影片：保留最值得看的瞬間與真實的對話，加上字幕、配樂、適合的轉場、片頭與跟著畫面節奏的動態設計。',
    'Cut the footage into a film with a clear story: keep the moments most worth watching and the real conversations, with captions, music, fitting transitions, an opening title and motion design that moves with the picture.')
  const [intent, setIntent] = usePromptDraft(projectId, 'production', brief || genericBrief)
  // The request the template just replaced, so the switch is visible and can be undone.
  const [replaced, setReplaced] = useState<{ previous: string; template: string } | null>(null)
  function followTemplateBrief(nextTemplateId: string, from: ProductionSkill[], announce = true) {
    const templates = from.flatMap((skill) => skill.templates ?? [])
    const next = briefAfterTemplateChange(intent, nextTemplateId, templates, brief || genericBrief, genericBrief)
    if (next === null) return
    if (announce && intent.trim()) setReplaced({ previous: intent, template: templates.find((item) => item.template_id === nextTemplateId)?.name ?? t('不使用樣板', 'No template') })
    setIntent(next)
  }
  const briefDefaults = new Set([genericBrief, ...skills.flatMap((skill) => skill.templates ?? []).map((item) => item.default_brief ?? '').filter(Boolean)])
  // Words the person wrote (or the project's own brief) are theirs: switching templates leaves them alone.
  const typedBrief = Boolean(intent.trim()) && !briefDefaults.has(intent.trim())
  // A template chosen on the home page brings its own request once the templates arrive; reading the
  // field then, not when the request went out, keeps words typed in the meantime. Without one, a request
  // left from another template is brought back in line with the template shown.
  const followHomeTemplate = useEffectEvent((from: ProductionSkill[]) => {
    followTemplateBrief(homeChoice?.templateId ?? templateId, from, false)
  })
  const [status, setStatus] = useState<EditAgentStatus | null>(() => { const seen = lastStatus.get(projectId); return seen?.locale === locale ? seen.value : null })
  // Asked once per AI and remembered; the person can untick it any time.
  const [, setConsent] = useConsent(provider.id)
  const [briefOpen, setBriefOpen] = useState(false)
  const [view, setView] = useState<'edit' | 'new'>(requestedView?.view ?? 'edit')
  // A button elsewhere (the footage page) can open the film or the new-film form.
  // Followed while rendering, so the asked-for view shows on the very first paint.
  const [askedView, setAskedView] = useState(requestedView?.nonce)
  if (requestedView && askedView !== requestedView.nonce) {
    setAskedView(requestedView.nonce)
    setView(requestedView.view)
    if (requestedView.view === 'new') setBriefOpen(true)
  }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(() => status === null)
  const [connectionError, setConnectionError] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const active = Boolean(status?.latest_run && ['queued', 'running'].includes(status.latest_run.state))
  // When the AI finishes while the person is on another tab, tell them.
  const wasActive = useRef(active)
  useEffect(() => {
    if (wasActive.current && !active && status?.latest_run) {
      const done = status.latest_run.state === 'succeeded'
      // What a whole new film used becomes this plan's own measure for the next estimate.
      const used = mainWindow(quota)
      const spent = runSpent(status.latest_run.run_id, used)
      const seconds = status.production?.finished_preview?.film_info?.duration_seconds
      if (done && spent && !spent.late && used && !status.production?.progress?.request) {
        if (seconds) rememberSpent({ provider: provider.id ?? '', kind: used.kind, film_seconds: seconds, percent: spent.percent })
        rememberRound(status.latest_run.run_id, status.latest_run.created_at, spent.percent)
      }
      notifyDone(done ? doneTitles.film() : doneTitles.stopped(), done ? t('回到 Clipen 看看、記下要改的地方。', 'Come back to watch it and note what to change.') : t('回到 Clipen 看看發生了什麼。', 'Come back to see what happened.'))
    }
    wasActive.current = active
  }, [active, status]) // eslint-disable-line react-hooks/exhaustive-deps
  // The server words its status and skills in the page's language; ask again when it changes.
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    void getProductionSkills().then((value) => {
      if (disposed) return
      lastSkills = { locale, value }
      setSkills(value)
      followHomeTemplate(value)
    })
      .catch((caught) => { if (!disposed) setError(String(caught)) })
    // Without the list the film is still made; the techniques just can't be ticked.
    void getEditingTechniques().then((value) => {
      if (disposed) return
      lastTechniques = { locale, value }
      setTechniques(value)
    }).catch(() => undefined)
    return () => { disposed = true }
  }, [projectId, lang])
  useEffect(() => {
    let disposed = false
    let timer: number | undefined
    const poll = async () => {
      let retry = false
      let slow = false
      try {
        const next = await getEditAgent(projectId)
        if (disposed) return
        lastStatus.set(projectId, { locale, value: next })
        setStatus(next); setConnectionError(false)
        setMusicId((value) => value || next.production?.intent.music_choice?.asset_id || '')
        retry = Boolean(next.latest_run && (['queued', 'running'].includes(next.latest_run.state)
          || (next.latest_run.state === 'succeeded' && next.latest_run.provider_attempt_id === null)))
          || Boolean(next.production?.local_jobs.some((job) => job.state === 'running'))
          || Boolean(next.production?.preview && ['queued', 'running'].includes(next.production.preview.state))
        // A draft that carries on by itself once usage is back: look now and then so the page follows it.
        if (!retry && next.auto_resume?.enabled) slow = true
      } catch {
        if (disposed) return
        setConnectionError(true); retry = true
      } finally {
        if (!disposed) {
          setLoading(false)
          if (retry || slow) timer = window.setTimeout(() => void poll(), retry ? 3000 : 15000)
        }
      }
    }
    void poll()
    return () => { disposed = true; window.clearTimeout(timer) }
  }, [projectId, refreshKey, lang])

  async function start() {
    if (busy || loading || connectionError || active || !sourceReady || !intent.trim() || !durationValid) return
    askToNotify()
    setBusy(true); setError(null)
    // Pressing the button is the agreement to spend the plan's usage; it is said on the button itself.
    setConsent(true)
    const before = mainWindow(quota)
    try {
      const started = await startProduction(csrf, projectId, skillId, intent, visualStyleId, fontStyleId, autoDuration ? undefined : targetDuration, musicId || undefined, templateId || undefined, aspect, chosenTechniques)
      markRunStart(started.run_id, before)
      forgetTemplateChoice(projectId)
      setStatus(await getEditAgent(projectId)); setBriefOpen(false); setView('edit')
    } catch (caught) {
      // Clipen answered and said why: show that, and leave the button for another try. Only a request
      // that got no readable answer leaves it unknown whether the run started.
      const answered = caught instanceof ApiError && caught.code !== 'response_invalid'
      if (!answered) setConnectionError(true)
      setError(answered ? caught.message : t('無法確認是否已啟動，正在重新讀取狀態。', 'Could not confirm it started; reading the status again.'))
    } finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function resume() {
    if (!status?.latest_run || busy || active) return
    setBusy(true); setError(null)
    try {
      await resumeProduction(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId)); setBriefOpen(false); setView('edit')
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法接續製作。', 'Could not continue the production.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function autoResume(enabled: boolean) {
    if (!status?.latest_run || busy) return
    setBusy(true); setError(null)
    try {
      const plan = await setAutoResume(csrf, projectId, status.latest_run.run_id, enabled)
      setStatus((current) => current ? { ...current, auto_resume: plan } : current)
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法變更自動繼續。', 'Could not change auto-continue.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function cancel() {
    if (!status?.latest_run || busy) return
    setBusy(true); setError(null)
    try {
      await cancelEditAgent(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId))
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法取消製作。', 'Could not stop the production.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  const production = status?.production
  const run = production ? status?.latest_run : null
  const timeline = production?.draft.timeline
  // A draft the delivery checks held back opens review with the fix already written.
  const blockedRequest = run?.state === 'failed' && run.error_code === 'delivery_blocked' && production ? deliveryRequest(production.validation, production.draft.timeline.frame_rate) : null
  // On the edit page a draft the checks held back is a small status in the review bar, not a banner over the
  // film: what failed and the way to make it again open from it, and the request above still fills the box.
  const blockedDraft = run?.state === 'failed' && run.error_code === 'delivery_blocked' && Boolean(timeline && timeline.duration_frames > 0)
  const remake = () => {
    setBriefOpen(true); setView('new')
    window.requestAnimationFrame(() => document.getElementById('production-intent')?.focus())
  }
  const delivery = blockedDraft && production ? {
    title: productionProblem('delivery_blocked').title,
    issues: deliveryIssues(production.validation, production.draft.timeline.frame_rate),
  } : null
  // The film page and the review page before its first cut share one frame, so the status bar stays put between them.
  const pendingReview = Boolean(production) && view === 'edit' && (!run || !timeline || timeline.duration_frames <= 0)
  const begun = Boolean(production)
  useEffect(() => { if (!loading) onShown?.(begun ? view : 'new', begun) }, [view, begun, loading]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    document.documentElement.classList.toggle('is-pending-review', pendingReview)
    return () => document.documentElement.classList.remove('is-pending-review')
  }, [pendingReview])

  function reuseSettings(keepTyped = false) {
    if (!production) return
    const style = production.skill.selected_visual_style_id ?? 'open'
    // A film made from a gallery template records the template's own Skill; pick the gallery card for it, so the
    // name shown and the ticked card always agree.
    const gallery = skills.find((s) => s.templates?.length)
    const card = gallery?.templates?.find((item) => item.skill?.skill_id === production.skill.skill_id)
      ?? gallery?.templates?.find((item) => item.visual_style_id === style)
    const owner = card ? gallery : skills.find((s) => s.skill_id === production.skill.skill_id) ?? skills.find((s) => s.visual_styles?.some((v) => v.visual_style_id === style))
    if (!owner) { setError(t('目前影片的樣板已無法用於新製作，請選擇其他樣板。', "This film's template cannot be used for a new film. Choose another.")); return }
    setSkillId(owner.skill_id); setVisualStyleId(style)
    setTemplateId(card?.template_id ?? '')
    setFontStyleId(production.skill.selected_font_style_id ?? 'default')
    setTargetSeconds(production.intent.target_duration_seconds ? String(production.intent.target_duration_seconds) : '')
    setCustomLength(Boolean(production.intent.target_duration_seconds && !LENGTH_CHOICES.includes(production.intent.target_duration_seconds)))
    setAspect(production.intent.aspect_ratio ?? '16:9')
    // Opening the form keeps words already typed there; the button brings the film's own request back too.
    if (keepTyped && typedBrief && intent.trim() !== production.intent.brief.trim()) { setReplaced(null) }
    else setIntent(production.intent.brief)
    setMusicId(production.intent.music_choice?.asset_id ?? '')
  }
  // The new-film form starts from the film already made: its template, shape, length, music and request.
  // Done once while rendering, as soon as the templates and the film have loaded.
  const [settled, setSettled] = useState(false)
  if (!settled && skills.length && !loading) {
    setSettled(true)
    if (production && !homeChoice) reuseSettings(true)
  }

  // What the start step says before anything is spent: the template, the length it will aim for and a rough cost.
  const gallery = skills.find((skill) => skill.templates?.length)
  const chosenTemplate = templateId
    ? gallery?.templates?.find((item) => item.template_id === templateId)
    : gallery?.templates?.find((item) => item.skill?.skill_id === skillId)
  const basicSkill = skills.find((skill) => skill.kind === 'genre')
  const templateName = chosenTemplate?.name ?? (basicSkill && skillId === basicSkill.skill_id ? t('不使用樣板', 'No template') : skills.find((skill) => skill.skill_id === skillId)?.name ?? '')
  // A template suggests a shape only through the shapes its own Skill is made for: food reviews list every shape,
  // so 9:16 gets no hint; a template made for 16:9 alone suggests 16:9 when another shape is chosen.
  // A template whose Skill lists no shapes speaks only through a default that differs from the usual 16:9 (a vertical reel).
  const declared = Object.keys(chosenTemplate?.skill?.duration_seconds ?? {}) as AspectRatio[]
  const madeFor: AspectRatio[] = declared.length ? declared : chosenTemplate?.aspect_ratio && chosenTemplate.aspect_ratio !== '16:9' ? [chosenTemplate.aspect_ratio] : []
  const suggestedAspect = madeFor.length && !madeFor.includes(aspect)
    ? (chosenTemplate?.aspect_ratio && madeFor.includes(chosenTemplate.aspect_ratio) ? chosenTemplate.aspect_ratio : madeFor[0]) : undefined
  const autoRange = autoLength(skills, skillId, templateId, aspect)
  const quotaWindow = mainWindow(quota)
  const windowName = quotaWindow?.kind === 'weekly' ? t('每週額度', 'weekly limit') : t('5 小時額度', '5-hour limit')
  const lengthRange: [number, number] | null = autoDuration ? autoRange : durationValid ? [targetDuration * 0.9, targetDuration * 1.1] : null
  const plan = lengthRange ? estimate(lengthRange, provider.id ?? '', quotaWindow) : null
  // While a new film is made (not a revision, whose size depends on the request), about how long it takes.
  const madeTarget = production?.intent.target_duration_seconds
  const madeLength: [number, number] | null = !production || production.progress?.request ? null
    : madeTarget ? [madeTarget * 0.9, madeTarget * 1.1] : autoLength(skills, production.skill.skill_id, '', production.intent.aspect_ratio ?? '16:9')
  const madePlan = madeLength ? estimate(madeLength, provider.id ?? '', quotaWindow) : null
  const expectedMinutes = madePlan?.minutes ?? null

  // Every player and every empty frame here takes the shape chosen for this film, from its first moment.
  const chosenShape = production?.intent.aspect_ratio ? SHAPE_SIZES[production.intent.aspect_ratio] : undefined
  const canvas = timeline?.canvas && timeline.canvas.width > 0 && timeline.canvas.height > 0 ? timeline.canvas
    : chosenShape ? { width: chosenShape[0], height: chosenShape[1] } : undefined
  const shape = canvas ? { ['--film-aspect']: `${canvas.width} / ${canvas.height}`, ['--film-ratio']: canvas.width / canvas.height } as CSSProperties : undefined
  // Upright and square films are limited by screen height, so review puts them beside the timeline, not above it.
  const upright = canvas ? canvas.width <= canvas.height : false
  return <section className="production-workspace" style={shape} data-upright={upright || undefined} aria-labelledby="production-heading" onPlayCapture={(event) => {
    event.currentTarget.querySelectorAll('video').forEach((video) => { if (video !== event.target) video.pause() })
  }}>
    <h2 id="production-heading" className="sr-only">{t('剪輯', 'Edit')}</h2>
    {error && <p className="inline-message error" role="alert">{error}</p>}
    {loading && (
      <div className="skeleton-panel" role="status" aria-label={t('正在讀取製作工作…', 'Loading the production…')}>
        <div className="skeleton-stack">
          <span className="skeleton-bar is-title" />
          <span className="skeleton-bar is-sub" />
        </div>
        <div className="skeleton-frame" />
        <p className="skeleton-caption">{t('正在讀取製作工作…', 'Loading the production…')}</p>
      </div>
    )}
    {connectionError && <div className="production-connection-notice" role="status"><strong>{t('暫時讀不到最新製作狀態', 'Cannot read the latest status right now')}</strong>
      <p>{t('以下保留上次讀取的資料；這不代表 AI 已停止。正在自動重新連線。', 'Showing what was last read; this does not mean the AI stopped. Reconnecting automatically.')}</p>
      <button type="button" className="button secondary" onClick={() => setRefreshKey((value) => value + 1)}>{t('立即重試連線', 'Reconnect now')}</button>
    </div>}
    {/* The bar is for work in progress and for problems. */}
    {status?.production && !(view === 'edit' && delivery) && ((view === 'edit' && (!timeline || timeline.duration_frames <= 0)) || active || ['failed', 'interrupted'].includes(run?.state ?? '')) && <ProductionStatusPanel status={status} busy={busy} csrf={csrf} expectedMinutes={expectedMinutes} expectedPercent={madePlan?.percent ?? null}
      onResume={() => void resume()} onCancel={() => void cancel()} onAutoResume={(enabled) => void autoResume(enabled)}
      onEdit={remake} />}
    {pendingReview && <section className="rv-pending" aria-labelledby="rv-pending-title">
      <div className="rv-pending-message">
        <h3 id="rv-pending-title">{active ? t('等待初剪', 'Waiting for the first cut') : t('還沒有可以審的剪輯', 'Nothing to review yet')}</h3>
        <p>{active
          ? t('片段挑選完成後，可在此觀看 AI 剪輯並隨時接手修改。', 'Once the clips are picked, you can watch the AI edit here and take over at any time.')
          : t('這次製作沒有留下時間線，可以到「設定」重新製作。', 'This production left no timeline; you can start it again in Settings.')}</p>
        {!active && <button type="button" className="button secondary" onClick={() => { setBriefOpen(true); setView('new') }}>{t('到設定', 'Open Settings')}</button>}
      </div>
      {/* Where the timeline will be, so the page already has the shape it is about to take. */}
      <div className="rv-pending-timeline" aria-hidden="true">
        <span className="rv-pending-ruler" />
        {[[0, 18, 34, 22, 26], [6, 30, 20, 30], [14, 44, 28], [0, 92]].map((track, row) => <span className="rv-pending-track" key={row}>
          {track.map((width, index) => index === 0 ? <i key={index} className="is-gap" style={{ flexBasis: `${width}%` }} /> : <i key={index} style={{ flexBasis: `${width}%` }} />)}
        </span>)}
      </div>
    </section>}
    {production && run && timeline && timeline.duration_frames > 0 && <div hidden={view !== 'edit'}><ProductionWorkbench key={run.run_id} projectName={projectName} sourceFolderName={sourceFolderName} visible={view === 'edit'} aiProgress={active ? production.progress ?? null : null} previous={status?.result && status.result.run_id !== status.latest_run?.run_id ? status.result : null} toolSlot={toolSlot} onAddFootage={onAddFootage} runProvider={run.provider} runState={run.state} runCompletedAt={run.completed_at} providerAttemptId={run.provider_attempt_id} projectId={projectId} csrf={csrf} runId={run.run_id} revisionId={production.draft.revision_id} previews={[production.preview, production.draft_preview, production.finished_preview, production.last_successful_preview]} editingSkills={production.skill.editing_skills ?? []} skills={skills} techniques={techniques} aiReview={production.ai_review ?? null} suggestion={blockedRequest} delivery={delivery} onRemake={delivery ? remake : undefined} jumpTo={requestedView?.view === 'edit' && requestedView.seekSeconds !== undefined ? { seconds: requestedView.seekSeconds, nonce: requestedView.nonce, versionId: requestedView.seekVersionId } : null} active={active} onChanged={() => setRefreshKey((value) => value + 1)} musicId={musicId} onMusicChange={setMusicId} /></div>}
    {!loading && <details className="production-editor" hidden={Boolean(production) && view !== 'new'} open={!production || briefOpen}
      onToggle={(event) => setBriefOpen(event.currentTarget.open)}>
      <summary className="sr-only">{production ? active ? t('本次製作需求', 'This production') : t('製作下一支影片', 'Make another film') : t('設定你的影片', 'Set up your film')}</summary>
      <div className="production-brief">
      <h2 className="sr-only">{production ? active ? t('本次製作需求', 'This production') : t('製作下一支影片', 'Make another film') : t('設定你的影片', 'Set up your film')}</h2>
      <div className="setup-desk">
      <aside className="setup-side" aria-label={t('製作確認與選項', 'Launch summary and options')}>
      <div className="setup-launch">
        {production && !active && <button type="button" className="button secondary setup-reuse" disabled={busy} onClick={() => reuseSettings()}>{t('沿用目前影片的設定', "Use this film's settings")}</button>}
        {!sourceReady && <p className="inline-message" role="status">{t('讀不到素材資料夾。回到「素材」確認磁碟有接上，再開始製作。', 'The footage folder cannot be read. Check the drive is connected on the Media page, then start.')}</p>}
        {active && production && <>
        <p className="setup-locked" role="status"><StudioIcon name="lock" size={16} />{t('製作中，設定已鎖定。要改設定，先停止製作，或等這支做完再剪一支。', 'Settings are locked while the AI works. Stop the production to change them, or make another film once this one is done.')}</p>
        <h3 className="setup-launch-title">{t('這次的設定', 'This film')}</h3>
        <dl className="setup-launch-list" aria-label={t('這次的設定', 'This film')}>
          <div><dt>{t('樣板', 'Template')}</dt><dd>{production.skill.name === '不使用樣板' ? t('不使用樣板', 'No template') : production.skill.name}</dd></div>
          <div><dt>{t('比例與片長', 'Shape & length')}</dt><dd>{production.intent.aspect_ratio ?? '16:9'} · {production.intent.target_duration_seconds ? lengthText(production.intent.target_duration_seconds) : t('自動', 'Auto')}</dd></div>
          <div><dt>{t('配樂', 'Music')}</dt><dd>{production.intent.music_choice?.name ?? t('讓 AI 找配樂', 'Let the AI find music')}</dd></div>
          {usableClips !== null && <div><dt>{t('素材', 'Footage')}</dt><dd>{t(`${usableClips.toLocaleString()} 個可用`, `${usableClips.toLocaleString()} usable`)}{sourceFolderName ? ` · ${sourceFolderName}` : ''}</dd></div>}
        </dl>
        </>}
        {!active && <>
        <h3 className="setup-launch-title">{t('準備開始製作', 'Ready to start')}</h3>
        <dl className="setup-launch-list" aria-label={t('這次的設定', 'Your settings')}>
          <div><dt>{t('樣板', 'Template')}</dt><dd>{templateName}</dd></div>
          <div><dt>{t('比例與片長', 'Shape & length')}</dt><dd>{aspect} · {autoDuration ? (autoRange ? t(`自動（約 ${rangeText(autoRange)}）`, `Auto (~${rangeText(autoRange)})`) : t('自動', 'Auto')) : durationValid ? lengthText(targetDuration) : t('還沒填好', 'Not set')}</dd></div>
          {usableClips !== null && <div><dt>{t('素材', 'Footage')}</dt><dd>{t(`${usableClips.toLocaleString()} 個可用`, `${usableClips.toLocaleString()} usable`)}{sourceFolderName ? ` · ${sourceFolderName}` : ''}</dd></div>}
        </dl>
        </>}
        {!active && <details className="setup-fold">
          <summary><span>{t('配樂', 'Music')}</span><small>{musicLabel || t('讓 AI 找配樂', 'Let the AI find music')}</small></summary>
          <div className="setup-fold-body">
            <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={setMusicId} disabled={busy} onInUse={setMusicLabel} />
          </div>
        </details>}
        {!active && techniqueChoices.length > 0 && <details className="setup-fold">
          <summary><span>{t('剪輯技巧', 'Editing Skills')}</span><small>{chosenTechniques.length ? t(`已選 ${chosenTechniques.length} 個`, `${chosenTechniques.length} chosen`) : t('讓 AI 決定', 'Let the AI decide')}</small></summary>
          <div className="setup-fold-body">
            <EditingSkills skills={techniqueChoices} value={chosenTechniques} disabled={busy} onChange={setChosenTechniques} />
          </div>
        </details>}
        {!active && <details className="setup-fold">
          <summary><span>{t('進階選項', 'Advanced')}</span><small>{t('螢幕不休眠等', 'Screen awake, etc.')}</small></summary>
          <div className="setup-fold-body">
            <PowerNotice csrf={csrf} />
          </div>
        </details>}
        {!active && <div className="setup-launch-foot">
          {plan && <dl className="setup-launch-list setup-estimate">
            <div><dt>{t('預計時間', 'Est. time')}</dt><dd>{minutesText(plan.minutes)}</dd></div>
            <div><dt>{t('預計用量', 'Est. usage')}</dt><dd>{plan.percent
              ? t(`${windowName}的 ${plan.percent[0]}–${plan.percent[1]}%`, `${plan.percent[0]}–${plan.percent[1]}% of the ${windowName}`)
              : t(`本機 ${provider.name} 額度`, `Local ${provider.name} quota`)}
              <HelpPopover label={t('預估說明', 'About the estimate')}>
                {quotaWindow && <p>{t(`${windowName}目前剩 ${Math.max(0, Math.round(100 - quotaWindow.used_percent))}%。`, `${Math.max(0, Math.round(100 - quotaWindow.used_percent))}% of the ${windowName} is left.`)}</p>}
                <p>{quotaWindow ? t('依實測推算，方案不同會有差距。', 'Estimated from test runs; plans differ.') : t(`可點右上角「${provider.name}」查看目前額度與模型。`, `Click “${provider.name}” top-right for quota & model.`)}</p>
                {production && <p>{t('會另外做一支新影片，目前這支會保留。', 'Makes a new film; the current one stays.')}</p>}
              </HelpPopover></dd></div>
          </dl>}
          {plan?.percent && quotaWindow && plan.percent[1] > 100 - quotaWindow.used_percent && <p className="production-hint is-error" role="status">{t('剩下的額度可能不夠一次做完；草稿會保留，恢復後可接著做。', 'What is left may not be enough to finish in one go; the draft is kept for when it resets.')}</p>}
          <button className="button primary setup-launch-btn" disabled={busy || loading || connectionError || !sourceReady || !intent.trim() || !durationValid || skills.length === 0} onClick={() => void start()}>{busy ? t('正在啟動…', 'Starting…') : t('開始製作', 'Start production')}</button>
        </div>}
      </div>
      </aside>
      <div className="setup-main">
      <section className="setup-block" aria-labelledby="setup-step-template">
        <h3 className="production-step" id="setup-step-template">{t('剪輯樣板', 'Template')}</h3>
        {active && production ? <p className="setup-readonly">{production.skill.name === '不使用樣板' ? t('不使用樣板', 'No template') : production.skill.name}</p>
          : skills.length > 0 && <SkillPicker skills={skills} skillId={skillId} templateId={templateId} disabled={busy} onChoose={(choice) => {
            setSkillId(choice.skillId); setTemplateId(choice.templateId); setVisualStyleId(choice.visualStyleId); setFontStyleId(choice.fontStyleId)
            setAspect(shapeAfterTemplateChange(aspect, shapeByHand, choice.aspectRatio))
            followTemplateBrief(choice.templateId, skills)
            if (choice.defaultDurationSeconds) { setTargetSeconds(String(choice.defaultDurationSeconds)); setCustomLength(!LENGTH_CHOICES.includes(choice.defaultDurationSeconds)) }
          }} />}
      </section>
      <section className="setup-block" aria-labelledby="setup-step-intent">
        <h3 className="production-step" id="setup-step-intent">{t('想剪成什麼樣子', 'What film you want')}</h3>
        {active && production ? <p className="setup-readonly is-request">{production.intent.brief}</p> : <>
        <textarea id="production-intent" aria-label={t('想剪成什麼樣子？', 'What film do you want?')} placeholder={t('補充節奏或風格（例：日系雜誌、輕鬆快節奏）', 'Add pacing or mood (e.g. calm vlog, snappy highlights)')} value={intent} maxLength={8000} rows={3} disabled={busy} onChange={(event) => { setIntent(event.target.value); setReplaced(null) }} />
        {replaced && <p className="production-brief-note" role="status">{t(`已套用「${replaced.template}」預設需求。`, `Using ${replaced.template}'s default.`)}
          <button type="button" className="link-button" onClick={() => { setIntent(replaced.previous); setReplaced(null) }}>{t('復原', 'Undo')}</button></p>}
        {chosenTemplate?.verified === false && <p className="production-brief-note">{t('這個樣板還在打磨，第一版可能需要多一點注記調整。', 'This template is still being refined; the first cut may need a few more review notes.')}</p>}
        <div className="setup-intent-foot">
          <PromptHistory projectId={projectId} csrf={csrf} kind="production" text={intent} onUse={setIntent} disabled={busy} />
        </div>
        </>}
      </section>
      <section className="setup-block" aria-labelledby="setup-step-shape">
        <h3 className="production-step" id="setup-step-shape">{t('畫面比例與片長', 'Shape & length')}</h3>
        {active && production ? <p className="setup-readonly">{(() => { const ratio = production.intent.aspect_ratio ?? '16:9'; return `${ratio} ${SHAPE_NAMES[ratio]()}` })()} · {production.intent.target_duration_seconds ? lengthText(production.intent.target_duration_seconds) : t('片長依樣板自動', 'Length set by the template')}</p> : <>
        <AspectPicker value={aspect} disabled={busy} projectId={projectId} onChange={(value) => { setShapeByHand(true); setAspect(value) }}>
          {suggestedAspect && suggestedAspect !== aspect && <p className="production-brief-note" role="status">{t(`「${templateName}」預設為 ${suggestedAspect}，用 ${aspect} 也沒問題，AI 會自動重新構圖。`, `${templateName} defaults to ${suggestedAspect}; ${aspect} works too and AI will reframe.`)}
            <button type="button" className="link-button" onClick={() => { setShapeByHand(false); setAspect(suggestedAspect) }}>{t(`改回 ${suggestedAspect}`, `Use ${suggestedAspect}`)}</button></p>}
        </AspectPicker>
        <div className="setup-length-block">
          <span className="setup-sub-label" id="setup-length-label">{t('片長', 'Length')}</span>
          <div className="length-choices" role="radiogroup" aria-labelledby="setup-length-label">
            <button type="button" role="radio" aria-checked={autoDuration && !customLength} disabled={busy} onClick={() => { setTargetSeconds(''); setCustomLength(false) }}>
              {autoRange ? t(`自動（約 ${rangeText(autoRange)}）`, `Auto (~${rangeText(autoRange)})`) : t('自動', 'Auto')}</button>
            {LENGTH_CHOICES.map((seconds) => <button key={seconds} type="button" role="radio" aria-checked={!customLength && targetDuration === seconds && !autoDuration} disabled={busy} onClick={() => { setTargetSeconds(String(seconds)); setCustomLength(false) }}>{lengthText(seconds)}</button>)}
            <button type="button" role="radio" aria-checked={customLength} disabled={busy} onClick={() => { setCustomLength(true); window.requestAnimationFrame(() => document.getElementById('production-duration')?.focus()) }}>{t('自訂', 'Custom')}</button>
          </div>
          {customLength && <div className="setup-length-custom"><label htmlFor="production-duration">{t('片長（秒）', 'Length (seconds)')}</label>
            <input id="production-duration" type="number" min={30} max={1200} step={1} inputMode="numeric"
              value={targetSeconds} placeholder={t('例如 75', 'For example 75')}
              disabled={busy} aria-describedby="production-duration-hint" aria-invalid={!durationValid}
              onChange={(event) => setTargetSeconds(event.target.value)} /></div>}
          {!durationValid && <p id="production-duration-hint" className="production-hint is-error" role="alert">{t('請輸入 30–1200 秒，或選「自動」。', 'Enter 30 to 1200 seconds, or choose Auto.')}</p>}
        </div>
        </>}
      </section>
      </div>
      </div>
    </div></details>}
    {!production && status?.result && status.result.run_id !== status.latest_run?.run_id && <details className="production-output">
      <summary>{t('上一次完成的版本', 'The last finished version')}</summary>
      {status.result.preview_url && <video controls preload="metadata" src={status.result.preview_url} aria-label={t('上一次完成版本', 'The last finished version')} />}
      {status.result.export_url && <a className="button ghost icon-btn" href={status.result.export_url} download data-tip={t('下載可編輯時間軸', 'Download editable timeline')} aria-label={t('下載可編輯時間軸', 'Download editable timeline')}><StudioIcon name="download" size={16} /></a>}
    </details>}
  </section>
}
