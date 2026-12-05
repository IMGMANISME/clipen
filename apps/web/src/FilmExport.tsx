import { useEffect, useState } from 'react'
import { t } from './i18n'
import { addStyleSkill, cancelFilmExport, getFilmExport, revealFilmExport, startFilmExport } from './api'
import type { FilmExportJob, FilmExportOptions, FilmExportQuality } from './api'

const SIZE_NOTES: Record<number, () => string> = {
  720: () => t('檔案小，傳訊息分享夠用', 'Small file; fine for sharing in a message'),
  1080: () => t('大部分平台的標準', 'The standard for most platforms'),
  2160: () => t('最清楚，輸出最久', 'Sharpest; takes longest'),
}
const QUALITY_NAMES: Record<FilmExportQuality, [() => string, () => string]> = {
  standard: [() => t('標準', 'Standard'), () => t('檔案較小', 'Smaller file')],
  high: [() => t('高', 'High'), () => t('看不出壓縮痕跡', 'No visible compression')],
  best: [() => t('最佳', 'Best'), () => t('接近原始畫質，檔案很大', 'Close to the original; large file')],
}

/** Pick a size and quality, then watch this version render again as the finished MP4. */
export function FilmExport({ projectId, runId, csrf, revisionId, onClose }: { projectId: string; runId: string; csrf: string; revisionId: string; onClose: () => void }) {
  const [options, setOptions] = useState<FilmExportOptions | null>(null)
  const [job, setJob] = useState<FilmExportJob | null>(null)
  const [size, setSize] = useState(0)
  const [quality, setQuality] = useState<FilmExportQuality>('high')
  const [error, setError] = useState('')
  const [again, setAgain] = useState(false)
  const [styleAdded, setStyleAdded] = useState('')
  useEffect(() => {
    let disposed = false
    void getFilmExport(projectId, runId).then((next) => {
      if (disposed) return
      setOptions(next); setJob(next.job); setSize(next.default_resolution); setQuality(next.default_quality)
    }).catch((e) => { if (!disposed) setError(e instanceof Error ? e.message : String(e)) })
    return () => { disposed = true }
  }, [projectId, runId])
  const running = job?.state === 'running'
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => { void getFilmExport(projectId, runId).then((next) => setJob(next.job)).catch(() => { /* The next tick asks again. */ }) }, 1000)
    return () => window.clearInterval(timer)
  }, [running, projectId, runId])

  async function start() {
    setError(''); setAgain(false)
    try { setJob(await startFilmExport(csrf, projectId, runId, revisionId, size, quality)) }
    catch (e) { setError(e instanceof Error ? e.message : t('沒辦法開始輸出。', 'The export could not start.')) }
  }
  async function act(work: () => Promise<unknown>) {
    try { await work() } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  const done = job?.state === 'succeeded' && !again
  return <>
    <h3>{t('輸出成品', 'Export the film')}</h3>
    {error && <p className="rv-note" role="alert">{error}</p>}
    {running ? <>
      <p>{t('正在用較好的畫質重新輸出這一版。可以關掉這個視窗繼續做別的事，好了會在 Finder 打開。', 'Rendering this version again at a finer quality. You can close this and carry on; Finder opens it when done.')}</p>
      <div className="rv-export-progress" role="status" aria-live="polite">
        <div className="rv-render-bar" aria-hidden="true"><i style={{ width: `${Math.max(3, job.progress * 100)}%` }} /></div>
        <span>{Math.round(job.progress * 100)}%{job.stage ? ` · ${job.stage}` : ''}</span>
      </div>
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => void act(async () => setJob((await cancelFilmExport(csrf, projectId, runId) as { job: FilmExportJob | null }).job))}>{t('取消輸出', 'Cancel export')}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('在背景繼續', 'Keep going in the background')}</button>
      </div>
    </> : done && job ? <>
      <p>{t('輸出好了，已存到毛片資料夾裡的「Clipen 匯出」。', 'Done. It is saved in “Clipen 匯出” inside the footage folder.')}</p>
      {job.path && <p className="rv-path">{job.path}</p>}
      {job.style_path && <div className="rv-style-skill">
        <p>{t('這支片的剪輯風格也整理成樣板，放在旁邊的資料夾。加入「我的剪輯樣板」後，下一支片就能用同樣的感覺剪。', "This film's editing style is saved beside it as a template. Add it to My templates and your next film can be cut the same way.")}</p>
        <p className="rv-path">{job.style_path}</p>
        {styleAdded ? <p role="status">{t(`已加入「${styleAdded}」，製作新影片時就能選用。`, `Added “${styleAdded}”. Choose it when you make a new film.`)}</p>
          : <button type="button" className="button secondary" onClick={() => void act(async () => setStyleAdded((await addStyleSkill(csrf, projectId, runId)).name))}>{t('加入我的剪輯樣板', 'Add to My templates')}</button>}
      </div>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => setAgain(true)}>{t('用其他設定再輸出', 'Export with other settings')}</button>
        <button type="button" className="button secondary" onClick={() => void act(() => revealFilmExport(csrf, projectId, runId))}>{t('在 Finder 顯示', 'Show in Finder')}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('好', 'OK')}</button>
      </div>
    </> : <>
      <p>{t('用這一版重新輸出畫質較好的 MP4（H.264），存到毛片資料夾裡的「Clipen 匯出」。審片時播的是較小的預覽檔，不受影響。', 'Renders this version again as a finer MP4 (H.264) into “Clipen 匯出” inside the footage folder. The smaller preview you review with is not affected.')}</p>
      {job?.state === 'failed' && !again && <p className="rv-note">{job.error}</p>}
      {options && <>
        <fieldset className="rv-export-choice">
          <legend>{t('解析度', 'Resolution')}</legend>
          <div role="radiogroup" aria-label={t('解析度', 'Resolution')}>
            {options.resolutions.map((choice) => <button key={choice.short_side} type="button" role="radio" aria-checked={size === choice.short_side} onClick={() => setSize(choice.short_side)}>
              <strong>{choice.label}</strong><small>{SIZE_NOTES[choice.short_side]?.()}</small></button>)}
          </div>
          {!options.resolutions.some((choice) => choice.short_side === 2160) && <small className="rv-export-hint">{t('毛片本身不到 4K，所以不提供 4K。', 'The footage is below 4K, so 4K is not offered.')}</small>}
        </fieldset>
        <fieldset className="rv-export-choice">
          <legend>{t('畫質', 'Quality')}</legend>
          <div role="radiogroup" aria-label={t('畫質', 'Quality')}>
            {options.qualities.map((choice) => <button key={choice} type="button" role="radio" aria-checked={quality === choice} onClick={() => setQuality(choice)}>
              <strong>{QUALITY_NAMES[choice][0]()}</strong><small>{QUALITY_NAMES[choice][1]()}</small></button>)}
          </div>
        </fieldset>
      </>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={onClose}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={!options || !size} onClick={() => void start()}>{t('開始輸出', 'Export')}</button>
      </div>
    </>}
  </>
}
