import { english, t } from './i18n'
import { useProvider } from './providerContext'
import { useEffect, useState } from 'react'
import { evidenceCommand, getEvidence } from './api'
import type { EvidenceItem, EvidenceSummary } from './api'

const states: Record<string, string> = english
  ? { running: 'Working', succeeded: 'Done', failed: 'Not finished', cancelled: 'Stopped', interrupted: 'Interrupted' }
  : { running: '處理中', succeeded: '已完成', failed: '未完成', cancelled: '已停止', interrupted: '已中斷' }
const errors: Record<string, string> = {
  evidence_disk_full: t('Clipen 儲存磁碟空間不足，請釋放空間後再試；毛片不會被刪除。', "Clipen's disk is full. Free some space and try again; your footage is not deleted."),
  source_changed: t('來源檔案已改變，請重新檢查素材。', 'The source file changed. Check the footage again.'),
  time_metadata_missing: t('缺少可靠的來源時間資訊，未推測時間位置。', 'There is no reliable source timing, so no time was guessed.'),
  frame_decode_failed: t('無法解碼畫面。', 'Could not decode the picture.'), scene_decode_failed: t('無法取得場景變化。', 'Could not read scene changes.'),
  frame_time_mapping_invalid: t('無法可靠對應來源時間，結果未採用。', 'Could not map to source time reliably; the result was not used.'),
  audio_decode_failed: t('無法解碼音訊。', 'Could not decode the audio.'), evidence_scope_changed: t('素材範圍已改變，請重新擷取。', 'The footage changed. Sample it again.'),
  outcome_unknown: t('中斷時無法確認 AI 是否完成；不會自動重送，可能已使用額度。', 'It stopped before Clipen could tell whether the AI finished. It is not resent automatically; usage may have been spent.'),
  controller_stopped: t('Clipen 已關閉，已完成的本機成果保留。', 'Clipen closed; finished local results are kept.'),
}
function timeAt(item: EvidenceItem, pts: string): string {
  if (!item.source) return t('時間未知', 'time unknown')
  const ticks = BigInt(pts) - BigInt(item.source.start_pts)
  const seconds = Number(ticks) * item.source.time_base.num / item.source.time_base.den
  return t(`${Math.round(seconds)} 秒`, `${Math.round(seconds)} s`)
}

export function EvidenceSection({ projectId, csrf, inventoryId }: { projectId: string; csrf: string; inventoryId: string }) {
  const provider = useProvider()
  const [summary, setSummary] = useState<EvidenceSummary | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [approvedItem, setApprovedItem] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)
  const [offset, setOffset] = useState(0)
  const running = summary?.latest?.state === 'running' || summary?.latest?.observations.some(o => o.state === 'running')
  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    async function refresh() {
      try {
        const next = await getEvidence(projectId, offset)
        if (!active) return
        setSummary(next)
        setError('')
        if (next.latest?.state === 'running' || next.latest?.observations.some(o => o.state === 'running')) {
          timer = setTimeout(() => void refresh(), 1500)
        }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : t('無法讀取分析狀態。', 'Could not read the analysis status.'))
      }
    }
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [projectId, inventoryId, running, retry, offset])
  async function act(action: 'start' | 'cancel' | 'resume' | 'observe', item?: string) {
    if (busy || !summary) return
    setBusy(true)
    setError('')
    try {
      const payload = action === 'start'
        ? { request_id: crypto.randomUUID(), expected_revision: summary.scope?.project_revision, scope_id: summary.scope?.scope_id }
        : action === 'observe'
          ? { run_id: summary.latest?.run_id, request_id: crypto.randomUUID(), item_key: item, consent: true }
          : { run_id: summary.latest?.run_id }
      await evidenceCommand(projectId, csrf, action, payload)
      setSummary(await getEvidence(projectId, offset))
      setApprovedItem(null)
      setRetry(v => v + 1)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t('操作失敗，請重新讀取狀態。', 'That failed. Read the status again.'))
    } finally { setBusy(false) }
  }
  const latest = summary?.latest
  const availableCalls = Math.max(0, (summary?.limits.ai_calls_per_run ?? 3) - (latest?.observations.length ?? 0))
  return <section className="analysis-section evidence-section" aria-labelledby="evidence-title">
    <div className="analysis-heading"><div><p className="eyebrow">{t('畫面與聲音取樣', 'Picture and sound samples')}</p><h2 id="evidence-title">{t('先看取樣，再決定是否交給 AI', 'See the samples, then decide whether to show the AI')}</h2></div></div>
    <p>{t('在本機取樣代表畫面與音量，不花 AI 額度，也不改動毛片。這一頁可以跳過：AI 剪片時會自己看素材，這裡只是讓你先看一眼。', 'Samples key frames and loudness on this Mac; no AI usage, and your footage is untouched. You can skip this page: the AI looks at the footage itself when it edits; this is only for you to see first.')}</p>
    {error && <div role="alert"><p>{error}</p><button className="button secondary" type="button" onClick={() => setRetry(v => v + 1)}>{t('重新讀取狀態', 'Read the status again')}</button></div>}
    {!summary && !error && <p role="status">{t('正在讀取取樣狀態…', 'Reading the sampling status…')}</p>}
    {summary?.blocked_reason && <p>{summary.blocked_reason}</p>}
    {summary?.scope && <div className="evidence-actions">
      <span>{t(`${summary.scope.total} 段影音`, `${summary.scope.total} clips`)}</span>
      <button className="button primary" type="button" disabled={busy || running} onClick={() => void act('start')}>{latest ? t('重新取樣', 'Sample again') : t('開始取樣', 'Take samples')}</button>
      {running && <button className="button secondary" type="button" disabled={busy} onClick={() => void act('cancel')}>{t('停止取樣', 'Stop')}</button>}
      {latest && !latest.stale && ['interrupted', 'cancelled'].includes(latest.state) && <button className="button secondary" type="button" disabled={busy || running} onClick={() => void act('resume')}>{t('接著取樣', 'Continue sampling')}</button>}
    </div>}
    {latest && <>
      <p role="status">{t(`取樣：${states[latest.state] ?? latest.state} · 已處理 ${latest.completed_count} / ${latest.total} 段${latest.issue_count ? ` · ${latest.issue_count} 段需要看一下` : ''}`, `Sampling: ${states[latest.state] ?? latest.state} · ${latest.completed_count} of ${latest.total} clips done${latest.issue_count ? ` · ${latest.issue_count} need a look` : ''}`)}</p>
      {latest.state === 'running' && latest.progress.display_name && <p role="status">{t(`正在處理 ${latest.progress.display_name}：`, `Working on ${latest.progress.display_name}: `)}{latest.progress.phase === 'frames' ? t(`取樣畫面 ${latest.progress.frames}（動態，上限 ${summary.limits.frames_per_stream}）`, `sampling frame ${latest.progress.frames} (adaptive, up to ${summary.limits.frames_per_stream})`)
        : latest.progress.phase === 'scenes' ? t('找出畫面變化的位置', 'finding where the picture changes') : t('量前 120 秒的音量', 'measuring loudness over the first 120 seconds')}</p>}
      {latest.state === 'running' && <progress value={latest.completed_count} max={latest.total} aria-label={t('取樣進度', 'Sampling progress')} />}
      {latest.error_code && <p>{errors[latest.error_code] ?? t('未完成，已保存的成果仍保留。', 'Not finished; saved results are kept.')}</p>}
      {latest.stale && <p role="alert">{t('以下是舊素材範圍的結果，不能再送出 AI 觀察。請重新擷取。', 'These results are for older footage and cannot go to the AI. Sample again.')}</p>}
      <p>{t(`AI 觀察剩餘 ${availableCalls} 次`, `${availableCalls} AI looks left`)}</p>
      <details className="evidence-samples">
      <summary>{t('查看取樣畫面與技術資訊', 'Samples and technical details')}</summary>
      <div>
      <p>{t(`每支影片依片長取樣，略過相似畫面，保留 1～${summary.limits.frames_per_stream} 張代表畫面；音量只量前 120 秒，不逐幀掃描，也不是完整的影片理解。未變更的成果會重用；本機語音辨識執行中時，擷取會等它。每次 AI 觀察最多 8 張縮圖、120 秒；Token 用量不等於帳號 Quota 百分比，無法保證固定額度成本。`,
        `Each video is sampled by length, skipping similar frames, keeping 1 to ${summary.limits.frames_per_stream} key frames; loudness covers the first 120 seconds only. This is not frame-by-frame and not a full understanding of the video. Unchanged results are reused; sampling waits while local speech recognition runs. Each AI look takes up to 8 thumbnails and 120 seconds; tokens are not a percentage of your plan, so the cost is not fixed.`)}</p>
      {latest.total > latest.page_size && <nav className="evidence-actions" aria-label={t('結果分頁', 'Result pages')}>
        <button className="button secondary" type="button" disabled={offset === 0 || busy} onClick={() => setOffset(v => Math.max(0, v - latest.page_size))}>{t('上一頁', 'Previous')}</button>
        <span>{t(`第 ${Math.floor(offset / latest.page_size) + 1} / ${Math.ceil(latest.total / latest.page_size)} 頁`, `Page ${Math.floor(offset / latest.page_size) + 1} of ${Math.ceil(latest.total / latest.page_size)}`)}</span>
        <button className="button secondary" type="button" disabled={offset + latest.page_size >= latest.total || busy} onClick={() => setOffset(v => v + latest.page_size)}>{t('下一頁', 'Next')}</button>
      </nav>}
      {latest.results.length === 0 && latest.state === 'running' && <p>{t('這一頁的影音還在排隊。', 'The clips on this page are still waiting.')}</p>}
      {latest.results.map(item => {
        const observation = latest.observations.find(o => o.item_key === item.key)
        return <details className="evidence-item" key={item.key}>
          <summary>{item.role === 'reference' ? t('範例作品', 'Reference') : t('毛片', 'Footage')} · {item.display_name} · {item.kind === 'video' ? t(`${item.frames.length} 張畫面取樣`, `${item.frames.length} frames sampled`) : t('音量', 'loudness')}{item.error_code ? t(' · 需注意', ' · needs attention') : ''}</summary>
          {item.error_code ? <p role="alert">{errors[item.error_code] ?? t('這段影音無法取樣，請確認素材磁碟有接上。', 'Could not sample this clip. Check the footage drive is connected.')}</p> : <>
            {item.kind === 'video' ? <>
              <p>{t('畫面：僅在下列時間點有取樣。語音請見本機逐字稿分析區；圖片無法證明聲音或畫面間的動作；預覽色彩不適合用來判斷精確調色。', 'Picture: sampled only at these times. For speech, see the transcripts; still frames say nothing of sound or motion between them, and preview colour is not good enough for grading.')}</p>
              <div className="evidence-frames">{item.frames.map((frame, index) => <figure key={frame.artifact_id}>
                <img loading="lazy" width="240" height="160" src={`/api/projects/${projectId}/evidence/${latest.run_id}/images/${frame.artifact_id}`} alt={t(`${item.display_name}，${timeAt(item, frame.pts)}的取樣畫面`, `${item.display_name}, frame at ${timeAt(item, frame.pts)}`)} />
                <figcaption>{index + 1} · {timeAt(item, frame.pts)}</figcaption>
              </figure>)}</div>
              <p>{item.scene_error_code ? t('舊版場景變化分析未完成；已取得的畫面取樣仍保留。', 'The older scene-change analysis did not finish; the frames sampled are kept.')
                : item.keyframe_fallback_code ? t('找不到畫面變化的位置，已改成平均取樣整段。', 'Could not find where the picture changes, so frames were sampled evenly across the clip instead.')
                : t(`在全片 ${item.keyframe_candidates?.probe_count ?? 0} 個稀疏時間點讀到 ${item.keyframe_candidates?.candidate_pts.length ?? 0} 個 codec 關鍵幀候選點${item.keyframe_candidates?.candidate_limit_reached ? '（已達 256 點上限）' : ''}，再與整段時間錨點共同選擇；封包大小只代表壓縮內容複雜度，不代表語意或真正換場。`,
                  `Read ${item.keyframe_candidates?.candidate_pts.length ?? 0} codec keyframe candidates at ${item.keyframe_candidates?.probe_count ?? 0} sparse points across the clip${item.keyframe_candidates?.candidate_limit_reached ? ' (the 256-point limit)' : ''}, then chose together with evenly spaced anchors. Packet size reflects compression complexity only, not meaning or real scene changes.`)}</p>
              {item.keyframe_selection && <p>{t(`這支影片去除相似畫面後最多保留 ${item.keyframe_selection.retained_limit ?? item.keyframe_selection.frame_budget ?? 8} 張；從 ${item.keyframe_selection.candidate_count} 個候選時間點解出 ${item.keyframe_selection.decoded_count ?? item.keyframe_selection.selected.length} 張，略過 ${item.keyframe_selection.duplicate_count ?? 0} 張相似畫面，並補取 ${item.keyframe_selection.backfill_attempts ?? 0} 張後，保留 ${item.frames.length} 張代表畫面。${item.keyframe_selection.semantic_relevance ? '包含本機語意相關性訊號。' : '目前僅使用本機時間、壓縮內容複雜度與縮圖相似度訊號。'}`,
                `This video keeps up to ${item.keyframe_selection.retained_limit ?? item.keyframe_selection.frame_budget ?? 8} frames after dropping similar ones: ${item.keyframe_selection.decoded_count ?? item.keyframe_selection.selected.length} decoded from ${item.keyframe_selection.candidate_count} candidate times, ${item.keyframe_selection.duplicate_count ?? 0} similar ones skipped and ${item.keyframe_selection.backfill_attempts ?? 0} filled in, leaving ${item.frames.length}. ${item.keyframe_selection.semantic_relevance ? 'Includes a local relevance signal.' : 'Uses only local timing, compression complexity and thumbnail similarity.'}`)}</p>}
            </> : <p>{t(`聲音：已量測 ${item.audio_features?.windows.length ?? 0} 個音訊能量視窗，其中 ${item.audio_features?.windows.filter(w => w.low_energy).length ?? 0} 個低能量視窗；未判斷音樂、人聲或音效種類。`,
              `Sound: measured ${item.audio_features?.windows.length ?? 0} loudness windows, ${item.audio_features?.windows.filter(w => w.low_energy).length ?? 0} of them quiet. Music, voice and effects are not told apart.`)}</p>}
            <p>{t('連續覆蓋：', 'Coverage: ')}{item.coverage?.complete ? t('整段的音量都量完了', 'loudness measured for the whole clip') : t('仍有未分析範圍', 'some ranges are not measured yet')}{t('。', '.')}</p>
            {!!item.coverage?.uncovered.length && <p>{t('未連續分析：', 'Not measured: ')}{item.coverage.uncovered.map(r => `${timeAt(item, r.start_pts)}～${timeAt(item, r.end_pts)}`).join(t('、', ', '))}</p>}
            {item.kind === 'video' && !observation && !latest.stale && <>
              {approvedItem === item.key ? <div className="evidence-consent">
                <p>{t(`將從上方 ${item.frames.length} 張本機縮圖中，依時間平均選出最多 ${summary.limits.ai_images_per_call} 張傳給 ${provider.name}，包含圖片中可見的私人資訊。不會傳送原始影片、音訊、完整逐字稿或 Repo。這會使用 AI 額度；失敗不會自動重試。`,
                  `Up to ${summary.limits.ai_images_per_call} of the ${item.frames.length} thumbnails above, spread over time, go to ${provider.name}, including any private details they show. No original video, audio, full transcript or repository is sent. This uses AI usage; a failure is not retried automatically.`)}</p>
                <button className="button primary" type="button" disabled={busy || running} onClick={() => void act('observe', item.key)}>{t('同意傳送並開始觀察', 'Agree and send')}</button>
                <button className="button secondary" type="button" disabled={busy} onClick={() => setApprovedItem(null)}>{t('先不要', 'Not now')}</button>
              </div> : <button className="button secondary" type="button" disabled={busy || running || latest.state !== 'succeeded' || availableCalls === 0 || !summary?.provider_available} onClick={() => setApprovedItem(item.key)}>{t('讓 AI 觀察這批畫面', 'Let the AI look at these frames')}</button>}
            </>}
          </>}
          {observation && <div className="evidence-observation">
            <h3>{t('AI 圖片觀察：', 'AI look: ')}{states[observation.state] ?? observation.state}</h3>
            {observation.error_code && <p>{errors[observation.error_code] ?? t('此次觀察未完成，不會自動重送。', 'This look did not finish and is not resent automatically.')}</p>}
            <p>{observation.usage ? t(`AI 用量：讀入 ${observation.usage.input_tokens.toLocaleString()}（其中快取 ${observation.usage.cached_input_tokens.toLocaleString()}）、寫出 ${observation.usage.output_tokens.toLocaleString()}`, `Actual usage: ${observation.usage.input_tokens.toLocaleString()} input · ${observation.usage.cached_input_tokens.toLocaleString()} cached · ${observation.usage.output_tokens.toLocaleString()} output tokens`) : t('還不知道實際用量，不代表沒有用到額度。', 'Token usage is not known yet; that does not mean none was used.')}</p>
            {observation.result && <>
              <ol>{observation.result.observations.map(o => <li key={o.index}>{o.description}<p>{t('不確定處：', 'Unsure about: ')}{o.uncertainty}</p></li>)}</ol>
              <h4>{item.role === 'reference' ? t('範例的風格', 'Reference style') : t('畫面風格觀察', 'Visual style')}</h4><p>{observation.result.style_summary}</p>
              <p>{t('限制：', 'Limits: ')}{observation.result.limitations}</p>
            </>}
          </div>}
        </details>
      })}
      </div>
      </details>
    </>}
  </section>
}
