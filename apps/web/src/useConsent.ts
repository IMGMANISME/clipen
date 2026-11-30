import { useState } from 'react'

/** Agreeing to spend an AI plan's usage, remembered per AI on this browser so it is asked once;
 * unticking it asks again next time. */
export function useConsent(provider: string | undefined): [boolean, (agreed: boolean) => void] {
  const key = `clipen:consent:${provider || 'ai'}`
  const [agreed, setAgreed] = useState(() => { try { return localStorage.getItem(key) === 'yes' } catch { return false } })
  function update(value: boolean) {
    setAgreed(value)
    try { if (value) localStorage.setItem(key, 'yes'); else localStorage.removeItem(key) } catch { /* Asked again next time. */ }
  }
  return [agreed, update]
}
