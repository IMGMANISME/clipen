import { t } from './i18n'
import { musicListenUrl } from './api'
import type { MusicChoiceReport } from './api'

/** Shown with any song whose page says nothing clear about its terms. */
function Unconfirmed({ song }: { song: { license_confirmed?: boolean; source_url?: string } }) {
  return song.license_confirmed === false ? <a className="music-unconfirmed" href={song.source_url} target="_blank" rel="noreferrer">{t('授權未確認', 'Licence not confirmed')}</a> : null
}

/** The song the AI chose by itself: why, and the others it kept, each a press away from taking its place. */
export function MusicPick({ pick, projectId, musicId, disabled, onSwap }: { pick: MusicChoiceReport; projectId: string; musicId: string; disabled: boolean; onSwap: (assetId: string, name: string) => void }) {
  return <details className="rv-report-more"><summary>{t(`AI 挑了「${pick.name}」`, `The AI chose “${pick.name}”`)}{pick.alternates.length > 0 && t(`，還有 ${pick.alternates.length} 首可以換`, `, with ${pick.alternates.length} to swap in`)}</summary>
    <div className="music-pick">
      <p>{pick.why}</p>
      <Unconfirmed song={pick} />
      {pick.alternates.length > 0 && <ul className="music-list">{pick.alternates.map((song) => {
        const chosen = musicId === song.asset_id
        return <li key={song.asset_id} className={chosen ? 'is-chosen' : ''}>
          <span className="music-track-name"><strong>{song.name}</strong></span>
          <p>{song.why} <Unconfirmed song={song} /></p>
          <audio controls preload="none" src={musicListenUrl(projectId, song.asset_id)} aria-label={t(`試聽 ${song.name}`, `Listen to ${song.name}`)} />
          <button type="button" className="button secondary" disabled={disabled || chosen} onClick={() => onSwap(song.asset_id, song.name)}>{chosen ? t('已選', 'Chosen') : t('換成這首', 'Use this instead')}</button>
        </li>
      })}</ul>}
      {pick.alternates.some((song) => song.asset_id === musicId) && <p className="music-pick-hint" role="status">{t('按「交給 AI」就會換', 'Press “Hand to the AI” to change it')}</p>}
    </div>
  </details>
}
