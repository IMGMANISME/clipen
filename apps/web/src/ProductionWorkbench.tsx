import { plural, t } from './i18n'
import { PowerNotice } from './PowerNotice'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { convertResolveTitles, exportProduction, getResolveTimelineStatus, exportToResolve, getProductionWorkbench, refineProduction, renderProduction, restoreProduction, editComponent, editComponentLook, removeComponent } from './api'
import type { FilmPreview, FilmVersion, ProductionWorkbenchState, ResolveExport, ResolveTimelineStatus } from './api'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { usePromptDraft } from './usePromptDraft'
import { ReviewNotes } from './ReviewNotes'
import { ComponentLooks } from './ComponentLooks'
import { ChangeReportView } from './ChangeReportView'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'
import { clock, composePrompt, usageText, versionTitle, when } from './reviewModel'
import { providerName, useProvider } from './providerContext'

type Props = { visible: boolean; runProvider?: string; projectId: string; csrf: string; runId: string; revisionId: string; active: boolean; onChanged: () => void; musicId: string; previews: Array<FilmPreview | null | undefined>; onMusicChange: (id: string) => void
  aiReview?: { revision_id: string; total: number; unreviewed_item_ids: string[] } | null }
const MAX_INSTRUCTION = 8000
// The DaVinci Resolve export is hidden for now; set this to true to offer it in the 匯出 menu again.
const RESOLVE_EXPORT = false

/** Review the film: watch, note, reword graphics, and hand the notes to the AI. Everything else waits in menus. */
export function ProductionWorkbench({ visible, projectId, csrf, runId, revisionId, active, onChanged, musicId, onMusicChange, previews, runProvider, aiReview = null }: Props) {
  const provider = useProvider()
  // A revision may hand the draft to the AI Clipen was started with.
  const switching = Boolean(runProvider && provider.id && runProvider !== provider.id)
  const [data, setData] = useState<ProductionWorkbenchState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [instruction, setInstruction] = usePromptDraft(projectId, 'refinement', '', runId)
  const [consent, setConsent] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [noteOpen, setNoteOpen] = useState(false)
  const [resolved, setResolved] = useState<ResolveExport | null>(null)
  const [timeline, setTimeline] = useState<ResolveTimelineStatus | null>(null)
  const [exporting, setExporting] = useState(false)
  const [compare, setCompare] = useState<FilmVersion | null>(null)
  const [returning, setReturning] = useState<FilmVersion | null>(null)
  const [reading, setReading] = useState<FilmVersion | null>(null)
  // The side panel with the AI's report and the notes folds away so the film can take the width.
  const [side, setSide] = useState(() => { try { return localStorage.getItem('clipen:review-side') !== 'closed' } catch { return true } })
  function showSide(open: boolean) { setSide(open); try { localStorage.setItem('clipen:review-side', open ? 'open' : 'closed') } catch { /* Opens again next time. */ } }
  // The AI's report on its latest change shows until it has been read, once per version.
  const readKey = `clipen:report-read:${projectId}:${runId}`
  const [read, setRead] = useState<string | null>(() => { try { return localStorage.getItem(readKey) } catch { return null } })
  function markRead(id: string) { setRead(id); try { localStorage.setItem(readKey, id) } catch { /* Shown again next time; harmless. */ } }
  useEffect(() => {
    let disposed = false
    void getProductionWorkbench(projectId, runId).then((next) => { if (!disposed) { setData(next); setResolved(null); setCompare(null) } }).catch((e) => { if (!disposed) setError(String(e)) })
    return () => { disposed = true }
  }, [projectId, runId, revisionId])
  useEffect(() => { if (!message) return; const timer = window.setTimeout(() => setMessage(''), 4000); return () => window.clearTimeout(timer) }, [message])
  // Note times are positions in the current version, so review only a film rendered from it.
  const revision = data?.revision.revision_id
  const video = previews.find((preview) => preview?.state === 'succeeded' && preview.revision_id === revision) ?? null
  const job = previews.find((preview) => preview && preview.revision_id === revision && ['queued', 'running'].includes(preview.state)) ?? null
  const rendering = Boolean(job)
  // Changing the film while its new version renders would make that render stale at once, so wait.
  const locked = busy || active || rendering
  const notes = data?.references?.items ?? []
  const prompt = data ? composePrompt(instruction, notes, data.revision.timeline) : ''
  const current = data?.history.find((version) => version.revision_id === revision)
  const fresh = current && current === data?.history[0] && current.kind === 'ai_complete' && current.report && read !== current.revision_id ? current : null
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
  function send() {
    if (!data) return
    // The notes travel as structured data too, so a very long list can fall back to the overall request.
    const text = prompt.length <= MAX_INSTRUCTION ? prompt : t(`${instruction.trim() || '請依審片注記修改目前影片，其他部分保留。'}\n\n（共 ${notes.length} 筆審片注記，詳見附帶的注記資料。）`,
      `${instruction.trim() || 'Change the current film as the review notes say; keep everything else.'}\n\n(${notes.length} review notes; see the attached note data.)`).slice(0, MAX_INSTRUCTION)
    setConfirming(false)
    void action(async () => { await refineProduction(csrf, projectId, runId, data.revision.revision_id, text, musicId || undefined, data.references?.version ?? 0); setInstruction(''); setConsent(false) }, t('AI 開始修改了。', 'The AI has started on your changes.'))
  }
  // A hand edit renders its new version right away, so the player shows the change without another click.
  async function renderAfter(edit: Promise<unknown>) {
    const result = await edit as { revision?: { revision_id?: string } }
    const next = result.revision?.revision_id
    if (next) await renderProduction(csrf, projectId, runId, next).catch(() => { /* The render button stays available. */ })
  }
  function render() {
    if (data) void action(() => renderProduction(csrf, projectId, runId, data.revision.revision_id), t('開始輸出這一版，好了就能播放。', 'Rendering this version; it plays once it is ready.'))
  }
  function exportResolve() {
    setExporting(true)
    void action(async () => { try { setResolved(await exportToResolve(csrf, projectId, runId)); setTimeline(null) } finally { setExporting(false) } }, t('已匯出，Finder 打開了匯出的資料夾。', 'Exported. Finder opened the export folder.'))
  }
  function convertTitles() {
    if (!resolved) return
    void action(async () => { await convertResolveTitles(csrf, projectId, runId, resolved.folder); setTimeline(await getResolveTimelineStatus(csrf, projectId, runId, resolved.folder)) }, t('可改字的時間線做好了。', 'The timeline with editable text is ready.'))
  }
  function downloadData() {
    void action(async () => {
      const result = await exportProduction(csrf, projectId, runId)
      const link = document.createElement('a'); link.href = result.download_url; link.download = ''; link.click()
    }, t('剪輯資料開始下載。', 'The edit data is downloading.'))
  }
  // While the Resolve steps are open, keep checking for the .drt saved in Resolve so the person sees it land.
  useEffect(() => {
    if (!resolved || !resolved.editable_overlays || !visible) return
    let disposed = false
    const check = () => void getResolveTimelineStatus(csrf, projectId, runId, resolved.folder).then((next) => { if (!disposed) setTimeline(next) }).catch(() => { /* Keep the last status. */ })
    check()
    const timer = window.setInterval(check, 3000)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [resolved, visible, csrf, projectId, runId])

  function returnTo(version: FilmVersion) {
    if (!data) return
    setReturning(null)
    void action(() => restoreProduction(csrf, projectId, runId, data.revision.revision_id, version.revision_id), t(`已回到${when(version.created_at)} 的樣子。`, `Back to ${when(version.created_at)}.`)).then((ok) => { if (ok) setCompare(null) })
  }
  const comparing = compare?.preview_url ? <div className="rv-compare">
    <video key={compare.preview_url} controls autoPlay preload="metadata" src={compare.preview_url} aria-label={t(`${when(compare.created_at)} 的影片`, `The film from ${when(compare.created_at)}`)} />
    <div className="rv-compare-bar"><span>{t('正在看', 'Watching the film from ')}<strong>{when(compare.created_at)}</strong>{t(`的影片：${versionTitle(compare)}。現在的影片不受影響。`, `: ${versionTitle(compare)}. The current film is not affected.`)}</span>
      <button type="button" className="button secondary" disabled={locked} onClick={() => setReturning(compare)}>{t('回到這裡', 'Go back to this')}</button>
      <button type="button" className="button ghost" onClick={() => setCompare(null)}>{t('回到現在', 'Back to now')}</button></div>
  </div> : undefined

  return <section className="rv" aria-label={t('審片修改', 'Review')}>
    <header className="rv-bar">
      <div className="rv-title"><h3>{t('審片', 'Review')}</h3>{data && <span>{current ? t(`已儲存 · ${when(current.created_at)}`, `Saved · ${when(current.created_at)}`) : t('目前的影片', 'Current film')} · {clock(seconds)}</span>}</div>
      <div className="rv-tools">
        <button type="button" className="button secondary rv-side-toggle" aria-pressed={side} onClick={() => showSide(!side)}><StudioIcon name="sidebar" size={16} />{side ? t('收起側欄', 'Hide panel') : t(`顯示側欄${notes.length ? `（${notes.length}）` : ''}`, `Show panel${notes.length ? ` (${notes.length})` : ''}`)}</button>
        {data && !video && !rendering && <button type="button" className="button primary" disabled={locked} onClick={render}>{t('輸出這一版', 'Render this version')}</button>}
        <Menu label={t('元件外觀', 'Graphic looks')} disabled={!data}>{() => <ComponentLooks looks={data?.component_editing?.looks ?? []} fonts={data?.component_editing?.font_choices ?? []} disabled={locked}
          onSave={(lookId, change) => action(() => renderAfter(editComponentLook(csrf, projectId, runId, data!.revision.revision_id, { look_id: lookId, ...change })), t('外觀換好了，正在輸出新影片。', 'Look changed; rendering the new film.'))} />}</Menu>
        <Menu label={t('修改紀錄', 'History')} disabled={!data}>{(close) => <>{data?.ai_usage && <p className="rv-usage-total" title={usageText(data.ai_usage).detail}>{t('這部片 AI 總用量 ', 'AI usage for this film: ')}<strong>{usageText(data.ai_usage).short}</strong><span>{usageText(data.ai_usage).detail}</span></p>}
          <ol className="rv-versions" aria-label={t('修改紀錄，最新的在最上面', 'History, newest first')}>{data?.history.map((version, index) => {
          const now = index === 0 && version.revision_id === revision
          const same = !now && version.revision_id === revision
          return <li key={`${version.revision_id}-${version.created_at}`} className={now ? 'is-current' : ''}>
            <div><span className="rv-version-time">{now && <em>{t('現在', 'Now')}</em>}{when(version.created_at)}{version.duration_seconds != null ? ` · ${clock(version.duration_seconds)}` : ''}</span>
              <strong title={versionTitle(version)}>{versionTitle(version)}</strong>
              {version.kind !== 'manual' && version.kind !== 'restore' && version.changes && <small>{version.changes}</small>}
              {version.report && <button type="button" className="rv-text-button rv-report-open" onClick={() => { close(); setReading(version) }}>{t('看 AI 的修改說明', "Read the AI's report")}</button>}
              <small className="rv-usage" title={version.usage ? usageText(version.usage).detail : undefined}>{(version.kind === 'ai_complete' || version.kind === 'ai_partial')
                ? version.usage ? t(`AI 用量：${usageText(version.usage).short}`, `AI usage: ${usageText(version.usage).short}`) : t('AI 用量沒有記錄', 'AI usage not recorded')
                : t('手動，不用 AI 額度', 'By hand; no AI usage')}</small></div>
            {!now && <div className="rv-row">
              {same ? <span className="rv-version-same">{t('和現在一樣', 'Same as now')}</span> : <>
                {version.preview_url && <button type="button" className="rv-text-button" onClick={() => { setCompare(version); close() }}>{t('看看', 'Watch')}</button>}
                <button type="button" className="rv-text-button" disabled={locked} onClick={() => { close(); setReturning(version) }}>{t('回到這裡', 'Go back to this')}</button></>}
            </div>}
          </li>
        })}</ol></>}</Menu>
        <Menu label={exporting ? t('匯出中…', 'Exporting…') : t('下載影片', 'Download')} icon="download" primary disabled={!data || exporting}>{(close) => <div className="rv-menu-list">
          {RESOLVE_EXPORT && <button type="button" disabled={busy || active} onClick={() => { close(); exportResolve() }}><strong>DaVinci Resolve</strong><span>{t('自己動手細剪，素材、元件和配樂一起帶過去', 'Fine-cut it yourself; footage, graphics and music come along')}</span></button>}
          {video && <a href={video.media_url} download onClick={close}><strong>{t('下載這一版影片', 'Download this film')}</strong><span>MP4</span></a>}
          <button type="button" disabled={busy || active} onClick={() => { close(); downloadData() }}><strong>{t('剪輯資料', 'Edit data')}</strong><span>{t('JSON，給開發或備份用', 'JSON, for developers or backup')}</span></button>
        </div>}</Menu>
      </div>
    </header>
    {job && <RenderStatus job={job} playing={playable ? (earlierVersion ? t(`${when(earlierVersion.created_at)} `, when(earlierVersion.created_at)) : t('上一版', 'the previous version')) : null} />}
    {data && !video && !rendering && playable && <p className="rv-stale">{t(`現在播的是${earlierVersion ? `${when(earlierVersion.created_at)} ` : '上一版'}的影片，還看不到剛改的地方。按「輸出這一版」更新。`,
      `This plays the film from ${earlierVersion ? when(earlierVersion.created_at) : 'the previous version'}, without your latest change. Press “Render this version” to update it.`)}</p>}
    {error && <p className="rv-alert" role="alert">{error}<button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setError('')}>×</button></p>}
    {message && <p className="rv-toast" role="status">{message}</p>}
    {data && <ReviewNotes side={side} report={fresh?.report && <section className="rv-report" aria-label={t('AI 這次的修改說明', "The AI's report on this change")}>
      <div className="rv-report-head"><strong>{t('AI 這次的修改說明', "The AI's report on this change")}</strong><span>{when(fresh.created_at)}</span>
        <button type="button" className="rv-icon" aria-label={t('知道了', 'Got it')} onClick={() => markRead(fresh.revision_id)}>×</button></div>
      <ChangeReportView report={fresh.report} />
      <div className="rv-row"><button type="button" className="button ghost" onClick={() => markRead(fresh.revision_id)}>{t('知道了', 'Got it')}</button></div>
    </section>} composer={<footer className="rv-composer">
      {active ? <p className="rv-working"><span className="rv-pulse" />{t('AI 正在修改這支片，好了會自動更新。', 'The AI is changing this film; it updates here when done.')}</p>
        : rendering ? <p className="rv-working"><span className="rv-spinner" aria-hidden="true" />{t('新影片輸出中。完成後就能繼續修改或交給 AI；這段時間可以看片、記注記。', 'A new film is rendering. Once it is done you can edit or hand it to the AI; meanwhile, watch and take notes.')}</p> : <>
        <textarea aria-label={t('這一版還要怎麼改？', 'What else should change?')} rows={1} value={instruction} maxLength={MAX_INSTRUCTION} onChange={(e) => setInstruction(e.target.value)}
          placeholder={notes.length ? t(`還有其他想法嗎？（可不填，${notes.length} 筆注記會一起交給 AI）`, `Anything else? (Optional; your ${notes.length} ${plural(notes.length, 'note goes', 'notes go')} to the AI too)`)
            : t('這一版還要怎麼改？例如：節奏再快一點，早餐段落縮短', 'What else should change? For example: faster pace, shorter breakfast part')} />
        <Menu label={t('配樂', 'Music')} disabled={busy} up>{() => <div className="rv-music">
          <ProductionMusicPicker projectId={projectId} csrf={csrf} value={musicId} onChange={onMusicChange} disabled={busy} defaultLabel={t('沿用目前配樂', 'Keep the current music')} /></div>}</Menu>
        <button type="button" className="button primary" disabled={busy || noteOpen || !prompt} title={noteOpen ? t('先記下或取消正在寫的注記', 'Save or cancel the note you are writing first') : undefined} onClick={() => setConfirming(true)}>{t('交給 AI 修改', 'Hand to the AI')}</button>
      </>}
    </footer>} unreviewed={aiReview && aiReview.revision_id === revision ? aiReview.unreviewed_item_ids : []} visible={visible} projectId={projectId} csrf={csrf} runId={runId} data={data} video={playable} disabled={busy || active} locked={rendering ? t('新影片輸出中，完成後才能再修改元件。', 'A new film is rendering; graphics can be edited again once it is done.') : undefined} stage={comparing}
      onChanged={(references) => setData((value) => value ? { ...value, references } : value)} onDirty={setNoteOpen}
      onSaveComponent={(draft) => action(() => renderAfter(editComponent(csrf, projectId, runId, data.revision.revision_id, draft)), t('存好了，正在輸出新影片。', 'Saved; rendering the new film.'))}
      onRemoveComponent={(elementId) => action(() => renderAfter(removeComponent(csrf, projectId, runId, data.revision.revision_id, elementId)), t('元件刪掉了，正在輸出新影片。可以從「版本」還原。', 'Graphic removed; rendering the new film. You can bring it back from History.'))} />}
    <Dialog open={confirming} label={t('交給 AI 修改', 'Hand to the AI')} onClose={() => setConfirming(false)}>
      <h3>{t(`交給 ${provider.name} 修改`, `Hand to ${provider.name}`)}</h3>
      <p>{t(`${notes.length ? `${notes.length} 筆注記${instruction.trim() ? '和你的說明' : ''}` : '你的說明'}會交給 ${provider.name}，從現在的影片繼續改。現在這版會留在修改紀錄裡，隨時可以回來。`,
        `${notes.length ? `Your ${notes.length} ${plural(notes.length, 'note', 'notes')}${instruction.trim() ? ' and your words' : ''}` : 'Your words'} go to ${provider.name}, who carries on from the current film. This version stays in History; you can come back to it any time.`)}</p>
      {switching && <p className="rv-note">{t(`這支片原本由 ${providerName(runProvider)} 製作，這次改由 ${provider.name} 接手。`, `${providerName(runProvider)} made this film; ${provider.name} takes over this time.`)}</p>}
      <PowerNotice />
      <label className="consent-check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />{t(`同意使用 ${provider.name} 的額度`, `I agree to use my ${provider.name} usage`)}</label>
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={() => setConfirming(false)}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={!consent || busy} onClick={send}>{t('開始修改', 'Start')}</button></div>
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
          <button type="button" className="button primary" disabled={locked} onClick={() => returnTo(returning)}>{t('回到這裡', 'Go back to this')}</button></div>
      </>}
    </Dialog>
    <Dialog open={Boolean(resolved)} label={t('到 DaVinci Resolve 繼續剪', 'Continue in DaVinci Resolve')} onClose={() => setResolved(null)}>
      {resolved && <>
        <h3>{t('到 DaVinci Resolve 繼續剪', 'Continue in DaVinci Resolve')}</h3>
        <p className="rv-path">{resolved.folder}</p>
        <ol className="rv-steps">
          <li>{t('在 Resolve 選「檔案 › 匯入 › 時間線…」，選資料夾裡的 .fcpxml。', 'In Resolve choose File › Import › Timeline… and pick the .fcpxml in the folder.')}</li>
          <li>{t('如果說找不到素材，按「Locate」，選毛片資料夾。', 'If it cannot find the footage, press Locate and choose the footage folder.')}</li>
          {resolved.captions > 0 && <li>{t('再選「檔案 › 匯入 › 字幕…」，選「字幕.srt」，拖到字幕軌。', 'Then choose File › Import › Subtitle…, pick 字幕.srt and drag it onto the subtitle track.')}</li>}
        </ol>
        {resolved.editable_overlays > 0 && <details className="rv-resolve-titles"><summary>{t('也想在 Resolve 改元件的字', 'To edit the graphics’ text in Resolve too')}</summary>
          <ol className="rv-steps">
            <li>{t('在 Resolve 選「檔案 › 匯出 › 時間線…」，存成 .drt。', 'In Resolve choose File › Export › Timeline… and save a .drt.')}</li>
            <li>{t('Clipen 會做好一份「（可改字）」的 .drt，匯入它就能改字。', 'Clipen makes an “(editable text)” .drt; import it to edit the text.')}</li>
          </ol>
          <ResolveTimeline status={timeline} disabled={busy || active} onConvert={convertTitles} />
        </details>}
        {resolved.notes.length > 0 && <details><summary>{t(`要留意的地方（${resolved.notes.length}）`, `Things to watch (${resolved.notes.length})`)}</summary><ul>{resolved.notes.map((note) => <li key={note}>{note}</li>)}</ul></details>}
        <div className="rv-row rv-dialog-actions"><button type="button" className="button primary" onClick={() => setResolved(null)}>{t('好', 'OK')}</button></div>
      </>}
    </Dialog>
  </section>
}

/** How far the new film has come, and roughly how long is left, while the page waits for it. */
function RenderStatus({ job, playing }: { job: FilmPreview; playing: string | null }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer) }, [])
  const progress = job.state === 'running' ? Math.max(0, Math.min(1, job.progress)) : 0
  const started = Date.parse(job.started_at ?? job.created_at)
  const elapsed = Number.isFinite(started) ? Math.max(0, (now - started) / 1000) : 0
  // Only guess once there is enough progress to guess from.
  const left = progress > .08 && elapsed > 3 ? Math.max(1, Math.round(elapsed * (1 - progress) / progress)) : null
  const remaining = left === null ? t('正在估算時間', 'Estimating time') : left < 60 ? t(`約剩 ${left} 秒`, `about ${left}s left`) : t(`約剩 ${Math.ceil(left / 60)} 分鐘`, `about ${Math.ceil(left / 60)} min left`)
  return <div className="rv-render" role="status" aria-live="polite">
    <div className="rv-render-head"><span className="rv-spinner" aria-hidden="true" />
      <strong>{job.state === 'queued' ? t('準備輸出新影片…', 'Getting ready to render…') : t('正在輸出新影片', 'Rendering the new film')}</strong>
      {job.state === 'running' && <span>{job.stage ? `${job.stage} · ` : ''}{Math.round(progress * 100)}% · {remaining}</span>}</div>
    <div className="rv-render-bar" aria-hidden="true"><i style={{ width: `${Math.max(3, progress * 100)}%` }} /></div>
    <p>{t(`${playing ? `先播${playing}的影片，` : ''}完成後會自動換成新影片。輸出期間先不能修改影片，可以繼續看片、記注記。`,
      `${playing ? `Playing the film from ${playing} for now; ` : ''}the new film replaces it when done. You cannot change the film while it renders, but you can watch and take notes.`)}</p>
  </div>
}

/** A button that opens a small panel, closed by clicking outside or pressing Escape. */
function Menu({ label, icon, primary, disabled, up, children }: { label: string; icon?: StudioIconName; primary?: boolean; disabled?: boolean; up?: boolean; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', away); document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', escape) }
  }, [open])
  return <div className="rv-menu" ref={root}>
    <button type="button" className={`button ${primary ? 'primary' : 'secondary'}`} aria-expanded={open} disabled={disabled} onClick={() => setOpen(!open)}>{icon && <StudioIcon name={icon} size={16} />}{label}<span className="rv-caret" aria-hidden="true" /></button>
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

const fileName = (path: string) => path.split('/').pop() ?? path
/** Whether Clipen has found the .drt saved in Resolve, and where it looks while it has not. */
function ResolveTimeline({ status, disabled, onConvert }: { status: ResolveTimelineStatus | null; disabled: boolean; onConvert: () => void }) {
  if (!status) return <p className="rv-hint" role="status">{t('正在找 Resolve 存出的 .drt…', 'Looking for the .drt saved from Resolve…')}</p>
  if (status.state === 'converted' && status.converted) return <p className="resolve-timeline is-ready" role="status">{t(`做好了：「${fileName(status.converted)}」，在匯出的資料夾裡。`, `Done: “${fileName(status.converted)}” is in the export folder.`)}</p>
  if (status.state === 'found' && status.source) return <div className="resolve-timeline" role="status">
    <p>{t(`找到「${fileName(status.source)}」，正在轉成可改字的版本。沒自動完成的話按這裡：`, `Found “${fileName(status.source)}”; converting it to editable text. If that does not finish by itself, press this:`)}</p>
    <button type="button" className="button ghost" disabled={disabled} onClick={onConvert}>{t('轉成可改字的版本', 'Convert to editable text')}</button>
  </div>
  return <div className="resolve-timeline" role="status">
    <p>{t('還沒找到 .drt。存到下面任一個地方就行：', 'No .drt yet. Save it in any of these places:')}</p>
    <ul>{status.folders.map((folder) => <li key={folder.path}>{folder.label}<small>{folder.path}</small></li>)}</ul>
  </div>
}
