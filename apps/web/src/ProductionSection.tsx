import { locale, plural, t, useLocale } from './i18n'
import { AnimatedNumber } from './AnimatedNumber'
import { HelpPopover } from './HelpPopover'
import { PowerNotice } from './PowerNotice'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { cancelEditAgent, getEditAgent, getProductionSkills, resumeProduction, startProduction } from './api'
import type { AspectRatio, EditAgentRun, EditAgentStatus, ProductionSkill } from './api'
import { AspectPicker } from './AspectPicker'
import { ChangeReportView } from './ChangeReportView'
import { ProductionStatusPanel } from './ProductionStatusPanel'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { ProductionWorkbench } from './ProductionWorkbench'
import { deliveryRequest } from './productionMessages'
import { FilmExport } from './FilmExport'
import { previewFileName } from './filmNames'
import { PromptHistory } from './PromptHistory'
import { SkillPicker } from './SkillPicker'
import { forgetTemplateChoice, storedTemplateChoice } from './templateChoice'
import { briefAfterTemplateChange } from './templateBrief'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { askToNotify, doneTitles, notifyDone } from './notice'
import { useProvider } from './providerContext'
import { clock, spent as spentText, usageText, when } from './reviewModel'
import { LENGTH_CHOICES, autoLength, lengthText, rangeText } from './filmLength'
import { estimate, minutesText, rememberSpent } from './productionEstimate'
import { mainWindow, markRunStart, rememberRound, roundSpent, runSpent, useQuota } from './useQuota'

/** viewSlot is where the film, review and new-film views are offered: the project bar when there is one. */
type Props = { projectId: string; projectName: string; requestedView?: { view: 'overview' | 'edit' | 'new'; nonce: number; seekSeconds?: number; seekVersionId?: string }; csrf: string; brief: string; sourceReady: boolean; sourceFolderName?: string | null; usableClips?: number | null; skippedClips?: number; viewSlot?: Element | null; toolSlot?: Element | null; onAddFootage?: () => void }

type MusicCredit = NonNullable<NonNullable<NonNullable<EditAgentStatus['production']>['finished_preview']>['film_info']>['music'][number]

/** Merge repeated clips of the same music/sound track into one credit card listing every used range. */
function groupMusicCredits(items: MusicCredit[]): Array<MusicCredit & { ranges: Array<[number, number]> }> {
  const grouped = new Map<string, MusicCredit & { ranges: Array<[number, number]> }>()
  for (const item of items) {
    const key = [item.role, item.name, item.provenance.creator ?? '', item.provenance.license ?? '', item.provenance.source_url ?? ''].join('|')
    const start = item.source_offset_seconds ?? 0
    const end = start + item.duration_seconds
    const existing = grouped.get(key)
    if (existing) {
      existing.ranges.push([start, end])
      if (existing.source_duration_seconds == null && item.source_duration_seconds != null) {
        existing.source_duration_seconds = item.source_duration_seconds
      }
    } else {
      grouped.set(key, { ...item, ranges: [[start, end]] })
    }
  }
  return [...grouped.values()]
}

/** The latest AI round in people's terms: 「花了 X，額度約用掉 Y%」; tokens stay in the details. */
function runCost(run: EditAgentRun): string | null {
  const from = Date.parse(run.started_at ?? run.created_at), to = run.completed_at ? Date.parse(run.completed_at) : NaN
  const elapsedSec = Number.isFinite(from) && Number.isFinite(to) && to > from ? (to - from) / 1000 : 0
  const time = elapsedSec >= 1 ? spentText(elapsedSec) : null
  const share = run.completed_at ? roundSpent(run.run_id, run.completed_at) : null
  if (time && share !== null) return `${time} · ${Math.round(share)}%`
  return time
}

// The last reading of each project's production, so coming back to the edit tab shows it at once
// and refreshes it in place, instead of an empty loading panel each time.
const lastStatus = new Map<string, { locale: string; value: EditAgentStatus }>()
let lastSkills: { locale: string; value: ProductionSkill[] } | null = null

export function ProductionSection({ projectId, projectName, requestedView, csrf, brief, sourceReady, sourceFolderName = null, usableClips = null, skippedClips = 0, viewSlot, toolSlot, onAddFootage }: Props) {
  const provider = useProvider()
  const [skills, setSkills] = useState<ProductionSkill[]>(() => lastSkills?.locale === locale ? lastSkills.value : [])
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
  const [view, setView] = useState<'overview' | 'edit' | 'new'>(requestedView?.view ?? 'overview')
  // A button elsewhere (the footage page) can open the film or the new-film form.
  // Followed while rendering, so the asked-for view shows on the very first paint.
  const [askedView, setAskedView] = useState(requestedView?.nonce)
  if (requestedView && askedView !== requestedView.nonce) {
    setAskedView(requestedView.nonce)
    setView(requestedView.view)
    if (requestedView.view === 'new') setBriefOpen(true)
  }
  const [showDraft, setShowDraft] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const exportDialog = useRef<HTMLDialogElement>(null)
  const overviewPlayer = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    if (view !== 'overview') return
    function onKeyDown(event: KeyboardEvent) {
      if (event.code !== 'Space' || event.repeat || event.metaKey || event.ctrlKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, select, [contenteditable="true"], button, a, summary, dialog')) return
      const element = overviewPlayer.current
      if (!element || target === element) return
      event.preventDefault()
      void (element.paused ? element.play().catch(() => undefined) : element.pause())
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [view])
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
    return () => { disposed = true }
  }, [projectId, lang])
  useEffect(() => {
    let disposed = false
    let timer: number | undefined
    const poll = async () => {
      let retry = false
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
      } catch {
        if (disposed) return
        setConnectionError(true); retry = true
      } finally {
        if (!disposed) {
          setLoading(false)
          if (retry) timer = window.setTimeout(() => void poll(), 3000)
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
      const started = await startProduction(csrf, projectId, skillId, intent, visualStyleId, fontStyleId, autoDuration ? undefined : targetDuration, musicId || undefined, templateId || undefined, aspect)
      markRunStart(started.run_id, before)
      forgetTemplateChoice(projectId)
      setStatus(await getEditAgent(projectId)); setBriefOpen(false); setView('overview')
    } catch (caught) {
      setConnectionError(true)
      setError(caught instanceof Error ? caught.message : t('無法確認是否已啟動，正在重新讀取狀態。', 'Could not confirm it started; reading the status again.'))
    } finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function resume() {
    if (!status?.latest_run || busy || active) return
    setBusy(true); setError(null)
    try {
      await resumeProduction(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId)); setBriefOpen(false); setView('overview')
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法接續製作。', 'Could not continue the production.')) }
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
  const latestPreview = production?.preview
  // Show the last finished film by default; a newer, unfinished draft is opt-in and labelled.
  const finished = production?.finished_preview ?? null
  const draft = production?.draft_preview ?? null
  const viewingDraft = Boolean(draft && (showDraft || !finished))
  const fallback = latestPreview?.state === 'succeeded' ? latestPreview : production?.last_successful_preview ?? latestPreview
  const preview = viewingDraft ? draft : finished ?? fallback
  const filmInfo = preview?.film_info
  const shownDuration = filmInfo?.duration_seconds ?? preview?.version?.duration_seconds
  const previewMatchesDraft = preview?.revision_id === production?.draft.revision_id
  const shownVersion = viewingDraft ? draft?.version : preview === finished ? finished?.version : null
  const showingPreviousPreview = !viewingDraft && preview?.state === 'succeeded' && preview.render_id !== latestPreview?.render_id && !draft
  const timeline = production?.draft.timeline
  // A draft the delivery checks held back opens review with the fix already written.
  const blockedRequest = run?.state === 'failed' && run.error_code === 'delivery_blocked' && production ? deliveryRequest(production.validation, production.draft.timeline.frame_rate) : null
  useEffect(() => { if (view !== 'overview') overviewPlayer.current?.pause() }, [view])
  const isOverview = Boolean(production) && view === 'overview'
  useEffect(() => {
    document.documentElement.classList.toggle('is-overview', isOverview)
    return () => document.documentElement.classList.remove('is-overview')
  }, [isOverview])
  useEffect(() => {
    const dialog = exportDialog.current
    if (!dialog) return
    if (exportOpen && !dialog.open) dialog.showModal()
    if (!exportOpen && dialog.open) dialog.close()
  }, [exportOpen])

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
  const expectedMinutes = madeLength ? estimate(madeLength, provider.id ?? '').minutes : null

  // Every player here takes the film's own shape.
  const canvas = view === 'overview' && filmInfo ? filmInfo : timeline?.canvas
  const shape = canvas ? { ['--film-aspect']: `${canvas.width} / ${canvas.height}`, ['--film-ratio']: canvas.width / canvas.height } as CSSProperties : undefined
  // Upright and square films are limited by screen height, so review puts them beside the timeline, not above it.
  const upright = canvas ? canvas.width <= canvas.height : false
  return <section className="production-workspace" style={shape} data-upright={upright || undefined} aria-labelledby="production-heading" onPlayCapture={(event) => {
    event.currentTarget.querySelectorAll('video').forEach((video) => { if (video !== event.target) video.pause() })
  }}>
    <h2 id="production-heading" className="sr-only">{t('剪輯', 'Edit')}</h2>
    {production && (() => {
      const nav = <nav className="studio-view-nav" aria-label={t('製作工作區', 'Production')}>{([
        ['overview', t('成品', 'Film'), 'play', undefined],
        ['edit', t('審片修改', 'Review'), 'edit', undefined],
        ['new', t('再剪一支', 'Make another'), 'plus', t('用同一批素材重設樣板另剪一支新版本，目前的成品會保留。', 'Cut a new version from the same footage; your current film stays.')],
      ] as const).map(([id, label, icon, tip]) => <button key={id} type="button" data-tip={tip} aria-pressed={view === id} onClick={() => { setView(id); if (id === 'new') setBriefOpen(true) }}><StudioIcon name={icon as StudioIconName} />{label}</button>)}</nav>
      return viewSlot ? createPortal(nav, viewSlot) : nav
    })()}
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
    {status?.production && (view === 'overview' || (view === 'edit' && (!timeline || timeline.duration_frames <= 0)) || active || ['failed', 'interrupted'].includes(run?.state ?? '')) && <ProductionStatusPanel status={status} busy={busy} csrf={csrf} expectedMinutes={expectedMinutes}
      onWatch={view !== 'edit' ? () => setView('edit') : undefined} onRefine={view !== 'edit' && timeline && timeline.duration_frames > 0 ? () => setView('edit') : undefined} onResume={() => void resume()} onCancel={() => void cancel()}
      onEdit={() => {
        setBriefOpen(true); setView('new')
        window.requestAnimationFrame(() => document.getElementById('production-intent')?.focus())
      }} />}
    {production && <div className="production-output studio-screen" id="production-output" tabIndex={-1} hidden={view !== 'overview'}>
      <h3 className="sr-only">{t('你的影片', 'Your film')}</h3>
      <div className="overview-body">
        <div className="overview-media">
          {preview?.state === 'succeeded' ? <div className="overview-stage">
            <video ref={overviewPlayer} key={preview.render_id} controls preload="metadata"
              poster={`/api/projects/${encodeURIComponent(projectId)}/cover?v=${encodeURIComponent(preview.render_id)}`}
              src={preview.media_url} aria-label={t('影片預覽', 'Film preview')} />
          </div> : <div className="overview-empty">
            <p>{preview && ['queued', 'running'].includes(preview.state) ? t('正在合成預覽…', 'Rendering a preview…') : preview?.state === 'failed' ? t('這次預覽沒有更新成功，草稿仍保留。', 'This preview failed to render; the draft is kept.') : t('AI 尚未產生可觀看預覽。', 'The AI has not made a preview to watch yet.')}</p>
          </div>}
        </div>
        <aside className="overview-side" aria-label={t('影片摘要與操作', 'Film summary and actions')}>
          {preview?.state === 'succeeded' && <div className={`film-version-bar overview-head ${viewingDraft ? 'is-draft' : ''} ${preview.stale || showingPreviousPreview ? 'is-stale' : ''}`} role="status">
            <div className="overview-head-row">
              <span className="film-version-now">{t('正在看：', 'Watching: ')}<strong>{viewingDraft && draft?.first_cut ? t('初剪', 'the first cut') : viewingDraft ? t(`未完成的草稿${draft?.version?.kind === 'ai_partial' ? `（${draft.version.label}）` : ''}`, `unfinished draft${draft?.version?.kind === 'ai_partial' ? ` (${draft.version.label})` : ''}`)
                : finished && preview === finished ? t(`完成的版本${finished.version ? `（${finished.version.label}）` : ''}`, `finished version${finished.version ? ` (${finished.version.label})` : ''}`)
                  : preview.stale || showingPreviousPreview ? t('先前的版本', 'an earlier version') : t('目前的預覽', 'the current preview')}</strong>
                {shownVersion && <small>{when(shownVersion.created_at)}</small>}</span>
              {shownDuration !== undefined && <span className="studio-version">{clock(Math.round(shownDuration))}</span>}
            </div>
            {(viewingDraft || draft || showingPreviousPreview || preview.stale) && (() => {
              const [shortTag, fullWhy] = viewingDraft && draft?.first_cut
                ? [t('初剪', 'First cut'), active ? t('還沒加畫面效果，AI 正在設計中，完成後會自動替換。', 'No effects yet; the AI is designing them now.') : t('這是還沒加畫面效果的初剪。', 'This is the first cut, before any effects.')]
                : viewingDraft
                  ? [t('草稿', 'Draft'), active ? t('AI 還在製作，畫面可能只改了一部分。', 'The AI is still at work; the picture may be only partly changed.') : t('AI 沒做完這一輪的檢查，畫面可能只改了一部分。', 'The AI did not finish checking this round.')]
                  : draft
                    ? [t('有新草稿', 'Newer draft'), active ? t('AI 製作中，有一份新的草稿。', 'The AI is at work and there is a newer draft.') : t('有一份比這版新、但還沒做完的草稿。', 'There is a newer draft that is not finished.')]
                    : showingPreviousPreview
                      ? [t('預覽待更新', 'Preview behind'), latestPreview && ['queued', 'running'].includes(latestPreview.state) ? t('預覽正在更新。', 'The preview is updating.') : t('最新一次預覽沒有更新成功。', 'The latest preview update did not finish.')]
                      : [t('預覽待更新', 'Preview behind'), t('之後的修改還沒更新到預覽。', 'Later changes are not in the preview yet.')]
              return <div className="overview-head-sub">
                <span className="film-version-why" data-tip={fullWhy}>{shortTag}</span>
                {viewingDraft && finished && <button type="button" className="button ghost" onClick={() => setShowDraft(false)}>{t('看完成版', 'Finished')}</button>}
                {!viewingDraft && draft && <button type="button" className="button ghost" onClick={() => setShowDraft(true)}>{t('看草稿', 'Draft')}</button>}
              </div>
            })()}
          </div>}
          <div className="overview-scroll">
            {(() => {
              const needsYou = shownVersion?.report?.not_done.filter((item) => item.reason === 'needs_you') ?? []
              return needsYou.length > 0 ? <section className="overview-decisions" aria-label={t('需要你決定', 'Needs your decision')}>
                <div className="overview-decisions-head">
                  <h4 className="overview-section-title">{t(`需要你決定或提供（${needsYou.length}）`, `Needs your decision (${needsYou.length})`)}</h4>
                  <button type="button" className="button ghost" onClick={() => setView('edit')}>{t('到審片回覆', 'Answer in Review')}</button>
                </div>
                <ul className="overview-decisions-list">
                  {needsYou.map((item, index) => <li key={index}><strong>{item.what}</strong>{item.detail && <span>{item.detail}</span>}</li>)}
                </ul>
              </section> : null
            })()}
            {(shownVersion?.report || filmInfo?.summary) && <section className="overview-ai-notes" aria-label={t('AI 說明', 'AI notes')}>
              <h4 className="overview-section-title">{t('AI 說明', 'AI notes')}</h4>
              {shownVersion?.report ? <ChangeReportView report={shownVersion.report} excludeNeedsYou />
                : filmInfo?.summary ? <p className="overview-summary-text">{filmInfo.summary}</p> : null}
            </section>}
            <section className="overview-meta-card" aria-label={t('影片與配樂資訊', 'Film & music info')}>
              <h4 className="overview-section-title">{t('影片與配樂資訊', 'Film & music info')}</h4>
              <p className="overview-meta-line">{production.skill.name === '不使用樣板' ? t('不使用樣板', 'No template') : production.skill.name}</p>
              {filmInfo && <p className="overview-meta-line">
                <AnimatedNumber value={Math.max(1, Math.round(filmInfo.duration_seconds))} />{t(' 秒 · ', ' s · ')}
                <AnimatedNumber value={filmInfo.caption_count} />{t(' 段字幕 · ', ` ${plural(filmInfo.caption_count, 'caption', 'captions')} · `)}
                <AnimatedNumber value={filmInfo.component_count} />{t(' 個畫面效果', ` ${plural(filmInfo.component_count, 'graphic', 'graphics')}`)}
              </p>}
              {shownVersion?.report && filmInfo?.summary && filmInfo.summary.trim() !== shownVersion.report.summary.trim() && <p className="overview-meta-summary">{filmInfo.summary}</p>}
              {filmInfo?.music && groupMusicCredits(filmInfo.music).map((music, index) => <div className="finishing-music-credit" key={`${music.name}-${index}`}>
                <strong>{music.role === 'music' ? t('配樂', 'Music') : t('聲音素材', 'Sound')}{t('：', ': ')}{music.name}</strong>
                <p>{t('音源使用 ', 'Uses ')}{music.ranges.map(([a, b]) => `${clock(a, true)}–${clock(b, true)}`).join(t('、', ', '))}{music.ranges.length > 1 ? t(`（共 ${music.ranges.length} 段）`, ` (${music.ranges.length} segments)`) : ''}{music.source_duration_seconds != null ? t(`／原曲 ${clock(music.source_duration_seconds, true)}`, ` of ${clock(music.source_duration_seconds, true)}`) : ''}</p>
                <p>{music.provenance.creator ? t(`作者：${music.provenance.creator} · `, `By ${music.provenance.creator} · `) : ''}{music.provenance.license === 'by' ? `CC BY ${music.provenance.license_version ?? ''}` : music.provenance.license === 'cc0' ? 'CC0' : music.provenance.license === 'user_supplied' ? t('使用者提供', 'Your own') : music.provenance.license ?? t('授權條件尚未取得', 'License not known yet')}</p>
                {music.provenance.attribution && <p>{t('署名內容：', 'Credit: ')}{music.provenance.attribution}</p>}
                {music.provenance.changes && <p>{t('使用方式：', 'Changes: ')}{music.provenance.changes}</p>}
                {music.provenance.source_url && <a href={music.provenance.source_url} target="_blank" rel="noreferrer">{t('曲目來源', 'Track source')}</a>}{' '}
                {music.provenance.license_url && <a href={music.provenance.license_url} target="_blank" rel="noreferrer">{t('授權條件', 'License')}</a>}
              </div>)}
              {run && runCost(run) && <p className="overview-cost-line">{runCost(run)}</p>}
              <div className="overview-meta-links">
                {filmInfo?.export_url && <a className="button ghost icon-btn" href={filmInfo.export_url} download data-tip={t('下載剪輯資料', 'Download edit data')} aria-label={t('下載剪輯資料', 'Download edit data')}><StudioIcon name="download" size={16} /></a>}
                {run?.usage && <details className="rv-usage-detail"><summary>{t('詳細資訊', 'Details')}</summary>{usageText(run.usage).detail}</details>}
              </div>
            </section>
            {status?.result && status.result.run_id !== status.latest_run?.run_id && <details className="overview-previous">
              <summary>{t('上一次完成的版本', 'The last finished version')}</summary>
              {status.result.preview_url && <video controls preload="metadata" src={status.result.preview_url} aria-label={t('上一次完成版本', 'The last finished version')} />}
              {status.result.export_url && <a className="button ghost icon-btn" href={status.result.export_url} download data-tip={t('下載可編輯時間軸', 'Download editable timeline')} aria-label={t('下載可編輯時間軸', 'Download editable timeline')}><StudioIcon name="download" size={16} /></a>}
            </details>}
          </div>
          {preview?.state === 'succeeded' && <div className="overview-actions">
            {!previewMatchesDraft && <p className="production-hint">{draft?.revision_id === production.draft.revision_id
              ? t('若要匯出最新草稿，請先選「看草稿」。', 'Choose “Draft” to export the latest draft.')
              : t('若要匯出最新剪輯，請先到「審片修改」更新預覽。', 'Update the preview in Review before exporting.')}</p>}
            <button type="button" className={`button ${active ? 'secondary' : 'primary'} overview-export-btn`} disabled={!run || active || busy || !previewMatchesDraft} onClick={() => setExportOpen(true)}><StudioIcon name="download" />{t('匯出影片', 'Export the film')}</button>
            <div className="overview-actions-secondary">
              <button type="button" className="button secondary" onClick={() => setView('edit')}><StudioIcon name="edit" />{t('進入審片修改', 'Open Review & notes')}</button>
              <a className="button secondary icon-btn" href={preview.media_url} download={previewFileName(projectName)} data-tip={t('下載預覽版（畫質較低）', 'Download preview (lower quality)')} aria-label={t('下載預覽版（畫質較低）', 'Download preview (lower quality)')}><StudioIcon name="download" size={16} /></a>
            </div>
          </div>}
        </aside>
      </div>
    </div>}
    <dialog ref={exportDialog} className="rv-dialog" aria-label={t('匯出影片', 'Export the film')} onClose={() => setExportOpen(false)} onClick={(event) => { if (event.target === event.currentTarget) setExportOpen(false) }}>
      <div className="rv-dialog-body">{exportOpen && run && production && <FilmExport projectId={projectId} runId={run.run_id} csrf={csrf} revisionId={production.draft.revision_id} sourceFolderName={sourceFolderName} onClose={() => setExportOpen(false)} />}</div>
    </dialog>
    {production && view === 'edit' && (!run || !timeline || timeline.duration_frames <= 0) && <section className="rv-pending" aria-label={t('審片修改', 'Review')}>
      <h3>{active ? t('正在準備第一版剪輯', 'Preparing the first cut') : t('尚未產生可審閱的剪輯', 'No cut to review yet')}</h3>
      <p>{active
        ? t('AI 正在整理素材與編排影片。產生時間線後，這裡會自動顯示剪輯畫面。', 'The AI is organizing footage and assembling the film. The editing view will appear here once the timeline is ready.')
        : t('目前還沒有時間線。請依上方製作狀態繼續，或到「再剪一支」重新製作。', 'There is no timeline yet. Follow the production status above to continue, or start again in Make another.')}</p>
    </section>}
    {production && run && timeline && timeline.duration_frames > 0 && <div hidden={view !== 'edit'}><ProductionWorkbench key={run.run_id} projectName={projectName} sourceFolderName={sourceFolderName} visible={view === 'edit'} onStop={() => void cancel()} toolSlot={toolSlot} onAddFootage={onAddFootage} runProvider={run.provider} runState={run.state} runCompletedAt={run.completed_at} providerAttemptId={run.provider_attempt_id} projectId={projectId} csrf={csrf} runId={run.run_id} revisionId={production.draft.revision_id} previews={[latestPreview, draft, finished, production.last_successful_preview]} editingSkills={production.skill.editing_skills ?? []} skills={skills} aiReview={production.ai_review ?? null} suggestion={blockedRequest} jumpTo={requestedView?.view === 'edit' && requestedView.seekSeconds !== undefined ? { seconds: requestedView.seekSeconds, nonce: requestedView.nonce, versionId: requestedView.seekVersionId } : null} active={active} onChanged={() => setRefreshKey((value) => value + 1)} musicId={musicId} onMusicChange={setMusicId} /></div>}
    {!loading && <details className="production-editor" hidden={Boolean(production) && view !== 'new'} open={!production || briefOpen}
      onToggle={(event) => setBriefOpen(event.currentTarget.open)}>
      <summary className="sr-only">{production ? active ? t('本次製作需求', 'This production') : t('製作下一支影片', 'Make another film') : t('設定你的影片', 'Set up your film')}</summary>
      <div className="production-brief">
      <div className="setup-intro-bar">
        <div className="setup-intro-title-row">
          <h2>{production ? active ? t('本次製作需求', 'This production') : t('製作下一支影片', 'Make another film') : t('設定你的影片', 'Set up your film')}</h2>
        </div>
        <div className="setup-intro-end">
          {!production && usableClips !== null && <span className="setup-footage-pill" role="status">
            <StudioIcon name="check" size={14} />
            {sourceFolderName
              ? t(`${sourceFolderName} · ${usableClips.toLocaleString()} 段可用素材${skippedClips > 0 ? `（略過 ${skippedClips}）` : ''}`, `${sourceFolderName} · ${usableClips.toLocaleString()} usable${skippedClips > 0 ? ` (${skippedClips} skipped)` : ''}`)
              : t(`${usableClips.toLocaleString()} 段可用素材`, `${usableClips.toLocaleString()} usable clips`)}
          </span>}
          {production && !active && <button type="button" className="button secondary" disabled={busy} onClick={() => reuseSettings()}>{t('沿用目前影片的設定', "Use this film's settings")}</button>}
        </div>
      </div>
      <div className="production-brief-scroll">
      <div className="production-columns setup-clean-grid">
      <div className="production-col-left setup-col-creative">
      <h3 className="production-step"><span>1</span>{t('選剪輯樣板', 'Choose a template')}<em>{t('選填', 'Optional')}</em></h3>
      {active && production ? <p className="skill-picker-active">{t('本次使用的剪輯樣板：', 'Template for this film: ')}<strong>{production.skill.name}</strong></p>
        : skills.length > 0 && <SkillPicker skills={skills} skillId={skillId} templateId={templateId} disabled={busy} onChoose={(choice) => {
          setSkillId(choice.skillId); setTemplateId(choice.templateId); setVisualStyleId(choice.visualStyleId); setFontStyleId(choice.fontStyleId)
          followTemplateBrief(choice.templateId, skills)
          if (choice.defaultDurationSeconds) { setTargetSeconds(String(choice.defaultDurationSeconds)); setCustomLength(!LENGTH_CHOICES.includes(choice.defaultDurationSeconds)) }
        }} />}
      <div className="inline-title-help">
        <h3 className="production-step"><span>2</span>{t('想剪成什麼樣子？', 'What film do you want?')}</h3>
        <HelpPopover label={t('需求撰寫說明', 'About your request')}>
          <p>{t('可補充節奏或風格（例：日系雜誌、手寫筆記、輕鬆快節奏）。', 'Add pacing or mood (e.g. calm vlog, snappy highlights).')}</p>
          {!active && !replaced && typedBrief && <p>{t('你寫的內容，切換樣板時不會被覆蓋。', 'Written by you; switching templates leaves it alone.')}</p>}
          {!active && chosenTemplate?.verified === false && <p>{t('這個樣板還在打磨，第一版可能需要多一點注記調整。', 'This template is still being refined; the first cut may need a few more review notes.')}</p>}
        </HelpPopover>
      </div>
      <textarea id="production-intent" aria-label={t('想剪成什麼樣子？', 'What film do you want?')} placeholder={t('補充節奏或風格（例：日系雜誌、輕鬆快節奏）', 'Add pacing or mood (e.g. calm vlog, snappy highlights)')} value={active ? production?.intent.brief ?? intent : intent} maxLength={8000} rows={2} disabled={Boolean(active) || busy} onChange={(event) => { setIntent(event.target.value); setReplaced(null) }} />
      {!active && replaced && <p className="production-brief-note" role="status">{t(`已套用「${replaced.template}」預設需求。`, `Using ${replaced.template}'s default.`)}
        <button type="button" className="link-button" onClick={() => { setIntent(replaced.previous); setReplaced(null) }}>{t('復原', 'Undo')}</button></p>}
      <div className="setup-intent-foot">
        <PromptHistory projectId={projectId} csrf={csrf} kind="production" text={intent} onUse={setIntent} disabled={active || busy} />
      </div>
      </div>
      <div className="production-col-left setup-col-format">
      <div className="inline-title-help">
        <h3 className="production-step"><span>3</span>{t('畫面比例與片長', 'Shape & length')}</h3>
        <HelpPopover label={t('比例與構圖說明', 'About shape and framing')}>
          <p>{t('橫直素材都能混剪，AI 會自動對準畫面主角；這支片與後續修改會沿用這個比例。', 'Landscape and vertical clips mix smoothly—AI keeps the subject framed and keeps this ratio for revisions.')}</p>
        </HelpPopover>
      </div>
      <AspectPicker value={active ? production?.intent.aspect_ratio ?? '16:9' : aspect} disabled={active || busy} projectId={projectId} onChange={setAspect} />
      {!active && suggestedAspect && suggestedAspect !== aspect && <p className="production-brief-note" role="status">{t(`「${templateName}」預設為 ${suggestedAspect}，用 ${aspect} 也沒問題，AI 會自動重新構圖。`, `${templateName} defaults to ${suggestedAspect}; ${aspect} works too and AI will reframe.`)}
        <button type="button" className="link-button" onClick={() => setAspect(suggestedAspect)}>{t(`改回 ${suggestedAspect}`, `Use ${suggestedAspect}`)}</button></p>}
      <div className="setup-length-block">
        <span className="setup-sub-label">{t('片長', 'Length')}</span>
        <div className="length-choices" role="radiogroup" aria-label={t('片長', 'Length')}>
          <button type="button" role="radio" aria-checked={autoDuration && !customLength} disabled={active || busy} onClick={() => { setTargetSeconds(''); setCustomLength(false) }}>
            {autoRange ? t(`自動（約 ${rangeText(autoRange)}）`, `Auto (~${rangeText(autoRange)})`) : t('自動', 'Auto')}</button>
          {LENGTH_CHOICES.map((seconds) => <button key={seconds} type="button" role="radio" aria-checked={!customLength && targetDuration === seconds && !autoDuration} disabled={active || busy} onClick={() => { setTargetSeconds(String(seconds)); setCustomLength(false) }}>{lengthText(seconds)}</button>)}
          <button type="button" role="radio" aria-checked={customLength} disabled={active || busy} onClick={() => { setCustomLength(true); window.requestAnimationFrame(() => document.getElementById('production-duration')?.focus()) }}>{t('自訂', 'Custom')}</button>
        </div>
        {customLength && <><label htmlFor="production-duration">{t('片長（秒）', 'Length (seconds)')}</label>
          <input id="production-duration" type="number" min={30} max={1200} step={1} inputMode="numeric"
            value={active ? production?.intent.target_duration_seconds ?? '' : targetSeconds} placeholder={t('例如 75', 'For example 75')}
            disabled={active || busy} aria-describedby="production-duration-hint" aria-invalid={!active && !durationValid}
            onChange={(event) => setTargetSeconds(event.target.value)} /></>}
        {(!active && !durationValid) && <p id="production-duration-hint" className="production-hint is-error" role="alert">{t('請輸入 30–1200 秒，或選「自動」。', 'Enter 30 to 1200 seconds, or choose Auto.')}</p>}
      </div>
      </div>
      <aside className="production-col-right setup-launch-col" aria-label={t('製作確認與選項', 'Launch summary and options')}>
      {!sourceReady && <p className="inline-message" role="status">{t('讀不到素材資料夾。回到「素材」確認磁碟有接上，再開始製作。', 'The footage folder cannot be read. Check the drive is connected on the Footage page, then start.')}</p>}
      {!active && <div className="setup-launch-card">
        <div className="inline-title-help">
          <h3 className="setup-launch-title">{t('準備開始製作', 'Ready to start')}</h3>
          <HelpPopover label={t('隱私與本機處理說明', 'Privacy & local processing')}>
            <p>{t('影片與聲音都留在你的電腦上，不會上傳原始檔。', 'Your footage stays on this Mac; raw files are never uploaded.')}</p>
          </HelpPopover>
        </div>
        <dl className="setup-launch-list" aria-label={t('這次的設定', 'Your settings')}>
          <div><dt>{t('樣板', 'Template')}</dt><dd>{templateName}</dd></div>
          <div><dt>{t('比例與片長', 'Shape & length')}</dt><dd>{aspect} · {autoDuration ? (autoRange ? t(`自動（約 ${rangeText(autoRange)}）`, `Auto (~${rangeText(autoRange)})`) : t('自動', 'Auto')) : durationValid ? lengthText(targetDuration) : t('還沒填好', 'Not set')}</dd></div>
          <div><dt>{t('配樂', 'Music')}</dt><dd>{musicLabel || t('讓 AI 找配樂', 'Let the AI find music')}</dd></div>
          {usableClips !== null && <div><dt>{t('素材', 'Footage')}</dt><dd><AnimatedNumber value={usableClips} />{t(' 段可用', ' usable')}{sourceFolderName ? ` · ${sourceFolderName}` : ''}</dd></div>}
        </dl>
        {plan && <p className="production-estimate">{t('粗估 ', 'Est. ')}{minutesText(plan.minutes)}
          {plan.percent
            ? <span data-tip={`${windowName}${quotaWindow ? ` · ${t(`剩 ${Math.max(0, Math.round(100 - quotaWindow.used_percent))}%`, `${Math.max(0, Math.round(100 - quotaWindow.used_percent))}% left`)}` : ''}`}> · {plan.percent[0]}–{plan.percent[1]}%</span>
            : t(` · 使用本機 ${provider.name} 額度`, ` · uses local ${provider.name} quota`)}
          <HelpPopover label={t('預估說明', 'About the estimate')}>
            <p>{quotaWindow ? t('依實測推算，方案不同會有差距。', 'Estimated from test runs; plans differ.') : t(`可點右上角「${provider.name}」查看目前額度與模型。`, `Click “${provider.name}” top-right for quota & model.`)}</p>
            {production && <p>{t('會另外做一支新影片，目前這支會保留。', 'Makes a new film; the current one stays.')}</p>}
          </HelpPopover></p>}
        {plan?.percent && quotaWindow && plan.percent[1] > 100 - quotaWindow.used_percent && <p className="production-hint is-error" role="status">{t('剩下的額度可能不夠一次做完；草稿會保留，恢復後可接著做。', 'What is left may not be enough to finish in one go; the draft is kept for when it resets.')}</p>}
        <button className="button primary setup-launch-btn" disabled={busy || loading || connectionError || !sourceReady || !intent.trim() || !durationValid || skills.length === 0} onClick={() => void start()}>{busy ? t('正在啟動…', 'Starting…') : t('開始製作', 'Start production')}</button>
      </div>}
      <details className="setup-fold">
        <summary><span>{t('配樂設定', 'Music')}</span><small>{musicLabel || t('讓 AI 找配樂', 'Let the AI find music')}</small></summary>
        <div className="setup-fold-body">
          <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={setMusicId} disabled={active || busy} onInUse={setMusicLabel} />
        </div>
      </details>
      {!active && <details className="setup-fold">
        <summary><span>{t('進階選項', 'Advanced')}</span><small>{t('螢幕不休眠等', 'Screen awake, etc.')}</small></summary>
        <div className="setup-fold-body">
          <PowerNotice csrf={csrf} />
        </div>
      </details>}
      </aside>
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
