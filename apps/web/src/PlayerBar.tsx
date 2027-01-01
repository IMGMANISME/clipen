import { useEffect, useState } from 'react'
import type { RefObject } from 'react'
import { fullscreenElement } from './fullscreenEscape'
import { t } from './i18n'
import { clock } from './reviewModel'
import { StudioIcon } from './StudioIcon'

export const SPEEDS = [0.25, 0.5, 1, 1.5, 2] as const
const VOLUME = 'clipen.player-volume'
function savedVolume(): number { try { const value = Number(localStorage.getItem(VOLUME) ?? 1); return value >= 0 && value <= 1 ? value : 1 } catch { return 1 } }

/** The film's own controls, under the picture and never over it. The speed is only how it is watched: the film stays as it is. */
export function PlayerBar({ player, film, stage, now, seconds, fps, paused, onSeek, onStep, cover, disabled }: {
  player: RefObject<HTMLVideoElement | null>; film: string; stage: RefObject<HTMLElement | null>; now: number; seconds: number; fps: number; paused: boolean; onSeek: (seconds: number) => void; onStep: (frames: number) => void; disabled: boolean
  /** Whether this picture is the film's cover, and making it that; pressed once more, it is chosen for the person again. */ cover?: { here: boolean; pick: () => void } | null
}) {
  const [speed, setSpeed] = useState(1)
  const [volume, setVolume] = useState(savedVolume)
  const [muted, setMuted] = useState(false)
  const [full, setFull] = useState(false)
  // Another version of the film is another player: it plays on as the person had set the last one.
  useEffect(() => {
    const element = player.current
    if (!element) return
    element.defaultPlaybackRate = speed; element.playbackRate = speed; element.volume = volume; element.muted = muted
  }, [player, film, speed, volume, muted, disabled])
  useEffect(() => {
    const change = () => setFull(Boolean(stage.current) && fullscreenElement(document) === stage.current)
    document.addEventListener('fullscreenchange', change)
    return () => document.removeEventListener('fullscreenchange', change)
  }, [stage])
  const toggle = () => { const element = player.current; if (element) void (element.paused ? element.play().catch(() => undefined) : element.pause()) }
  const loud = (value: number) => { setVolume(value); setMuted(false); try { localStorage.setItem(VOLUME, String(value)) } catch { /* Only for this visit then. */ } }
  const screen = () => void (full ? document.exitFullscreen() : stage.current?.requestFullscreen())?.catch(() => undefined)
  const asCover = t('當封面', 'Use as the cover')
  const last = Math.max(0, seconds - 1 / fps)
  return <div className="rv-player" role="group" aria-label={t('播放', 'Player')}>
    <button type="button" className="rv-icon" disabled={disabled} data-tip={t('上一格（⇧←）', 'Back a frame (⇧←)')} aria-label={t('上一格', 'Back a frame')} onClick={() => onStep(-1)}><StudioIcon name="previous" size={16} /></button>
    <button type="button" className="rv-icon rv-player-play" disabled={disabled} data-tip={t('播放或暫停（空白鍵）', 'Play or pause (Space)')} aria-label={paused ? t('播放', 'Play') : t('暫停', 'Pause')} onClick={toggle}><StudioIcon name={paused ? 'play' : 'pause'} size={18} /></button>
    <button type="button" className="rv-icon" disabled={disabled} data-tip={t('下一格（⇧→）', 'Forward a frame (⇧→)')} aria-label={t('下一格', 'Forward a frame')} onClick={() => onStep(1)}><StudioIcon name="next" size={16} /></button>
    <span className="rv-player-time">{clock(now, true)}<i> / {clock(seconds)}</i></span>
    <input className="rv-player-seek" type="range" min={0} max={last} step={1 / fps} value={Math.min(now, last)} disabled={disabled} aria-label={t('播放位置', 'Position')} aria-valuetext={clock(now)} onChange={(e) => onSeek(Number(e.target.value))} />
    <label className="rv-player-speed"><select aria-label={t('播放速度', 'Playback speed')} value={speed} disabled={disabled} onChange={(e) => setSpeed(Number(e.target.value))}>
      {SPEEDS.map((one) => <option key={one} value={one}>{one}×</option>)}</select></label>
    <button type="button" className="rv-icon" disabled={disabled} aria-pressed={muted} aria-label={muted ? t('開聲音', 'Sound on') : t('靜音', 'Mute')} data-tip={muted ? t('開聲音', 'Sound on') : t('靜音', 'Mute')} onClick={() => setMuted(!muted)}><StudioIcon name={muted || volume === 0 ? 'muted' : 'speaker'} size={16} /></button>
    <input className="rv-player-volume" type="range" min={0} max={1} step={0.05} value={muted ? 0 : volume} disabled={disabled} aria-label={t('音量', 'Volume')} onChange={(e) => loud(Number(e.target.value))} />
    {cover && <button type="button" className="rv-icon rv-player-cover" disabled={disabled} aria-pressed={cover.here} aria-label={asCover} data-tip={cover.here ? t('現在的封面', 'This is the cover') : asCover} onClick={cover.pick}><StudioIcon name="cover" size={16} /></button>}
    <button type="button" className="rv-icon" aria-label={full ? t('離開全螢幕', 'Leave full screen') : t('全螢幕', 'Full screen')} data-tip={full ? t('離開全螢幕', 'Leave full screen') : t('全螢幕', 'Full screen')} onClick={screen}><StudioIcon name={full ? 'shrink' : 'expand'} size={16} /></button>
  </div>
}
