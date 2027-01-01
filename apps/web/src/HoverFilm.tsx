import { useEffect, useRef, useState } from 'react'
import { calm } from './motion'

// Long enough that passing over a page of cards starts nothing.
const RESTS = 250

/** A film or clip that plays, once and without sound, while the pointer rests on its card or the keyboard is on it. Until then nothing
 * is read, and it is let go of the moment the card is left: one plays at a time. What cannot be played leaves the still as it is.
 * The card is the nearest thing around it that carries data-plays. */
export function HoverFilm({ src, from = 0 }: { src: string; from?: number }) {
  const mark = useRef<HTMLSpanElement>(null)
  const film = useRef<HTMLVideoElement>(null)
  const [on, setOn] = useState(false)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    const card = mark.current?.closest('[data-plays]')
    if (!card) return
    let timer = 0
    const start = () => { window.clearTimeout(timer); if (!calm()) timer = window.setTimeout(() => setOn(true), RESTS) }
    const stop = () => {
      window.clearTimeout(timer)
      // A film that is only taken off the page may go on being read for a while.
      if (film.current) { film.current.pause(); film.current.removeAttribute('src'); film.current.load() }
      setOn(false); setReady(false)
    }
    // A finger has no way to rest on something: there it only opens.
    const enter = (event: Event) => { if ((event as PointerEvent).pointerType === 'mouse') start() }
    const focus = (event: Event) => { if ((event.target as Element).matches(':focus-visible')) start() }
    const heard: [string, (event: Event) => void][] = [['pointerenter', enter], ['pointerleave', stop], ['focusin', focus], ['focusout', stop]]
    heard.forEach(([name, does]) => card.addEventListener(name, does))
    return () => { stop(); heard.forEach(([name, does]) => card.removeEventListener(name, does)) }
  }, [])
  return <span ref={mark} className="hover-film" aria-hidden="true">
    {on && <video ref={film} src={src} muted playsInline preload="auto" className={ready ? 'is-on' : undefined}
      onLoadedMetadata={(event) => { if (from) event.currentTarget.currentTime = from; void event.currentTarget.play().catch(() => undefined) }}
      onPlaying={() => setReady(true)} onError={() => { setOn(false); setReady(false) }} />}
  </span>
}
