import { ApiError } from './api'
import { t } from './i18n'
import { NOT_ANSWERING, type Told } from './Silence'
import { StudioIcon } from './StudioIcon'

const KNOWN: Record<string, () => Told> = {
  disk_full: () => ({ title: t('磁碟空間不足', 'The disk is full'), next: t('進度已保留，釋出空間後可繼續。', 'Your progress is kept. Free some space to continue.') }),
  disk_readonly: () => ({ title: t('磁碟無法寫入', 'The disk cannot be written to'), next: t('進度已保留，請確認磁碟未鎖定。', 'Your progress is kept. Check that the disk is not locked.') }),
  workspace_gone: () => ({ title: t('作品磁碟未連接', 'The project disk is not connected'), next: t('連接後自動恢復。', 'This resumes automatically once it is connected.') }),
  workspace_moved: () => ({ title: t('找不到作品資料夾', 'The project folder cannot be found'), next: t('還原位置後自動恢復。', 'This resumes automatically once its location is restored.') }),
}

/** Why it is, where the reason is one that the page has words for. */
export const knownTrouble = (caught: unknown): Told | null => (caught instanceof ApiError ? KNOWN[caught.code]?.() ?? null : null)

/** An answer that says why is told as it says it; only silence is a lost connection. */
export function troubleOf(caught: unknown): Told {
  if (!(caught instanceof ApiError) || caught.status === 0) return NOT_ANSWERING()
  return knownTrouble(caught) ?? { title: t('無法讀取這個作品', 'This project cannot be read'), next: caught.message }
}

/** In the place and the look of the line that says how a film is coming along. */
export function Trouble({ told, onAgain }: { told: Told; onAgain?: () => void }) {
  return <section className="production-status-line has-problem" aria-label={t('狀態', 'Status')} data-trouble>
    <div className="production-status-top">
      <span className="production-status-dot" aria-hidden="true" />
      <p className="production-status-headline" role="status"><strong>{told.title}</strong></p>
      <p className="production-status-detail"><span>{told.next}</span></p>
      {onAgain && <div className="production-status-actions"><button type="button" className="button secondary" onClick={onAgain}><StudioIcon name="refresh" size={16} />{t('再試一次', 'Try again')}</button></div>}
    </div>
  </section>
}
