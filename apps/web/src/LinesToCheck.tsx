import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import type { LineToCheck } from './api'
import { t } from './i18n'
import { rememberSkipped, settledLines, skippedLines, whyLeftOut } from './linesToCheck'
import { clock } from './reviewModel'
import { StudioIcon } from './StudioIcon'

/** The lines Clipen was not sure of: the person plays each one, types what was said, and puts them all in at once. */
export function LinesToCheck({ projectId, lines, fps, player, disabled, onSeek, onSave }: {
  projectId: string; lines: LineToCheck[]; fps: number; player: RefObject<HTMLVideoElement | null>; disabled: boolean
  onSeek: (seconds: number) => void
  onSave: (lines: Array<{ cue_id: string; text: string }>) => Promise<boolean>
}) {
  const [skipped, setSkipped] = useState(() => skippedLines(projectId))
  // What the person settled on for a line; one left alone is not in here.
  const [answers, setAnswers] = useState<Record<string, string | undefined>>({})
  const [playing, setPlaying] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const stop = useRef<(() => void) | null>(null)
  useEffect(() => () => stop.current?.(), [])
  const shown = lines.filter((line) => !skipped.includes(line.cue_id))
  const settled = settledLines(shown, answers)
  if (!lines.length) return null

  function skip(ids: string[]) { setSkipped(ids); rememberSkipped(projectId, ids) }
  function listen(line: LineToCheck) {
    stop.current?.()
    const video = player.current
    // A little before and after, so the first and last words are heard whole.
    const from = Math.max(0, line.start_frame / fps - 0.3)
    const until = (line.start_frame + line.duration_frames) / fps + 0.3
    onSeek(from)
    if (!video) return
    const check = () => { if (video.currentTime >= until) { video.pause(); done() } }
    const done = () => { video.removeEventListener('timeupdate', check); video.removeEventListener('pause', done); stop.current = null; setPlaying(null) }
    video.addEventListener('timeupdate', check)
    stop.current = done
    setPlaying(line.cue_id)
    void video.play().then(() => video.addEventListener('pause', done), done)
  }
  async function save() {
    if (!settled.length || saving) return
    setSaving(true)
    try { if (await onSave(settled)) setAnswers({}) } finally { setSaving(false) }
  }

  return <details className="rv-check" open={shown.length > 0}>
    <summary><strong>{t('沒把握的句子', 'Lines to check')}</strong><span className="rv-count">{shown.length}</span></summary>
    {shown.length > 0 && <p className="rv-check-lead">{t('這幾句聽不準，聽一下再放', 'Not heard clearly; listen before adding them')}</p>}
    <ul>{shown.map((line) => {
      const answer = answers[line.cue_id]
      const at = clock(line.start_frame / fps)
      const set = (text: string | undefined) => setAnswers({ ...answers, [line.cue_id]: text })
      return <li key={line.cue_id} className={answer?.trim() ? 'is-settled' : ''}>
        <div className="rv-check-line">
          <button type="button" className="button secondary" aria-label={t(`聽 ${at} 這句`, `Play the line at ${at}`)} onClick={() => listen(line)}><StudioIcon name={playing === line.cue_id ? 'audio' : 'play'} size={16} />{at}</button>
          <span>{whyLeftOut(line)}</span>
        </div>
        <input type="text" maxLength={80} value={answer ?? line.text} disabled={disabled} aria-label={t(`${at} 這句的字幕`, `Caption for the line at ${at}`)}
          onChange={(event) => set(event.target.value)} />
        {line.guess && <button type="button" className="rv-check-other" disabled={disabled} onClick={() => set(line.guess)}>{t(`AI 猜是：${line.guess}`, `The AI thinks: ${line.guess}`)}</button>}
        {line.other && <button type="button" className="rv-check-other" disabled={disabled} onClick={() => set(line.other!.slice(0, 80))}>{t(`另一次聽到：${line.other}`, `Also heard as: ${line.other}`)}</button>}
        <div className="rv-check-line">
          <label><input type="checkbox" checked={Boolean(answer?.trim())} disabled={disabled} onChange={(event) => set(event.target.checked ? line.text : undefined)} />{t('字是對的', 'The words are right')}</label>
          <button type="button" className="button ghost" onClick={() => skip([...skipped, line.cue_id])}>{t('不放字幕', 'Leave it out')}</button>
        </div>
      </li>
    })}</ul>
    {shown.length > 0 && <button type="button" className="button secondary" disabled={disabled || saving || !settled.length} onClick={() => void save()}>{settled.length ? t(`放上 ${settled.length} 句字幕`, `Add ${settled.length} ${settled.length === 1 ? 'caption' : 'captions'}`) : t('勾選聽過的句子', 'Tick the lines you have heard')}</button>}
    {shown.length < lines.length && <button type="button" className="button ghost" onClick={() => skip(skipped.filter((id) => !lines.some((line) => line.cue_id === id)))}>{t(`叫回不放字幕的 ${lines.length - shown.length} 句`, `Bring back the ${lines.length - shown.length} left out`)}</button>}
  </details>
}
