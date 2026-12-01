import { useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { t } from './i18n'
import { addFootage } from './api'
import { StudioIcon } from './StudioIcon'

type Upload = { name: string; progress: number; error?: string }

/** Footage added later, from any folder or dropped here: copied into the project, then checked with the rest. */
export function AddFootage({ csrf, projectId, disabled, onAdded }: { csrf: string; projectId: string; disabled: boolean; onAdded: () => void }) {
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
      <StudioIcon name="plus" size={18} />
      <div>
        <strong>{t('加入素材', 'Add footage')}</strong>
        <p>{t('把影片或聲音檔拖到這裡，或從任何資料夾挑選。檔案會複製一份進這個作品，加入後會自動檢查；交給 AI 修改時，AI 會看到新素材並決定怎麼用。', 'Drop video or sound files here, or pick them from any folder. They are copied into this project and checked; when you hand the film to the AI, it sees the new footage and decides how to use it.')}</p>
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
