import { useEffect, useState } from 'react'
import { t } from './i18n'
import { getLikeness } from './referenceFilmData'
import type { Likeness } from './referenceFilmData'

/** A film made with a style learnt from another: both read the same way, side by side. Whether it feels alike is the person's to say. */
export function LikeReference({ projectId, runId, version }: { projectId: string; runId: string; version: string | null }) {
  const [found, setFound] = useState<Likeness | null>(null)
  useEffect(() => {
    let gone = false
    getLikeness(projectId, runId).then((value) => { if (!gone) setFound(value) }).catch(() => undefined)
    return () => { gone = true }
  }, [projectId, runId, version])
  if (!found?.reference || !found.rows?.length) return null
  return <details className="rv-report-more like-reference"><summary>{t(`跟參考片比（${found.reference}）`, `Beside the reference film (${found.reference})`)}</summary>
    <table><thead><tr><th scope="col"><span className="sr-only">{t('項目', 'What')}</span></th><th scope="col">{t('參考片', 'Reference')}</th><th scope="col">{t('這支', 'This film')}</th></tr></thead>
      <tbody>{found.rows.map((row) => <tr key={row.key}><th scope="row">{row.what}</th><td>{row.reference}</td><td>{row.yours}</td></tr>)}</tbody></table>
    <p className="rv-hint">{t('只量得出剪法接不接近', 'Only measures how near the cutting is')}</p></details>
}
