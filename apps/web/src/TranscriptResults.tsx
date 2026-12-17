import { t } from './i18n'
import { useEffect, useState } from 'react'
import { getAnalysisResults, getMaterialAnnotation, getTranscriptSegments } from './api'
import { MaterialAnnotationEditor } from './MaterialAnnotationEditor'
import type {
  AnalysisResultItem,
  AnalysisResultsPage,
  AnalysisRun,
  MaterialAnnotationState,
  TranscriptPage,
} from './api'

const statusCopy: Record<AnalysisResultItem['status'], string> = {
  pending: t('尚未處理', 'Not done'),
  prepared: t('等待辨識', 'Waiting'),
  transcribed: t('有逐字稿', 'Transcribed'),
  needs_review: t('辨識不確定', 'Unsure'),
  no_audio: t('沒有音軌', 'No audio'),
  no_speech: t('未偵測到人聲', 'No speech'),
  failed: t('需要處理', 'Needs attention'),
}

const issueCopy: Record<string, string> = {
  root_changed: t('外接磁碟重新掛載後的素材位置無法確認，這個項目沒有進行辨識。', 'The footage could not be confirmed after the drive was remounted, so this was not transcribed.'),
  root_unavailable: t('目前無法讀取素材磁碟，這個項目沒有進行辨識。', 'The footage drive cannot be read, so this was not transcribed.'),
  source_changed: t('分析期間素材有變動，這份結果未被採用。', 'The clip changed during analysis, so this result was not used.'),
  audio_decode_failed: t('無法從這個素材讀取音訊。', 'Could not read audio from this clip.'),
  audio_decode_timeout: t('音訊準備時間過長，已安全停止這個項目。', 'Preparing the audio took too long and was stopped.'),
  audio_output_missing: t('沒有取得可供辨識的音訊。', 'No audio to recognise was produced.'),
  audio_artifact_too_large: t('音訊衍生成果超過安全大小限制。', 'The prepared audio is larger than allowed.'),
  audio_time_mapping_invalid: t('無法把音訊時間可靠地對回原始素材。', 'The audio timing could not be mapped back to the clip reliably.'),
  normalized_audio_invalid: t('轉換後的音訊格式無法驗證。', 'The converted audio could not be verified.'),
  ffmpeg_unavailable: t('找不到 FFmpeg，無法準備音訊。', 'FFmpeg was not found, so the audio could not be prepared.'),
  ffmpeg_unsupported: t('目前的 FFmpeg 版本不支援這個素材。', 'This FFmpeg version does not support this clip.'),
  ffmpeg_output_too_large: t('音訊轉換輸出超過安全大小限制。', 'The audio conversion output is larger than allowed.'),
  asr_failed: t('本機語音辨識沒有完成這個項目。', 'Local speech recognition did not finish this one.'),
  asr_timeout: t('語音辨識時間過長，已安全停止這個項目。', 'Speech recognition took too long and was stopped.'),
  asr_result_invalid: t('語音辨識結果格式無法驗證。', 'The recognition result could not be verified.'),
  asr_result_too_large: t('逐字稿結果超過安全大小限制。', 'The transcript is larger than allowed.'),
  asr_output_too_large: t('語音辨識輸出超過安全大小限制。', 'The recognition output is larger than allowed.'),
  asr_model_changed: t('辨識期間模型內容有變動，結果未被採用。', 'The model changed during recognition, so the result was not used.'),
  asr_model_unavailable: t('本機語音辨識模型暫時無法使用。', 'The local speech model is not available right now.'),
  asr_runtime_unavailable: t('本機語音辨識環境暫時無法使用。', 'Local speech recognition is not available right now.'),
  asr_runtime_unsupported: t('目前的語音辨識環境不受支援。', 'This speech recognition setup is not supported.'),
  transcript_low_confidence: t('有些句子可能聽錯，或無法確認是不是拍攝主體在說話。標成「可能聽錯」的句子不會被當成可信口語，請搭配畫面與原音確認。', 'Some lines may be misheard, or the voice may not be the person filmed. Lines marked "May be misheard" are not treated as reliable speech; check them against the picture and sound.'),
  transcript_quality_unverified: t('這是舊版產生的逐字稿，品質尚未驗證，請先核對。', 'An older version made this transcript and its quality is not verified. Check it first.'),
  preparation_item_internal_error: t('處理這個項目時發生未預期的本機錯誤。', 'An unexpected local error happened on this one.'),
}

const usageCopy = {
  normal: t('一般素材', 'Normal'),
  must_use: t('優先使用', 'Use it'),
  exclude: t('不要使用', "Don't use"),
  ambient_only: t('只取畫面／環境音', 'Picture and ambient sound only'),
} as const

const userStateCopy: Record<AnalysisResultItem['user_state'], string> = {
  pending: t('尚未處理', 'Not done'),
  reviewed: t('已看過', 'Seen'),
  confirmed: t('已核對', 'Checked'),
  priority: t('優先使用', 'Use it'),
  excluded: t('不要使用', "Don't use"),
}

type TranscriptView = {
  state: 'loading' | 'ready' | 'failed'
  page?: TranscriptPage
  message?: string
  loadingMore?: boolean
}

type AnnotationView = {
  state: 'loading' | 'ready' | 'failed'
  annotation?: MaterialAnnotationState
  message?: string
}

type ResultsView = {
  requestKey: string
  state: 'ready' | 'failed'
  page?: AnalysisResultsPage
  message?: string
}

function itemKey(item: AnalysisResultItem): string {
  return `${item.version_id}:${item.stream_index}`
}

function formatSourceTime(pts: string, timeBase: { num: number; den: number }): string {
  try {
    const milliseconds = BigInt(pts) * BigInt(timeBase.num) * 1000n / BigInt(timeBase.den)
    const negative = milliseconds < 0n
    let remaining = negative ? -milliseconds : milliseconds
    const hours = remaining / 3_600_000n
    remaining %= 3_600_000n
    const minutes = remaining / 60_000n
    remaining %= 60_000n
    const seconds = remaining / 1000n
    const millis = remaining % 1000n
    const main = hours > 0n
      ? `${hours}:${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`
      : `${minutes}:${seconds.toString().padStart(2, '0')}`
    return `${negative ? '−' : ''}${main}.${millis.toString().padStart(3, '0')}`
  } catch {
    return t('時間未知', 'time unknown')
  }
}

function ptsToSeconds(pts: string, timeBase: { num: number; den: number }): number | null {
  try {
    return Number(BigInt(pts) * BigInt(timeBase.num)) / timeBase.den
  } catch {
    return null
  }
}

export function TranscriptResults({
  csrf,
  projectId,
  run,
  refreshToken = 0,
  onJumpToReview,
}: {
  csrf: string
  projectId: string
  run: AnalysisRun
  refreshToken?: number
  onJumpToReview?: (seconds: number, versionId: string) => void
}) {
  const [offset, setOffset] = useState(0)
  const [tripDay, setTripDay] = useState<number | null>(null)
  const [reviewState, setReviewState] = useState<'all' | 'pending' | 'reviewed'>('all')
  const [search, setSearch] = useState('')
  const [appliedSearch, setAppliedSearch] = useState('')
  const [listRevision, setListRevision] = useState(0)
  const [results, setResults] = useState<ResultsView | null>(null)
  const [transcripts, setTranscripts] = useState<Record<string, TranscriptView>>({})
  const [annotations, setAnnotations] = useState<Record<string, AnnotationView>>({})
  const requestKey = `${run.run_id}:${offset}:${tripDay ?? 'all'}:${reviewState}:${refreshToken}:${listRevision}:${appliedSearch}`
  const currentResults = results?.requestKey === requestKey ? results : null
  const page = currentResults?.state === 'ready' ? currentResults.page ?? null : null
  const loading = currentResults === null
  const error = currentResults?.state === 'failed' ? currentResults.message ?? t('無法讀取逐字稿清單。', 'Could not read the transcript list.') : null

  useEffect(() => {
    const next = search.trim().slice(0, 100)
    if (next === appliedSearch) return
    const timer = window.setTimeout(() => { setOffset(0); setAppliedSearch(next) }, 300)
    return () => window.clearTimeout(timer)
  }, [appliedSearch, search])

  useEffect(() => {
    let mounted = true
    getAnalysisResults(projectId, run.run_id, offset, { tripDay, reviewState, query: appliedSearch })
      .then((result) => {
        if (mounted) setResults({ requestKey, state: 'ready', page: result })
      })
      .catch((caught) => {
        if (mounted) {
          setResults({
            requestKey,
            state: 'failed',
            message: caught instanceof Error ? caught.message : t('無法讀取逐字稿清單。', 'Could not read the transcript list.'),
          })
        }
      })
    return () => { mounted = false }
  }, [appliedSearch, offset, projectId, requestKey, reviewState, run.run_id, tripDay])

  function openTranscript(item: AnalysisResultItem, open: boolean) {
    if (!open) return
    const key = itemKey(item)
    if (!annotations[key]) {
      setAnnotations((current) => ({ ...current, [key]: { state: 'loading' } }))
      getMaterialAnnotation(projectId, item.version_id, item.stream_index)
        .then((annotation) => setAnnotations((current) => ({ ...current, [key]: { state: 'ready', annotation } })))
        .catch((caught) => setAnnotations((current) => ({ ...current, [key]: {
          state: 'failed',
          message: caught instanceof Error ? caught.message : t('無法讀取素材資訊。', 'Could not read the clip details.'),
        } })))
    }
    if (!['transcribed', 'needs_review'].includes(item.status) || transcripts[key]) return
    setTranscripts((current) => ({ ...current, [key]: { state: 'loading' } }))
    getTranscriptSegments(projectId, run.run_id, item.version_id, item.stream_index)
      .then((result) => {
        setTranscripts((current) => ({
          ...current,
          [key]: { state: 'ready', page: result },
        }))
      })
      .catch((caught) => {
        setTranscripts((current) => ({
          ...current,
          [key]: {
            state: 'failed',
            message: caught instanceof Error ? caught.message : t('無法讀取這份逐字稿。', 'Could not read this transcript.'),
          },
        }))
      })
  }

  function loadMore(item: AnalysisResultItem) {
    const key = itemKey(item)
    const current = transcripts[key]
    if (current?.state !== 'ready' || !current.page || current.page.next_offset === null) return
    setTranscripts((all) => ({ ...all, [key]: { ...current, loadingMore: true } }))
    getTranscriptSegments(
      projectId,
      run.run_id,
      item.version_id,
      item.stream_index,
      current.page.next_offset,
    )
      .then((next) => {
        setTranscripts((all) => ({
          ...all,
          [key]: {
            state: 'ready',
            page: {
              ...next,
              offset: 0,
              segments: [...current.page!.segments, ...next.segments],
            },
          },
        }))
      })
      .catch((caught) => {
        setTranscripts((all) => ({
          ...all,
          [key]: {
            ...current,
            loadingMore: false,
            message: caught instanceof Error ? caught.message : t('無法讀取更多逐字稿。', 'Could not load more of the transcript.'),
          },
        }))
      })
  }

  const pageNumber = page ? Math.floor(page.offset / page.limit) + 1 : 1
  const pageCount = page ? Math.max(1, Math.ceil(page.total / page.limit)) : 1

  return (
    <section className="transcript-results" aria-labelledby="transcript-results-title">
      <div className="transcript-results-heading">
        <div>
          <h3 id="transcript-results-title">{t('挑重要素材，補充剪輯線索', 'Pick the clips that matter and add clues')}</h3>
          <p>{t('只處理想放進成片、或 AI 容易誤解的片段，其餘交給 AI 判斷。', 'Only touch clips you want in the film or the AI could misread; leave the rest to the AI.')}</p>
        </div>
        {page && <span>{t(`共 ${page.total.toLocaleString()} 支素材`, `${page.total.toLocaleString()} clips`)}</span>}
      </div>

      {page && (
        <div className="review-filters" aria-label={t('篩選素材', 'Filter clips')}>
          <label className="transcript-search-field">
            <span>{t('搜尋', 'Search')}</span>
            <input type="search" value={search} placeholder={t('搜尋逐字稿關鍵字或檔名…', 'Search transcript text or clip…')}
              onChange={(event) => setSearch(event.target.value)} />
          </label>
          {(page.filters?.trip_days?.length ?? 0) > 0 && (
            <label>
              <span>{t('旅行日', 'Trip day')}</span>
              <select value={tripDay ?? ''} onChange={(event) => { setOffset(0); setTripDay(event.target.value ? Number(event.target.value) : null) }}>
                <option value="">{t('全部日期', 'All days')}</option>
                {(page.filters?.trip_days ?? []).map((item) => <option key={item.day} value={item.day}>{t(`第 ${item.day} 天（${item.count}）`, `Day ${item.day} (${item.count})`)}</option>)}
              </select>
            </label>
          )}
          <label>
            <span>{t('處理狀態', 'Status')}</span>
            <select value={reviewState} onChange={(event) => { setOffset(0); setReviewState(event.target.value as 'all' | 'pending' | 'reviewed') }}>
              <option value="all">{t('全部狀態', 'All')}</option>
              <option value="pending">{t('尚未處理', 'Not done')}</option>
              <option value="reviewed">{t('已處理', 'Done')}</option>
            </select>
          </label>
          {(tripDay !== null || reviewState !== 'all' || appliedSearch) && <span>{t(`符合條件：${page.total.toLocaleString()} 支`, `${page.total.toLocaleString()} match`)}</span>}
        </div>
      )}

      {loading && <p className="transcript-list-state" role="status">{t('正在讀取分析結果…', 'Reading the results…')}</p>}
      {error && <p className="transcript-list-state has-error" role="alert">{error}</p>}

      {page && !loading && (() => {
        const needle = appliedSearch.toLocaleLowerCase()
        const visibleItems = page.items
        return <>
          <div className="transcript-list">
            {visibleItems.length === 0 && (
              <p className="transcript-list-state">{needle ? t('沒有符合關鍵字的逐字稿。', 'No transcript matches your search.') : t('這次分析沒有可顯示的項目。', 'Nothing to show from this analysis.')}</p>
            )}
            {visibleItems.map((item) => {
              const key = itemKey(item)
              const transcript = transcripts[key]
              const annotation = annotations[key]
              const hasTranscript = ['transcribed', 'needs_review'].includes(item.status)
              const userState = item.user_state ?? 'pending'
              const startSec = item.source && item.preview_start_pts ? ptsToSeconds(item.preview_start_pts, item.source.time_base) : 0
              const startTime = item.source && item.preview_start_pts
                ? formatSourceTime(item.preview_start_pts, item.source.time_base)
                : null
              const sourceTime = startTime === '0:00.000' ? '0:00' : startTime?.replace(/\.\d+$/, '') ?? null
              const origin = [
                item.role === 'reference' ? t('參考作品', 'Reference') : null,
                item.stream_index > 1 ? t(`音軌 ${item.stream_index}`, `Track ${item.stream_index}`) : null,
              ].filter(Boolean).join(' · ')
              return (
                <details
                  className={`transcript-item status-${item.status} user-${userState}`}
                  key={key}
                  onToggle={(event) => openTranscript(item, event.currentTarget.open)}
                >
                  <summary>
                    <div className="transcript-item-main">
                      <div className="transcript-item-head">
                        {sourceTime && (onJumpToReview ? (
                          <button type="button" className="transcript-time-jump" title={t('點一下跳到審片這個時間點', 'Jump to this time in Review')}
                            onClick={(e) => { e.preventDefault(); e.stopPropagation(); onJumpToReview(startSec ?? 0, item.version_id) }}>{sourceTime}</button>
                        ) : <span className="transcript-time-tag">{sourceTime}</span>)}
                        <strong>{item.display_name}</strong>
                        {origin && <span className="transcript-origin">{origin}</span>}
                      </div>
                      {annotation?.state === 'ready' && annotation.annotation && (
                        <div className="annotation-summary">
                          {annotation.annotation.material.usage !== 'normal' && <span>{usageCopy[annotation.annotation.material.usage]}</span>}
                          {annotation.annotation.material.trip_day && <span>{t(`第 ${annotation.annotation.material.trip_day} 天`, `Day ${annotation.annotation.material.trip_day}`)}</span>}
                          {annotation.annotation.material.location && <span>{annotation.annotation.material.location}</span>}
                          {annotation.annotation.material.people.map((person) => <span key={person}>{person}</span>)}
                          {annotation.annotation.transcript?.discarded && <span>{t('逐字稿已移除', 'Transcript removed')}</span>}
                          {annotation.annotation.transcript?.confirmed && <span>{t('逐字稿已核對', 'Transcript checked')}</span>}
                        </div>
                      )}
                      {item.preview_text && <p>{item.preview_text}{item.preview_truncated ? '…' : ''}</p>}
                    </div>
                    <div className="transcript-item-meta">
                      {item.trip_day && <span className="trip-day-badge">{t(`第 ${item.trip_day} 天`, `Day ${item.trip_day}`)}</span>}
                      {item.transcript_discarded && <span className="user-state state-discarded">{t('逐字稿已移除', 'Transcript removed')}</span>}
                      {userState !== 'pending' && <span className={`user-state state-${userState}`}>{userStateCopy[userState]}</span>}
                      <span className={`transcript-status is-${item.status}`}>{statusCopy[item.status]}</span>
                    </div>
                  </summary>

                  <div className="transcript-item-body">
                    {hasTranscript && transcript?.state === 'ready' && transcript.page && transcript.page.segments.length > 0 && onJumpToReview && (
                      <div className="transcript-quick-lines" aria-label={t('快速跳轉時間點', 'Jump to timestamps')}>
                        {transcript.page.segments.slice(0, 12).map((seg) => {
                          const sec = ptsToSeconds(seg.start_pts, transcript.page!.time_base)
                          const label = formatSourceTime(seg.start_pts, transcript.page!.time_base).replace(/\.\d+$/, '')
                          const confNum = seg.confidence !== null ? Number(seg.confidence) : NaN
                          const unsure = seg.confidence === 'low' || (Number.isFinite(confNum) && confNum < 0.65)
                          return (
                            <button key={seg.ordinal} type="button" className={`transcript-jump-row${unsure ? ' is-unsure' : ''}${needle && seg.text.toLocaleLowerCase().includes(needle) ? ' is-match' : ''}`}
                              onClick={() => { if (sec !== null) onJumpToReview(sec, item.version_id) }}>
                              <span className="transcript-time-tag">{label}</span>
                              <span>{seg.text}</span>
                              {unsure && <em className="transcript-unsure-tag">{t('可能聽錯', 'Unsure')}</em>}
                            </button>
                          )
                        })}
                      </div>
                    )}
                    {item.status === 'failed' && (
                      <p className="transcript-issue">{item.issue_code ? issueCopy[item.issue_code] ?? t('這個項目沒有產生可靠逐字稿，可以重新分析後再確認。', 'No reliable transcript came out of this; analyse it again to check.') : t('這個項目沒有產生可靠逐字稿。', 'No reliable transcript came out of this.')}</p>
                    )}
                    {item.status === 'no_speech' && <p>{t('這段有音軌，但本機辨識沒有找到可轉錄的人聲。', 'This has audio, but local recognition found no speech to transcribe.')}</p>}
                    {item.status === 'no_audio' && <p>{t('這個素材沒有可供語音辨識的音軌。', 'This clip has no audio track to recognise.')}</p>}
                    {item.status === 'needs_review' && (
                      <p className="transcript-issue">{item.issue_code ? issueCopy[item.issue_code] ?? issueCopy.transcript_low_confidence : issueCopy.transcript_low_confidence}</p>
                    )}
                    {hasTranscript && transcript?.state === 'loading' && (
                      <div className="skeleton-stack" role="status">
                        <span className="skeleton-bar is-wide" />
                        <span className="skeleton-bar is-mid" />
                        <span className="skeleton-caption">{t('正在載入逐字稿…', 'Loading the transcript…')}</span>
                      </div>
                    )}
                    {hasTranscript && transcript?.state === 'failed' && <p role="alert" className="transcript-issue">{transcript.message}</p>}
                    {annotation?.state === 'loading' && (
                      <div className="skeleton-stack" role="status">
                        <span className="skeleton-bar is-mid" />
                        <span className="skeleton-caption">{t('正在載入素材資訊…', 'Loading the clip details…')}</span>
                      </div>
                    )}
                    {annotation?.state === 'failed' && <p role="alert" className="transcript-issue">{annotation.message}</p>}
                    {annotation?.state === 'ready' && annotation.annotation && (!hasTranscript || transcript?.state === 'ready') && (
                      <MaterialAnnotationEditor
                        key={`${annotation.annotation.material.revision}:${annotation.annotation.transcript?.revision ?? 0}`}
                        csrf={csrf}
                        projectId={projectId}
                        initial={annotation.annotation}
                        transcript={transcript?.page}
                        mediaKind={item.kind}
                        formatTime={(pts) => formatSourceTime(pts, transcript?.page?.time_base ?? { num: 1, den: 1 })}
                        onSaved={(saved) => {
                          setAnnotations((current) => ({ ...current, [key]: { state: 'ready', annotation: saved } }))
                          setListRevision((current) => current + 1)
                        }}
                      />
                    )}
                    {hasTranscript && transcript?.state === 'ready' && transcript.page?.next_offset !== null && (
                      <button className="button secondary load-transcript" onClick={() => loadMore(item)} disabled={transcript.loadingMore}>
                        {transcript.loadingMore ? t('正在載入…', 'Loading…') : t('載入更多逐字稿', 'Load more')}
                      </button>
                    )}
                    {transcript?.message && <p role="alert" className="transcript-issue">{transcript.message}</p>}
                  </div>
                </details>
              )
            })}
          </div>

          <nav className="transcript-pagination" aria-label={t('逐字稿結果分頁', 'Transcript pages')}>
            <button
              className="button secondary"
              disabled={page.offset === 0 || loading}
              onClick={() => setOffset(Math.max(0, page.offset - page.limit))}
            >{t('上一頁', 'Previous')}</button>
            <span>{t(`第 ${pageNumber} / ${pageCount} 頁`, `Page ${pageNumber} of ${pageCount}`)}</span>
            <button
              className="button secondary"
              disabled={page.next_offset === null || loading}
              onClick={() => page.next_offset !== null && setOffset(page.next_offset)}
            >{t('下一頁', 'Next')}</button>
          </nav>
        </>
      })()}
    </section>
  )
}
