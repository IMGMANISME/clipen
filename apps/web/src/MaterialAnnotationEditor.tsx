import { english, t } from './i18n'
import { useMemo, useRef, useState } from 'react'
import { saveMaterialAnnotation } from './api'
import type { DayPart, MaterialAnnotationState, MaterialUsage, TranscriptPage } from './api'

const dayParts: Array<{ value: DayPart; label: string }> = [
  { value: 'dawn', label: t('清晨', 'Dawn') },
  { value: 'morning', label: t('早上', 'Morning') },
  { value: 'noon', label: t('中午', 'Noon') },
  { value: 'afternoon', label: t('下午', 'Afternoon') },
  { value: 'evening', label: t('傍晚', 'Evening') },
  { value: 'night', label: t('晚上', 'Night') },
  { value: 'late_night', label: t('深夜', 'Late night') },
]

const usages: Array<{ value: MaterialUsage; label: string; help: string }> = [
  { value: 'normal', label: t('交給 AI 判斷', 'Let the AI decide'), help: t('依剪輯計畫選用', 'Used as the edit needs') },
  { value: 'must_use', label: t('優先使用', 'Use it'), help: t('這段對成片很重要', 'This matters for the film') },
  { value: 'ambient_only', label: t('只取畫面', 'Picture only'), help: t('不採用這段逐字稿', 'Ignore what is said') },
  { value: 'exclude', label: t('不要使用', "Don't use"), help: t('排除這段素材', 'Leave this clip out') },
]

// Lines the recogniser was not sure of; matches the server's review threshold.
function unsure(confidence: string | null): boolean {
  return confidence !== null && Number(confidence) < 0.65
}

function parsePeople(value: string): string[] {
  return [...new Set(value.split(/[,，、\n]/).map((item) => item.trim()).filter(Boolean))]
}

function applySuggestion(initial: MaterialAnnotationState): MaterialAnnotationState {
  if (initial.material.revision !== 0) return initial
  return {
    ...initial,
    material: {
      ...initial.material,
      location: initial.suggestion.location,
      trip_day: initial.suggestion.trip_day,
      day_part: initial.suggestion.day_part,
    },
  }
}

export function MaterialAnnotationEditor({
  csrf,
  projectId,
  initial,
  transcript,
  mediaKind,
  formatTime,
  onSaved,
}: {
  csrf: string
  projectId: string
  initial: MaterialAnnotationState
  transcript?: TranscriptPage
  mediaKind: 'video' | 'audio'
  formatTime: (pts: string) => string
  onSaved: (annotation: MaterialAnnotationState) => void
}) {
  const base = useMemo(() => applySuggestion(initial), [initial])
  const [annotation, setAnnotation] = useState(base)
  const [people, setPeople] = useState(initial.material.people.join('、'))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [playbackError, setPlaybackError] = useState(false)
  const player = useRef<HTMLMediaElement | null>(null)
  const corrected = useMemo(
    () => new Map(annotation.transcript?.corrections.map((item) => [item.ordinal, item.text]) ?? []),
    [annotation.transcript?.corrections],
  )
  const pending = useMemo(() => ({
    ...annotation,
    material: { ...annotation.material, people: parsePeople(people) },
  }), [annotation, people])
  const dirty = JSON.stringify(pending) !== JSON.stringify(base)
  const neverReviewed = initial.material.revision === 0 && (initial.transcript?.revision ?? 0) === 0
  const currentDayPart = dayParts.find((part) => part.value === annotation.material.day_part)?.label
  const contextSummary = [
    annotation.material.trip_day ? t(`第 ${annotation.material.trip_day} 天`, `Day ${annotation.material.trip_day}`) : null,
    currentDayPart ?? null,
    annotation.material.location,
    ...parsePeople(people).slice(0, 2),
  ].filter(Boolean).join(' · ')

  function updateMaterial<K extends keyof MaterialAnnotationState['material']>(
    key: K,
    value: MaterialAnnotationState['material'][K],
  ) {
    setSaved(false)
    setAnnotation((current) => ({
      ...current,
      material: { ...current.material, [key]: value },
    }))
  }

  function updateTranscript(ordinal: number, original: string, text: string) {
    if (!annotation.transcript) return
    const corrections = annotation.transcript.corrections.filter((item) => item.ordinal !== ordinal)
    if (text !== original) corrections.push({ ordinal, text })
    corrections.sort((left, right) => left.ordinal - right.ordinal)
    setSaved(false)
    setAnnotation((current) => ({
      ...current,
      transcript: current.transcript && { ...current.transcript, corrections, confirmed: false },
    }))
  }

  async function persist(candidate: MaterialAnnotationState) {
    setSaving(true)
    setError(null)
    try {
      const result = await saveMaterialAnnotation(csrf, projectId, candidate)
      setAnnotation(result)
      setPeople(result.material.people.join('、'))
      setSaved(true)
      onSaved(result)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t('無法保存素材資訊。', 'Could not save the clip details.'))
    } finally {
      setSaving(false)
    }
  }

  async function save() {
    await persist(pending)
  }

  async function setTranscriptDiscarded(discarded: boolean) {
    if (!annotation.transcript) return
    if (discarded && !window.confirm(t('確定要移除這份逐字稿？\n\n素材與原始辨識紀錄不會被刪除，之後仍可恢復；移除後 AI 不會使用這份文字。', 'Remove this transcript?\n\nThe clip and the original recognition are kept and can be restored; once removed, the AI will not use this text.'))) return
    const candidate: MaterialAnnotationState = {
      ...pending,
      transcript: {
        ...annotation.transcript,
        discarded,
        confirmed: discarded ? false : annotation.transcript.confirmed,
      },
    }
    setAnnotation(candidate)
    setSaved(false)
    await persist(candidate)
  }

  function seek(pts: string) {
    if (!player.current || !transcript) return
    const ticks = Number(BigInt(pts) - BigInt(transcript.source_start_pts))
    player.current.currentTime = Math.max(0, ticks * transcript.time_base.num / transcript.time_base.den)
    void player.current.play()
  }

  return (
    <div className="annotation-editor">
      <div className="annotation-workbench">
        <div className="material-player">
          {mediaKind === 'video'
            ? <video ref={(node) => { player.current = node }} controls preload="metadata" onError={() => setPlaybackError(true)} src={`/api/projects/${projectId}/media/${initial.material.version_id}`}>
                {t('目前的瀏覽器無法直接播放這個素材。', 'This browser cannot play this clip directly.')}
              </video>
            : <audio ref={(node) => { player.current = node }} controls preload="metadata" onError={() => setPlaybackError(true)} src={`/api/projects/${projectId}/media/${initial.material.version_id}`}>
                {t('目前的瀏覽器無法直接播放這個素材。', 'This browser cannot play this clip directly.')}
              </audio>}
          <p>{playbackError ? t('無法直接播放。請確認外接硬碟仍連接；若素材編碼不受瀏覽器支援，後續可建立本機預覽檔。', 'Cannot play it directly. Check the external drive is still connected; if the browser cannot decode the clip, a local preview can be made later.') : t('本機唯讀播放，不會上傳或建立副本。', 'Played locally and read-only; nothing is uploaded or copied.')}</p>
        </div>
        <div className="annotation-decision">
          <div className="annotation-intro">
            <div><strong>{t('整理這段素材', 'About this clip')}</strong><p>{t('先決定怎麼使用，再補充必要線索。', 'Decide how to use it, then add any clues it needs.')}</p></div>
            <div className="annotation-origin">
              {initial.material.revision === 0 && initial.suggestion.capture_time && <span>{t('拍攝於 ', 'Shot ')}{initial.suggestion.capture_time.replace('T', ' ').slice(5, 16)}</span>}
            </div>
          </div>

          <fieldset className="annotation-usage">
            <legend>{t('這段要怎麼用？', 'How should it be used?')}</legend>
            <div className="usage-options">
              {usages.map((usage) => (
                <label className={annotation.material.usage === usage.value ? 'is-selected' : ''} key={usage.value}>
                  <input
                    type="radio"
                    name={`usage-${initial.material.version_id}`}
                    value={usage.value}
                    checked={annotation.material.usage === usage.value}
                    onChange={() => updateMaterial('usage', usage.value)}
                  />
                  <span><strong>{usage.label}</strong><small>{usage.help}</small></span>
                </label>
              ))}
            </div>
          </fieldset>
        </div>
      </div>

      <details className="annotation-context-disclosure">
        <summary>
          <div>
            <strong>{t('場景資訊與備註', 'Scene details and notes')}</strong>
            <span>{contextSummary || t('沒有補充資訊', 'Nothing added')}</span>
          </div>
          <span className="disclosure-action"><span className="when-closed">{t('選填 · 展開', 'Optional · open')}</span><span className="when-open">{t('收合', 'Close')}</span></span>
        </summary>
        <div className="annotation-context">
            <div className="annotation-grid compact">
              <label className="annotation-field">
                <span>{t('人物', 'People')}</span>
                <input value={people} maxLength={800} placeholder={t('例如：我、朋友', 'For example: me, a friend')} onChange={(event) => { setPeople(event.target.value); setSaved(false) }} />
              </label>
              <label className="annotation-field">
                <span>{t('地點', 'Place')} {initial.material.revision === 0 && initial.suggestion.location && <small className="auto-label">{t('自動', 'auto')}</small>}</span>
                <input value={annotation.material.location ?? ''} maxLength={160} placeholder={t('未指定', 'Not set')} onChange={(event) => updateMaterial('location', event.target.value || null)} />
              </label>
              <label className="annotation-field">
                <span>{t('旅行日', 'Trip day')} {initial.material.revision === 0 && initial.suggestion.capture_time && <small className="auto-label">{t('自動', 'auto')}</small>}</span>
                <div className="day-input"><span>{t('第', 'Day')}</span><input aria-label={t('旅行第幾天', 'Day of the trip')} type="number" min="1" max="365" value={annotation.material.trip_day ?? ''} placeholder="—" onChange={(event) => updateMaterial('trip_day', event.target.value ? Number(event.target.value) : null)} />{!english && <span>天</span>}</div>
              </label>
              <label className="annotation-field">
                <span>{t('時段', 'Time of day')} {initial.material.revision === 0 && initial.suggestion.capture_time && <small className="auto-label">{t('自動', 'auto')}</small>}</span>
                <select value={annotation.material.day_part ?? ''} onChange={(event) => updateMaterial('day_part', (event.target.value || null) as DayPart | null)}>
                  <option value="">{t('未指定', 'Not set')}</option>
                  {dayParts.map((part) => <option key={part.value} value={part.value}>{part.label}</option>)}
                </select>
              </label>
            </div>

          <label className="annotation-field annotation-note">
            <span>{t('給剪輯 AI 的備註 ', 'A note for the editing AI ')}<small>{t('選填', 'optional')}</small></span>
            <textarea rows={2} maxLength={2000} value={annotation.material.note} placeholder={t('例如：進店前的轉場，希望保留笑聲', 'For example: the transition before we walk in; keep the laughter')} onChange={(event) => updateMaterial('note', event.target.value)} />
            <small>{annotation.material.note.length.toLocaleString()} / 2,000</small>
          </label>
        </div>
      </details>

      {transcript && annotation.transcript && (
        <div className="transcript-review">
          {annotation.transcript.stale && (
            <p className="annotation-stale" role="status">{t('逐字稿已重新分析；舊修正沒有自動套用，請依目前文字重新核對。', 'The transcript was analysed again; earlier corrections were not carried over. Check the current text again.')}</p>
          )}
          <div className="transcript-review-heading">
            <div>
              <strong>{annotation.transcript.discarded ? t('逐字稿已移除', 'Transcript removed') : t('核對逐字稿', 'Check the transcript')}</strong>
              <p>{annotation.transcript.discarded ? t('AI 不會使用這份文字；素材仍可依畫面內容參與剪輯。', 'The AI will not use this text; the clip can still be used for its picture.') : t('只改錯字；時間碼仍以原始分析為準。', 'Fix typos only; the timing stays as analysed.')}</p>
            </div>
            <div className="transcript-heading-actions">
              {!annotation.transcript.discarded && <label className="confirm-transcript">
                <input type="checkbox" disabled={transcript.next_offset !== null} checked={annotation.transcript.confirmed} onChange={(event) => {
                  setSaved(false)
                  setAnnotation((current) => ({ ...current, transcript: current.transcript && { ...current.transcript, confirmed: event.target.checked } }))
                }} />
                <span>{transcript.next_offset === null ? t('我已核對全部文字', 'I have checked all the text') : t('載入全部文字後可確認', 'Load all the text to confirm')}</span>
              </label>}
              <button
                className={`button transcript-discard ${annotation.transcript.discarded ? 'restore' : ''}`}
                type="button"
                disabled={saving}
                onClick={() => void setTranscriptDiscarded(!annotation.transcript?.discarded)}
              >
                {annotation.transcript.discarded ? t('恢復逐字稿', 'Restore transcript') : t('移除逐字稿', 'Remove transcript')}
              </button>
            </div>
          </div>
          {annotation.transcript.discarded ? (
            <div className="transcript-discarded-message">
              <strong>{t('已從剪輯計畫的文字線索中移除', 'Removed from what the edit reads')}</strong>
              <p>{t('適合背景談話、路人聲音或與作品無關的收音。原始影片與辨識資料都還在。', 'Good for background chatter, passers-by or sound unrelated to the film. The original video and recognition are still there.')}</p>
            </div>
          ) : <ol className="transcript-segments editable">
            {transcript.segments.map((segment) => {
              const edited = corrected.get(segment.ordinal)
              const removed = edited === ''
              return (
                <li className={removed ? 'is-removed' : ''} key={segment.ordinal}>
                  <button className="transcript-seek" type="button" onClick={() => seek(segment.start_pts)}>{formatTime(segment.start_pts)}</button>
                  {removed
                    ? <div className="transcript-segment-removed"><strong>{t('這段逐字稿已移除', 'This part was removed')}</strong><span>{t('不會提供給剪輯 AI', 'The editing AI will not see it')}</span></div>
                    : <textarea
                        rows={2}
                        aria-label={t(`逐字稿片段 ${segment.ordinal + 1}`, `Transcript part ${segment.ordinal + 1}`)}
                        value={edited ?? segment.text}
                        onChange={(event) => updateTranscript(segment.ordinal, segment.text, event.target.value)}
                      />}
                  <div className="transcript-segment-actions">
                    {!removed && (corrected.has(segment.ordinal)
                      ? <span className="corrected">{t('已修正', 'Corrected')}</span>
                      : unsure(segment.confidence)
                        ? <span className="unsure">{t('可能聽錯，請聽原音確認', 'May be misheard, check the sound')}</span>
                        : <span>{t('原始辨識', 'As recognised')}</span>)}
                    <button
                      type="button"
                      className={`transcript-segment-remove ${removed ? 'restore' : ''}`}
                      onClick={() => updateTranscript(segment.ordinal, segment.text, removed ? segment.text : '')}
                    >{removed ? t('恢復這段', 'Restore this part') : t('移除這段', 'Remove this part')}</button>
                  </div>
                </li>
              )
            })}
          </ol>}
        </div>
      )}

      <div className={`annotation-actions ${dirty ? 'has-changes' : ''}`}>
        <div aria-live="polite">
          {error && <p className="form-error" role="alert">{error}</p>}
          {saved && <p className="save-success">{t('已保存。AI 製作時會參考這些標註。', 'Saved. The AI uses these notes when it makes the film.')}</p>}
          {!error && !saved && dirty && <p className="unsaved-hint">{t('有尚未保存的修改', 'Unsaved changes')}</p>}
        </div>
        {dirty || saving
          ? <button className="button primary" type="button" disabled={saving} onClick={() => void save()}>{saving ? t('正在保存…', 'Saving…') : t('保存修改', 'Save changes')}</button>
          : neverReviewed
            ? <button className="button secondary mark-reviewed" type="button" onClick={() => void save()}>{t('標記為已看過', 'Mark as seen')}</button>
          : <span className="annotation-current">{t('✓ 目前設定已套用', '✓ Current settings applied')}</span>}
      </div>
    </div>
  )
}
