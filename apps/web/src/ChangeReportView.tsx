import { t } from './i18n'
import type { ChangeReport } from './api'

/** The account the AI gave of one change: what it is now, what changed and why, each note answered, and what it did not do. */
export function ChangeReportView({ report, request, excludeNeedsYou = false, hideSummary = false }: { report: ChangeReport; request?: string | null; excludeNeedsYou?: boolean; hideSummary?: boolean }) {
  const notDone = excludeNeedsYou ? report.not_done.filter((item) => item.reason !== 'needs_you') : report.not_done
  const notices = report.notices ?? []
  const empty = !report.changes.length && !report.notes.length && !report.not_done.length && !notices.length
  return <div className="rv-report-body">
    {request && <p className="rv-report-request"><span>{t('你的要求', 'You asked')}</span>{request}</p>}
    {report.summary && !hideSummary && <p className="rv-report-summary">{report.summary}</p>}
    {notices.length > 0 && <section className="rv-report-notices"><h5>{t('請留意', 'Worth knowing')}</h5><ul>
      {notices.map((notice, index) => <li key={index}>{notice}</li>)}</ul></section>}
    {report.changes.length > 0 && <section><h5>{t('改了什麼', 'What changed')}</h5><ol className="rv-report-changes">
      {report.changes.map((change, index) => <li key={index}><strong>{change.what}</strong><span>{change.why}</span></li>)}</ol></section>}
    {report.notes.length > 0 && <section><h5>{t('你的注記', 'Your notes')}</h5><ul className="rv-report-notes">
      {report.notes.map((note) => <li key={note.reference_id} className={`is-${note.outcome}`}>
        <span className="rv-report-outcome">{note.outcome_label}</span>
        <div>{note.note && <q>{note.note}</q>}<p>{note.explanation}</p>
          {note.reason_label && <small className="rv-report-reason">{note.reason_label}</small>}</div></li>)}</ul></section>}
    {notDone.length > 0 && <section className="rv-report-missing"><h5>{t('沒做到的地方', 'Not done')}</h5><ul>
      {notDone.map((item, index) => <li key={index} className={item.reason ? `is-${item.reason}` : undefined}>
        {item.reason_label && <span className="rv-report-reason">{item.reason_label}</span>}
        <strong>{item.what}</strong>{item.detail && <span>{item.detail}</span>}</li>)}</ul>
      {notDone.some((item) => item.reason === 'needs_you') && <p className="rv-hint">{t('回覆「需要你決定或提供」的項目後，下一次修改 AI 會接著做。', 'Answer the items marked “needs you” and the AI picks them up in the next revision.')}</p>}</section>}
    {empty && (!report.summary || hideSummary) && <p className="rv-hint">{t('目前還沒有這一版的修改明細。', 'No detailed change notes for this version yet.')}</p>}
  </div>
}
