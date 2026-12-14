import { plural, t } from './i18n'
import { PowerNotice } from './PowerNotice'
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { cancelEditAgent, getEditAgent, getProductionSkills, resumeProduction, startProduction } from './api'
import type { AspectRatio, EditAgentStatus, ProductionSkill } from './api'
import { AspectPicker } from './AspectPicker'
import { ProductionStatusPanel } from './ProductionStatusPanel'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { ProductionWorkbench } from './ProductionWorkbench'
import { deliveryRequest } from './productionMessages'
import { FilmExport } from './FilmExport'
import { PromptHistory } from './PromptHistory'
import { SkillPicker } from './SkillPicker'
import { forgetTemplateChoice, storedTemplateChoice } from './templateChoice'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { askToNotify, doneTitles, notifyDone } from './notice'
import { useProvider } from './providerContext'
import { clock, when } from './reviewModel'

/** viewSlot is where the film, review and new-film views are offered: the project bar when there is one. */
type Props = { projectId: string; csrf: string; brief: string; sourceReady: boolean; viewSlot?: Element | null; toolSlot?: Element | null; onAddFootage?: () => void }

export function ProductionSection({ projectId, csrf, brief, sourceReady, viewSlot, toolSlot, onAddFootage }: Props) {
  const provider = useProvider()
  const [skills, setSkills] = useState<ProductionSkill[]>([])
  const [musicId, setMusicId] = useState('')
  const [editingIds, setEditingIds] = useState<string[]>([])
  const [homeChoice] = useState(() => storedTemplateChoice(projectId))
  const [skillId, setSkillId] = useState(homeChoice?.skillId ?? 'clipen-basic')
  const [visualStyleId, setVisualStyleId] = useState(homeChoice?.visualStyleId ?? 'variety')
  const [templateId, setTemplateId] = useState(homeChoice?.templateId ?? '')
  const [fontStyleId, setFontStyleId] = useState(homeChoice?.fontStyleId ?? 'default')
  const [targetMinutes, setTargetMinutes] = useState('10')
  // The film's shape: the template suggests it, the person decides, and it stays for every revision.
  const [aspect, setAspect] = useState<AspectRatio>(homeChoice?.aspectRatio ?? '16:9')
  const targetDuration = Math.round(Number(targetMinutes) * 60)
  const durationValid = targetMinutes.trim() !== '' && Number.isFinite(targetDuration) && targetDuration >= 30 && targetDuration <= 1200
  const [intent, setIntent] = usePromptDraft(projectId, 'production', brief || t('用素材剪出一支有清楚故事的影片：保留最值得看的瞬間與真實的對話，加上字幕、配樂、適合的轉場、片頭與跟著畫面節奏的動態設計。',
    'Cut the footage into a film with a clear story: keep the moments most worth watching and the real conversations, with captions, music, fitting transitions, an opening title and motion design that moves with the picture.'))
  const [status, setStatus] = useState<EditAgentStatus | null>(null)
  // Asked once per AI and remembered; the person can untick it any time.
  const [consent, setConsent] = useConsent(provider.id)
  const [briefOpen, setBriefOpen] = useState(false)
  const [view, setView] = useState<'overview' | 'edit' | 'new'>('overview')
  const [showDraft, setShowDraft] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const exportDialog = useRef<HTMLDialogElement>(null)
  const overviewPlayer = useRef<HTMLVideoElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [connectionError, setConnectionError] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const active = Boolean(status?.latest_run && ['queued', 'running'].includes(status.latest_run.state))
  // When the AI finishes while the person is on another tab, tell them.
  const wasActive = useRef(active)
  useEffect(() => {
    if (wasActive.current && !active && status?.latest_run) {
      const done = status.latest_run.state === 'succeeded'
      notifyDone(done ? doneTitles.film() : doneTitles.stopped(), done ? t('回到 Clipen 看看、記下要改的地方。', 'Come back to watch it and note what to change.') : t('回到 Clipen 看看發生了什麼。', 'Come back to see what happened.'))
    }
    wasActive.current = active
  }, [active, status])
  useEffect(() => {
    let disposed = false
    void getProductionSkills().then((value) => { if (!disposed) setSkills(value) })
      .catch((caught) => { if (!disposed) setError(String(caught)) })
    return () => { disposed = true }
  }, [projectId])
  useEffect(() => {
    let disposed = false
    let timer: number | undefined
    const poll = async () => {
      let retry = false
      try {
        const next = await getEditAgent(projectId)
        if (disposed) return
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
  }, [projectId, refreshKey])

  async function start() {
    if (busy || loading || connectionError || active || !consent || !sourceReady || !intent.trim() || !durationValid) return
    askToNotify()
    setBusy(true); setError(null)
    try {
      await startProduction(csrf, projectId, skillId, intent, visualStyleId, fontStyleId, targetDuration, musicId || undefined, templateId || undefined, aspect, editingIds)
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
  const shownVersion = viewingDraft ? draft?.version : preview === finished ? finished?.version : null
  const showingPreviousPreview = !viewingDraft && preview?.state === 'succeeded' && preview.render_id !== latestPreview?.render_id && !draft
  const timeline = production?.draft.timeline
  // A draft the delivery checks held back opens review with the fix already written.
  const blockedRequest = run?.state === 'failed' && run.error_code === 'delivery_blocked' && production ? deliveryRequest(production.validation, production.draft.timeline.frame_rate) : null
  const components = timeline?.tracks.filter((track) => track.track_id === 'program-components' || track.track_id.startsWith('program-components-')).reduce((total, track) => total + track.items.length, 0) ?? 0
  const captions = timeline?.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.length ?? 0
  const duration = timeline ? timeline.duration_frames * timeline.frame_rate.den / timeline.frame_rate.num : 0
  useEffect(() => { if (view !== 'overview') overviewPlayer.current?.pause() }, [view])
  useEffect(() => {
    const dialog = exportDialog.current
    if (!dialog) return
    if (exportOpen && !dialog.open) dialog.showModal()
    if (!exportOpen && dialog.open) dialog.close()
  }, [exportOpen])

  function reuseSettings() {
    if (!production) return
    const style = production.skill.selected_visual_style_id ?? 'variety'
    const owner = skills.find((s) => s.skill_id === production.skill.skill_id) ?? skills.find((s) => s.visual_styles?.some((v) => v.visual_style_id === style))
    if (!owner) { setError(t('目前影片的樣板已無法用於新製作，請選擇其他樣板。', "This film's template cannot be used for a new film. Choose another.")); return }
    setSkillId(owner.skill_id); setVisualStyleId(style)
    setTemplateId(owner.templates?.find((t) => t.visual_style_id === style)?.template_id ?? '')
    setFontStyleId(production.skill.selected_font_style_id ?? 'default')
    setEditingIds((production.skill.editing_skills ?? []).map((each) => each.skill_id).filter((id) => skills.some((s) => s.skill_id === id)))
    setTargetMinutes(String(Number(((production.intent.target_duration_seconds ?? 60) / 60).toFixed(3))))
    setAspect(production.intent.aspect_ratio ?? '16:9')
    setIntent(production.intent.brief); setMusicId(production.intent.music_choice?.asset_id ?? '')
  }

  // Every player here takes the film's own shape.
  const shape = timeline?.canvas ? { ['--film-aspect']: `${timeline.canvas.width} / ${timeline.canvas.height}`, ['--film-ratio']: timeline.canvas.width / timeline.canvas.height } as CSSProperties : undefined
  // Upright and square films are limited by screen height, so review puts them beside the timeline, not above it.
  const upright = timeline?.canvas ? timeline.canvas.width <= timeline.canvas.height : false
  return <section className="production-workspace" style={shape} data-upright={upright || undefined} aria-labelledby="production-heading" onPlayCapture={(event) => {
    event.currentTarget.querySelectorAll('video').forEach((video) => { if (video !== event.target) video.pause() })
  }}>
    <h2 id="production-heading" className="sr-only">{t('AI 節目製作', 'AI production')}</h2>
    {production && (() => {
      const nav = <nav className="studio-view-nav" aria-label={t('製作工作區', 'Production')}>{([
        ['overview', t('影片總覽', 'Film'), 'play'], ['edit', t('審片修改', 'Review'), 'edit'], ['new', t('新片設定', 'New film'), 'plus'],
      ] as const).map(([id, label, icon]) => <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); if (id === 'new') setBriefOpen(true) }}><StudioIcon name={icon as StudioIconName} />{label}</button>)}</nav>
      return viewSlot ? createPortal(nav, viewSlot) : nav
    })()}
    {error && <p className="inline-message error" role="alert">{error}</p>}
    {loading && <p role="status">{t('正在讀取製作工作…', 'Loading the production…')}</p>}
    {connectionError && <div className="production-connection-notice" role="status"><strong>{t('暫時讀不到最新製作狀態', 'Cannot read the latest status right now')}</strong>
      <p>{t('以下保留上次讀取的資料；這不代表 AI 已停止。正在自動重新連線。', 'Showing what was last read; this does not mean the AI stopped. Reconnecting automatically.')}</p>
      <button type="button" className="button secondary" onClick={() => setRefreshKey((value) => value + 1)}>{t('立即重試連線', 'Reconnect now')}</button>
    </div>}
    {status?.production && (view === 'overview' || (view === 'edit' && (!timeline || timeline.duration_frames <= 0)) || active || ['failed', 'interrupted'].includes(run?.state ?? '')) && <ProductionStatusPanel status={status} busy={busy} csrf={csrf}
      onWatch={view !== 'edit' ? () => setView('edit') : undefined} onRefine={view !== 'edit' && timeline && timeline.duration_frames > 0 ? () => setView('edit') : undefined} onResume={() => void resume()} onCancel={() => void cancel()}
      onEdit={() => {
        setBriefOpen(true); setView('new')
        window.requestAnimationFrame(() => document.getElementById('production-intent')?.focus())
      }} />}
    {production && <div className="production-output studio-screen" id="production-output" tabIndex={-1} hidden={view !== 'overview'}>
      <h3 className="sr-only">{t('你的影片', 'Your film')}</h3>
      {preview?.state === 'succeeded' ? <>
        {/* One line says which film is playing, why it may not be the newest, and how to switch. */}
        <div className={`film-version-bar ${viewingDraft ? 'is-draft' : ''}`} role="status">
          <span className="film-version-now">{t('正在看：', 'Watching: ')}<strong>{viewingDraft ? t(`未完成的草稿${draft?.version?.kind === 'ai_partial' ? `（${draft.version.label}）` : ''}`, `unfinished draft${draft?.version?.kind === 'ai_partial' ? ` (${draft.version.label})` : ''}`)
            : finished && preview === finished ? t(`完成的版本${finished.version ? `（${finished.version.label}）` : ''}`, `finished version${finished.version ? ` (${finished.version.label})` : ''}`)
              : preview.stale || showingPreviousPreview ? t('先前的版本', 'an earlier version') : t('目前的預覽', 'the current preview')}</strong>
            {shownVersion && <small>{when(shownVersion.created_at)}</small>}</span>
          <span className="film-version-why">{viewingDraft ? (active ? t('AI 還在製作，畫面可能只改了一部分。', 'The AI is still at work; the picture may be only partly changed.') : t('AI 沒做完這一輪的檢查，畫面可能只改了一部分。', 'The AI did not finish checking this round; the picture may be only partly changed.'))
            : draft ? (active ? t('AI 製作中，有一份新的草稿。', 'The AI is at work and there is a newer draft.') : t('有一份比這版新、但還沒做完的草稿。', 'There is a newer draft that is not finished.'))
            : showingPreviousPreview ? (latestPreview && ['queued', 'running'].includes(latestPreview.state) ? t('新的影片正在輸出。', 'A new film is rendering.') : t('最新一次輸出沒有完成。', 'The latest render did not finish.'))
            : preview.stale ? t('之後的修改還沒輸出成影片。', 'Later changes have not been rendered yet.') : ''}</span>
          {viewingDraft && finished && <button type="button" className="button ghost" onClick={() => setShowDraft(false)}>{t('回到完成的版本', 'Back to the finished version')}</button>}
          {!viewingDraft && draft && <button type="button" className="button ghost" onClick={() => setShowDraft(true)}>{t('看草稿', 'Watch the draft')}</button>}
          {/* Keeping the film and changing it are the two ways on from here, side by side above the film. */}
          <span className="film-version-actions"><span className="studio-version">{Math.floor(duration / 60)}:{String(Math.round(duration % 60)).padStart(2, '0')}</span>
            <button type="button" className="button secondary" onClick={() => setView('edit')}><StudioIcon name="edit" />{t('審片並交給 AI 修改', 'Review and have the AI change it')}</button>
            <a className="button secondary" href={preview.media_url} download><StudioIcon name="download" />{t('下載預覽檔', 'Download preview')}</a>
            <button type="button" className="button primary" disabled={!run || active || busy || preview.revision_id !== production.draft.revision_id} onClick={() => setExportOpen(true)} title={preview.revision_id !== production.draft.revision_id ? t('請先輸出目前版本的預覽，再輸出成品。', 'Render the current version preview before exporting.') : undefined}><StudioIcon name="download" />{t('輸出成品', 'Export the film')}</button></span>
        </div>
        {preview.revision_id !== production.draft.revision_id && <p className="production-hint">{t('目前播放的是先前版本；請到「審片修改」輸出目前版本的預覽後，再輸出成品。', 'This is an earlier version. Render the current preview in Review before exporting the film.')}</p>}
        <video ref={overviewPlayer} key={preview.render_id} controls preload="metadata" src={preview.media_url} aria-label={t('影片預覽', 'Film preview')} />
      </> : <p>{preview && ['queued', 'running'].includes(preview.state) ? t('正在合成預覽…', 'Rendering a preview…') : preview?.state === 'failed' ? t('這次預覽輸出失敗，草稿仍保留。', 'This preview failed to render; the draft is kept.') : t('AI 尚未產生可觀看預覽。', 'The AI has not made a preview to watch yet.')}</p>}
      <details className="production-film-info"><summary>{t('影片資訊與配樂來源', 'Film details and music credits')}</summary>
        <p>{production.skill.name} · {production.skill.version}</p>
        <p>{t(`${duration.toFixed(1)} 秒 · ${captions} 段字幕 · ${components} 個畫面元件`, `${duration.toFixed(1)} s · ${captions} ${plural(captions, 'caption', 'captions')} · ${components} ${plural(components, 'graphic', 'graphics')}`)}</p>
        <p>{production.draft.summary}</p>
      {production.production_contents?.music.map((music, index) => <div className="finishing-music-credit" key={`${music.name}-${index}`}>
        <strong>{music.role === 'music' ? t('配樂', 'Music') : t('聲音素材', 'Sound')}{t('：', ': ')}{music.name}</strong>
        <p>{t('音源使用 ', 'Uses ')}{clock(music.source_offset_seconds ?? 0, true)}–{clock((music.source_offset_seconds ?? 0) + music.duration_seconds, true)}{music.source_duration_seconds != null ? t(`／原曲 ${clock(music.source_duration_seconds, true)}`, ` of ${clock(music.source_duration_seconds, true)}`) : ''}</p>
        <p>{music.provenance.creator ? t(`作者：${music.provenance.creator} · `, `By ${music.provenance.creator} · `) : ''}{music.provenance.license === 'by' ? `CC BY ${music.provenance.license_version ?? ''}` : music.provenance.license === 'cc0' ? 'CC0' : music.provenance.license === 'user_supplied' ? t('使用者提供', 'Your own') : music.provenance.license ?? t('授權條件尚未取得', 'License not known yet')}</p>
        {music.provenance.attribution && <p>{t('署名內容：', 'Credit: ')}{music.provenance.attribution}</p>}
        {music.provenance.changes && <p>{t('使用方式：', 'Changes: ')}{music.provenance.changes}</p>}
        {music.provenance.source_url && <a href={music.provenance.source_url} target="_blank" rel="noreferrer">{t('曲目來源', 'Track source')}</a>}{' '}
        {music.provenance.license_url && <a href={music.provenance.license_url} target="_blank" rel="noreferrer">{t('授權條件', 'License')}</a>}
      </div>)}
      {production.export_url && <a className="button ghost" href={production.export_url} download>{t('下載剪輯資料', 'Download the edit data')}</a>}
      {run?.usage && <p>{t(`最近一次 AI 執行用量：輸入 ${run.usage.input_tokens.toLocaleString()}、快取輸入 ${run.usage.cached_input_tokens.toLocaleString()}、輸出 ${run.usage.output_tokens.toLocaleString()} Tokens。`,
        `Latest AI run: ${run.usage.input_tokens.toLocaleString()} input (${run.usage.cached_input_tokens.toLocaleString()} cached), ${run.usage.output_tokens.toLocaleString()} output tokens.`)}</p>}
      {run && !run.usage && <p>{t('實際 AI 用量尚未取得，不代表零用量。', 'The actual AI usage is not known yet; that does not mean zero.')}</p>}
      </details>
    </div>}
    <dialog ref={exportDialog} className="rv-dialog" aria-label={t('輸出成品', 'Export the film')} onClose={() => setExportOpen(false)} onClick={(event) => { if (event.target === event.currentTarget) setExportOpen(false) }}>
      <div className="rv-dialog-body">{exportOpen && run && production && <FilmExport projectId={projectId} runId={run.run_id} csrf={csrf} revisionId={production.draft.revision_id} onClose={() => setExportOpen(false)} />}</div>
    </dialog>
    {production && view === 'edit' && (!run || !timeline || timeline.duration_frames <= 0) && <section className="rv-pending" aria-label={t('審片修改', 'Review')}>
      <h3>{active ? t('正在準備第一版剪輯', 'Preparing the first cut') : t('尚未產生可審閱的剪輯', 'No cut to review yet')}</h3>
      <p>{active
        ? t('AI 正在整理素材與編排影片。產生時間線後，這裡會自動顯示剪輯畫面。', 'The AI is organizing footage and assembling the film. The editing view will appear here once the timeline is ready.')
        : t('目前還沒有時間線。請依上方製作狀態繼續，或到「新片設定」重新製作。', 'There is no timeline yet. Follow the production status above to continue, or start again in New film.')}</p>
    </section>}
    {production && run && timeline && timeline.duration_frames > 0 && <div hidden={view !== 'edit'}><ProductionWorkbench key={run.run_id} visible={view === 'edit'} onStop={() => void cancel()} toolSlot={toolSlot} onAddFootage={onAddFootage} runProvider={run.provider} projectId={projectId} csrf={csrf} runId={run.run_id} revisionId={production.draft.revision_id} previews={[latestPreview, draft, finished, production.last_successful_preview]} editingSkills={production.skill.editing_skills ?? []} skills={skills} aiReview={production.ai_review ?? null} suggestion={blockedRequest} active={active} onChanged={() => setRefreshKey((value) => value + 1)} musicId={musicId} onMusicChange={setMusicId} /></div>}
    {!loading && <details className="production-editor" hidden={Boolean(production) && view !== 'new'} open={!production || briefOpen}
      onToggle={(event) => setBriefOpen(event.currentTarget.open)}>
      <summary>{production ? active ? t('本次製作需求', 'This production') : t('製作下一支影片', 'Make another film') : t('設定你的影片', 'Set up your film')}</summary>
      <div className="production-brief">
      {production && !active && <div className="production-reuse"><button type="button" className="button secondary" disabled={busy} onClick={reuseSettings}>{t('沿用目前影片的設定', "Use this film's settings")}</button></div>}
      <h3 className="production-step"><span>1</span>{t('這次想做什麼影片？', 'What film do you want?')}</h3>
      <textarea id="production-intent" aria-label={t('這次想做什麼影片？', 'What film do you want?')} value={active ? production?.intent.brief ?? intent : intent} maxLength={8000} rows={4} disabled={Boolean(active) || busy} onChange={(event) => setIntent(event.target.value)} />
      <p className="production-hint">{t('想要的畫面感覺也寫在這裡，例如日系雜誌、手寫筆記、霓虹街頭。', 'Describe the look here too, for example: Japanese magazine, handwritten notes, neon streets.')}</p>
      <PromptHistory projectId={projectId} csrf={csrf} kind="production" text={intent} onUse={setIntent} disabled={active || busy} />
      <h3 className="production-step"><span>2</span>{t('選樣板', 'Template')}</h3>
      {active && production ? <p className="skill-picker-active">{t('本次使用的剪輯樣板：', 'Template for this film: ')}<strong>{production.skill.name}</strong></p>
        : skills.length > 0 && <SkillPicker skills={skills} skillId={skillId} templateId={templateId} disabled={busy} editingIds={editingIds} onEditing={setEditingIds} onChoose={(choice) => {
          setSkillId(choice.skillId); setTemplateId(choice.templateId); setVisualStyleId(choice.visualStyleId); setFontStyleId(choice.fontStyleId); setAspect(choice.aspectRatio ?? '16:9')
          if (choice.defaultDurationSeconds && choice.defaultDurationSeconds % 60 === 0) setTargetMinutes(String(choice.defaultDurationSeconds / 60))
        }} />}
      <h3 className="production-step"><span>3</span>{t('畫面比例', 'Shape')}</h3>
      <AspectPicker value={active ? production?.intent.aspect_ratio ?? '16:9' : aspect} disabled={active || busy} onChange={setAspect} />
      <h3 className="production-step"><span>4</span>{t('片長與配樂', 'Length and music')}</h3>
      <label htmlFor="production-duration">{t('片長（分鐘）', 'Length (minutes)')}</label>
      <input id="production-duration" type="number" min={0.5} max={20} step="any" inputMode="decimal"
        value={active ? Number(production?.intent.target_duration_seconds ?? 60) / 60 : targetMinutes}
        disabled={active || busy} aria-describedby="production-duration-hint" aria-invalid={!active && !durationValid}
        onChange={(event) => setTargetMinutes(event.target.value)} />
      <p id="production-duration-hint" className={!active && !durationValid ? 'production-hint is-error' : 'production-hint'} role={!active && !durationValid ? 'alert' : undefined}>
        {!active && !durationValid ? t('請輸入 0.5–20 分鐘。', 'Enter 0.5 to 20 minutes.') : t('0.5–20 分鐘，可以有小數，例如 1.5。', '0.5 to 20 minutes; decimals are fine, like 1.5.')}</p>
      <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={setMusicId} disabled={active || busy} />
      {!sourceReady && <p className="inline-message" role="status">{t('讀不到毛片資料夾。回到「素材」確認磁碟有接上，再開始製作。', 'The footage folder cannot be read. Check the drive is connected on the Footage page, then start.')}</p>}
      {!active && <div className="production-start">
        <h3 className="production-step"><span>5</span>{t('開始製作', 'Start')}</h3>
        <p>{production ? t('會另外做一支新影片，目前這支會保留。', 'This makes a separate new film; the current one is kept. ') : ''}{durationValid ? t(`片長約 ${clock(targetDuration)}；越長，需要的時間和 AI 額度越多。`, `About ${clock(targetDuration)} long; longer films take more time and AI usage.`) : ''}</p>
        <PowerNotice csrf={csrf} />
        <label className="consent-check"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
          <span>{t(`同意使用 ${provider.name} 的額度製作，需要時會下載語音模型和有授權的配樂。影片和聲音都留在你的電腦上。`,
          `I agree to use my ${provider.name} usage for this. Clipen downloads a speech model and licensed music when needed; your video and sound stay on your computer.`)}</span></label>
        <button className="button primary" disabled={busy || loading || connectionError || !sourceReady || !consent || !intent.trim() || !durationValid || skills.length === 0} onClick={() => void start()}>{busy ? t('正在啟動…', 'Starting…') : t('開始製作', 'Start')}</button>
      </div>}
    </div></details>}
    {status?.result && status.result.run_id !== status.latest_run?.run_id && <details className="production-output">
      <summary>{t('上一次完成的版本', 'The last finished version')}</summary>
      <p>{t('這版已保留供比較，仍需依實際觀看結果驗收。', 'Kept for comparison; judge it by watching it.')}</p>
      {status.result.preview_url && <video controls preload="metadata" src={status.result.preview_url} aria-label={t('上一次完成版本', 'The last finished version')} />}
      {status.result.export_url && <a href={status.result.export_url} download>{t('下載這版可編輯時間軸', 'Download its editable timeline')}</a>}
    </details>}
  </section>
}
