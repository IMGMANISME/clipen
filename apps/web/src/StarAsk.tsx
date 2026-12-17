import { t } from './i18n'
import { StudioIcon } from './StudioIcon'
import { GITHUB_URL } from './star'

/** The quiet way in, always in the top bar. */
export function GitHubLink() {
  return (
    <a className="star-link" href={GITHUB_URL} target="_blank" rel="noreferrer" data-tip={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')} aria-label={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')}>
      <StudioIcon name="star" size={14} />GitHub
    </a>
  )
}

export function StarCard({ onClose }: { onClose: () => void }) {
  return (
    <aside className="star-card" role="status" aria-label={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')}>
      <a className="button ghost" href={GITHUB_URL} target="_blank" rel="noreferrer" onClick={onClose}><StudioIcon name="star" size={14} />{t('給 Clipen 一顆星', 'Star Clipen on GitHub')}</a>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClose}>×</button>
    </aside>
  )
}
