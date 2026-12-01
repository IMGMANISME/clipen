import { t } from './i18n'
import { StudioIcon } from './StudioIcon'
import { GITHUB_URL } from './star'

/** The quiet way in, always in the top bar. */
export function GitHubLink() {
  return (
    <a className="star-link" href={GITHUB_URL} target="_blank" rel="noreferrer" title={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')} aria-label={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')}>
      <StudioIcon name="star" size={14} />GitHub
    </a>
  )
}

export function StarCard({ onClose }: { onClose: () => void }) {
  return (
    <aside className="star-card" role="status" aria-label={t('在 GitHub 給 Clipen 一顆星', 'Star Clipen on GitHub')}>
      <div>
        <strong>{t('影片做好了 🎉', 'Your film is ready 🎉')}</strong>
        <p>{t('如果 Clipen 幫上忙，到 GitHub 給它一顆星，讓更多人找到它。', 'If Clipen helped, a star on GitHub helps others find it.')}</p>
        <a className="button primary" href={GITHUB_URL} target="_blank" rel="noreferrer" onClick={onClose}><StudioIcon name="star" size={14} />{t('到 GitHub 給星', 'Star on GitHub')}</a>
      </div>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClose}>×</button>
    </aside>
  )
}
