import { Component, type ReactNode } from 'react'
import { ApiError, tellPageError } from './api'
import { t } from './i18n'

const noted = (error: unknown) => tellPageError(error instanceof Error ? error.message : String(error), error instanceof Error ? error.stack ?? '' : '')
export function noteUncaught(): void {
  window.addEventListener('error', (event) => { if (event.error) noted(event.error) })
  window.addEventListener('unhandledrejection', (event) => { if (!(event.reason instanceof ApiError)) noted(event.reason) })
}

/** What is left when the page itself breaks: words and a button, in place of nothing. */
export class PageBroke extends Component<{ children: ReactNode }, { broke: boolean }> {
  state = { broke: false }
  static getDerivedStateFromError() { return { broke: true } }
  componentDidCatch(error: unknown) { noted(error) }
  render() {
    if (!this.state.broke) return this.props.children
    return <div className="app-shell"><div className="app-viewport"><main className="system-main"><section className="system-card warning" role="alert"><span className="notice-symbol">!</span>
      <div><h1>{t('無法顯示這個畫面', 'This page cannot be shown')}</h1><p>{t('已儲存的內容不受影響，請重新載入。', 'Saved work is not affected. Please reload.')}</p>
        <div className="rv-row"><button type="button" className="button primary" onClick={() => window.location.reload()}>{t('重新載入', 'Reload')}</button>
          <button type="button" className="button secondary" onClick={() => { window.location.href = '/' }}>{t('回到所有作品', 'All projects')}</button></div></div></section></main></div></div>
  }
}
