import { useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { t } from './i18n'
import { addFootage } from './api'
import { StudioIcon } from './StudioIcon'

type Upload = { name: string; progress: number; error?: string }

/** Footage added later, from any folder or dropped here: copied into the project, then checked with the rest. */
export function AddFootage({ csrf, projectId, disabled, hasFilm = false, onAdded }: { csrf: string; projectId: string; disabled: boolean; hasFilm?: boolean; onAdded: () => void }) {
  const picker = useRef<HTMLInputElement>(null)
  const [uploads, setUploads] = useState<Upload[]>([])
  const [over, setOver] = useState(false)
  const busy = uploads.some((upload) => upload.progress < 1 && !upload.error)

  async function add(files: File[]) {
    if (!files.length || busy || disabled) return
    setUploads(files.map((file) => ({ name: file.name, progress: 0 })))
    let added = 0
    for (const [index, file] of files.entries()) {
      const update = (change: Partial<Upload>) => setUploads((list) => list.map((upload, n) => n === index ? { ...upload, ...change } : upload))
      try {
        await addFootage(csrf, projectId, file, (progress) => update({ progress: Math.min(progress, .99) }))
        update({ progress: 1 }); added += 1
      } catch (e) {
        update({ error: e instanceof Error ? e.message : t('沒有加入。', 'Not added.') })
      }
    }
    // The new files join the footage once checked.
    if (added) onAdded()
  }
  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault(); setOver(false)
    void add([...event.dataTransfer.files])
  }

  return <div className={`add-footage${over ? ' is-over' : ''}`} onDragOver={(event) => { event.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}>
    <div className="add-footage-body">
      <div className="add-footage-icon" aria-hidden="true"><StudioIcon name="plus" size={22} /></div>
      <div className="add-footage-copy">
        <strong>{t('拖放加入更多影片或音樂', 'Drop more videos or music here')}</strong>
        <p>{hasFilm
          ? t('把影片、照片或配樂拖到這裡，或點按鈕挑選。檔案會複製進作品並自動檢查，之後請 AI 修改時會一併納入。', 'Drop clips, photos or music here, or pick files from any folder. They are copied into this project and checked automatically for later AI revisions.')
          : t('把其他影片、照片或配樂拖到這裡，或點按鈕挑選。檔案會複製進作品並自動檢查，製作影片時會一併納入。', 'Drop extra clips, photos or music here, or pick files from any folder. They are copied into this project and checked automatically for your cut.')}</p>
      </div>
      <button type="button" className="button secondary" disabled={disabled || busy} onClick={() => picker.current?.click()}>{t('選擇檔案', 'Choose files')}</button>
      <input ref={picker} type="file" multiple hidden accept="video/*,audio/*,.mov,.mp4,.m4v,.mts,.m2ts,.mkv,.avi,.webm,.mxf,.braw,.r3d,.wav,.mp3,.m4a,.aac,.aif,.aiff,.flac,.ogg,.opus"
        onChange={(event) => { void add([...(event.target.files ?? [])]); event.target.value = '' }} />
    </div>
    {uploads.length > 0 && <ul className="add-footage-list" aria-live="polite">{uploads.map((upload) => <li key={upload.name} className={upload.error ? 'has-error' : ''}>
      <span>{upload.name}</span>
      {upload.error ? <small>{upload.error}</small>
        : upload.progress >= 1 ? <small>{t('已加入', 'Added')}</small>
        : <progress value={upload.progress} max={1} aria-label={t(`${upload.name} 複製進度`, `Copying ${upload.name}`)} />}
    </li>)}</ul>}
  </div>
}
