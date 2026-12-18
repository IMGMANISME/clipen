import { useEffect, useState } from 'react'
import { useLocale } from './i18n'
import { getUpdateStatus } from './api'
import type { UpdateStatus } from './api'

/** A newer Clipen on npm and what each version changed, from clipen.app; checked again every few hours. */
export function useUpdates(ready: boolean) {
  const [status, setStatus] = useState<UpdateStatus | null>(null)
  const lang = useLocale()
  useEffect(() => {
    // Asked once the session is open; before that the server would turn the request away.
    if (!ready) return
    let disposed = false
    const load = () => void getUpdateStatus().then((value) => { if (!disposed) setStatus(value) }).catch(() => {})
    load()
    const timer = window.setInterval(load, 3 * 60 * 60 * 1000)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [ready, lang])
  return status
}
