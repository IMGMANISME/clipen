import { useState } from 'react'

export const GITHUB_URL = 'https://github.com/IMGMANISME/clipen'

const ASKED = 'clipen:star-asked'

/** Asked once, the first time a film is downloaded: the moment Clipen has just done its job. */
export function useStarAsk(): [boolean, () => void, () => void] {
  const [open, setOpen] = useState(false)
  function ask() {
    // Remembered as soon as it shows, so leaving without closing it does not bring it back.
    try {
      if (localStorage.getItem(ASKED) === 'yes') return
      localStorage.setItem(ASKED, 'yes')
    } catch { return }
    setOpen(true)
  }
  return [open, ask, () => setOpen(false)]
}
