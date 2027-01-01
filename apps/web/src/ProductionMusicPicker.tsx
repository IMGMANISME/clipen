import { Seen } from './features'
import { t, useLocale } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import { getFootageMusic, getProductionMusic, musicListenUrl, uploadProductionMusic, chooseFootageMusic } from './api'
import type { FootageMusic, MusicAsset } from './api'
import { musicChoices } from './musicChoices'
import { MusicFinder } from './MusicFinder'
import { licenceName } from './musicFinds'
import { keepMusicChoice, keptMusicChoice } from './musicWay'
import type { MusicWay } from './musicWay'

type Props = {
  /** The last whole check of the footage: its songs are asked for again after a new one. */
  checked?: string | null
 projectId: string; csrf: string; value: string; onChange: (value: string) => void; disabled: boolean; defaultLabel?: string
  /** Told the name of the music in use, for a summary elsewhere. */
  onInUse?: (label: string) => void
  /** The template's words for its music, and the film's length: what a search starts from. */
  suggested?: string; seconds?: number
  /** A film without music. */
  none?: { chosen: boolean; onChoose: (none: boolean) => void } }
type Way = 'ai' | 'none' | MusicWay

/** A track's length as people read it: 2:05. */
function length(seconds: number) {
  const whole = Math.round(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

/** Where the film's music comes from, one way at a time, with the track in use always named. */
export function ProductionMusicPicker({ projectId, csrf, value, onChange, disabled, defaultLabel, onInUse, suggested, seconds, none, checked }: Props) {
  const id = useId()
  // In a revision the empty choice keeps the film's music; in a new film it lets the AI find some.
  const keeps = defaultLabel !== undefined
  const emptyLabel = defaultLabel ?? t('讓 AI 自己挑', 'Let the AI choose')
  const [assets, setAssets] = useState<MusicAsset[]>([])
  const [footage, setFootage] = useState<FootageMusic[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const chosen = assets.find((asset) => asset.asset_id === value)
  const source = chosen?.provenance?.source
  // The way follows the track in use; picking a way without a track yet keeps the AI's choice until one is picked.
  // A new film's way is remembered, so closing Clipen while listening does not hand the choice back to the AI.
  const [picked, setPickedNow] = useState<Way | null>(() => keeps ? null : keptMusicChoice(projectId).way ?? null)
  function setPicked(next: Way | null) {
    setPickedNow(next)
    if (!keeps) keepMusicChoice(projectId, { way: next && next !== 'ai' && next !== 'none' ? next : undefined })
  }
  const way: Way = none?.chosen ? 'none' : picked ?? (!value ? 'ai' : source === 'user_footage' ? 'footage' : source === 'user_upload' ? 'upload' : 'earlier')
  const earlier = musicChoices(assets.filter((asset) => !['user_footage', 'user_upload'].includes(asset.provenance?.source ?? '')), value)
  const uploads = musicChoices(assets.filter((asset) => asset.provenance?.source === 'user_upload'), value)
  const file = useRef<HTMLInputElement>(null)
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    void getProductionMusic(projectId).then((rows) => {
      if (disposed) return
      setAssets(rows)
      // A song remembered from before may be gone; then the AI chooses again.
      if (!keeps && value && value === keptMusicChoice(projectId).musicId && !rows.some((asset) => asset.asset_id === value)) onChange('')
    }).catch((e) => { if (!disposed) setError(e instanceof Error ? e.message : String(e)) })
    return () => { disposed = true }
  }, [projectId, value, lang])
  useEffect(() => {
    let disposed = false
    void getFootageMusic(projectId).then((rows) => { if (!disposed) setFootage(rows.filter((row) => (row.kind ?? 'music') === 'music')) }).catch(() => { /* Footage music is an extra; the other ways still work. */ })
    return () => { disposed = true }
  }, [projectId, checked])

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
    catch (e) { setError(e instanceof Error ? e.message : t('這個檔不能用', 'This file cannot be used')) }
    finally { setBusy('') }
  }
  function choose(next: Way) {
    setPicked(next === 'none' ? null : next)
    if (next === 'ai' || next === 'none') onChange('')
    none?.onChoose(next === 'none')
  }
  const inUse = none?.chosen ? t('不放配樂', 'No music') : !value ? emptyLabel : chosen
    ? `${chosen.name}${source === 'user_footage' ? t('（素材資料夾）', ' (footage folder)') : source === 'user_upload' ? t('（你上傳的）', ' (your upload)') : ''}`
    : t('先前選的配樂', 'The music chosen earlier')
  useEffect(() => { onInUse?.(inUse) }, [inUse, onInUse])
  const radio = (option: Way, label: string, enabled = true) => <label className={`music-way ${way === option ? 'is-chosen' : ''}`}>
    <input type="radio" name={`${id}-way`} checked={way === option} disabled={!enabled} onChange={() => choose(option)} />{label}</label>

  return <fieldset className="production-music-picker" disabled={disabled || Boolean(busy)}>
    <legend>{t('配樂', 'Music')}</legend>
    {chosen && <p className="music-in-use" role="status">{t('目前使用：', 'In use: ')}<strong>{inUse}</strong>{chosen?.provenance?.license === 'unconfirmed' && <> · <a className="music-unconfirmed" href={chosen.provenance.source_url} target="_blank" rel="noreferrer">{t('授權未確認', 'Licence not confirmed')}</a></>}</p>}
    <div className="music-ways" role="radiogroup" aria-label={t('配樂從哪裡來', 'Where the music comes from')}>
      {radio('ai', emptyLabel)}
      {none && radio('none', t('不放配樂', 'No music'))}
      {radio('find', t('先聽幾首再選', 'Hear some first'))}
      {radio('footage', footage.length ? t(`用素材資料夾裡的音樂（${footage.length} 首）`, `Use music from the footage folder (${footage.length})`) : t('用素材資料夾裡的音樂（沒有找到音樂檔）', 'Use music from the footage folder (none found)'), footage.length > 0)}
      {radio('upload', t('上傳自己的音樂', 'Upload your own music'))}
      {earlier.length > 0 && radio('earlier', t('這個作品找過、用過的音樂', 'Music found or used in this project'))}
    </div>
    {way === 'ai' && !keeps && <p className="music-elsewhere">{t('會用一點額度', 'Uses a little of your quota')}</p>}
    {way === 'find' && <MusicFinder projectId={projectId} csrf={csrf} disabled={disabled || Boolean(busy)} inUse={chosen?.provenance?.catalog_id} suggested={suggested} seconds={seconds}
      onChosen={(asset) => { setAssets((rows) => [...rows.filter((a) => a.asset_id !== asset.asset_id), asset]); onChange(asset.asset_id) }} />}
    {way === 'footage' && <ul className="music-list">{footage.map((track) => {
      const used = source === 'user_footage' && chosen?.name === track.name
      return <li key={track.version_id} className={used ? 'is-chosen' : ''}>
        {/* The name has its own line so a narrow form never squeezes it away; the player loads the length up front. */}
        <span className="music-track-name"><strong>{track.name}</strong>{track.duration_seconds ? ` · ${length(track.duration_seconds)}` : ''}</span>
        <audio controls preload="metadata" src={track.media_url} aria-label={t(`試聽 ${track.name}`, `Listen to ${track.name}`)} />
        <button type="button" className="button secondary" disabled={used} onClick={() => void fromFootage(track)}>{busy === track.version_id ? t('正在使用…', 'Using…') : used ? t('使用中', 'In use') : t('用這首', 'Use this')}</button>
      </li>
    })}</ul>}
    {way === 'upload' && <>
      <Seen of="own_music" />
      <input ref={file} id={`${id}-file`} className="sr-only" type="file" accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.opus,.aiff,.aif" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = '' }} />
      <div className="music-upload"><button type="button" className="button secondary" onClick={() => file.current?.click()}>{busy === 'upload' ? t('正在匯入音樂…', 'Importing music…') : t('選擇音樂檔…', 'Choose a music file…')}</button>
        <span>{source === 'user_upload' && chosen ? chosen.name : ''}</span></div>
      <p className="music-elsewhere"><span>{t('想自己找歌？', 'Looking for a song yourself? ')}<a href="https://www.youtube.com/audiolibrary" target="_blank" rel="noreferrer">{t('打開 YouTube 音樂庫', 'Open the YouTube Audio Library')}</a></span>
        <span>{t('要登入 Google；要註明作者的歌，發布時記得寫', 'Needs a Google sign-in; where a song needs a credit, add it when you publish')}</span></p>
      {uploads.length > 1 && <ul className="music-list">{uploads.map(({ asset, label }) => <li key={asset.asset_id} className={asset.asset_id === value ? 'is-chosen' : ''}>
        <span><strong>{label}</strong></span><audio controls preload="metadata" src={musicListenUrl(projectId, asset.asset_id)} aria-label={t(`試聽 ${asset.name}`, `Listen to ${asset.name}`)} />
        <button type="button" className="button secondary" disabled={asset.asset_id === value} onClick={() => { onChange(asset.asset_id); setPicked(null) }}>{asset.asset_id === value ? t('使用中', 'In use') : t('用這首', 'Use this')}</button></li>)}</ul>}
      {source === 'user_upload' && chosen && uploads.length <= 1 && <audio controls preload="metadata" src={musicListenUrl(projectId, chosen.asset_id)} aria-label={t(`試聽 ${chosen.name}`, `Listen to ${chosen.name}`)} />}
    </>}
    {way === 'earlier' && <ul className="music-list">{earlier.map(({ asset, label }) => <li key={asset.asset_id} className={asset.asset_id === value ? 'is-chosen' : ''}>
      <span><strong>{label}</strong>{asset.provenance?.creator && ` · ${asset.provenance.creator} · ${licenceName(asset.provenance.license ?? '', asset.provenance.license_version ?? '')}`}</span><audio controls preload="metadata" src={musicListenUrl(projectId, asset.asset_id)} aria-label={t(`試聽 ${asset.name}`, `Listen to ${asset.name}`)} />
      <button type="button" className="button secondary" disabled={asset.asset_id === value} onClick={() => { onChange(asset.asset_id); setPicked(null) }}>{asset.asset_id === value ? t('使用中', 'In use') : t('用這首', 'Use this')}</button></li>)}</ul>}
    {error && <p role="alert" className="inline-message error">{error}</p>}
  </fieldset>
}
