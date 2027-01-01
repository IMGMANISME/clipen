import { useEffect } from 'react'
import { listenForAnswers, useSilent } from './answering'
import { t } from './i18n'

/** What went wrong and what to do: the one shape every failure is told in. */
export type Told = { title: string; next: string }
export const NOT_ANSWERING = (): Told => ({ title: t('Clipen 沒有回應，正在重新連線', 'Clipen is not responding. Reconnecting'), next: t('已儲存的內容不受影響。', 'Saved work is not affected.') })

/** On every page, while the program behind it does not answer; it goes by itself. Not where the page's own line says so already. */
export function Silence() {
  const silent = useSilent()
  useEffect(() => listenForAnswers(), [])
  const told = NOT_ANSWERING()
  return silent ? <p className="rv-toast is-silence" role="status">{told.title}{t('。', '. ')}{told.next}</p> : null
}
