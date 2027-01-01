import { t } from './i18n'

/** Telling the person something finished while they are on another tab: a system notification when
 * they allowed it, and a mark on the tab's title until they come back. */
let plainTitle = ''

export function askToNotify() {
  // Asked when the person starts long work, so the browser shows the request after a click of theirs.
  try {
    if ('Notification' in window && Notification.permission === 'default') void Notification.requestPermission()
  } catch { /* Some browsers refuse outside a click; the title mark still works. */ }
}

export function notifyDone(title: string, body: string) {
  if (!document.hidden) return
  plainTitle ||= document.title
  document.title = `✓ ${title} · ${plainTitle}`
  const restore = () => { if (!document.hidden) { document.title = plainTitle; document.removeEventListener('visibilitychange', restore) } }
  document.addEventListener('visibilitychange', restore)
  try {
    if ('Notification' in window && Notification.permission === 'granted') {
      const shown = new Notification(title, { body, tag: 'clipen-done' })
      shown.onclick = () => { window.focus(); shown.close() }
    }
  } catch { /* The title mark is enough. */ }
}

export const doneTitles = {
  film: () => t('Clipen：影片做好了', 'Clipen: your film is ready'),
  sample: () => t('Clipen：樣片好了，等你看', 'Clipen: the sample is ready for you'),
  question: () => t('Clipen：開剪前想問你一件事', 'Clipen: one question before cutting'),
  cut: () => t('Clipen：影片剪好了', 'Clipen: your film is cut'),
  stopped: () => t('Clipen：AI 停下來了', 'Clipen: the AI stopped'),
  rendered: () => t('Clipen：預覽更新好了', 'Clipen: the preview is updated'),
}
