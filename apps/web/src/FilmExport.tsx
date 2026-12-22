import { useEffect, useRef, useState } from 'react'
import { t, useLocale } from './i18n'
import { HelpPopover } from './HelpPopover'
import { fileSize, sizeRange } from './filmNames'
import { addStyleSkill, cancelFilmExport, getFilmExport, revealFilmExport, startFilmExport } from './api'
import type { FilmExportJob, FilmExportOptions, FilmExportQuality } from './api'
import { fileBrowser } from './system'

const SIZE_NOTES: Record<number, () => string> = {
  720: () => t('檔案小，傳訊息分享夠用', 'Small file; fine for sharing in a message'),
  1080: () => t('大部分平台的標準', 'The standard for most platforms'),
  2160: () => t('最清楚，匯出最久', 'Sharpest; takes longest'),
}
const QUALITY_NAMES: Record<FilmExportQuality, [() => string, () => string]> = {
  standard: [() => t('標準', 'Standard'), () => t('檔案較小', 'Smaller file')],
  high: [() => t('高', 'High'), () => t('看不出壓縮痕跡', 'No visible compression')],
  best: [() => t('最佳', 'Best'), () => t('接近原始畫質，檔案很大', 'Close to the original; large file')],
}

/** Pick a size and quality, then watch this version render again as the finished MP4. */
export function FilmExport({ projectId, runId, csrf, revisionId, sourceFolderName = null, pendingNotesCount = 0, onClose }: { projectId: string; runId: string; csrf: string; revisionId: string; sourceFolderName?: string | null; pendingNotesCount?: number; onClose: () => void }) {
  const [options, setOptions] = useState<FilmExportOptions | null>(null)
  const [job, setJob] = useState<FilmExportJob | null>(null)
  const [size, setSize] = useState(0)
  const [quality, setQuality] = useState<FilmExportQuality>('high')
  const [error, setError] = useState('')
  const [again, setAgain] = useState(false)
  const [styleAdded, setStyleAdded] = useState('')
  const lang = useLocale()
  // Asked again when the language changes; the choices already made stay.
  const chosenFor = useRef<string | null>(null)
  useEffect(() => {
    let disposed = false
    void getFilmExport(projectId, runId).then((next) => {
      if (disposed) return
      setOptions(next); setJob(next.job)
      if (chosenFor.current !== `${projectId}:${runId}`) { chosenFor.current = `${projectId}:${runId}`; setSize(next.default_resolution); setQuality(next.default_quality) }
    }).catch((e) => { if (!disposed) setError(e instanceof Error ? e.message : String(e)) })
    return () => { disposed = true }
  }, [projectId, runId, lang])
  const running = job?.state === 'running'
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => { setNow(Date.now()); void getFilmExport(projectId, runId).then((next) => setJob(next.job)).catch(() => { /* The next tick asks again. */ }) }, 1000)
    return () => window.clearInterval(timer)
  }, [running, projectId, runId])
  const estimate = options?.estimated_bytes?.[String(size)]
  const elapsed = job?.started_at ? Math.max(0, Math.floor((now - new Date(job.started_at).getTime()) / 1000)) : null

  async function start() {
    setError(''); setAgain(false)
    try { setJob(await startFilmExport(csrf, projectId, runId, revisionId, size, quality)) }
    catch (e) { setError(e instanceof Error ? e.message : t('沒辦法開始匯出。', 'The export could not start.')) }
  }
  async function act(work: () => Promise<unknown>) {
    try { await work() } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const done = job?.state === 'succeeded' && !again
  return <>
    <div className="inline-title-help">
      <h3>{t('匯出影片', 'Export the film')}</h3>
      <HelpPopover label={t('存檔位置與匯出說明', 'Save location and details')}>
        <p>{t('存檔位置：', 'Saves to: ')}<strong>{sourceFolderName ? `${sourceFolderName} / Clipen 匯出` : t('素材資料夾 / Clipen 匯出', 'Footage folder / Clipen 匯出')}</strong></p>
        <p>{t('輸出為高畫質 MP4，不影響審片預覽檔。', 'Exports a high-quality MP4 without affecting the review preview.')}</p>
      </HelpPopover>
    </div>
    {error && <p className="rv-note" role="alert">{error}</p>}
    {running ? <>
      <p>{t(`正在用較好的畫質匯出這一版。可以關掉這個視窗繼續做別的事，好了會在${fileBrowser()}打開。`, `Rendering this version again at a finer quality. You can close this and carry on; ${fileBrowser()} opens it when done.`)}</p>
      {/* Drawing graphics takes most of the time but little of the measured work, so a percentage would stall
          and then jump; the step and its count (製作畫面效果 3/12) say honestly where it is. */}
      <div className="rv-export-progress" role="status" aria-live="polite">
        <div className="rv-render-bar is-indeterminate" aria-hidden="true"><i /></div>
        <span>{job.stage ?? t('準備中', 'Getting ready')}{elapsed !== null ? t(` · 已經 ${clockText(elapsed)}`, ` · ${clockText(elapsed)} so far`) : ''}</span>
      </div>
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => void act(async () => setJob((await cancelFilmExport(csrf, projectId, runId) as { job: FilmExportJob | null }).job))}>{t('取消匯出', 'Cancel export')}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('在背景繼續', 'Keep going in the background')}</button>
      </div>
    </> : done && job ? <>
      <p>{t('匯出好了，已存到素材資料夾裡的「Clipen 匯出」。', 'Done. It is saved in “Clipen 匯出” inside your footage folder.')}</p>
      {job.path && <p className="rv-path">{job.path}</p>}
      {job.style_path && <div className="rv-style-skill">
        <p>{t('這支片的剪輯風格也整理成樣板，放在旁邊的資料夾。加入「我的剪輯樣板」後，下一支片就能用同樣的感覺剪。', "This film's editing style is saved beside it as a template. Add it to My templates and your next film can be cut the same way.")}</p>
        <p className="rv-path">{job.style_path}</p>
        {styleAdded ? <p role="status">{t(`已加入「${styleAdded}」，製作新影片時就能選用。`, `Added “${styleAdded}”. Choose it when you make a new film.`)}</p>
          : <button type="button" className="button secondary" onClick={() => void act(async () => setStyleAdded((await addStyleSkill(csrf, projectId, runId)).name))}>{t('加入我的剪輯樣板', 'Add to My templates')}</button>}
      </div>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => setAgain(true)}>{t('用其他設定再匯出', 'Export with other settings')}</button>
        <button type="button" className="button secondary" onClick={() => void act(() => revealFilmExport(csrf, projectId, runId))}>{t(`在${fileBrowser()}顯示`, `Show in ${fileBrowser()}`)}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('好', 'OK')}</button>
      </div>
    </> : <>
      {pendingNotesCount > 0 && <div className="rv-export-pending-warn" role="alert">
        <strong>{t(`你有 ${pendingNotesCount} 筆審片注記尚未交給 AI 修改`, `You have ${pendingNotesCount} unapplied review note${pendingNotesCount === 1 ? '' : 's'}`)}</strong>
        <p>{t('現在匯出的是修改前的版本，不會包含剛寫的注記。若要套用修改，請先取消並按「交給 AI 修改」。', 'Exporting now saves the version before your notes. To include those edits, cancel and click “Hand to the AI” first.')}</p>
      </div>}
      {job?.state === 'failed' && !again && <p className="rv-note">{job.error}</p>}
      {options && <>
        <fieldset className="rv-export-choice">
          <legend>{t('解析度', 'Resolution')}</legend>
          <div role="radiogroup" aria-label={t('解析度', 'Resolution')}>
            {options.resolutions.map((choice) => <button key={choice.short_side} type="button" role="radio" aria-checked={size === choice.short_side} data-tip={SIZE_NOTES[choice.short_side]?.()} onClick={() => setSize(choice.short_side)}>
              <strong>{choice.label}</strong></button>)}
          </div>
          {!options.resolutions.some((choice) => choice.short_side === 2160) && <small className="rv-export-hint">{t('原始素材不到 4K，所以不提供 4K。', 'The source footage is below 4K, so 4K is not offered.')}</small>}
        </fieldset>
        <fieldset className="rv-export-choice">
          <legend>{t('畫質', 'Quality')}</legend>
          <div role="radiogroup" aria-label={t('畫質', 'Quality')}>
            {options.qualities.map((choice) => <button key={choice} type="button" role="radio" aria-checked={quality === choice} data-tip={QUALITY_NAMES[choice][1]()} onClick={() => setQuality(choice)}>
              <strong>{QUALITY_NAMES[choice][0]()}</strong>{estimate?.[choice] && <small>{fileSize(estimate[choice])}</small>}</button>)}
          </div>
        </fieldset>
        {estimate?.[quality] && <p className="rv-export-estimate">{t(`預估約 ${fileSize(estimate[quality])}（視畫面動態 ${sizeRange(estimate[quality])}）。`, `Estimated around ${fileSize(estimate[quality])} (${sizeRange(estimate[quality])} depending on motion).`)}</p>}
      </>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={onClose}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={!options || !size} onClick={() => void start()}>{t('開始匯出', 'Export')}</button>
      </div>
    </>}
  </>
}

function clockText(seconds: number): string {
  return seconds < 60 ? t(`${seconds} 秒`, `${seconds}s`) : t(`${Math.floor(seconds / 60)} 分 ${String(seconds % 60).padStart(2, '0')} 秒`, `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, '0')}s`)
}
