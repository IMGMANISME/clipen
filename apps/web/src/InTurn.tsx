import { useEffect, useRef, useState } from 'react'

/** A window keeps no more than six conversations with Clipen going at a time. Stills of a slow disk would take them all, and what the
 *  person presses would wait behind them: so they are asked for a few at a time. */
const MOST = 3
let going = 0
const waiting: (() => void)[] = []

function take(begin: () => void) { if (going < MOST) { going += 1; begin() } else waiting.push(begin) }
function give() { const next = waiting.shift(); if (next) next(); else going -= 1 }

/** A picture that is fetched once it is nearly in sight and it is its turn. */
export function InTurn({ src, onFail }: { src: string; onFail: () => void }) {
  const place = useRef<HTMLSpanElement>(null)
  const [near, setNear] = useState(false)
  const [mine, setMine] = useState(false)
  const [there, setThere] = useState(false)
  const over = useRef<() => void>(() => undefined)
  useEffect(() => {
    if (near || !place.current) return
    const watch = new IntersectionObserver((seen) => { if (seen.some((one) => one.isIntersecting)) setNear(true) }, { rootMargin: '300px' })
    watch.observe(place.current)
    return () => watch.disconnect()
  }, [near])
  useEffect(() => {
    if (!near) return
    let state: 'waiting' | 'going' | 'over' = 'waiting'
    const begin = () => { state = 'going'; setMine(true) }
    over.current = () => {
      if (state === 'going') give()
      else if (state === 'waiting') waiting.splice(waiting.indexOf(begin), 1)
      state = 'over'
    }
    take(begin)
    return () => over.current()
  }, [near])
  return mine ? <img alt="" className={there ? 'is-there' : undefined} src={src} onLoad={() => { setThere(true); over.current() }} onError={() => { over.current(); onFail() }} /> : <span ref={place} aria-hidden="true" />
}
