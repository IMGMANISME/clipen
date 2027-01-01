import { useEffect } from 'react'
import { saysAway } from './api'

const BACK = 'clipen:footage-back'

/** The disk of the footage is connected again. */
export const footageIsBack = () => window.dispatchEvent(new Event(BACK))

/** What was said of a disk that was not connected goes once it is. */
export function useFootageBack<T extends string | null>(say: (change: (last: T) => T) => void, nothing: NoInfer<T>) {
  useEffect(() => {
    const back = () => say((last) => (saysAway(last) ? nothing : last))
    window.addEventListener(BACK, back)
    return () => window.removeEventListener(BACK, back)
  }, [say, nothing])
}
