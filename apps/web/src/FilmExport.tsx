import { useEffect, useRef, useState } from 'react'
import { Seen } from './features'
import { t, useLocale } from './i18n'
import { fileSize, sizeRange } from './filmNames'
import { placeName } from './places'
import { addStyleSkill, cancelFilmExport, clearFilmExport, getFilmExport, placeFilmExport, revealFilmExport, startFilmExport } from './api'
import type { FilmExportJob, FilmExportOptions, FilmExportPlace, FilmExportQuality, FilmIn4k } from './api'
import { fileBrowser, inFileBrowser } from './system'
import { FilmCoverChoice } from './FilmCover'
import { unconfirmedMusic } from './musicFinds'
import type { MusicCredit } from './MusicCredits'
import { keepLacksRead, lacksReadOf, untold } from './notDrawn'

const QUALITY_NAMES: Record<FilmExportQuality, [() => string, () => string]> = {
  best: [() => t('一般', 'Normal'), () => ''],
  high: [() => t('小一點', 'Smaller'), () => t('小約三成，畫質略低', 'About a third smaller, slightly lower quality')],
}

/** Pick a size, then watch this version be saved as the finished MP4. How it is compressed is only asked in the advanced settings, and only where it is compressed. */
export function FilmExport({ projectId, runId, csrf, revisionId, sourceFolderName = null, pendingNotesCount = 0, music = [], onLacksRead, onCover, onClose }: { projectId: string; runId: string; csrf: string; revisionId: string; sourceFolderName?: string | null; pendingNotesCount?: number; music?: MusicCredit[]; /** What the film is without was told here. */ onLacksRead?: (key: string) => void; onCover?: (cover: { frame: number; chosen: boolean }) => void; onClose: () => void }) {
  const [options, setOptions] = useState<FilmExportOptions | null>(null)
  const [job, setJob] = useState<FilmExportJob | null>(null)
  const [size, setSize] = useState(0)
  const [quality, setQuality] = useState<FilmExportQuality>('best')
  const [place, setPlace] = useState<FilmExportPlace | null>(null)
  const [choosing, setChoosing] = useState(false)
  const [error, setError] = useState('')
  const [again, setAgain] = useState(false)
  const [starting, setStarting] = useState(false)
  const [styleAdded, setStyleAdded] = useState('')
  const lang = useLocale()
  // Asked again when the language changes; the choices already made stay.
  const chosenFor = useRef<string | null>(null)
  useEffect(() => {
    let disposed = false
    void getFilmExport(projectId, runId).then((next) => {
      if (disposed) return
      setOptions(next); setJob(next.job); setPlace(next.place ?? null)
      if (chosenFor.current !== `${projectId}:${runId}`) { chosenFor.current = `${projectId}:${runId}`; setSize(next.default_resolution); setQuality(next.default_quality)
        // One that did not finish is offered again as it was.
        if (next.job && ['interrupted', 'failed'].includes(next.job.state) && next.resolutions.some((choice) => choice.short_side === next.job?.short_side && !choice.off)) { setSize(next.job.short_side); setQuality(next.job.quality) } }
    }).catch((e) => { if (!disposed) setError(e instanceof Error ? e.message : String(e)) })
    return () => { disposed = true }
  }, [projectId, runId, lang])
  const unclear = unconfirmedMusic(music)
  const running = job?.state === 'running'
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => { setNow(Date.now()); void getFilmExport(projectId, runId).then((next) => setJob(next.job)).catch(() => { /* The next tick asks again. */ }) }, 1000)
    return () => window.clearInterval(timer)
  }, [running, projectId, runId])
  // The sizes are measured on the film while the dialog is open; until then they are rough.
  const measuring = !running && options?.measuring === true
  useEffect(() => {
    if (!measuring) return
    const timer = window.setInterval(() => { void getFilmExport(projectId, runId, size, quality).then((next) => setOptions(next)).catch(() => { /* The next tick asks again. */ }) }, 1000)
    return () => window.clearInterval(timer)
  }, [measuring, projectId, runId, size, quality])
  const chosen = options?.resolutions.find((choice) => choice.short_side === size)
  const large = size === 2160 && !chosen?.off ? options?.in_4k ?? null : null
  const anew = large?.room !== undefined
  // What 4K takes is found out once it is chosen; asked again when an export has ended, which may have left shots behind.
  const [asked, setAsked] = useState(0)
  useEffect(() => {
    if (running || !anew) return
    let disposed = false
    void getFilmExport(projectId, runId, 2160, quality).then((next) => { if (!disposed) setOptions(next) }).catch(() => { /* The rest of the dialog stays as it is. */ })
    return () => { disposed = true }
  }, [running, anew, quality, projectId, runId, asked])
  useEffect(() => {
    if (running || !anew || !large?.measuring) return
    const timer = window.setInterval(() => setAsked((n) => n + 1), 1500)
    return () => window.clearInterval(timer)
  }, [running, anew, large?.measuring])
  const asMade = chosen?.as_made === true
  const estimate = options?.estimated_sizes?.[String(size)]
  /** The one size shown with a choice, at the compression picked where there is any. */
  const sizeText = (side: number, how: FilmExportQuality) => {
    const found = options?.estimated_sizes?.[String(side)]
    if (!found) return null
    // Told from the finished film, it is close already; from the length alone it may be ten times out.
    const wide = found[how].most > 2 * found[how].least && !(side === 2160 && options?.in_4k?.room)
    return found.measured ? fileSize(found[how].likely) : measuring && wide ? t('試算中', 'Working it out') : t(`約 ${fileSize(found[how].likely)}`, `About ${fileSize(found[how].likely)}`)
  }
  const elapsed = job?.started_at ? Math.max(0, Math.floor((now - new Date(job.started_at).getTime()) / 1000)) : null

  async function start() {
    // With little room left on the disk the film is measured first, which takes a moment.
    if (place?.away) return choosePlace(true)
    setError(''); setAgain(false); setStarting(true)
    try { setJob(await startFilmExport(csrf, projectId, runId, revisionId, size, asMade ? 'best' : quality)) }
    catch (e) { setError(e instanceof Error ? e.message : t('沒辦法開始匯出。', 'The export could not start.'))
      // Checking the disk may have measured the film, or stopped that beside the dialog.
      void getFilmExport(projectId, runId, size, quality).then(setOptions).catch(() => { /* The sizes shown stay. */ }) }
    finally { setStarting(false) }
  }
  async function act(work: () => Promise<unknown>) {
    try { await work() } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }

  async function choosePlace(choose: boolean) {
    setError(''); setChoosing(true)
    try { const next = await placeFilmExport(csrf, projectId, runId, choose); if (next) setPlace(next) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setChoosing(false) }
  }

  const beside = sourceFolderName ? `${sourceFolderName} / Clipen 匯出` : t('素材資料夾 / Clipen 匯出', 'Footage folder / Clipen 匯出')
  const placed = place?.away ? t('匯出位置的磁碟未連接', 'Export disk not connected') : place?.chosen && place.path ? placeName(place.path) : beside
  const done = job?.state === 'succeeded' && !again
  // Told here once; it stays to be read until this is closed.
  const [lacksRead] = useState(() => lacksReadOf(projectId))
  const lacks = done ? untold(job?.not_drawn, lacksRead) : null
  useEffect(() => { if (lacks) { keepLacksRead(projectId, lacks.key); onLacksRead?.(lacks.key) } }, [lacks?.key]) // eslint-disable-line react-hooks/exhaustive-deps
  return <>
    <h3>{t('匯出影片', 'Export the film')}</h3>
    {error && <p className="rv-note" role="alert">{error}</p>}
    {running ? <>
      <p>{t('Clipen 要開著', 'Keep Clipen open')}</p>
      {/* Drawing graphics takes most of the time but little of the measured work, so a percentage would stall
          and then jump; the step and its count (製作畫面效果 3/12) say honestly where it is. */}
      <div className="rv-export-progress" role="status" aria-live="polite">
        {job.in_4k?.of ? <div className="rv-render-bar" aria-hidden="true"><i style={{ width: `${Math.max(2, Math.round(job.progress * 100))}%` }} /></div>
          : <div className="rv-render-bar is-indeterminate" aria-hidden="true"><i /></div>}
        <span>{job.stage ?? (job.in_4k?.of ? shotsText(job.in_4k.done ?? 0, job.in_4k.of, job.in_4k.left_seconds) : t('準備中', 'Getting ready'))}{elapsed !== null ? t(` · 已經 ${clockText(elapsed)}`, ` · ${clockText(elapsed)} so far`) : ''}</span>
      </div>
      {job.in_4k?.of && <p className="rv-export-estimate">{t('取消也會留著進度', 'Cancelling keeps the progress')}</p>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => void act(async () => setJob((await cancelFilmExport(csrf, projectId, runId) as { job: FilmExportJob | null }).job))}>{t('取消匯出', 'Cancel export')}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('在背景繼續', 'Keep going in the background')}</button>
      </div>
    </> : done && job ? <>
      <p>{t('匯出好了', 'Exported')}</p>
      {job.path && <p className="rv-path">{placeName(job.path, 3)}</p>}
      {job.cover && <p className="rv-export-estimate" role="status">{job.cover.lacks === 'picture' ? t('封面沒存成', 'The cover could not be saved; the film is fine') : job.cover.lacks === 'title' ? t('封面在旁邊，少了標題', 'The cover is beside it, without its title') : t('封面在旁邊', 'The cover is beside it')}</p>}
      {lacks && <p className="rv-export-estimate" role="status">{lacks.said}</p>}
      {job.in_4k?.shots !== undefined && <p className="rv-export-estimate">{realText(job.in_4k.shots, job.in_4k.real ?? [], job.in_4k.taken ?? [])}</p>}
      {job.style_path && <div className="rv-style-skill">
        <p>{t('剪輯風格也存在旁邊', 'Its editing style is saved beside it')}</p>
        <p className="rv-path">{placeName(job.style_path, 3)}</p>
        {styleAdded ? <p role="status">{t('已加入', 'Added')}</p>
          : <button type="button" className="button secondary" onClick={() => void act(async () => setStyleAdded((await addStyleSkill(csrf, projectId, runId)).name))}>{t('加入我的剪輯樣板', 'Add to My templates')}</button>}
      </div>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={() => setAgain(true)}>{t('再匯出一次', 'Export again')}</button>
        <button type="button" className="button secondary" onClick={() => void act(() => revealFilmExport(csrf, projectId, runId))}>{t(`${inFileBrowser()}顯示`, `Show in ${fileBrowser()}`)}</button>
        <button type="button" className="button primary" onClick={onClose}>{t('好', 'OK')}</button>
      </div>
    </> : <>
      {pendingNotesCount > 0 && <div className="rv-export-pending-warn" role="alert">
        <strong>{t(`還有 ${pendingNotesCount} 筆注記沒改進去`, `${pendingNotesCount} notes not in the film yet`)}</strong>
      </div>}
      {unclear.length > 0 && <div className="rv-export-pending-warn" role="status">
        <strong>{t('配樂的授權狀態未確認', 'The licence of the music is not confirmed')}</strong>
        <p>{t('公開前請到歌曲頁面確認：', 'Before publishing, check the song’s page: ')}{unclear.map((song, index) => <span key={song.name}>{index > 0 && t('、', ', ')}<a href={song.url} target="_blank" rel="noreferrer">{song.name}</a></span>)}</p>
      </div>}
      {job?.state === 'failed' && !again && <div className="rv-note" role="alert">
        <p>{job.error}</p>
        {job.kept && <p>{t('已經算好，再匯出很快', 'Already made; exporting again is quick')}</p>}
      </div>}
      {job?.state === 'interrupted' && !again && <p className="rv-note" role="alert">{large?.there ? t('上次沒匯出完，會接著算', 'The last export was not finished; it goes on from there') : t('上次沒匯出完，請再匯出一次', 'The last export was not finished; export again')}</p>}
      {options && <>
        <fieldset className="rv-export-choice">
          <legend>{t('解析度', 'Resolution')}</legend>
          {options.resolutions.some((choice) => choice.short_side === 2160) && <Seen of="export_4k" />}
          <div role="radiogroup" aria-label={t('解析度', 'Resolution')}>
            {options.resolutions.map((choice) => <button key={choice.short_side} type="button" role="radio" aria-checked={size === choice.short_side} aria-disabled={!!choice.off} data-tip={choice.off ?? undefined} onClick={() => { if (!choice.off) setSize(choice.short_side) }}>
              <strong>{choice.label}</strong><small>{choice.off ? t('不能選', 'Not available') : sizeText(choice.short_side, quality)}</small></button>)}
          </div>
        </fieldset>
        {!asMade && options.qualities.length > 1 && <fieldset className="rv-export-choice">
          <legend>{t('檔案大小', 'File size')}</legend>
          <div role="radiogroup" aria-label={t('檔案大小', 'File size')}>
            {options.qualities.map((choice) => <button key={choice} type="button" role="radio" aria-checked={quality === choice} data-tip={QUALITY_NAMES[choice][1]() || undefined} onClick={() => setQuality(choice)}>
              <strong>{QUALITY_NAMES[choice][0]()}</strong><small>{sizeText(size, choice)}</small></button>)}
          </div>
        </fieldset>}
        {options.resolutions.map((choice) => choice.footage_away && <p key={choice.short_side} className="rv-export-4k">{choice.off}</p>)}
        {large && <div className="rv-export-4k" role="status">
          <p><strong>{realText(large.shots, large.real)}</strong></p>
          {large.drawn_small.length > 0 && <p>{t(`第 ${large.drawn_small.join('、')} 顆裡有些畫出來的圖只能放大。`, `Some of what is drawn in ${shotsNamed(large.drawn_small)} can only be enlarged.`)}</p>}
          {anew && large.there !== large.shots && <p>{[large.seconds ? spanText(large.seconds) : large.measuring ? t('正在估時間', 'Working out the time') : null, estimate && t(`檔案 ${sizeRange(estimate[quality].least, estimate[quality].most)}`, `${sizeRange(estimate[quality].least, estimate[quality].most)} file`), t(`要留 ${fileSize(large.room ?? 0)} 空間`, `${fileSize(large.room ?? 0)} free space needed`)].filter(Boolean).join(' · ')}</p>}
          {(!!large.there || !!large.kept_bytes) && <p>{!large.there ? t('上次算的用不到了', 'Last time’s shots no longer fit')
            : large.there === large.shots ? t('已經算好', 'Already made')
              : t(`已算好 ${large.there} 顆`, `${large.there} shots already made`)}
            {!!large.kept_bytes && <button type="button" className="rv-link" onClick={() => void act(async () => { await clearFilmExport(csrf, projectId, runId); setAsked((n) => n + 1) })}>{t(`清掉（${fileSize(large.kept_bytes)}）`, `Clear (${fileSize(large.kept_bytes)})`)}</button>}</p>}
        </div>}
        <FilmCoverChoice projectId={projectId} runId={runId} csrf={csrf} revisionId={revisionId} onCover={onCover} />
        <div className="rv-export-place">
          <span>{t('存到', 'Save to')}</span><span className="rv-path">{placed}</span>
          <button type="button" className="button ghost" disabled={choosing} onClick={() => void choosePlace(true)}>{t('換位置', 'Change')}</button>
          {place?.chosen && <button type="button" className="button ghost" disabled={choosing} onClick={() => void choosePlace(false)}>{t('改回素材旁邊', 'Back to beside the footage')}</button>}
        </div>
      </>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={onClose}>{t('取消', 'Cancel')}</button>
        <button type="button" className="button primary" disabled={!options || !size || starting} onClick={() => void start()}>{starting ? t('準備中', 'Getting ready') : t('開始匯出', 'Export')}</button>
      </div>
    </>}
  </>
}

/** How many shots are 4K from the footage itself, and which are only enlarged. */
/** In English: shot 8; shots 8 and 17; shots 2, 8 and 17. */
function shotsNamed(which: number[]): string {
  return which.length === 1 ? `shot ${which[0]}` : `shots ${which.slice(0, -1).join(', ')} and ${which.at(-1)}`
}

function realText(shots: number, real: number[], taken: number[] = []): string {
  const rest = Array.from({ length: shots }, (_, n) => n + 1).filter((n) => !real.includes(n))
  const failed = taken.length ? t(`第 ${taken.join('、')} 顆做不出 4K，用 1080p 的畫面放大。`, ` ${shotsNamed(taken).replace('s', 'S')} could not be made in 4K, so ${taken.length === 1 ? 'it is' : 'they are'} enlarged from 1080p.`) : ''
  if (!rest.length) return t('全部是真的 4K', 'All real 4K') + (failed && t('。', '.') + failed)
  const named = rest.length <= 6 ? t(`，第 ${rest.join('、')} 顆放大`, `; ${shotsNamed(rest)} enlarged`) : t('，其他放大', '; the others enlarged')
  return t(`${real.length} / ${shots} 顆是真的 4K${named}`, `${real.length} of ${shots} shots ${real.length === 1 ? 'is' : 'are'} real 4K${named}`) + (failed && t('。', '.') + failed)
}

function spanText([least, most]: NonNullable<FilmIn4k['seconds']>): string {
  if (most < 90) return t('大約 1 分鐘', 'About a minute')
  const [a, b] = [Math.max(1, Math.round(least / 60)), Math.round(most / 60)]
  return a === b ? t(`大約 ${a} 分鐘`, `About ${a} min`) : t(`大約 ${a} 到 ${b} 分鐘`, `About ${a}–${b} min`)
}

function shotsText(done: number, of: number, left?: number | null): string {
  const some = t(`已算 ${done}/${of} 顆`, `${done} of ${of} shots made`)
  if (left == null) return some
  return some + (left < 30 ? t(' · 快好了', ' · nearly there') : t(` · 大約還要 ${Math.ceil(left / 60)} 分鐘`, ` · about ${Math.ceil(left / 60)} min left`))
}

function clockText(seconds: number): string {
  return seconds < 60 ? t(`${seconds} 秒`, `${seconds}s`) : t(`${Math.floor(seconds / 60)} 分 ${String(seconds % 60).padStart(2, '0')} 秒`, `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, '0')}s`)
}
