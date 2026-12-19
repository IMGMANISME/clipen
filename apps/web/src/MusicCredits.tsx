import { t } from './i18n'
import type { FilmPreview } from './api'
import { clock } from './reviewModel'

type MusicCredit = NonNullable<FilmPreview['film_info']>['music'][number]

/** Merge repeated clips of the same music/sound track into one credit listing every used range. */
function groupMusicCredits(items: MusicCredit[]): Array<MusicCredit & { ranges: Array<[number, number]> }> {
  const grouped = new Map<string, MusicCredit & { ranges: Array<[number, number]> }>()
  for (const item of items) {
    const key = [item.role, item.name, item.provenance.creator ?? '', item.provenance.license ?? '', item.provenance.source_url ?? ''].join('|')
    const start = item.source_offset_seconds ?? 0
    const end = start + item.duration_seconds
    const existing = grouped.get(key)
    if (existing) {
      existing.ranges.push([start, end])
      if (existing.source_duration_seconds == null && item.source_duration_seconds != null) {
        existing.source_duration_seconds = item.source_duration_seconds
      }
    } else {
      grouped.set(key, { ...item, ranges: [[start, end]] })
    }
  }
  return [...grouped.values()]
}

/** Who made the music and sound in the film, and on what terms: what a credit line needs. */
export function MusicCredits({ music }: { music: MusicCredit[] }) {
  return <>{groupMusicCredits(music).map((item, index) => <div className="music-credit" key={`${item.name}-${index}`}>
    <strong>{item.role === 'music' ? t('配樂', 'Music') : t('聲音素材', 'Sound')}{t('：', ': ')}{item.name}</strong>
    <p>{t('音源使用 ', 'Uses ')}{item.ranges.map(([a, b]) => `${clock(a, true)}–${clock(b, true)}`).join(t('、', ', '))}{item.ranges.length > 1 ? t(`（共 ${item.ranges.length} 段）`, ` (${item.ranges.length} segments)`) : ''}{item.source_duration_seconds != null ? t(`／原曲 ${clock(item.source_duration_seconds, true)}`, ` of ${clock(item.source_duration_seconds, true)}`) : ''}</p>
    <p>{item.provenance.creator ? t(`作者：${item.provenance.creator} · `, `By ${item.provenance.creator} · `) : ''}{item.provenance.license === 'by' ? `CC BY ${item.provenance.license_version ?? ''}` : item.provenance.license === 'cc0' ? 'CC0' : item.provenance.license === 'user_supplied' ? t('使用者提供', 'Your own') : item.provenance.license ?? t('授權條件尚未取得', 'License not known yet')}</p>
    {item.provenance.attribution && <p>{t('署名內容：', 'Credit: ')}{item.provenance.attribution}</p>}
    {item.provenance.changes && <p>{t('使用方式：', 'Changes: ')}{item.provenance.changes}</p>}
    {item.provenance.source_url && <a href={item.provenance.source_url} target="_blank" rel="noreferrer">{t('曲目來源', 'Track source')}</a>}{' '}
    {item.provenance.license_url && <a href={item.provenance.license_url} target="_blank" rel="noreferrer">{t('授權條件', 'License')}</a>}
  </div>)}</>
}
