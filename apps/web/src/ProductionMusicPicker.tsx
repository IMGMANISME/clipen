import { t } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import { getFootageMusic, getProductionMusic, musicListenUrl, uploadProductionMusic, chooseFootageMusic } from './api'
import type { FootageMusic, MusicAsset } from './api'
import { musicChoices } from './musicChoices'

type Props = { projectId: string; csrf: string; value: string; onChange: (value: string) => void; disabled: boolean; defaultLabel?: string
  /** Told the name of the music in use, for a summary elsewhere. */
  onInUse?: (label: string) => void }
type Way = 'ai' | 'footage' | 'upload' | 'earlier'

/** A track's length as people read it: 2:05. */
function length(seconds: number) {
  const whole = Math.round(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

/** Where the film's music comes from, one way at a time, with the track in use always named. */
export function ProductionMusicPicker({ projectId, csrf, value, onChange, disabled, defaultLabel, onInUse }: Props) {
  const id = useId()
  // In a revision the empty choice keeps the film's music; in a new film it lets the AI find some.
  const keeps = defaultLabel !== undefined
  const emptyLabel = defaultLabel ?? t('讓 AI 找配樂', 'Let the AI find music')
  const [assets, setAssets] = useState<MusicAsset[]>([])
  const [footage, setFootage] = useState<FootageMusic[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const chosen = assets.find((asset) => asset.asset_id === value)
  const source = chosen?.provenance?.source
  // The way follows the track in use; picking a way without a track yet keeps the AI's choice until one is picked.
  const [picked, setPicked] = useState<Way | null>(null)
  const way: Way = picked ?? (!value ? 'ai' : source === 'user_footage' ? 'footage' : source === 'user_upload' ? 'upload' : 'earlier')
  const earlier = musicChoices(assets.filter((asset) => !['user_footage', 'user_upload'].includes(asset.provenance?.source ?? '')), value)
  const uploads = musicChoices(assets.filter((asset) => asset.provenance?.source === 'user_upload'), value)
  const file = useRef<HTMLInputElement>(null)
  useEffect(() => {
    let disposed = false
    void getProductionMusic(projectId).then((rows) => { if (!disposed) setAssets(rows) }).catch((e) => { if (!disposed) setError(String(e)) })
    return () => { disposed = true }
  }, [projectId, value])
  useEffect(() => {
    let disposed = false
    void getFootageMusic(projectId).then((rows) => { if (!disposed) setFootage(rows) }).catch(() => { /* Footage music is an extra; the other ways still work. */ })
    return () => { disposed = true }
  }, [projectId])

  async function upload(chosenFile?: File) {
    if (!chosenFile || disabled) return
    if (chosenFile.size > 128 * 1024 * 1024) { setError(t('音樂檔上限為 128 MB。', 'Music files can be up to 128 MB.')); return }
    setBusy('upload'); setError('')
    try { const asset = await uploadProductionMusic(csrf, projectId, chosenFile); setAssets((rows) => [...rows.filter((a) => a.asset_id !== asset.asset_id), asset]); onChange(asset.asset_id); setPicked(null) }
    catch (e) { setError(e instanceof Error ? e.message : t('音樂上傳失敗。', 'The music upload failed.')) }
    finally { setBusy('') }
  }
  async function fromFootage(track: FootageMusic) {
    setBusy(track.version_id); setError('')
    try { const asset = await chooseFootageMusic(csrf, projectId, track.version_id); setAssets((rows) => [...rows.filter((a) => a.asset_id !== asset.asset_id), asset]); onChange(asset.asset_id); setPicked(null) }
    catch (e) { setError(e instanceof Error ? e.message : t('沒辦法使用這個音樂檔。', 'Could not use this music file.')) }
    finally { setBusy('') }
  }
  function choose(next: Way) {
    setPicked(next)
    if (next === 'ai') onChange('')
  }
  const inUse = !value ? emptyLabel : chosen
    ? `${chosen.name}${source === 'user_footage' ? t('（素材資料夾）', ' (footage folder)') : source === 'user_upload' ? t('（你上傳的）', ' (your upload)') : ''}`
    : t('先前選的配樂', 'The music chosen earlier')
  useEffect(() => { onInUse?.(inUse) }, [inUse, onInUse])
  const radio = (option: Way, label: string, enabled = true) => <label className={`music-way ${way === option ? 'is-chosen' : ''}`}>
    <input type="radio" name={`${id}-way`} checked={way === option} disabled={!enabled} onChange={() => choose(option)} />{label}</label>

  return <fieldset className="production-music-picker" disabled={disabled || Boolean(busy)}>
    <legend>{t('配樂', 'Music')}</legend>
    <p className="music-in-use" role="status">{t('目前使用：', 'In use: ')}<strong>{inUse}</strong></p>
    <div className="music-ways" role="radiogroup" aria-label={t('配樂從哪裡來', 'Where the music comes from')}>
      {radio('ai', emptyLabel)}
      {radio('footage', footage.length ? t(`用素材資料夾裡的音樂（${footage.length} 首）`, `Use music from the footage folder (${footage.length})`) : t('用素材資料夾裡的音樂（沒有找到音樂檔）', 'Use music from the footage folder (none found)'), footage.length > 0)}
      {radio('upload', t('上傳自己的音樂', 'Upload your own music'))}
      {earlier.length > 0 && radio('earlier', t('這個作品用過的音樂', 'Music used in this project before'))}
    </div>
    {way === 'ai' && !keeps && <p className="production-hint">{t('AI 只會挑選可合法公開使用、附有作者與授權來源的免費音樂（免署名或標註作者即可發布），完整來源會列在「影片資訊與配樂來源」。', 'The AI uses only free public music with clear creator and license info (safe to publish with credit where required); full credits appear under Film details and music credits.')}</p>}
    {way === 'footage' && <ul className="music-list">{footage.map((track) => {
      const used = source === 'user_footage' && chosen?.name === track.name
      return <li key={track.version_id} className={used ? 'is-chosen' : ''}>
        {/* The name has its own line so a narrow form never squeezes it away; the player loads the length up front. */}
        <span className="music-track-name"><strong>{track.name}</strong>{track.duration_seconds ? ` · ${length(track.duration_seconds)}` : ''}</span>
        <audio controls preload="metadata" src={track.media_url} aria-label={t(`試聽 ${track.name}`, `Listen to ${track.name}`)} />
        <button type="button" className="button secondary" disabled={used} onClick={() => void fromFootage(track)}>{busy === track.version_id ? t('正在使用…', 'Using…') : used ? t('使用中', 'In use') : t('用這首', 'Use this')}</button>
      </li>
    })}</ul>}
    {way === 'footage' && <p className="production-hint">{t('這是你自己的檔案：請確認你有權使用這首音樂。原檔不會被移動或修改。', 'This is your own file: make sure you have the right to use it. The original is not moved or changed.')}</p>}
    {way === 'upload' && <>
      <input ref={file} id={`${id}-file`} className="sr-only" type="file" accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.aiff,.aif" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
      <div className="music-upload"><button type="button" className="button secondary" onClick={() => file.current?.click()}>{busy === 'upload' ? t('正在匯入音樂…', 'Importing music…') : t('選擇音樂檔…', 'Choose a music file…')}</button>
        <span>{source === 'user_upload' && chosen ? chosen.name : t('還沒有選檔案（MP3、WAV、M4A 等，最大 128 MB）', 'No file chosen yet (MP3, WAV, M4A and more, up to 128 MB)')}</span></div>
      {uploads.length > 1 && <ul className="music-list">{uploads.map(({ asset, label }) => <li key={asset.asset_id} className={asset.asset_id === value ? 'is-chosen' : ''}>
        <span><strong>{label}</strong></span><audio controls preload="metadata" src={musicListenUrl(projectId, asset.asset_id)} aria-label={t(`試聽 ${asset.name}`, `Listen to ${asset.name}`)} />
        <button type="button" className="button secondary" disabled={asset.asset_id === value} onClick={() => { onChange(asset.asset_id); setPicked(null) }}>{asset.asset_id === value ? t('使用中', 'In use') : t('用這首', 'Use this')}</button></li>)}</ul>}
      {source === 'user_upload' && chosen && uploads.length <= 1 && <audio controls preload="metadata" src={musicListenUrl(projectId, chosen.asset_id)} aria-label={t(`試聽 ${chosen.name}`, `Listen to ${chosen.name}`)} />}
      <p className="production-hint">{t('請確認你有權使用這首音樂，例如自己做的或已買授權。', 'Make sure you have the right to use this music, for example your own track or one you have licensed.')}</p>
    </>}
    {way === 'earlier' && <ul className="music-list">{earlier.map(({ asset, label }) => <li key={asset.asset_id} className={asset.asset_id === value ? 'is-chosen' : ''}>
      <span><strong>{label}</strong></span><audio controls preload="metadata" src={musicListenUrl(projectId, asset.asset_id)} aria-label={t(`試聽 ${asset.name}`, `Listen to ${asset.name}`)} />
      <button type="button" className="button secondary" disabled={asset.asset_id === value} onClick={() => { onChange(asset.asset_id); setPicked(null) }}>{asset.asset_id === value ? t('使用中', 'In use') : t('用這首', 'Use this')}</button></li>)}</ul>}
    {error && <p role="alert" className="inline-message error">{error}</p>}
  </fieldset>
}
