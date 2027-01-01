import { StudioIcon } from './StudioIcon'
import { clock } from './reviewModel'
import { t } from './i18n'
import type { ElementsMoving, Unsaid } from './api'

const WHY = () => ({
  unsure: t('沒聽清楚，可能有錯', 'Not heard clearly; it may be wrong'),
  voice: t('有人聲，聽不出內容', 'A voice, but no clear words'),
  unheard: t('這段毛片沒有聽過。', 'This clip was not listened to.'),
  unwritten: t('AI 沒放這句', 'The AI left this out'),
  room: t('和旁邊的撞在一起', 'Ran into the one beside it'),
})

/** A place where something is said and stands in no caption: written here, it goes into the film in the design its captions have. */
export function CaptionGap({ gap, words, fps, moving, disabled, held, onWords, onPlay, onApply, onLeaveOut, onClose, onStop }: {
  gap: Unsaid; words: string; fps: number; moving: ElementsMoving | null; disabled?: boolean; /** An AI is at the film: it can be written, and goes in once the AI is done. */ held?: boolean
  onWords: (words: string) => void; onPlay: () => void; onApply: () => void; onLeaveOut: () => void; onClose: () => void; onStop: () => void
}) {
  const done = moving && moving.of > 0 ? moving.done / moving.of : undefined, from = gap.start_frame / fps, to = (gap.start_frame + gap.duration_frames) / fps
  return <div className="rv-inspector rv-element-panel rv-caption-gap">
    <div className="rv-panel-head"><h4>{t('沒上字幕', 'No caption')}</h4><span className="rv-time">{clock(from)}–{clock(to)}</span>
      <button type="button" className="rv-icon" aria-label={t('聽這一段', 'Listen to it')} data-tip={t('聽這一段', 'Listen to it')} onClick={onPlay}><StudioIcon name="play" size={16} /></button>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} data-tip={t('關閉（Esc）', 'Close (Esc)')} onClick={onClose}>×</button></div>
    <p className="rv-hint">{WHY()[gap.why]}</p>
    <textarea aria-label={t('字幕內容', 'What the caption says')} rows={3} value={words} maxLength={600} disabled={disabled || Boolean(moving)} autoFocus
      placeholder={t('這裡說了什麼', 'What is said here')} onChange={(event) => onWords(event.target.value)} />
    <div className="rv-element-foot">{moving ? <div role="status" className="rv-element-moving"><progress max={1} value={done} aria-label={t('正在更新影片', 'Updating the film')} />
      <span>{done === undefined ? '' : `${Math.round(done * 100)}%`}</span><button type="button" className="button ghost" onClick={onStop}>{t('停止', 'Stop')}</button></div>
      : <><button type="button" className="button ghost" disabled={disabled || held} onClick={onLeaveOut}>{t('這裡不用字幕', 'No caption needed')}</button>
        <span className="tip-wrap" data-tip={held ? t('AI 剪完才能套用', 'Apply it when the AI finishes') : undefined}><button type="button" className="button primary" disabled={disabled || held || !words.trim()} onClick={onApply}>{t('套用', 'Apply')}</button></span></>}</div>
  </div>
}
