import { t } from './i18n'
import type { ChangeReport, FilmEditChange } from './api'
import { editPlace, editText } from './filmFacts'

/** What comes first in any account of a film: what it still lacks, and where it does something else than was asked. */
export function ReportFirst({ report }: { report: ChangeReport }) {
  return <>
    {report.open && report.open.length > 0 && <section className="rv-report-first"><h5>{t('還差什麼', 'Still open')}</h5><ul>
      {report.open.map((line, index) => <li key={index}>{line}</li>)}</ul></section>}
    {report.otherwise && report.otherwise.length > 0 && <section className="rv-report-first"><h5>{t('沒照要求做的', 'Not as you asked')}</h5><ul>
      {report.otherwise.map((line, index) => <li key={index}>{line}</li>)}</ul></section>}
  </>
}

/** What is not there, or was not done: read without opening anything. */
export function ReportMissing({ report }: { report: ChangeReport }) {
  const left = report.not_done.filter((item) => item.reason === 'left' || !item.reason), nothing = report.edits && !report.edits.length
  if (!report.lacking?.length && !left.length && !nothing) return null
  return <div className="rv-report-lacks">
    {nothing && <p>{t('片子沒變', 'The film did not change')}</p>}
    {report.lacking?.map((line, index) => <p key={index}>{line}</p>)}
    {left.length > 0 && <section><h5>{t('沒做到的地方', 'Not done')}</h5><ul>{left.map((item, index) => <li key={index}>{item.what}</li>)}</ul></section>}
  </div>
}

type Yours = Extract<FilmEditChange, { what: 'shot' | 'layer' }> & { yours: NonNullable<Extract<FilmEditChange, { what: 'shot' | 'layer' }>['yours']> }
export type PutBack = { shot: string | null; name: string; back: NonNullable<Yours['yours']['back']> }
/** What the person had changed by hand and is another now, whether they asked for that or not: each with what it was, and their words can be put back. */
export const yoursIn = (report?: ChangeReport | null) => (report?.edits ?? []).flatMap((edit) => edit.changes.filter((one): one is Yours => one.what === 'layer' && Boolean(one.yours)).map((change) => ({ edit, change })))
export function ReportYours({ report, disabled, onPutBack }: { report: ChangeReport; disabled?: boolean; onPutBack?: (back: PutBack) => void }) {
  const found = yoursIn(report)
  if (!found.length) return null
  const names = { words: '', place: t('位置', 'place'), type: t('字型', 'lettering'), gone: '' }
  return <section className="rv-report-yours"><h5>{t('你改過的，AI 這次改了', 'You had changed these; the AI changed them')}</h5><ul>{found.map(({ edit, change }, index) => {
    const { of, back } = change.yours, rest = of.map((one) => names[one]).filter(Boolean).join(t('、', ', '))
    return <li key={index}><span>{of[0] === 'gone' ? editText(change, t) : <>{of.includes('words') && t(`「${change.was}」 → 「${change.text}」`, `“${change.was}” → “${change.text}”`)}
      {rest && <>{of.includes('words') && <br />}{t(`「${change.text || change.name}」的${rest}`, `“${change.text || change.name}”: ${rest}`)}</>}</>}</span>
      {back && onPutBack && <button type="button" className="button secondary" disabled={disabled} onClick={() => onPutBack({ shot: edit.shot, name: change.name!, back })}>{t('換回我的', 'Put mine back')}</button>}</li>
  })}</ul></section>
}

/** What became different, shot by shot, as Clipen read it from both versions. */
function ReportEdits({ edits }: { edits: NonNullable<ChangeReport['edits']> }) {
  return <section className="rv-report-edits"><h5>{t('改了哪裡', 'What became different')}</h5>
    <ul>{edits.map((edit, index) => <li key={index}><strong>{editPlace(edit, t)}</strong><ul>{edit.changes.map((change, n) => <li key={n}>{editText(change, t)}</li>)}</ul></li>)}</ul></section>
}

/** The account the AI gave of one change: what it is now, what changed and why, each note answered, and what it did not do. */
export function ChangeReportView({ report, request, excludeNeedsYou = false, hideSummary = false, wholeSummary = null }: { report: ChangeReport; request?: string | null; excludeNeedsYou?: boolean; hideSummary?: boolean; wholeSummary?: string | null }) {
  // What was left undone stands above the details already, where there is one.
  const notDone = report.not_done.filter((item) => !(excludeNeedsYou && item.reason === 'needs_you') && !(hideSummary && (item.reason === 'left' || !item.reason)))
  const notices = report.notices ?? []
  const empty = !report.edits?.length && !report.changes.length && !report.notes.length && !report.not_done.length && !notices.length
  return <div className="rv-report-body">
    {request && <p className="rv-report-request"><span>{t('你的要求', 'You asked')}</span>{request}</p>}
    {report.summary && !hideSummary && report.open && <p className="rv-report-summary">{report.summary}</p>}
    {!hideSummary && <ReportFirst report={report} />}
    {report.viewer && !report.open && !hideSummary && <p className="rv-report-viewer">{report.viewer}</p>}
    {wholeSummary && <p className="rv-report-summary">{wholeSummary}</p>}
    {report.summary && !hideSummary && !report.open && <p className="rv-report-summary">{report.summary}</p>}
    {notices.length > 0 && <section className="rv-report-notices"><h5>{t('請留意', 'Worth knowing')}</h5><ul>
      {notices.map((notice, index) => <li key={index}>{notice}</li>)}</ul></section>}
    {report.edits && report.edits.length > 0 && <ReportEdits edits={report.edits} />}
    {!report.edits && report.changes.length > 0 && <section><h5>{t('改了什麼', 'What changed')}</h5><ol className="rv-report-changes">
      {report.changes.map((change, index) => <li key={index}><strong>{change.what}</strong><span>{change.why}</span></li>)}</ol></section>}
    {report.notes.length > 0 && <section><h5>{t('你的注記', 'Your notes')}</h5><ul className="rv-report-notes">
      {report.notes.map((note) => <li key={note.reference_id} className={`is-${note.outcome}`}>
        <span className="rv-report-outcome">{note.outcome_label}</span>
        <div>{note.note && <q>{note.note}</q>}<p>{note.explanation}</p>
          {note.reason_label && <small className="rv-report-reason">{note.reason_label}</small>}</div></li>)}</ul></section>}
    {notDone.length > 0 && <section className="rv-report-missing"><h5>{t('沒做到的地方', 'Not done')}</h5><ul>
      {notDone.map((item, index) => <li key={index} className={item.reason ? `is-${item.reason}` : undefined}>
        {item.reason_label && <span className="rv-report-reason">{item.reason_label}</span>}
        <strong>{item.what}</strong>{item.detail && <span>{item.detail}</span>}</li>)}</ul></section>}
    {empty && (!report.summary || hideSummary) && <p className="rv-hint">{t('沒有明細', 'No details')}</p>}
  </div>
}
