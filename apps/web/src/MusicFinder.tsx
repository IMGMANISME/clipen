import { useEffect, useId, useState } from 'react'
import { Seen } from './features'
import { t, useLocale } from './i18n'
import type { MusicAsset } from './api'
import { clock } from './reviewModel'
import { chooseFoundSong, COMMON, findMusic, getMusicFinds, licenceName, MOST, noneFromTheAi, searchingText, tellMusicFinds, withFeeling } from './musicFinds'
import type { MusicFinds } from './musicFinds'

type Props = { projectId: string; csrf: string; disabled: boolean
  /** The catalogue id of the song in use, if it came from the catalogue. */
  inUse?: string
  /** What the chosen template says of its music, searched when the person writes nothing. */
  suggested?: string
  /** How long the film will be, so songs that last it come first. */
  seconds?: number
  onChosen: (asset: MusicAsset) => void }

const said = (error: unknown) => error instanceof Error ? error.message : t('沒找成，請再找一次。', 'The search failed. Try again.')

/** Only one song plays at a time. */
function hushOthers(playing: HTMLAudioElement) {
  document.querySelectorAll('audio').forEach((other) => { if (other !== playing) other.pause() })
}

/** Finds a few songs to hear before the film is made, by feeling; the person takes one, asks for others, or leaves it. */
export function MusicFinder({ projectId, csrf, disabled, inUse, suggested = '', seconds, onChosen }: Props) {
  const id = useId()
  const lang = useLocale()
  const [finds, setFinds] = useState<MusicFinds | null>(null)
  const [feeling, setFeeling] = useState('')
  const [tags, setTags] = useState<string[]>([])
  const [all, setAll] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const searching = finds?.state === 'searching'

  useEffect(() => {
    let gone = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const look = async () => {
      let next: MusicFinds | null = null
      try { next = await getMusicFinds(projectId); if (!gone) setFinds(next) }
      catch (caught) { if (!gone && !searching) setError(said(caught)) }
      if (!gone && (next ? next.state === 'searching' : searching)) timer = setTimeout(() => void look(), 1200)
    }
    void look()
    return () => { gone = true; clearTimeout(timer) }
  }, [projectId, lang, searching])

  async function ask(name: string, work: () => Promise<MusicFinds>) {
    setBusy(name); setError('')
    try { setFinds(await work()) } catch (caught) { setError(said(caught)) } finally { setBusy('') }
  }
  async function take(catalogId: string) {
    setBusy(catalogId); setError('')
    try { onChosen(await chooseFoundSong(csrf, projectId, catalogId)) } catch (caught) { setError(said(caught)) } finally { setBusy('') }
  }
  const nothingSaid = !feeling.trim() && !tags.length
  const feelings = finds?.feelings ?? []
  const shown = all ? feelings : feelings.filter((one) => COMMON.includes(one.tag) || tags.includes(one.tag))
  const held = disabled || Boolean(busy)

  return <div className="music-finder">
    <Seen of="find_music" />
    <label htmlFor={`${id}-feeling`}>{t('想要什麼感覺', 'What should it feel like?')}</label>
    <input id={`${id}-feeling`} type="text" maxLength={300} value={feeling} disabled={held || searching}
      placeholder={suggested ? t(`不填就照樣板：${suggested}`, `Empty follows the template: ${suggested}`) : t('例如：安靜的鋼琴、旅行感', 'For example: calm piano, travelling')}
      onChange={(event) => setFeeling(event.target.value)}
      onKeyDown={(event) => { if (event.key === 'Enter' && !(nothingSaid && !suggested)) { event.preventDefault(); void ask('find', () => findMusic(csrf, projectId, nothingSaid ? suggested : feeling, tags, seconds)) } }} />
    {feelings.length > 0 && <div className="music-feelings" role="group" aria-label={t(`最多 ${MOST} 個`, `Up to ${MOST}`)}>
      {shown.map((one) => <button key={one.tag} type="button" aria-pressed={tags.includes(one.tag)} disabled={held || searching || (!tags.includes(one.tag) && tags.length >= MOST)}
        onClick={() => setTags((now) => withFeeling(now, one.tag))}>{one.label}</button>)}
      {!all && <button type="button" className="is-more" disabled={held || searching} onClick={() => setAll(true)}>{t('更多…', 'More…')}</button>}
    </div>}
    <div className="music-finder-go">
      {searching ? <><p role="status">{searchingText(finds)}</p>
        <button type="button" className="button ghost" disabled={busy === 'cancel'} onClick={() => void ask('cancel', () => tellMusicFinds(csrf, projectId, 'cancel'))}>{t('夠了，先停', 'That is enough')}</button></>
        : <button type="button" className="button secondary" disabled={held || (nothingSaid && !suggested)} onClick={() => void ask('find', () => findMusic(csrf, projectId, nothingSaid ? suggested : feeling, tags, seconds))}>{busy === 'find' ? t('正在開始…', 'Starting…') : t('找幾首來聽', 'Find some to hear')}</button>}
    </div>
    <small>{finds?.ai ? t('會用一點額度', 'Uses a little of your quota')
      : t('沒有 AI，只找公開音樂庫', 'No AI; only open music libraries are searched')}</small>
    {(error || finds?.error) && <p role="alert" className="inline-message error">{error || finds?.error}{!error && finds?.error && ` ${noneFromTheAi(finds)}`}</p>}
    {finds && finds.tracks.length > 0 && <>
      {!searching && !finds.error && !finds.tracks.some((song) => song.from_the_web) && noneFromTheAi(finds) && <p className="music-finder-words" role="status">{noneFromTheAi(finds)}</p>}
      <ul className="music-list music-found" onPlayCapture={(event) => hushOthers(event.target as HTMLAudioElement)}>{finds.tracks.map((song) => {
        const used = inUse === song.catalog_id
        return <li key={song.catalog_id} className={used ? 'is-chosen' : ''}>
          <span className="music-track-name"><strong>{song.name}</strong></span>
          <p className="music-found-about">{song.from_the_web ? t('AI 上網找的', 'Found on the web by the AI') : t('公開音樂庫', 'Open music library')} · {song.creator} · {clock(song.duration_seconds)} · {song.confirmed ? licenceName(song.license, song.license_version) : <strong className="music-unconfirmed">{licenceName(song.license, song.license_version)}</strong>}{!song.says_instrumental && t(' · 頁面沒寫有沒有人聲', ' · its page does not say whether anyone sings')}{song.matched.length > 0 && ` · ${song.matched.join(t('、', ', '))}`} · <a href={song.source_url} target="_blank" rel="noreferrer">{song.confirmed ? t('來源', 'Source') : t('到來源頁確認', 'Check on its page')}</a></p>
          {song.why && <p className="music-found-about">{song.why}</p>}
          <audio controls preload="none" src={song.media_url} aria-label={t(`試聽 ${song.name}`, `Listen to ${song.name}`)} />
          <button type="button" className="button secondary" disabled={used || held} onClick={() => void take(song.catalog_id)}>{busy === song.catalog_id ? t('正在使用…', 'Using…') : used ? t('使用中', 'In use') : t('用這首', 'Use this')}</button>
        </li>
      })}</ul></>}
    {finds && !searching && (finds.searched.length > 0 || finds.feeling) && finds.state !== 'idle' && <div className="music-finder-go">
      <button type="button" className="button ghost" disabled={held} onClick={() => void ask('more', () => tellMusicFinds(csrf, projectId, 'more'))}>{t('換一批', 'Other songs')}</button></div>}
  </div>
}
