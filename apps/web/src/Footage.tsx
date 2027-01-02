import { useEffect, useRef, useState } from 'react'
import type { Dispatch, ReactNode, SetStateAction } from 'react'
import { getFootageMusic, lookAtDiskAgain, sayWhatSounds } from './api'
import type { DirectoryAvailability, DirectoryReference, FootageMusic, InventoryItem, InventoryItemsPage, InventoryRun, InventorySummary, SoundKind } from './api'
import { mediaUrl } from './aiMotion'
import { HoverFilm } from './HoverFilm'
import { localized, t } from './i18n'
import { InTurn } from './InTurn'
import { binCounts } from './mediaBinCounts'
import { Pop } from './Pop'
import { clock } from './reviewModel'
import { StudioIcon } from './StudioIcon'
import { placeName } from './places'
import { IconButton } from './Tip'

const awayCopy: Record<DirectoryAvailability, string> = localized(() => ({
  available: '',
  offline: t('還原位置後自動恢復，或重新選擇', 'This resumes automatically once its location is restored, or choose it again'),
  changed: t('請還原原本的，或重新選擇', 'Restore the original one, or choose it again'),
  permission_required: t('請重選資料夾來允許存取。', 'Choose the folder again to allow access.'),
}))

const inventoryErrorCopy: Record<string, string> = localized(() => ({
  controller_restarted: t('上次沒檢查完。', 'The last check was not finished.'),
  controller_stopped: t('上次沒檢查完。', 'The last check was not finished.'),
  probe_unavailable: t('缺少 FFmpeg，裝好再檢查。', 'FFmpeg is missing. Install it, then check again.'),
  probe_unsupported: t('FFmpeg 太舊，請更新。', 'FFmpeg is too old. Update it.'),
  inventory_input_changed: t('素材有變動，請重新檢查。', 'The footage changed. Check again.'),
  root_unavailable: t('素材磁碟未連接。', 'The footage disk is not connected.'),
  root_changed: t('素材資料夾換了，請重選。', 'The folder changed. Choose it again.'),
  discovery_timeout: t('檔案太多，請縮小範圍。', 'Too many files. Choose a smaller folder.'),
  too_many_files: t('檔案太多，請縮小範圍。', 'Too many files. Choose a smaller folder.'),
  tree_too_deep: t('資料夾太多層，請整理。', 'Too many folders inside folders. Tidy it up.'),
}))

const itemIssueCopy: Record<string, string> = localized(() => ({
  entry_unreadable: t('無法讀取這個項目', 'Cannot read this item'),
  probe_unsupported: t('不支援的媒體格式', 'Unsupported format'),
  probe_unreadable: t('無法讀取媒體資訊', 'Cannot read media details'),
  probe_timeout: t('讀取媒體資訊逾時', 'Reading media details timed out'),
  probe_changed: t('檢查時檔案有變動', 'The file changed during the check'),
  probe_entry_unreadable: t('無法讀取檔案', 'Cannot read the file'),
  probe_entry_not_regular: t('檔案位置已改變', 'The file moved'),
}))

function formatBytes(value: number | null): string {
  if (value === null) return t('大小未知', 'size unknown')
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let unit = units[0]
  for (let index = 1; index < units.length && size >= 1024; index += 1) {
    size /= 1024
    unit = units[index]
  }
  return `${size >= 10 ? size.toFixed(0) : size.toFixed(1)} ${unit}`
}

function resolutionLabel(item: InventoryItem): string | null {
  const video = item.streams.find((stream) => stream.kind === 'video')
  // A phone held upright writes a lying picture and how far to turn it.
  const turned = Math.abs(Number(video?.details?.rotation ?? 0)) % 180 === 90
  const width = Number(turned ? video?.details?.height : video?.details?.width)
  const height = Number(turned ? video?.details?.width : video?.details?.height)
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null
  const shortSide = Math.min(width, height)
  const tier = shortSide >= 2160 ? '4K' : shortSide >= 1080 ? '1080p' : shortSide >= 720 ? '720p' : `${Math.round(width)}×${Math.round(height)}`
  const shape = height > width ? t('直式', 'Vertical') : width > height ? t('橫式', 'Landscape') : t('方形', 'Square')
  return `${tier} · ${shape}`
}

function subfolderOf(relativePath: string, displayName: string): string | null {
  if (!relativePath || relativePath === displayName) return null
  const slash = relativePath.lastIndexOf('/')
  return slash > 0 ? relativePath.slice(0, slash) : null
}

const issueText = (item: InventoryItem) => (item.issue_code && itemIssueCopy[item.issue_code]) || t('需要確認', 'Needs checking')

function Tile({ projectId, item }: { projectId: string; item: InventoryItem }) {
  const [thumbFailed, setThumbFailed] = useState(false)
  const duration = Number(item.probe?.duration_seconds ?? NaN)
  const long = Number.isFinite(duration) && duration > 0
  const picture = (item.kind === 'video' || item.kind === 'image') && item.status === 'usable' && !thumbFailed
  const asks = item.status === 'needs_attention'
  const facts = asks ? [issueText(item)]
    : [resolutionLabel(item), item.kind === 'video' && !item.streams.some((stream) => stream.kind === 'audio') ? t('無聲', 'Silent') : null, formatBytes(item.size_bytes)].filter(Boolean)
  return <article className={`foot-tile${asks ? ' is-asking' : ''}`} data-plays>
    <div className="foot-thumb">
      {picture ? <InTurn onFail={() => setThumbFailed(true)} src={`/api/projects/${encodeURIComponent(projectId)}/inventory/assets/${encodeURIComponent(item.asset_id)}/thumb`} />
        : <StudioIcon name={item.kind === 'video' ? 'film' : item.kind === 'audio' ? 'speaker' : 'folder'} size={24} />}
      {/* The thumbnail is the picture a second in; the clip goes on from there. */}
      {picture && item.kind === 'video' && item.version_id && <HoverFilm src={`${mediaUrl(projectId, item.version_id)}?small=1`} from={long && duration > 2 ? 1 : 0} />}
      {long && item.kind !== 'image' && <span className="work-length">{clock(Math.round(duration))}</span>}
    </div>
    <strong data-tip={item.relative_path}>{item.display_name}</strong>
    <small>{facts.join(' · ')}</small>
  </article>
}

const soundName: Record<SoundKind, string> = localized(() => ({ music: t('配樂', 'Music'), voice: t('旁白', 'Voice-over'), effect: t('音效', 'Sound') }))
const NEXT: Record<SoundKind, SoundKind> = { music: 'voice', voice: 'effect', effect: 'music' }

/** What the folder holds to listen to: none while it is not known, 'unknown' where it could not be told. */
function useSounds(projectId: string, inventoryId: string | null) {
  const [tracks, setTracks] = useState<FootageMusic[] | 'unknown' | null>(null)
  useEffect(() => {
    if (!inventoryId) return
    let active = true
    void getFootageMusic(projectId).then((files) => { if (active) setTracks(files) }).catch(() => { if (active) setTracks('unknown') })
    return () => { active = false }
  }, [projectId, inventoryId])
  return [tracks, setTracks] as const
}

/** The sounds of the folder, in the columns the pictures stand in; each says what it is, and a press says it is something else. */
function Sounds({ projectId, csrf, tracks, setTracks, items, broken, named, add }: { projectId: string; csrf: string; tracks: FootageMusic[]; setTracks: Dispatch<SetStateAction<FootageMusic[] | 'unknown' | null>>
  /** The files as the footage check told them, for where one lies and how large it is. */
  items: InventoryItem[]; /** Sound files that cannot be listened to. */ broken: InventoryItem[]; /** Under a heading, where they do not stand alone. */ named: boolean
  /** What takes more files, where there is no picture for it to stand beside. */ add?: ReactNode }) {
  const player = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  function listen(track: FootageMusic) {
    const element = player.current
    if (!element) return
    if (playing === track.version_id) { element.pause(); setPlaying(null); return }
    element.src = track.media_url
    setPlaying(track.version_id)
    void element.play().catch(() => setPlaying(null))
  }
  function sayOther(track: FootageMusic) {
    const kind = NEXT[track.kind ?? 'music'], as = (what?: SoundKind) => setTracks((rows) => !Array.isArray(rows) ? rows : rows.map((row) => row.version_id === track.version_id ? { ...row, kind: what } : row))
    as(kind)
    void sayWhatSounds(csrf, projectId, track.version_id, kind).catch(() => as(track.kind))
  }
  return <section className="foot-music" aria-label={t('資料夾裡的聲音', 'Sound in the folder')}>
    {named && <h2>{t('聲音', 'Sound')} <span className="works-count">{tracks.length + broken.length}</span></h2>}
    <ul>{tracks.map((track) => {
      const on = playing === track.version_id, file = items.find((item) => item.version_id === track.version_id)
      return <li key={track.version_id}>
        <IconButton icon={on ? 'pause' : 'play'} tone="ghost" aria-pressed={on} label={on ? t(`停止試聽 ${track.name}`, `Stop ${track.name}`) : t(`試聽 ${track.name}`, `Listen to ${track.name}`)} onClick={() => listen(track)} />
        <strong data-tip={file ? `${file.relative_path} · ${formatBytes(file.size_bytes)}` : track.name}>{track.name}</strong>
        <div>
        {track.kind && <button type="button" className="foot-kind" data-tip={t('不對？按一下換', 'Not right? Press to change it')} aria-label={t(`${track.name} 是${soundName[track.kind]}，按一下換`, `${track.name} is ${soundName[track.kind]}; press to change it`)} onClick={() => sayOther(track)}>{soundName[track.kind]}</button>}
        {track.duration_seconds != null && <small>{clock(Math.round(track.duration_seconds))}</small>}
        </div>
      </li>
    })}
      {broken.map((item) => <li key={item.asset_id} className="is-asking">
        <StudioIcon name="warning" size={18} />
        <strong data-tip={`${item.relative_path} · ${formatBytes(item.size_bytes)}`}>{item.display_name}</strong>
        <div><small>{issueText(item)}</small></div>
      </li>)}
      {add && <li className="foot-music-add">{add}</li>}</ul>
    <audio ref={player} preload="none" onEnded={() => setPlaying(null)} />
  </section>
}

const DISK_AGAIN_MS = 15_000, putAway = (projectId: string) => `clipen:slow-disk:${projectId}`
/** The disk the footage lies on gives it slowly. It goes once put away, or by itself once the disk is quick again. */
function SlowDisk({ projectId, speed }: { projectId: string; speed: number }) {
  const [now, setNow] = useState<number | null>(speed)
  const [away, setAway] = useState(() => localStorage.getItem(putAway(projectId)) !== null)
  useEffect(() => {
    const timer = window.setInterval(() => {
      void lookAtDiskAgain(projectId).then((next) => { if (next === null) localStorage.removeItem(putAway(projectId)); setNow(next) }).catch(() => undefined)
    }, DISK_AGAIN_MS)
    return () => window.clearInterval(timer)
  }, [projectId])
  if (now === null || away) return null
  const says = Math.round(now).toLocaleString()
  return <p className="foot-says" role="status"><StudioIcon name="warning" size={16} />{t(`素材磁碟讀取速度偏低（${says} MB/s），可能影響剪輯效能。請檢查傳輸線或連接埠。`, `The footage disk is reading slowly (${says} MB/s), which may affect editing performance. Check the cable or port.`)}
    <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => { localStorage.setItem(putAway(projectId), '1'); setAway(true) }}>×</button></p>
}

type Group = 'all' | 'video' | 'audio' | 'image' | 'ignored'

/** The footage of one film: the folder it comes from, everything in it, and the way on. */
export function Footage({ projectId, csrf, source, summary, page, inventoryId, loading, busy, choosing, film, onCheck, onStop, onChoose, onCancelChoose, onRemove, loadingMore, loadMoreError, onLoadMore, onStart, onWatch, onAnother, add }: {
  projectId: string
  csrf: string
  source?: DirectoryReference
  summary: InventorySummary | null
  page: InventoryItemsPage | null
  inventoryId: string | null
  loading: boolean
  busy: boolean
  /** The computer's own window for picking a folder is open. */
  choosing: boolean
  film: 'none' | 'working' | 'ready'
  onCheck: () => void
  onStop: (run: InventoryRun) => void
  onChoose: () => void
  onCancelChoose: () => void
  onRemove: () => void
  loadingMore: boolean
  loadMoreError: string | null
  onLoadMore: () => void
  onStart: () => void
  onWatch: () => void
  onAnother: () => void
  /** The tile that takes more files, last among the clips. */
  add: (checking: boolean) => ReactNode
}) {
  const [group, setGroup] = useState<Group>('all')
  const [tracks, setTracks] = useSounds(projectId, inventoryId)
  const ready = source?.availability === 'available'
  const latest = summary?.latest ?? null, current = summary?.current ?? null
  const checking = latest !== null && ['queued', 'running', 'cancelling'].includes(latest.state)
  const failed = latest !== null && ['failed', 'cancelled', 'interrupted'].includes(latest.state)
  const counted = binCounts(page)
  const items = (page?.items ?? []).filter((item) => item.status !== 'ignored')
  // A sound has nothing to look at: it stands in the list of sounds alone.
  const tiles = !ready || !inventoryId ? [] : items.filter((item) => (group === 'all' || item.kind === group) && !(item.kind === 'audio' && tracks !== 'unknown'))
  const broken = Array.isArray(tracks) ? items.filter((item) => item.kind === 'audio' && !tracks.some((track) => track.version_id === item.version_id)) : []
  const sounds = ready && inventoryId && (group === 'all' || group === 'audio') && Array.isArray(tracks) && tracks.length + broken.length > 0
    ? <Sounds projectId={projectId} csrf={csrf} tracks={tracks} setTracks={setTracks} items={items} broken={broken} named={group === 'all'} add={!tiles.length && add(checking)} /> : null
  const skipped = (page?.items ?? []).filter((item) => item.status === 'ignored' && !item.display_name.startsWith('._') && item.display_name !== '.DS_Store')
  const tabs = ([['all', t('全部', 'All'), counted.media], ['video', t('影片', 'Video'), counted.video], ['audio', t('聲音', 'Audio'), counted.audio], ['image', t('圖片', 'Photos'), counted.image], ['ignored', t('略過', 'Skipped'), counted.ignored]] as [Group, string, number][])
    .filter(([id, , count]) => id === 'all' || count > 0)
  const waiting = choosing ? <><span className="button-spinner" aria-hidden="true" />{t('等待選擇…', 'Waiting…')}</> : null

  return <div className="foot">
    <header className="foot-bar">
      <h1 className="sr-only">{t('素材', 'Media')}</h1>
      {source && <Pop width={200} className="ai-chip" panelClass="pop-menu" label={t(`素材資料夾：${source.display_name}`, `Footage folder: ${source.display_name}`)} disabled={choosing} tip={placeName(source.display_path)}
        face={<><StudioIcon name="folder" size={16} /><span className="ai-chip-text">{source.display_name}</span><span className="ai-caret"><StudioIcon name="chevron" size={12} /></span></>}>
        {(close) => <><button type="button" onClick={() => { close(); onChoose() }}>{t('換資料夾', 'Change folder')}</button>
          <button type="button" onClick={() => { close(); onRemove() }}>{t('不用這個資料夾', 'Stop using this folder')}</button></>}
      </Pop>}
      {ready && choosing && <><span className="foot-wait" role="status">{waiting}</span><button type="button" className="link-button" onClick={onCancelChoose}>{t('取消選擇', 'Cancel')}</button></>}
      {ready && !checking && latest && <IconButton icon="refresh" tone="ghost" label={busy ? t('準備中', 'Getting ready') : t('重新檢查', 'Check again')} disabled={busy} onClick={onCheck} />}
      <div className="foot-on">
        {film === 'ready' && <button type="button" className="button secondary" disabled={busy || !inventoryId} onClick={onAnother}>{t('重新剪一支', 'Make another film')}</button>}
        {film !== 'none' ? <button type="button" className="button primary" onClick={onWatch}>{film === 'working' ? t('看進度', 'See progress') : t('看影片', 'Watch the film')}</button>
          : inventoryId || (ready && checking) ? <button type="button" className="button primary" disabled={busy} onClick={onStart}>{t('設定', 'Set up')}</button>
            : ready && !checking && !loading && <button type="button" className="button primary" disabled={busy} onClick={onCheck}>{t('檢查素材', 'Check footage')}</button>}
      </div>
    </header>

    {!ready && !loading && <div className="foot-choose">
      <button type="button" aria-busy={choosing} onClick={() => { if (!choosing) onChoose() }}>
        <StudioIcon name="folder" size={32} />
        <strong>{source?.disk ? t(`素材磁碟「${source.disk}」未連接`, `The footage disk “${source.disk}” is not connected`)
          : source?.availability === 'offline' ? t(`找不到素材資料夾「${source.display_name}」`, `The footage folder “${source.display_name}” cannot be found`)
            : source?.availability === 'changed' ? t('這不是原本的素材資料夾', 'This is not the original footage folder') : source ? t('再選一次資料夾', 'Choose the folder again') : t('選擇素材資料夾', 'Choose the footage folder')}</strong>
        <span>{choosing ? t('在跳出來的視窗選；沒看到，可能在別的視窗後面', 'Choose in the window that opened; it may be behind another')
          : source?.disk ? t('作品已保留，連接後自動恢復', 'Your work is kept; it resumes automatically once connected')
            : source ? awayCopy[source.availability] : t('影片、照片、音樂都可以', 'Clips, photos or music')}</span>
        {waiting && <span className="foot-wait">{waiting}</span>}
      </button>
      {choosing && <button type="button" className="link-button" onClick={onCancelChoose}>{t('取消選擇', 'Cancel')}</button>}
    </div>}

    {ready && loading && !summary && <p className="foot-says" role="status"><span className="small-spinner" aria-hidden="true" />{t('讀取中', 'Reading')}</p>}
    {ready && summary?.slow_disk && <SlowDisk key={`${projectId}-${summary.slow_disk}`} projectId={projectId} speed={summary.slow_disk} />}
    {latest && checking && <p className="foot-says" role="status" aria-live="polite"><span className="small-spinner" aria-hidden="true" />
      {latest.state === 'cancelling' ? t('停止中…', 'Stopping…') : <>{t('檢查中', 'Checking')} <b>{latest.counts.discovered.toLocaleString()}{latest.found != null && ` / ${latest.found.toLocaleString()}`}</b></>}
      <IconButton icon="stop" tone="ghost" label={t('停止檢查', 'Stop checking')} disabled={busy || latest.state === 'cancelling'} onClick={() => onStop(latest)} /></p>}
    {latest && failed && <p className={`foot-says${latest.state === 'failed' ? ' is-wrong' : ''}`} role="status">{(latest.error_code && inventoryErrorCopy[latest.error_code]) || (latest.state === 'cancelled' ? t('檢查已取消', 'Check cancelled') : t('沒檢查完', 'Not finished'))}</p>}

    {ready && inventoryId && page && tabs.length > 2 && <div className="foot-tabs" role="tablist" aria-label={t('依類型篩選素材', 'Filter media by type')}>{tabs.map(([id, name, count]) =>
      <button key={id} type="button" role="tab" aria-selected={group === id} onClick={() => setGroup(id)}>{name} <span>{count.toLocaleString()}</span></button>)}</div>}
    {ready && inventoryId && page && !counted.media && <p className="foot-says">{t('沒有可以剪的檔案', 'Nothing here can be edited')}</p>}

    {group === 'ignored' ? <ul className="foot-skipped">{skipped.map((item) => {
      const folder = subfolderOf(item.relative_path, item.display_name)
      return <li key={item.asset_id}><strong>{item.display_name}</strong>{folder && <span>{folder}</span>}<small>{formatBytes(item.size_bytes)}</small></li>
    })}</ul> : (ready || current) && (tiles.length > 0 || !sounds) && <div className="foot-grid">
      {tiles.map((item) => <Tile key={item.asset_id} projectId={projectId} item={item} />)}
      {ready && add(checking)}
    </div>}
    {page && page.next_offset !== null && <button type="button" className="button secondary foot-more" disabled={loadingMore} onClick={onLoadMore}>{loadingMore ? t('載入中…', 'Loading…') : t('載入更多', 'Load more')} {!loadingMore && Math.max(0, page.total - page.items.length)}</button>}
    {loadMoreError && <p role="alert" className="foot-says is-wrong">{loadMoreError}</p>}
    {sounds}
  </div>
}
