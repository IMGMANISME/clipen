import { PowerNotice } from './PowerNotice'
import { useEffect, useRef, useState } from 'react'
import { cancelEditAgent, getEditAgent, getProductionSkills, resumeProduction, startProduction } from './api'
import type { EditAgentStatus, ProductionSkill } from './api'
import { ProductionStatusPanel } from './ProductionStatusPanel'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { ProductionWorkbench } from './ProductionWorkbench'
import { PromptHistory } from './PromptHistory'
import { SkillPicker } from './SkillPicker'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'
import { usePromptDraft } from './usePromptDraft'
import { useProvider } from './providerContext'
import { clock, when } from './reviewModel'

type Props = { projectId: string; csrf: string; brief: string; sourceReady: boolean }

export function ProductionSection({ projectId, csrf, brief, sourceReady }: Props) {
  const provider = useProvider()
  const [skills, setSkills] = useState<ProductionSkill[]>([])
  const [musicId, setMusicId] = useState('')
  const [skillId, setSkillId] = useState('travel-program')
  const [visualStyleId, setVisualStyleId] = useState('tpl-travel-vlog')
  const [templateId, setTemplateId] = useState('travel-vlog')
  const [fontStyleId, setFontStyleId] = useState('variety-tw')
  const [targetMinutes, setTargetMinutes] = useState('10')
  const targetDuration = Math.round(Number(targetMinutes) * 60)
  const durationValid = targetMinutes.trim() !== '' && Number.isFinite(targetDuration) && targetDuration >= 30 && targetDuration <= 1200
  const [intent, setIntent] = usePromptDraft(projectId, 'production', brief || '以人物對話與實際體驗串起一段旅遊節目，有清楚故事、節目字幕、配樂、適合的轉場、節目主標、動態大字與有設計感的畫面內動畫。保留人物與現場，不使用獨立字卡代替敘事。')
  const [status, setStatus] = useState<EditAgentStatus | null>(null)
  const [consent, setConsent] = useState(false)
  const [briefOpen, setBriefOpen] = useState(false)
  const [view, setView] = useState<'overview' | 'edit' | 'new'>('overview')
  const [showDraft, setShowDraft] = useState(false)
  const overviewPlayer = useRef<HTMLVideoElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [connectionError, setConnectionError] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const active = Boolean(status?.latest_run && ['queued', 'running'].includes(status.latest_run.state))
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
    setBusy(true); setError(null)
    try {
      await startProduction(csrf, projectId, skillId, intent, visualStyleId, fontStyleId, targetDuration, musicId || undefined, templateId || undefined)
      setStatus(await getEditAgent(projectId)); setConsent(false); setBriefOpen(false); setView('overview')
    } catch (caught) {
      setConnectionError(true)
      setError(caught instanceof Error ? caught.message : '無法確認是否已啟動，正在重新讀取狀態。')
    } finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function resume() {
    if (!status?.latest_run || busy || active) return
    setBusy(true); setError(null)
    try {
      await resumeProduction(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId)); setBriefOpen(false); setView('overview')
    } catch (caught) { setError(caught instanceof Error ? caught.message : '無法接續製作。') }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function cancel() {
    if (!status?.latest_run || busy) return
    setBusy(true); setError(null)
    try {
      await cancelEditAgent(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId))
    } catch (caught) { setError(caught instanceof Error ? caught.message : '無法取消製作。') }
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
  const components = timeline?.tracks.filter((track) => track.track_id === 'program-components' || track.track_id.startsWith('program-components-')).reduce((total, track) => total + track.items.length, 0) ?? 0
  const captions = timeline?.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.length ?? 0
  const duration = timeline ? timeline.duration_frames * timeline.frame_rate.den / timeline.frame_rate.num : 0
  useEffect(() => { if (view !== 'overview') overviewPlayer.current?.pause() }, [view])

  function reuseSettings() {
    if (!production) return
    const style = production.skill.selected_visual_style_id ?? 'tpl-travel-vlog'
    const owner = skills.find((s) => s.skill_id === production.skill.skill_id) ?? skills.find((s) => s.visual_styles?.some((v) => v.visual_style_id === style))
    if (!owner) { setError('目前影片的樣板已無法用於新製作，請選擇其他樣板。'); return }
    setSkillId(owner.skill_id); setVisualStyleId(style)
    setTemplateId(owner.templates?.find((t) => t.visual_style_id === style)?.template_id ?? '')
    setFontStyleId(production.skill.selected_font_style_id ?? 'default')
    setTargetMinutes(String(Number(((production.intent.target_duration_seconds ?? 60) / 60).toFixed(3))))
    setIntent(production.intent.brief); setMusicId(production.intent.music_choice?.asset_id ?? ''); setConsent(false)
  }

  return <section className="production-workspace" aria-labelledby="production-heading" onPlayCapture={(event) => {
    event.currentTarget.querySelectorAll('video').forEach((video) => { if (video !== event.target) video.pause() })
  }}>
    <h2 id="production-heading" className="sr-only">AI 節目製作</h2>
    {production && <nav className="studio-view-nav" aria-label="製作工作區">{([
      ['overview', '影片總覽', 'play'], ['edit', '審片修改', 'edit'], ['new', '新片設定', 'plus'],
    ] as const).map(([id, label, icon]) => <button key={id} type="button" aria-pressed={view === id} onClick={() => { setView(id); if (id === 'new') setBriefOpen(true) }}><StudioIcon name={icon as StudioIconName} />{label}</button>)}</nav>}
    {error && <p className="inline-message error" role="alert">{error}</p>}
    {loading && <p role="status">正在讀取製作工作…</p>}
    {connectionError && <div className="production-connection-notice" role="status"><strong>暫時讀不到最新製作狀態</strong>
      <p>以下保留上次讀取的資料；這不代表 AI 已停止。正在自動重新連線。</p>
      <button type="button" className="button secondary" onClick={() => setRefreshKey((value) => value + 1)}>立即重試連線</button>
    </div>}
    {status?.production && (view === 'overview' || active || ['failed', 'interrupted'].includes(run?.state ?? '')) && <ProductionStatusPanel status={status} busy={busy} compact={view !== 'overview'}
      onView={() => setView('overview')} onRefine={timeline && timeline.duration_frames > 0 ? () => setView('edit') : undefined} onResume={() => void resume()} onCancel={() => void cancel()} onRefresh={() => setRefreshKey((value) => value + 1)}
      onEdit={() => {
        setConsent(false); setBriefOpen(true); setView('new')
        window.requestAnimationFrame(() => document.getElementById('production-intent')?.focus())
      }} />}
    {production && <div className="production-output studio-screen" id="production-output" tabIndex={-1} hidden={view !== 'overview'}>
      <div className="screen-heading"><h3>你的影片</h3><span className="studio-version">{Math.floor(duration / 60)}:{String(Math.round(duration % 60)).padStart(2, '0')}</span></div>
      {preview?.state === 'succeeded' ? <>
        {/* One line says which film is playing, why it may not be the newest, and how to switch. */}
        <div className={`film-version-bar ${viewingDraft ? 'is-draft' : ''}`} role="status">
          <span className="film-version-now">正在看：<strong>{viewingDraft ? `未完成的草稿${draft?.version?.kind === 'ai_partial' ? `（${draft.version.label}）` : ''}`
            : finished && preview === finished ? `完成的版本${finished.version ? `（${finished.version.label}）` : ''}` : preview.stale || showingPreviousPreview ? '先前的版本' : '目前的預覽'}</strong>
            {shownVersion && <small>{when(shownVersion.created_at)}</small>}</span>
          <span className="film-version-why">{viewingDraft ? (active ? 'AI 還在製作，畫面可能只改了一部分。' : 'AI 沒做完這一輪的檢查，畫面可能只改了一部分。')
            : draft ? (active ? 'AI 製作中，有一份新的草稿。' : '有一份比這版新、但還沒做完的草稿。')
            : showingPreviousPreview ? (latestPreview && ['queued', 'running'].includes(latestPreview.state) ? '新的影片正在輸出。' : '最新一次輸出沒有完成。')
            : preview.stale ? '之後的修改還沒輸出成影片。' : ''}</span>
          {viewingDraft && finished && <button type="button" className="button ghost" onClick={() => setShowDraft(false)}>回到完成的版本</button>}
          {!viewingDraft && draft && <button type="button" className="button ghost" onClick={() => setShowDraft(true)}>看草稿</button>}
        </div>
        <video ref={overviewPlayer} key={preview.render_id} controls preload="metadata" src={preview.media_url} aria-label="影片預覽" />
        <div className="screen-actions"><a className="button secondary" href={preview.media_url} download><StudioIcon name="download" />下載這版影片</a><button type="button" className="button primary" onClick={() => setView('edit')}><StudioIcon name="edit" />審片並記下修改</button></div>
      </> : <p>{preview && ['queued', 'running'].includes(preview.state) ? '正在合成預覽…' : preview?.state === 'failed' ? '這次預覽輸出失敗，草稿仍保留。' : 'AI 尚未產生可觀看預覽。'}</p>}
      <details className="production-film-info"><summary>影片資訊與配樂來源</summary>
        <p>{production.skill.name} · {production.skill.version}</p>
        <p>{duration.toFixed(1)} 秒 · {captions} 段字幕 · {components} 個畫面元件</p>
        <p>{production.draft.summary}</p>
      {production.production_contents?.music.map((music, index) => <div className="finishing-music-credit" key={`${music.name}-${index}`}>
        <strong>{music.role === 'music' ? '配樂' : '聲音素材'}：{music.name}</strong>
        <p>音源使用 {clock(music.source_offset_seconds ?? 0, true)}–{clock((music.source_offset_seconds ?? 0) + music.duration_seconds, true)}{music.source_duration_seconds != null ? `／原曲 ${clock(music.source_duration_seconds, true)}` : ''}</p>
        <p>{music.provenance.creator ? `作者：${music.provenance.creator} · ` : ''}{music.provenance.license === 'by' ? `CC BY ${music.provenance.license_version ?? ''}` : music.provenance.license === 'cc0' ? 'CC0' : music.provenance.license === 'user_supplied' ? '使用者提供' : music.provenance.license ?? '授權條件尚未取得'}</p>
        {music.provenance.attribution && <p>署名內容：{music.provenance.attribution}</p>}
        {music.provenance.changes && <p>使用方式：{music.provenance.changes}</p>}
        {music.provenance.source_url && <a href={music.provenance.source_url} target="_blank" rel="noreferrer">曲目來源</a>}{' '}
        {music.provenance.license_url && <a href={music.provenance.license_url} target="_blank" rel="noreferrer">授權條件</a>}
      </div>)}
      {production.export_url && <a className="button ghost" href={production.export_url} download>下載剪輯資料</a>}
      {run?.usage && <p>最近一次 AI 執行用量：輸入 {run.usage.input_tokens.toLocaleString()}、快取輸入 {run.usage.cached_input_tokens.toLocaleString()}、輸出 {run.usage.output_tokens.toLocaleString()} Tokens。</p>}
      {run && !run.usage && <p>實際 AI 用量尚未取得，不代表零用量。</p>}
      </details>
    </div>}
    {production && run && timeline && timeline.duration_frames > 0 && <div hidden={view !== 'edit'}><ProductionWorkbench key={run.run_id} visible={view === 'edit'} runProvider={run.provider} projectId={projectId} csrf={csrf} runId={run.run_id} revisionId={production.draft.revision_id} previews={[latestPreview, draft, finished, production.last_successful_preview]} aiReview={production.ai_review ?? null} active={active} onChanged={() => setRefreshKey((value) => value + 1)} musicId={musicId} onMusicChange={setMusicId} /></div>}
    {!loading && <details className="production-editor" hidden={Boolean(production) && view !== 'new'} open={!production || briefOpen}
      onToggle={(event) => setBriefOpen(event.currentTarget.open)}>
      <summary>{production ? active ? '本次製作需求' : '製作下一支影片' : '設定你的影片'}</summary>
      <div className="production-brief">
      {production && !active && <div className="production-reuse"><button type="button" className="button secondary" disabled={busy} onClick={reuseSettings}>沿用目前影片的設定</button></div>}
      <h3 className="production-step"><span>1</span>這次想做什麼影片？</h3>
      <textarea id="production-intent" aria-label="這次想做什麼影片？" value={active ? production?.intent.brief ?? intent : intent} maxLength={8000} rows={4} disabled={Boolean(active) || busy} onChange={(event) => setIntent(event.target.value)} />
      <p className="production-hint">想要的畫面感覺也寫在這裡，例如日系雜誌、手寫筆記、霓虹街頭。</p>
      <PromptHistory projectId={projectId} csrf={csrf} kind="production" text={intent} onUse={setIntent} disabled={active || busy} />
      <h3 className="production-step"><span>2</span>選樣板</h3>
      {active && production ? <p className="skill-picker-active">本次使用的剪輯樣板：<strong>{production.skill.name}</strong></p>
        : skills.length > 0 && <SkillPicker skills={skills} skillId={skillId} templateId={templateId} disabled={busy} onChoose={(choice) => {
          setSkillId(choice.skillId); setTemplateId(choice.templateId); setVisualStyleId(choice.visualStyleId); setFontStyleId(choice.fontStyleId)
          if (choice.defaultDurationSeconds && choice.defaultDurationSeconds % 60 === 0) setTargetMinutes(String(choice.defaultDurationSeconds / 60))
        }} />}
      <h3 className="production-step"><span>3</span>片長與配樂</h3>
      <label htmlFor="production-duration">片長（分鐘）</label>
      <input id="production-duration" type="number" min={0.5} max={20} step="any" inputMode="decimal"
        value={active ? Number(production?.intent.target_duration_seconds ?? 60) / 60 : targetMinutes}
        disabled={active || busy} aria-describedby="production-duration-hint" aria-invalid={!active && !durationValid}
        onChange={(event) => setTargetMinutes(event.target.value)} />
      <p id="production-duration-hint" className={!active && !durationValid ? 'production-hint is-error' : 'production-hint'} role={!active && !durationValid ? 'alert' : undefined}>
        {!active && !durationValid ? '請輸入 0.5–20 分鐘。' : '0.5–20 分鐘，可以有小數，例如 1.5。'}</p>
      <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={setMusicId} disabled={active || busy} />
      {!sourceReady && <p className="inline-message" role="status">讀不到毛片資料夾。回到「素材」確認磁碟有接上，再開始製作。</p>}
      {!active && <div className="production-start">
        <h3 className="production-step"><span>4</span>開始製作</h3>
        <p>{production ? '會另外做一支新影片，目前這支會保留。' : ''}{durationValid ? `片長約 ${clock(targetDuration)}；越長，需要的時間和 AI 額度越多。` : ''}</p>
        <PowerNotice />
        <label className="consent-check"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
          <span>同意使用 {provider.name} 的額度製作，需要時會下載語音模型和有授權的配樂。影片和聲音都留在你的電腦上。</span></label>
        <button className="button primary" disabled={busy || loading || connectionError || !sourceReady || !consent || !intent.trim() || !durationValid || skills.length === 0} onClick={() => void start()}>{busy ? '正在啟動…' : '開始製作'}</button>
      </div>}
    </div></details>}
    {status?.result && status.result.run_id !== status.latest_run?.run_id && <details className="production-output">
      <summary>上一次完成的版本</summary>
      <p>這版已保留供比較，仍需依實際觀看結果驗收。</p>
      {status.result.preview_url && <video controls preload="metadata" src={status.result.preview_url} aria-label="上一次完成版本" />}
      {status.result.export_url && <a href={status.result.export_url} download>下載這版可編輯時間軸</a>}
    </details>}
  </section>
}
