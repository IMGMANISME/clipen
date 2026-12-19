import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { t } from './i18n'

type Props = {
  /** The shot's source file, played straight in the browser. */
  src: string
  /** Where in the source the shot now starts, and how long it is, in seconds. */
  from: number; length: number; fps: number
  /** How far into the shot the playhead is, in seconds. */
  at: number
  /** The film's shape (width over height), and where the shot's picture is kept when its footage is another shape. */
  aspect: number; focus: { x: number; y: number }
  /** Playing the new part over and over, to check it in motion. */
  playing: boolean
  onStop: () => void
  /** What to show when the browser cannot play the source file. */
  fallback: ReactNode
}

const SPACE_SEEN = 'clipen.slip-space-seen'
const spaceSeen = () => { try { return localStorage.getItem(SPACE_SEEN) === '1' } catch { return true } }

/**
 * The picture while changing which part of a shot is used: the frame under the playhead, live, cut to the film's
 * shape the way it will be exported, in the same place as the film so nothing around it moves.
 */
export function SlipStage({ src, from, length, fps, at, aspect, focus, playing, onStop, fallback }: Props) {
  const player = useRef<HTMLVideoElement>(null)
  const wanted = useRef(from + at)
  const [broken, setBroken] = useState(false)
  // The Space hint shows until Space has been used once.
  const [hint, setHint] = useState(() => !spaceSeen())
  const last = Math.max(0, length - 1 / fps)
  // Still: show the playhead's frame. Seeks are not queued; whichever time is newest when one lands is shown next.
  useEffect(() => {
    const element = player.current
    if (!element || playing) return
    element.pause()
    wanted.current = from + Math.min(at, last)
    if (!element.seeking) element.currentTime = wanted.current
  }, [from, at, last, playing])
  // Playing: loop the shot's new part, from its start, until stopped.
  useEffect(() => {
    const element = player.current
    if (!element || !playing) return
    element.currentTime = from
    element.muted = false
    void element.play().catch(() => onStop())
    return () => { element.pause(); element.muted = true }
  }, [playing, from]) // eslint-disable-line react-hooks/exhaustive-deps
  if (broken) return <>{fallback}</>
  // The video's size and fit are inline, so the review stage's rule for an upright film (fit the whole picture inside
  // the frame) cannot letterbox the footage; it is cut to the film's shape as the export cuts it.
  return <div className="rv-slip-live">
    <div className="rv-slip-frame" style={{ aspectRatio: `${aspect}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${aspect}))` }}>
      <video ref={player} src={src} preload="auto" playsInline muted aria-label={t('換用後的畫面', 'The shot with the new part')}
        style={{ width: '100%', height: '100%', maxHeight: 'none', minHeight: 0, aspectRatio: 'auto', objectFit: 'cover', objectPosition: `${focus.x * 100}% ${focus.y * 100}%` }}
        onError={() => setBroken(true)}
        onPlay={() => { if (hint) { setHint(false); try { localStorage.setItem(SPACE_SEEN, '1') } catch { /* Shown again next time. */ } } }}
        onSeeked={(event) => {
          const element = event.currentTarget
          if (!playing && Math.abs(element.currentTime - wanted.current) > .5 / fps) element.currentTime = wanted.current
        }}
        onTimeUpdate={(event) => {
          const element = event.currentTarget
          if (playing && (element.currentTime >= from + length || element.currentTime < from - .25)) element.currentTime = from
        }} />
    </div>
    {hint && <p className="rv-slip-live-key">{t('空白鍵：循環播放這段', 'Space: play this part in a loop')}</p>}
  </div>
}
