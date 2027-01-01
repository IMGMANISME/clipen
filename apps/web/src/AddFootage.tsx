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

  return <div className={`foot-add${over ? ' is-over' : ''}`} onDragOver={(event) => { event.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}>
    <button type="button" disabled={disabled || busy} onClick={() => picker.current?.click()}>
      <StudioIcon name="plus" size={22} /><strong>{t('加素材', 'Add media')}</strong><span>{t('拖進來，或按一下選', 'Drop or choose files')}</span>
    </button>
    <input ref={picker} type="file" multiple hidden accept="video/*,audio/*,image/jpeg,image/png,image/webp,image/tiff,image/bmp,image/gif,image/svg+xml,.apng,.heic,.heif,.mov,.mp4,.m4v,.mts,.m2ts,.mkv,.avi,.webm,.mxf,.braw,.r3d,.wav,.mp3,.m4a,.aac,.aif,.aiff,.flac,.ogg,.opus"
      onChange={(event) => { void add([...(event.target.files ?? [])]); event.target.value = '' }} />
    {uploads.length > 0 && <ul aria-live="polite">{uploads.map((upload) => <li key={upload.name} className={upload.error ? 'is-wrong' : ''}>
      <span>{upload.name}</span>
      {upload.error ? <small>{upload.error}</small>
        : upload.progress >= 1 ? <small>{t('已加入', 'Added')}</small>
        : <progress value={upload.progress} max={1} aria-label={t(`${upload.name} 複製進度`, `Copying ${upload.name}`)} />}
    </li>)}</ul>}
  </div>
}
