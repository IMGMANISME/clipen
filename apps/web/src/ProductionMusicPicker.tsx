import { t } from './i18n'
import { useEffect, useId, useState } from 'react'
import { getProductionMusic, uploadProductionMusic } from './api'
import type { MusicAsset } from './api'
import { musicChoices } from './musicChoices'

type Props = { projectId: string; csrf: string; value: string; onChange: (value: string) => void; disabled: boolean; defaultLabel?: string }
export function ProductionMusicPicker({ projectId, csrf, value, onChange, disabled, defaultLabel = t('讓 AI 尋找配樂', 'Let the AI find music') }: Props) {
  const id = useId()
  const [assets, setAssets] = useState<MusicAsset[]>([])
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const choices = musicChoices(assets, value)
  const matching = choices.filter(({ asset }) => asset.asset_id === value || asset.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  useEffect(() => { let disposed = false; void getProductionMusic(projectId).then((rows) => { if (!disposed) setAssets(rows) }).catch((e) => { if (!disposed) setError(String(e)) }); return () => { disposed = true } }, [projectId, value])
  async function upload(file?: File) {
    if (!file || disabled) return
    if (file.size > 128 * 1024 * 1024) { setError(t('音樂檔上限為 128 MB。', 'Music files can be up to 128 MB.')); return }
    setUploading(true); setError('')
    try { const asset = await uploadProductionMusic(csrf, projectId, file); setAssets((rows) => [...rows.filter((a) => a.asset_id !== asset.asset_id), asset]); onChange(asset.asset_id) }
    catch (e) { setError(e instanceof Error ? e.message : t('音樂上傳失敗。', 'The music upload failed.')) }
    finally { setUploading(false) }
  }
  return <fieldset className="production-music-picker" disabled={disabled || uploading}>
    <legend>{t('配樂', 'Music')}</legend>
    {choices.length > 5 && <label>{t('搜尋配樂', 'Search music')}<input type="search" aria-label={t('搜尋配樂', 'Search music')} value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('輸入曲名', 'Track name')} /></label>}
    <label htmlFor={`${id}-choice`} className="sr-only">{t('使用哪首音樂？', 'Which music?')}</label>
    <select id={`${id}-choice`} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{defaultLabel}</option>
      {matching.map(({ asset, label }) => <option key={asset.asset_id} value={asset.asset_id}>{label}</option>)}
    </select>
    {query.trim() && !matching.some(({ asset }) => asset.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())) && <p role="status">{t('沒有符合的曲目；目前選用的配樂仍保留。', 'No matching tracks; your current choice stays.')}</p>}
    <label htmlFor={`${id}-file`}>{t('或用自己的音樂檔', 'Or use your own music file')}</label>
    <input id={`${id}-file`} type="file" accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
    {uploading && <p role="status">{t('正在匯入音樂…', 'Importing music…')}</p>}
    {error && <p role="alert" className="inline-message error">{error}</p>}
  </fieldset>
}
