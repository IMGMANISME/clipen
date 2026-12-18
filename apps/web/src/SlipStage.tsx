import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { t } from './i18n'
import { useSourceStills } from './sourceStills'

type Props = {
  /** The shot's source file, played straight in the browser. */
  src: string
  /** Where in the source the shot now starts, and how long it is, in seconds. */
  from: number; length: number; fps: number
  /** How far into the shot the playhead is, in seconds. */
  at: number
  /** Playing the new stretch over and over, to check it in motion. */
  playing: boolean
  onStop: () => void
  /** What to show when the browser cannot play the source file. */
  fallback: ReactNode
}

/** The picture while changing which part of a shot is used: the frame under the playhead, live, with its first and last frames small beside it. */
export function SlipStage({ src, from, length, fps, at, playing, onStop, fallback }: Props) {
  const player = useRef<HTMLVideoElement>(null)
  const wanted = useRef(from + at)
  const [broken, setBroken] = useState(false)
  const last = Math.max(0, length - 1 / fps)
  const ends = useSourceStills(broken ? null : src, [from, from + last], 96, 150)
  // Still: show the playhead's frame. Seeks are not queued; whichever time is newest when one lands is shown next.
  useEffect(() => {
    const element = player.current
    if (!element || playing) return
    element.pause()
    wanted.current = from + Math.min(at, last)
    if (!element.seeking) element.currentTime = wanted.current
  }, [from, at, last, playing])
  // Playing: loop the shot's new stretch, from its start, until stopped.
  useEffect(() => {
    const element = player.current
    if (!element || !playing) return
    element.currentTime = from
    element.muted = false
    void element.play().catch(() => onStop())
    return () => { element.pause(); element.muted = true }
  }, [playing, from]) // eslint-disable-line react-hooks/exhaustive-deps
  if (broken) return <>{fallback}</>
  return <div className="rv-slip-live">
    <video ref={player} src={src} preload="auto" playsInline muted aria-label={t('換用後的畫面', 'The shot with the new part')}
      onError={() => setBroken(true)}
      onSeeked={(event) => {
        const element = event.currentTarget
        if (!playing && Math.abs(element.currentTime - wanted.current) > .5 / fps) element.currentTime = wanted.current
      }}
      onTimeUpdate={(event) => {
        const element = event.currentTarget
        if (playing && (element.currentTime >= from + length || element.currentTime < from - .25)) element.currentTime = from
      }} />
    <div className="rv-slip-ends">
      {[t('開頭', 'Start'), t('結尾', 'End')].map((label, index) => <figure key={label}>
        {ends.stills[index] ? <img src={ends.stills[index]} alt="" /> : <span className="rv-slip-ends-wait" />}
        <figcaption>{label}</figcaption></figure>)}
    </div>
    <p className="rv-slip-live-key">{playing ? t('空白鍵：停止播放', 'Space: stop') : t('空白鍵：循環播放這段', 'Space: play this part in a loop')}</p>
  </div>
}
